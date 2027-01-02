"""Starting, watching and stopping what the app runs: `choicegraph run`, `choicegraph study`, `choicegraph calibrate` or a command
that makes a batch of test runs (core.extra_runs), each in a child process, as from a shell.

The app runs exactly the commands the person could type (commands.py), and the page shows them, so a run started here is the same
run, saved to the same `runs/NAME`, with the same check before it starts. The app keeps no record of its own: what it shows of a
run comes from the run's folder (run.json, progress.jsonl, run.log) and, until the folder is there, from the child's output.

    progress.jsonl  one line per step start, beat (memory every few seconds) and end, from each process of the run
                    (`where` names the block or phase); summarised here to one row per step of the run order
    run.json        the run's status: running, finished, failed, stopped (seeds.json, study.json, batch.json: of several runs
                    that are one)
    calibration/passes.csv   how near each pass of a calibration came to its targets, written again after each pass

One press of Start may ask for several commands (`Job`). They go one after the other, each once the one before it has ended, as
long as the app is open: a thread waits for the end (`_watch`), so no page needs to be. When the run of the project as it is
fails, the others are not started: they start from what it ends on, and are read against it. Any other that fails is said, and
the rest goes on.

A command's output goes to a file in the temporary folder, not a pipe, so it goes on when the app is stopped; those that wait
then never start. Stop sends Ctrl-C, so the run writes `stopped` to its run.json as it does when stopped in a shell; a run that goes
on is asked again, and terminated after STOP_WAIT seconds.

A run is never replaced by accident: with no name given it takes a free one (commands.free_name), and a name that a saved
run has is refused unless the request says it replaces that run by name. The run sets the old one aside (runs/NAME.before)
and deletes it when it finishes (core.saved.runs.prepare). A calibration that stops puts it back
(core.calibration.calibrate.Previous).

When the app has no run of its own going, it follows one that is: a run an earlier app started, or a shell. The run's
run.json holds its process, so the page can show it and stop it (core.saved.runs.going says whether it still goes). Of a run of
several seeds it shows the seed that started last, of a study (run_study.py) or a batch the run that did, and Stop stops them all.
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
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, TYPE_CHECKING

from ..errors import SpecError
from ..machine import interrupt
from . import commands
from .commands import Command

if TYPE_CHECKING:
    from ..core.settings.calibration import Calibration

STOP_WAIT = 20.0
ASK_AGAIN = 3.0  # seconds before a run that goes on is interrupted again: Polars can lose an interrupt inside a query
CALIBRATION = "calibration "  # `where` of the steps of `choicegraph calibrate`: "calibration pass 2"
REFUSES = ("run", "calibrate", "study", "compare", "find")  # the commands that say why they did not run by their name
TAIL = 120  # console lines shown
TAIL_BYTES = 64_000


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
    has them (core.parallel.join_block_saves); the passes of its loops that have ended; and the memory held now by the processes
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
    """The run.json of a run's folder, or the seeds.json of a run of several seeds, the study.json of a study, the batch.json of
    a batch."""
    from ..core.saved import runs

    for marker in runs.MARKERS:
        try:
            meta = runs.said(folder / marker)
        except (OSError, ValueError):
            continue
        return meta if isinstance(meta, dict) else {}
    return {}


def _made_of(folder: Path) -> dict | None:
    """The study.json of a study, or the batch.json of a batch, which make the runs in their folder themselves; None for another
    run."""
    from ..core.saved import extra_run_files, study_runs

    if study_runs.is_study(folder):
        return study_runs.read(folder)
    return extra_run_files.read(folder) if extra_run_files.is_batch(folder) else None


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

    refused = tuple(f"choicegraph {verb}: " for verb in REFUSES)
    for starts in (refused, ("stopped: ", "FAILED: ", "FAILED in ")):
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


@dataclass
class Job:
    """One of the commands that a press of Start asked for, with its process once it has begun."""

    command: Command
    proc: subprocess.Popen | None = None
    output: Path | None = None  # what it prints, until its run's folder has a run.log
    started: float = 0.0
    ended: float | None = None
    told_to_stop: bool = False
    left: bool = False  # it never begins: the run that the others start from failed, or all were stopped
    before: dict[str, dict] = field(
        default_factory=dict
    )  # the name of each of its runs -> what that folder said till now

    def going(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def waits(self) -> bool:
        return self.proc is None and not self.left


class Runner:
    """What the app was asked to run, one command after the other; else a run that something else started and still goes."""

    several = True  # whether a run may start processes of its own; a browser tab has one alone

    def __init__(self, root: Path) -> None:
        self.root = root
        self.jobs: list[Job] = []  # of the last press of Start
        self.flow = ""  # the flow asked for; empty: the first of run:
        self.calibration: dict | None = None  # {name, limit, passes, from} of a calibration: the passes last seen
        self.followed: tuple[str, int] | None = None  # (name, process) of a run the app did not start
        self.of_chat: list[str] = []  # the runs that an AI chat on this computer said it started last, in their order
        self.began: Callable[[list[str]], None] = lambda names: None  # told of the runs that were asked for
        self._lock = threading.Lock()

    @property
    def job(self) -> Job | None:
        """The last command that has begun."""
        return next((job for job in reversed(self.jobs) if job.proc is not None), None)

    def running(self) -> bool:
        """Whether something that the app was asked for goes, or waits for it."""
        return any(job.going() or job.waits() for job in self.jobs)

    def forget(self) -> None:
        """Say nothing more of the runs that were asked for, which have ended: their folders have other names now."""
        with self._lock:
            self.jobs, self.flow, self.calibration, self.followed = [], "", None, None

    def plan(self, args: dict) -> dict:
        """What `start` would do (commands.plan)."""
        return commands.plan(self.root, args, self.several)

    # ------------------------------------------------------------------ starting
    def start(self, args: dict) -> dict:
        from ..core.saved import runs

        with self._lock:
            if self.running():
                job = self.job
                raise SpecError(f"run {'' if job is None else self._front(job)} is still going; stop it first")
            asked = commands.asked(self.root, args, self.several)
            one = next(iter(asked[0].makes))
            folder = runs.run_folder(self.root, one)
            aim, carried = self._aim(str(args.get("calibration") or ""), folder if args.get("resume") else None)
            self._make_way(asked, args.get("replace"))
            self.jobs = [Job(command) for command in asked]
            self.flow = aim.flow or "" if aim else asked[0].flow or str(args.get("flow") or "").strip()
            limit = aim and int(str(args.get("passes") or "").strip() or aim.passes)
            self.calibration = {"name": aim.name, "limit": limit, "passes": [], "from": carried} if aim else None
            self.followed = None
            try:
                self._next()
            except BaseException:
                self.jobs = []
                raise
        names = [name for job in self.jobs for name in job.command.makes]
        self.of_chat = [name for name in self.of_chat if name not in names]
        self.began(names)
        return self.status()

    def _make_way(self, asked: list[Command], allowed: object) -> None:
        """Refuse to replace a saved run that the request does not name, and a study whose runs are of an older project."""
        may = allowed if isinstance(allowed, list) else [allowed]
        for command in asked:
            name = next((n for n in command.way if n not in may), None)
            if name is not None:
                raise SpecError(f"runs/{name} holds a saved run; give this one another name, or say it replaces it")
            if command.changed and not command.again:
                name = next(iter(command.makes))
                raise SpecError(
                    f"the runs in runs/{name} are not what this study would run now ({command.changed}); say that it makes "
                    "all of them again"
                )

    def _next(self) -> None:
        """Begin the next command that waits, if there is one. Called holding the lock."""
        from ..core.saved import runs

        job = next((job for job in self.jobs if job.waits()), None)
        if job is None:
            return
        job.before = {name: _meta(runs.run_folder(self.root, name)) for name in job.command.makes}
        out = tempfile.NamedTemporaryFile(prefix="choicegraph-ui-run-", suffix=".txt", delete=False)
        job.output, job.started = Path(out.name), time.time()
        with out:  # a file, not a pipe: the run goes on writing when the app stops
            job.proc = self._begin(job, out)
        self._watch(job)

    def _begin(self, job: Job, out: IO[bytes]) -> subprocess.Popen:
        """Start the command, which prints to `out`."""
        return subprocess.Popen(
            # -P: the `choicegraph` command does not look for modules in the project's folder either (a queue.py there)
            [sys.executable, "-P", "-m", "choicegraph", *job.command.argv],
            cwd=self.root,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"},
            **interrupt.apart(),  # Ctrl-C in the app's terminal stops the app, not the run
        )

    def _watch(self, job: Job) -> None:
        """Have the next command begin once this one has ended, whether or not a page asks."""

        def wait() -> None:
            if job.proc is not None:
                job.proc.wait()
            self._over(job)

        threading.Thread(target=wait, name="choicegraph-ui-next", daemon=True).start()

    def _over(self, job: Job) -> None:
        with self._lock:
            job.ended = job.ended or time.time()
            if not any(j is job for j in self.jobs):  # Start was pressed again before this was seen
                return
            failed = job.proc is not None and job.proc.poll() != 0 and not job.told_to_stop
            if failed and commands.BASE in job.command.makes.values():
                self._leave()
            try:
                self._next()
            except OSError:  # no room for the file that it prints to: none of the others would find it either
                self._leave()

    def _leave(self) -> bool:
        """Have what waits never begin. Whether anything did."""
        waiting = [job for job in self.jobs if job.waits()]
        for job in waiting:
            job.left = True
        return bool(waiting)

    def _aim(self, name: str, carry_on: Path | None) -> "tuple[Calibration | None, int | None]":
        """The calibration of a name, read from its file, and the pass that it carries on from, of one stopped in the run's
        folder `carry_on`; None for no name, and for one that starts over."""
        from ..core.calibration import calibrate
        from ..core.settings import calibration
        from ..core.settings.project_settings import ProjectDecl

        if not name:
            return None, None
        decl = ProjectDecl.load(self.root)
        aim = calibration.read(decl.chain, name)
        at = calibrate.stopped(ProjectDecl.load(self.root, flow=aim.flow), name, carry_on) if carry_on else None
        return aim, at.passes if at is not None and not at.changed else None

    # ------------------------------------------------------------------ stopping
    def stop(self, name: str | None = None) -> dict:
        """Stop one run by its name, and the others that were asked for go on; with none, all of them, also those that wait."""
        with self._lock:  # so that none begins in between
            waited = name is None and self._leave()
            job = self.job
        if name is None:
            if job is None or not job.going():
                return self.status() if waited else self._stop_followed(None)
        elif job is None or not job.going() or name not in job.command.makes:
            return self._stop_followed(name)
        elif len(job.command.makes) > 1:  # a process of its own, which the command waits for
            now = self._going(name)
            if now is not None and job.proc is not None and now[1] == job.proc.pid:
                raise SpecError(f"the seeds of {_and(list(job.command.makes))} are made together: stop them all")
            return self._stop_followed(name)
        self._interrupt(job)
        return self.status()

    def _interrupt(self, job: Job) -> None:
        proc, makes = job.proc, list(job.command.makes)
        assert proc is not None
        job.told_to_stop = True

        def stop(at_once: bool = False) -> None:
            interrupt.stop(proc.pid, self._parts(makes, proc.pid), at_once)

        try:
            stop()
        except OSError:  # it is over, or so new that it does not listen yet
            proc.terminate()
        self._insist(makes, job.going, stop)

    def _parts(self, names: list[str], whole: int) -> list[int]:
        """The processes that go of runs which are several, or are made together: the process of them all (whole) waits for them."""
        from ..core.saved import runs, seeds, study_runs

        found = []
        for name in names:
            folder = runs.run_folder(self.root, name)
            metas = [_meta(folder), *seeds.run_metas(folder).values()]
            if (several := _made_of(folder)) is not None:
                begun = [n for n, run in several["runs"].items() if run["status"] == "running"]
                metas += [_meta(study_runs.run_folder(folder, n)) for n in begun]
            found += [meta["pid"] for meta in metas if runs.going(meta) and meta["pid"] != whole]
        return found

    def _insist(self, names: list[str], going: Callable[[], bool], stop: Callable[..., None]) -> None:
        """See, in the background, that the interrupted run ends: ask again while its run.json does not say that it
        is stopping, and terminate it after STOP_WAIT seconds. One that can't be asked again is over, or heard the
        first time and listens no more: it is left to write how it ended."""
        from ..core.saved import runs

        folders = [runs.run_folder(self.root, name) for name in names]

        def watch() -> None:
            asked = first = time.monotonic()
            while going():
                now = time.monotonic()
                if now - first > STOP_WAIT:
                    with suppress(OSError):
                        stop(at_once=True)
                    return
                if now - asked > ASK_AGAIN and any(_meta(folder).get("status") == "running" for folder in folders):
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
            interrupt.stop(pid, self._parts([name], pid), at_once)

        try:
            stop()
        except OSError as exc:
            raise SpecError(f"process {pid} could not be stopped: {exc}") from None
        self._insist([name], lambda: self._going(name) == now, stop)
        return self.status()

    # ------------------------------------------------------------------ what the page shows
    def status(self) -> dict:
        """The runs that the app was asked for (asked: each of them, as `_row` says), and of one of them its command, whether it
        goes, its output, and its steps so far. That one is the first that goes, else the last that ended; or a run that the app
        follows.
        going: whether any is still to end. shown: the run whose steps they are, name/seed_K in a run of several seeds. seconds: None
        until it has begun. carried_on: {run, after}: the saved run whose steps it took, up to that one. calibration: of a
        calibration, its passes so far (from: the one it carried on from). put_back: the run it was to replace is there again."""
        going = self.running()  # asked before the files are read: what an ended run left there is final
        if not going:
            followed = self._follow()
            if followed is not None:
                return {**followed, "going": followed["running"], "asked": []}
        job = self.job
        if job is None:
            return {"started": False}
        rows = [self._row(job, name) for job in list(self.jobs) for name in job.command.makes]
        return {**self._told(job, self._front(job), first=True), "going": going, "asked": rows}

    def of(self, name: str) -> dict:
        """What `status` says, of any run by its name: base, or base/seed_1 for one of several seeds."""
        from ..core.saved import runs
        from .one_run_results import saved_folder

        job = next((job for job in reversed(self.jobs) if name in job.command.makes), None)
        if job is not None:
            return self._told(job, name)
        if _made_of(runs.run_folder(self.root, name.partition("/")[0])) is None:
            saved_folder(self.root, name)
        return self._saved(name, self._going(name.partition("/")[0]) is not None)

    def _began(self, job: Job, name: str, meta: dict) -> bool:
        """Whether a folder holds the run that was asked for: until it starts, and again when it stopped before a step, it
        holds the one that this replaces."""
        return job.proc is not None and bool(meta) and meta != job.before.get(name)

    def _front(self, job: Job) -> str:
        """The run of a command that is shown when nobody picks one."""
        from ..core.saved import runs

        makes = list(job.command.makes)
        metas = {name: _meta(runs.run_folder(self.root, name)) for name in makes} if len(makes) > 1 else {}
        begun = {name: meta for name, meta in metas.items() if self._began(job, name, meta)}
        going = {name: meta for name, meta in begun.items() if runs.going(meta)}
        if going:
            return min(going, key=lambda name: str(going[name].get("started")))
        return max(begun, key=lambda name: str(begun[name].get("ended"))) if begun else makes[0]

    def _row(self, job: Job, name: str) -> dict:
        """One of the runs that were asked for, as a line of the page: {name, of: what of the form it is, state, seconds, stops: whether
        it can be stopped alone, base: of a scenario, the run that it is read against}, and of several seeds, a study or a batch how
        many of its runs are done, of how many. state: waiting, running, finished, failed, stopped, or left: it never began."""
        from ..core.saved import runs, seeds

        folder = runs.run_folder(self.root, name)
        meta = _meta(folder)
        alone, going = len(job.command.makes) == 1, job.going()
        begun = self._began(job, name, meta)
        if job.left or job.proc is None:
            state = "left" if job.left else "waiting"
        elif going and alone or begun and runs.going(meta):
            state = "running"
        elif going and not begun:  # the first of several stands for them all until one has a folder
            state = "running" if name == self._front(job) else "waiting"
        elif begun:
            state = str(runs.status(meta))
        elif job.proc.poll() == 0:
            state = "finished"
        else:
            state = "failed" if not job.told_to_stop else "stopped" if alone else "left"
        done = whole = None
        if begun and "wanted" in meta:
            done = sum((meta.get("runs") or {}).get(n, {}).get("status") == "finished" for n in meta["wanted"])
            whole = len(meta["wanted"])
        elif begun and "seeds" in meta:
            done, whole = len(seeds.finished(folder)), len(meta["seeds"])
        seconds = _seconds(meta, state == "running") if begun else None
        if begun and "wanted" in meta:
            seconds = _took(job)
        return {
            "name": name,
            "of": job.command.makes[name],
            "state": state,
            "seconds": seconds,
            "stops": state == "running"
            and (alone or begun and job.proc is not None and meta.get("pid") != job.proc.pid),
            "bases": job.command.bases.get(name, []),
            "done": done,
            "whole": whole,
        }

    def _told(self, job: Job, name: str, first: bool = False) -> dict:
        """What there is to say of a run that was asked for. first: it is the one that its command begins with."""
        from ..core.saved import runs

        folder = runs.run_folder(self.root, name)
        alone, going = len(job.command.makes) == 1, job.going()
        code = None if job.proc is None else job.proc.poll()
        meta = _meta(folder)
        console = self.console(job)
        if self._began(job, name, meta):
            it = self._saved(name, going if alone and going else runs.going(meta))
            printed = console if alone else it["console"]
        else:  # it has no folder yet, or never had: it was refused, or failed as it started
            state = self._row(job, name)["state"]
            ended = state if state in ("finished", "failed", "stopped") else None
            if ended and job.proc is not None:  # maybe since it was asked above: what it left there is read again
                going, code, meta = False, job.proc.poll(), _meta(folder)
            it = _blank(name, going and ended is None and (alone or first), ended)
            printed = console if alone else _apart(console, job.command.makes[name].partition("/")[2])
            it["message"] = _reason(printed) if it["status"] == "failed" else None
        if it["study"] or it["batch"]:
            it["seconds"] = _took(job)
            it["message"] = it["message"] or (_reason(console) if it["status"] == "failed" else None)
        if self.calibration is not None and it["shown"]:
            self.calibration["passes"] = passes_of(folder) or self.calibration["passes"]
        return {
            **it,
            "followed": False,
            "command": job.command.typed,
            "flow": self.flow or None,
            "returncode": code,
            "console": printed or console,
            "calibration": self.calibration,
            "put_back": bool(job.before.get(name)) and code not in (None, 0) and meta == job.before[name],
        }

    def console(self, job: Job | None = None) -> list[str]:
        """The last lines that a command printed."""
        job = job or self.job
        return [] if job is None or job.output is None else self._tail(job.output)

    @staticmethod
    def _tail(path: Path) -> list[str]:
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - TAIL_BYTES))
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return []
        # Windows ends a line with \r\n; an \r alone is a line that was written over, such as a count that goes up
        return text.replace("\r\n", "\n").replace("\r", "\n").splitlines()[-TAIL:]

    def _follow(self) -> dict | None:
        """The run the app follows without having started it, or None."""
        now = self._going()
        self.followed = now or self.followed  # one that ended stays shown, as the app's own does
        return None if self.followed is None else self._saved(self.followed[0], now is not None)

    def _saved(self, name: str, going: bool) -> dict:
        """What a run's folder says of it."""
        from ..core.saved import runs, seeds, study_runs
        from . import run_study

        whole, _, seed = name.partition("/")
        folder = runs.run_folder(self.root, whole)
        study, several = study_runs.is_study(folder), _made_of(folder)
        if seed:
            folder = study_runs.run_folder(folder, seed) if several is not None else folder / seed
        meta = _meta(folder)
        if seed:
            going = runs.going(meta)
        shown, message, peak, how = name, meta.get("message"), meta.get("peak_gb"), None
        if study and not seed:  # the run that started last, and its first one once it is over
            how = run_study.goes(folder, going)
            message, peak = next((f["message"] for f in how["failed"]), message), how.pop("peak_gb")
            shown = f"{name}/{how['shown']}"
            folder = study_runs.run_folder(folder, how.pop("shown"))
        elif (
            several is not None and not seed
        ):  # of a batch: the run that started last. One that another run stands for is not here
            metas = {n: _meta(study_runs.run_folder(folder, n)) for n in several["runs"]}
            failed = next((r["message"] for r in several["runs"].values() if r.get("message")), None)
            message = message or failed
            if last := max(metas, key=lambda n: str(metas[n].get("started") or ""), default=None):
                folder, shown = study_runs.run_folder(folder, last), f"{name}/{last}"
        elif seeds.is_seeds(folder):  # the seed that started last; its run says what it does
            metas = seeds.run_metas(folder)
            message = next((m["message"] for m in metas.values() if m.get("message")), None)
            if metas:
                last = max(metas, key=lambda k: (str(metas[k].get("started")), k))
                folder = seeds.folder_of(folder, last)
                shown = f"{name}/{folder.name}"
        status = "running" if going else runs.status(meta)
        progress = summarise(folder / "progress.jsonl", going and (shown == name or runs.going(_meta(folder))))
        calibrates = any(s["part"] for s in progress["steps"])
        return {
            **_blank(name, going, status),
            "by_chat": whole in self.of_chat,
            "shown": shown,
            "flow": _meta(folder).get("flow") or meta.get("flow"),
            "seconds": _seconds(meta, going),
            "peak_gb": peak,
            "message": message,
            "study": how,
            "carried_on": _meta(folder).get("carried_on"),
            "every_step": _every_step(folder / "run.log"),
            "console": self._tail(folder / "run.log"),
            "progress": _failed_steps(progress, status),
            "batch": _batch(several) if several is not None and not study else None,
            "calibration": {"name": None, "limit": None, "passes": passes_of(folder), "from": None}
            if calibrates
            else None,
        }


def _every_step(log: Path) -> str:
    """Why a scenario's run took no steps from another one, as one of its first lines says; empty when it took some."""
    from ..core.saved import runs

    try:
        with log.open(encoding="utf-8", errors="replace") as lines:
            said = next((line for line in itertools.islice(lines, 20) if line.startswith(runs.EVERY_STEP)), "")
    except OSError:  # it has printed nothing yet
        return ""
    return said.removeprefix(runs.EVERY_STEP).strip()


def _took(job: Job) -> float:
    """The seconds of a command: study.json and batch.json have when the first of their runs began, also when others were made another
    day."""
    return round((job.ended or time.time()) - job.started, 1)


def _blank(name: str, going: bool, status: str | None) -> dict:
    """What is said of a run whose folder says nothing yet."""
    return {
        "started": True,
        "followed": True,
        "by_chat": False,
        "name": name,
        "shown": None,
        "command": None,
        "flow": None,
        "running": going,
        "returncode": None,
        "seconds": None,
        "peak_gb": None,
        "status": status,
        "message": None,
        "console": [],
        "progress": summarise(Path("")),
        "calibration": None,
        "batch": None,
        "study": None,
        "carried_on": None,
        "every_step": "",
        "put_back": False,
    }


def _batch(meta: dict) -> dict:
    """What a batch of test runs is for, so that the page can go to what it says: {kind, base, about}: the name of its base run,
    and what the question keeps for itself."""
    return {"kind": meta.get("kind"), "base": (meta.get("base") or {}).get("name"), "about": meta.get("about") or {}}


def _apart(console: list[str], scenario: str) -> list[str]:
    """What the run of a scenario printed that was made with others (core.several_runs): those that go at once are said once
    they have failed, a little in; one that goes by itself prints under its name."""
    failed = f"   scenario {scenario}: failed"
    by_itself = re.compile(rf"== run \d+ of \d+: scenario {re.escape(scenario)}")
    for k, line in enumerate(console):
        if line.startswith(failed):
            said = itertools.takewhile(lambda line: line.startswith("     ") or not line.strip(), console[k + 1 :])
            return [line[5:] for line in said]
        if by_itself.fullmatch(line) and (said_ := list(itertools.takewhile(_its_own, console[k + 1 :]))):
            return said_
    return []


def _its_own(line: str) -> bool:
    return not line.startswith(("== ", "   scenario "))


def _and(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]
