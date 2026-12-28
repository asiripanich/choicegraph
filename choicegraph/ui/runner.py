"""Starting, watching and stopping a run from the app: `choicegraph run` or `choicegraph calibrate` in a child process, as
from a shell.

The app runs exactly the command the person could type (`python -m choicegraph run PROJECT --name NAME ...`, shown
on the page), so a run started here is the same run, saved to the same `runs/NAME`, with the same lint check
before it starts. The app keeps no record of its own: what it shows of a run comes from the run's folder
(run.json, progress.jsonl, run.log) and, until the folder is there, from the child's output.

    progress.jsonl  one line per step start, beat (memory every few seconds) and end, from each process of the run
                    (`where` names the block or phase); summarised here to one row per step of the run order
    run.json        the run's status: running, finished, failed, stopped
    calibration/passes.csv   how near each pass of a calibration came to its targets, written again after each pass

The run's output goes to a file in the temporary folder, not a pipe, so a run goes on when the app is stopped.
One run at a time from one app (one person, one machine). Stop sends Ctrl-C, so the run writes `stopped` to its
run.json as it does when stopped in a shell; a run that goes on is asked again, and terminated after STOP_WAIT seconds.

A run is never replaced by accident: with no name given it takes a free one (`free_name`), and a name that a saved
run has is refused unless the request says it replaces that run by name. The run sets the old one aside (runs/NAME.before)
and deletes it when it finishes (core.saved.runs.prepare). A calibration that stops puts it back
(core.calibration.calibrate.Previous).

When the app has no run of its own going, it follows one that is: a run an earlier app started, or a shell. The run's
run.json holds its process, so the page can show it and stop it (core.saved.runs.going says whether it still goes). Of a run of
several seeds it shows the seed that started last, and Stop stops them all.
"""

from __future__ import annotations

import csv
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import IO, TYPE_CHECKING

from ..errors import SpecError
from ..machine import interrupt

if TYPE_CHECKING:
    from ..core.settings.calibration import Calibration

STOP_WAIT = 20.0
ASK_AGAIN = 3.0  # seconds before a run that goes on is interrupted again: Polars can lose an interrupt inside a query
CALIBRATION = "calibration "  # `where` of the steps of `choicegraph calibrate`: "calibration pass 2"
TAIL = 120  # console lines shown
TAIL_BYTES = 64_000
NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


def free_name(root: Path) -> str:
    """A name no run folder has: base for the first run, then run-2, run-3 ..."""
    from ..core.saved import runs

    names = itertools.chain(["base"], (f"run-{n}" for n in itertools.count(2)))
    return next(n for n in names if not runs.run_folder(root, n).exists())


def _flags(args: dict, flags: dict[str, str]) -> list[str]:
    """The flags of what the page's form was given."""
    cmd = []
    for key, flag in flags.items():
        value = str(args.get(key) or "").strip()
        if value:
            if value.startswith("-") or any(c.isspace() for c in value):
                raise SpecError(f"{key}: {value!r} is not a value")
            cmd += [flag, value]
    return cmd


def command(root: Path, args: dict) -> list[str]:
    """The command for the page's form: `choicegraph run`, or `choicegraph calibrate` for one with a calibration."""
    # -P: the `choicegraph` command does not look for modules in the project's folder either (a queue.py there)
    cmd = [sys.executable, "-P", "-m", "choicegraph"]
    calibration = str(args.get("calibration") or "")
    name = str(args.get("name") or "").strip() or calibration or free_name(root)
    if not set(name) <= NAME_CHARS or name[0] in ".-":
        raise SpecError(f"{name!r} is not a run name: letters, digits, _ . and -, not starting with . or -")
    # always named, so the app knows the folder it watches
    if not calibration:
        flags = {"flow": "--flow", "scenario": "--scenario", "memory": "--memory", "workers": "--workers"}
        return [*cmd, "run", str(root), "--name", name, *_flags(args, flags)]
    if calibration.startswith("-"):
        raise SpecError(f"{calibration!r} is not a calibration")
    passes = str(args.get("passes") or "").strip()
    if passes and (not passes.isdecimal() or int(passes) < 1):
        raise SpecError(f"passes: {passes!r} is not a number of passes, 1 or more")
    # one that carries on keeps the options it had
    form = {"passes": "--passes"} if args.get("resume") else {"sample": "--sample", "passes": "--passes"}
    return [
        *cmd,
        "calibrate",
        calibration,
        str(root),
        "--name",
        name,
        *(["--resume"] if args.get("resume") else []),
        *_flags(args, form),
    ]


def typed(cmd: list[str]) -> str:
    """The command as a person types it in the project's folder."""
    verb, *rest = cmd[4:]
    if verb == "run":
        return " ".join(["choicegraph", verb, ".", *rest[1:]])
    calibration, _, flag, name, *more = rest  # it finds the project it is in, and saves to the calibration's name
    return " ".join(["choicegraph", verb, calibration, *([] if name == calibration else [flag, name]), *more])


def passes_of(folder: Path) -> list[dict]:
    """The passes that a calibration has ended, from the CSV it writes in its run's folder; none in any other run."""
    try:
        with (folder / "calibration" / "passes.csv").open(encoding="utf-8", newline="") as f:
            return [
                {
                    "number": int(r["pass"]),
                    "met": int(r["rows_inside"]),
                    "rows": int(r["target_rows"]),
                    "furthest": float(r["furthest_gap_in_tolerances"]),
                    "seconds": float(r["run_seconds"]),
                }
                for r in csv.DictReader(f)
            ]
    except (OSError, ValueError, TypeError, KeyError):  # none yet, or one being written
        return []


def summarise(path: Path, going: bool = True) -> dict:
    """progress.jsonl as one row per step (package, step number) and pass, in the order the run started them, with how
    many of its processes have started and ended it, its seconds, and the peaks of its processes added up, as steps.csv
    has them (core.parallel.merge); the passes of its loops that have ended; and the memory held now by the processes
    that are in a step (each one's latest line). going: whether the run still goes; in one that ended, a step with no
    end line stopped (a killed process writes none).
    Of a step: seconds, those of its longest process, and until now of one that is in it; held_gb, the most that a process
    held as it ended it; blocks, how many it runs in (null: not in blocks), and parts, those that have begun: {block,
    status, seconds}."""
    steps: dict[tuple, dict] = {}
    passes: dict[tuple, dict] = {}
    memory: dict[str, float] = {}  # where -> the memory its latest line gave
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"steps": [], "passes": [], "memory_gb": None, "processes": 0}
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue  # a line being written
        where = str(e.get("where") or "")
        part = where.removeprefix(CALIBRATION) if where.startswith(CALIBRATION) else None
        if e.get("event") == "pass":
            keep = ("loop", "iteration", "seconds", "demand_change", "converged")
            passes[part, e.get("loop"), e.get("iteration")] = {"part": part, **{k: e.get(k) for k in keep}}
            continue
        key = (part, e.get("package"), e.get("step"), e.get("loop"), e.get("iteration"))
        s = steps.setdefault(
            key,
            {"package": e.get("package"), "step": e.get("step"), "name": e.get("name"), "loop": e.get("loop"),
             "iteration": e.get("iteration"), "part": part, "running": {}, "ended": 0, "stopped": 0, "seconds": 0.0,
             "rows": 0, "peak_gb": None, "held_gb": None, "blocks": None, "parts": {}},
        )  # fmt: skip
        event = e.get("event")
        s["blocks"] = e.get("blocks") or s["blocks"]
        if event == "start":
            s["running"][where] = e.get("at")
            s["parts"][where] = {"status": "running", "seconds": None}
        elif event in ("end", "stopped"):
            s["running"].pop(where, None)
            s["parts"][where] = {"status": "done" if event == "end" else "stopped", "seconds": e.get("seconds")}
            s["ended" if event == "end" else "stopped"] += 1
            s["seconds"] = max(s["seconds"], float(e.get("seconds") or 0))
            s["rows"] += int(e.get("rows") or 0)
            if e.get("peak_gb") is not None:
                so_far, peak = s["peak_gb"] or 0, e["peak_gb"]
                # the run's own process, which has no name, goes on after its blocks and not beside them
                s["peak_gb"] = round(so_far + peak, 3) if where and part is None else max(so_far, peak)
        if e.get("memory_gb") is not None:
            memory[where] = float(e["memory_gb"])
            if event == "end":
                s["held_gb"] = max(s["held_gb"] or 0.0, memory[where])
    rows = []
    busy: set[str] = set()  # the processes in a step now
    for s in steps.values():
        running = s.pop("running")
        if not going and running:
            s["stopped"] += len(running)
            for where in running:
                s["parts"][where]["status"] = "stopped"
            running = {}
        if running:
            s["seconds"] = max(s["seconds"], *(_since(at) for at in running.values()))
        s["parts"] = (
            sorted(({"block": _block(w), **p} for w, p in s["parts"].items()), key=lambda p: p["block"])
            if s["blocks"]
            else []
        )
        s["status"] = "running" if running else "stopped" if s["stopped"] else "done"
        s["where"] = sorted(running)
        busy |= set(running)
        rows.append(s)
    held = [memory[w] for w in busy if w in memory]
    return {
        "steps": rows,
        "passes": list(passes.values()),
        "memory_gb": round(sum(held), 2) if held else None,
        "processes": len(busy),
    }


def _since(at: object) -> float:
    """Seconds since a line of progress.jsonl was written, by its `at`, the local time."""
    try:
        return round(max(0.0, (datetime.now() - datetime.fromisoformat(str(at))).total_seconds()), 1)
    except (ValueError, TypeError):
        return 0.0


def _block(where: str) -> int:
    """The number of the block that a process is: 2 of "pass 3, block 2"."""
    found = re.search(r"\bblock (\d+)$", where)
    return int(found[1]) if found else 0


def _meta(folder: Path) -> dict:
    """The run.json of a run's folder, or the seeds.json of a run of several seeds."""
    from ..core.saved import runs, seeds

    for marker in ("run.json", seeds.FILE):
        try:
            meta = runs.said(folder / marker)
        except (OSError, ValueError):
            continue
        return meta if isinstance(meta, dict) else {}
    return {}


def _seconds(meta: dict, going: bool) -> float | None:
    """How long a run has taken, by its run.json: until now while it goes, else what it says itself (a run of several
    seeds says when it began and ended). None when it does not say."""
    if not going and meta.get("seconds") is not None:
        return meta["seconds"]
    try:
        ended = time.time() if going else datetime.fromisoformat(str(meta.get("ended"))).timestamp()
        return round(max(0.0, ended - datetime.fromisoformat(str(meta.get("started"))).timestamp()), 1)
    except ValueError:
        return None


def _reason(console: list[str]) -> str | None:
    """Why the command did not run, from what it printed: its last message (`choicegraph run: ` and the like), else its last report
    of a failure (core.reporting.failure.report), else its last line."""

    def beside(line: str) -> bool:  # what may stand around the reason, and is none
        return line.startswith(
            ("no step ran, so ", "full traceback: ", "Traceback (most recent call last)", "kernels: ")
        )

    for starts in (("choicegraph run: ", "choicegraph calibrate: "), ("stopped: ", "FAILED: ", "FAILED in ")):
        at = max((k for k, line in enumerate(console) if line.startswith(starts)), default=None)
        if at is not None:
            said = "\n".join(itertools.takewhile(lambda line: not beside(line), console[at:])).strip()
            return said if said.startswith("FAILED") else re.sub(r"^(choicegraph \w+|stopped): ", "", said)
    return next((line.strip() for line in reversed(console) if line.strip() and not beside(line)), None)


def _failed_steps(progress: dict, status: object) -> dict:
    """The same progress; a step that a failed run stopped in is the one that failed."""
    if status == "failed":
        for s in progress["steps"]:
            if s["status"] == "stopped":
                s["status"] = "failed"
    return progress


class Runner:
    """The one run the app started, if any; else one that something else started and still goes."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.proc: subprocess.Popen | None = None
        self.cmd: list[str] = []
        self.name = ""
        self.flow = ""  # the flow asked for; empty: the first of run:
        self.calibration: dict | None = None  # {name, limit, passes, from} of a calibration: the passes last seen
        self.started = 0.0
        self.ended: float | None = None
        self.output: Path | None = None  # what the run prints, until its folder has a run.log
        self.told_to_stop = False
        self.replaces: str | None = None  # the key (run.json) of the run that this one replaces
        self.followed: tuple[str, int] | None = None  # (name, process) of a run the app did not start
        self._lock = threading.Lock()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, args: dict) -> dict:
        from ..core.saved import runs

        with self._lock:
            if self.running():
                raise SpecError(f"run {self.name} is still going; stop it first")
            cmd = command(self.root, args)
            folder = runs.run_folder(self.root, cmd[cmd.index("--name") + 1])
            aim, carried = self._aim(str(args.get("calibration") or ""), folder if args.get("resume") else None)
            if folder.exists() and args.get("replace") != folder.name:
                raise SpecError(
                    f"runs/{folder.name} holds a saved run; give this one another name, or say it replaces it"
                )
            self.name, self.replaces = folder.name, _meta(folder).get("key")
            out = tempfile.NamedTemporaryFile(prefix="choicegraph-ui-run-", suffix=".txt", delete=False)
            self.output = Path(out.name)
            with out:  # a file, not a pipe: the run goes on writing when the app stops
                self.proc = self._begin(cmd, out)
            self.flow = aim.flow or "" if aim else str(args.get("flow") or "").strip()
            limit = aim and int(cmd[cmd.index("--passes") + 1] if "--passes" in cmd else aim.passes)
            self.calibration = {"name": aim.name, "limit": limit, "passes": [], "from": carried} if aim else None
            self.cmd, self.started, self.ended = cmd, time.time(), None
            self.told_to_stop, self.followed = False, None
        return self.status()

    def _begin(self, cmd: list[str], out: IO[bytes]) -> subprocess.Popen:
        """Start the command, which prints to `out`."""
        return subprocess.Popen(
            cmd,
            cwd=self.root,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"},
            **interrupt.apart(),  # Ctrl-C in the app's terminal stops the app, not the run
        )

    def _aim(self, name: str, carry_on: Path | None) -> "tuple[Calibration | None, int | None]":
        """The calibration of a name, read from its file, and the pass that it carries on from, of one stopped in the run's
        folder `carry_on`; None for no name, and for one that starts over."""
        from ..core.calibration import calibrate
        from ..core.settings import calibration
        from ..core.settings.project_decl import ProjectDecl

        if not name:
            return None, None
        decl = ProjectDecl.load(self.root)
        aim = calibration.read(decl.chain, name)
        at = calibrate.stopped(ProjectDecl.load(self.root, flow=aim.flow), name, carry_on) if carry_on else None
        return aim, at.passes if at is not None and not at.changed else None

    def console(self) -> list[str]:
        """The last lines the run printed."""
        return [] if self.output is None else self._tail(self.output)

    @staticmethod
    def _tail(path: Path) -> list[str]:
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - TAIL_BYTES))
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return []
        return text.replace("\r", "\n").splitlines()[-TAIL:]

    def stop(self, name: str | None = None) -> dict:
        """Stop a run by its name; with none, the one that `status` shows."""
        proc = self.proc
        if proc is None or proc.poll() is not None or name not in (None, self.name):
            return self._stop_followed(name)
        self.told_to_stop = True

        def stop(at_once: bool = False) -> None:
            interrupt.stop(proc.pid, self._seeds(self.name), at_once)

        try:
            stop()
        except OSError:  # it is over, or so new that it does not listen yet
            proc.terminate()
        self._insist(self.name, lambda: proc.poll() is None, stop)
        return self.status()

    def _seeds(self, name: str) -> list[int]:
        """The processes of the seeds that are going, of a run of several: the process of them all waits for them."""
        from ..core.saved import runs, seeds

        metas = seeds.run_metas(runs.run_folder(self.root, name)).values()
        return [meta["pid"] for meta in metas if runs.going(meta)]

    def _insist(self, name: str, going: Callable[[], bool], stop: Callable[..., None]) -> None:
        """See, in the background, that the interrupted run ends: ask again while its run.json does not say that it
        is stopping, and terminate it after STOP_WAIT seconds. One that can't be asked again is over, or heard the
        first time and listens no more: it is left to write how it ended."""
        from ..core.saved import runs

        folder = runs.run_folder(self.root, name)

        def watch() -> None:
            asked = first = time.monotonic()
            while going():
                now = time.monotonic()
                if now - first > STOP_WAIT:
                    with suppress(OSError):
                        stop(at_once=True)
                    return
                if now - asked > ASK_AGAIN and _meta(folder).get("status") == "running":
                    asked = now
                    with suppress(OSError):
                        stop()
                time.sleep(0.25)

        threading.Thread(target=watch, name="choicegraph-ui-stop", daemon=True).start()

    def _going(self, name: str | None = None) -> tuple[str, int] | None:
        """(name, process) of the newest run of the project that is going, whoever started it; name: of that one alone."""
        from ..core.saved import runs

        found = []
        for folder in runs.run_folder(self.root, "base").parent.glob("*"):
            if name not in (None, folder.name):
                continue
            meta = _meta(folder)
            if meta.get("host") != runs.process()["host"]:
                continue  # over, or of another machine or container, whose process ids are not ours
            if runs.going(meta):
                found.append((str(meta.get("started")), folder.name, meta["pid"]))
        return max(found)[1:] if found else None

    def _stop_followed(self, asked: str | None) -> dict:
        now = self._going(asked)
        if now is None or (asked is None and now != self.followed):
            raise SpecError("no run is going" if asked is None else f"run {asked} is not going")
        name, pid = now

        def stop(at_once: bool = False) -> None:
            interrupt.stop(pid, self._seeds(name), at_once)

        try:
            stop()
        except OSError as exc:
            raise SpecError(f"process {pid} could not be stopped: {exc}") from None
        self._insist(name, lambda: self._going(name) == now, stop)
        return self.status()

    def _follow(self) -> dict | None:
        """The run the app follows without having started it, or None."""
        now = self._going()
        self.followed = now or self.followed  # one that ended stays shown, as the app's own does
        return None if self.followed is None else self._saved(self.followed[0], now is not None)

    def of(self, name: str) -> dict:
        """What `status` says, of any run by its name: base, or base/seed_1 for one of several seeds."""
        from .results import saved_folder

        if self.proc is not None and name == self.name and (now := self.status()).get("name") == name:
            return now
        saved_folder(self.root, name)
        whole = name.partition("/")[0]
        return self._saved(name, self._going(whole) is not None)

    def _saved(self, name: str, going: bool) -> dict:
        """What a run's folder says of it."""
        from ..core.saved import runs, seeds

        whole, _, seed = name.partition("/")
        folder = runs.run_folder(self.root, whole)
        if seed:
            folder /= seed
        meta = _meta(folder)
        if seed:
            going = runs.going(meta)
        shown, message, of_seeds = name, meta.get("message"), seeds.is_seeds(folder)
        if of_seeds:  # the seed that started last; its run says what it does
            metas = seeds.run_metas(folder)
            message = next((m["message"] for m in metas.values() if m.get("message")), None)
            if metas:
                seed = max(metas, key=lambda k: (str(metas[k].get("started")), k))
                folder = seeds.folder_of(folder, seed)
                shown = f"{name}/{folder.name}"
        status = "running" if going else runs.status(meta)
        progress = summarise(folder / "progress.jsonl", going)
        calibrates = any(s["part"] for s in progress["steps"])
        return {
            "started": True,
            "followed": True,
            "name": name,
            "shown": shown,
            "command": None,
            "flow": _meta(folder).get("flow"),
            "running": going,
            "returncode": None,
            "seconds": _seconds(meta, going),
            "peak_gb": meta.get("peak_gb"),
            "status": status,
            "message": message,
            "console": self._tail(folder / "run.log"),
            "progress": _failed_steps(progress, status),
            "calibration": {"name": None, "limit": None, "passes": passes_of(folder), "from": None}
            if calibrates
            else None,
            "put_back": False,
        }

    def status(self) -> dict:
        """The run the app started (or follows): its command, whether it goes, its output, and its steps so far.
        shown: the run whose steps they are, name/seed_K in a run of several seeds. seconds: None until it has begun.
        calibration: of a calibration, its passes so far (from: the one it carried on from). put_back: the run it was to replace is there again."""
        from ..core.saved import runs

        if not self.running():
            followed = self._follow()
            if followed is not None:
                return followed
        if self.proc is None:
            return {"started": False}
        folder = runs.run_folder(self.root, self.name)
        going = self.running()  # asked before the files are read: what an ended run left there is final
        meta = _meta(folder)
        if meta.get("status") == "running" and not going:
            meta["status"] = "stopped"  # the process is gone and wrote no end, as core.saved.runs.list_runs says it
        if self.ended is None and not going:
            self.ended = time.time()
        code = None if going else self.proc.poll()
        # the folder holds the run this one replaces until this one starts, and again when it stopped before a step
        ours = meta.get("key") not in (None, self.replaces)
        status, message = (meta.get("status"), meta.get("message")) if ours else (None, None)
        console = self.console()
        if status is None and code is not None:  # it ended before it had a folder: refused, or failed as it started
            status = (
                "finished" if code == 0 else "stopped" if self.told_to_stop or code < 0 or code == 130 else "failed"
            )
            message = _reason(console) if status == "failed" else None
        seconds = _seconds(meta, going) if ours else None
        if seconds is None and self.ended is not None:
            seconds = round(self.ended - self.started, 1)
        progress = summarise(folder / "progress.jsonl", going) if ours else summarise(Path(""))
        if self.calibration is not None and ours:
            self.calibration["passes"] = passes_of(folder) or self.calibration["passes"]
        return {
            "started": True,
            "followed": False,
            "name": folder.name,
            "shown": folder.name if ours else None,
            "command": typed(self.cmd) if self.cmd else None,
            "flow": self.flow or None,
            "running": going,
            "returncode": code,
            "seconds": seconds,
            "peak_gb": meta.get("peak_gb") if ours else None,
            "status": status,
            "message": message,
            "console": console,
            "progress": _failed_steps(progress, status),
            "calibration": self.calibration,
            "put_back": self.replaces is not None and not going and meta.get("key") == self.replaces,
        }
