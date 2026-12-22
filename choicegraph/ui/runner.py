"""Starting, watching and stopping a run from the app: `choicegraph run` in a child process, as from a shell.

The app runs exactly the command the person could type (`python -m choicegraph run PROJECT --name NAME ...`, shown
on the page), so a run started here is the same run, saved to the same `runs/NAME`, with the same lint check
before it starts. The app keeps no record of its own: what it shows of a run comes from the run's folder
(run.json, progress.jsonl, console.txt) and, until the folder is there, from the child's output.

    progress.jsonl  one line per step start, beat (memory every few seconds) and end, from each process of the run
                    (`where` names the block or phase); summarised here to one row per step of the run order
    run.json        the run's status: running, finished, failed, stopped

The run's output goes to a file in the temporary folder, not a pipe, so a run goes on when the app is stopped.
One run at a time from one app (one person, one machine). Stop sends Ctrl-C, so the run writes `stopped` to its
run.json as it does when stopped in a shell; a run that does not end within STOP_WAIT seconds is terminated.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ..spec import SpecError

STOP_WAIT = 20.0
TAIL = 120  # console lines shown
TAIL_BYTES = 64_000
NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


def command(root: Path, args: dict) -> list[str]:
    """The `choicegraph run` command for the page's form."""
    cmd = [sys.executable, "-m", "choicegraph", "run", str(root)]
    name = str(args.get("name") or "").strip() or "base"
    if not set(name) <= NAME_CHARS or name[0] in ".-":
        raise SpecError(f"{name!r} is not a run name: letters, digits, _ . and -, not starting with . or -")
    cmd += ["--name", name]  # always named, so the app knows the folder it watches
    for key, flag in (("flow", "--flow"), ("scenario", "--scenario"), ("memory", "--memory"), ("workers", "--workers")):
        value = str(args.get(key) or "").strip()
        if value:
            if value.startswith("-") or any(c.isspace() for c in value):
                raise SpecError(f"{key}: {value!r} is not a value")
            cmd += [flag, value]
    return cmd


def summarise(path: Path, going: bool = True) -> dict:
    """progress.jsonl as one row per step (package, step number), in the order the run started them, with how
    many of its processes have started and ended it and its seconds; and the memory held now by the processes that
    are in a step (each one's latest line). going: whether the run still goes; in one that ended, a step with no end
    line stopped (a killed process writes none)."""
    steps: dict[tuple, dict] = {}
    memory: dict[str, float] = {}  # where -> the memory its latest line gave
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"steps": [], "memory_gb": None, "processes": 0}
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue  # a line being written
        key = (e.get("package"), e.get("step"), e.get("loop"), e.get("iteration"))
        s = steps.setdefault(
            key,
            {"package": e.get("package"), "step": e.get("step"), "name": e.get("name"), "loop": e.get("loop"),
             "iteration": e.get("iteration"), "running": {}, "ended": 0, "stopped": 0, "seconds": 0.0,
             "rows": 0, "peak_gb": None},
        )  # fmt: skip
        where = str(e.get("where") or "")
        event = e.get("event")
        if event == "start":
            s["running"][where] = e.get("at")
        elif event in ("end", "stopped"):
            s["running"].pop(where, None)
            s["ended" if event == "end" else "stopped"] += 1
            s["seconds"] = max(s["seconds"], float(e.get("seconds") or 0))
            s["rows"] += int(e.get("rows") or 0)
            if e.get("peak_gb") is not None:
                s["peak_gb"] = max(s["peak_gb"] or 0, e["peak_gb"])
        if e.get("memory_gb") is not None:
            memory[where] = float(e["memory_gb"])
    rows = []
    busy: set[str] = set()  # the processes in a step now
    for s in steps.values():
        running = s.pop("running")
        if not going and running:
            s["stopped"] += len(running)
            running = {}
        s["status"] = "running" if running else "stopped" if s["stopped"] else "done"
        s["where"] = sorted(running)
        busy |= set(running)
        rows.append(s)
    held = [memory[w] for w in busy if w in memory]
    return {"steps": rows, "memory_gb": round(sum(held), 2) if held else None, "processes": len(busy)}


def _since(started: object, t: float) -> bool:
    """Whether run.json's start time (seconds resolution) is this run's, not an older one's."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(started)).timestamp() >= int(t) - 1
    except ValueError:
        return False


class Runner:
    """The one run the app started, if any."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.proc: subprocess.Popen | None = None
        self.cmd: list[str] = []
        self.name = ""
        self.started = 0.0
        self.ended: float | None = None
        self.output: Path | None = None  # what the run prints, until its folder's console.txt is there
        self._lock = threading.Lock()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, args: dict) -> dict:
        from ..core import runs

        with self._lock:
            if self.running():
                raise SpecError(f"run {self.name} is still going; stop it first")
            cmd = command(self.root, args)
            self.name = runs.run_folder(self.root, cmd[cmd.index("--name") + 1]).name
            out = tempfile.NamedTemporaryFile(prefix="choicegraph-ui-run-", suffix=".txt", delete=False)  # noqa: SIM115
            self.output = Path(out.name)
            env = {**os.environ, "PYTHONUNBUFFERED": "1"}
            with out:  # a file, not a pipe: the run goes on writing when the app stops
                self.proc = subprocess.Popen(  # noqa: S603 - our own command, built from checked values
                    cmd,
                    cwd=self.root,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env=env,
                    start_new_session=True,  # Ctrl-C in the app's terminal stops the app, not the run
                )
            self.cmd, self.started, self.ended = cmd, time.time(), None
        return self.status()

    def console(self) -> list[str]:
        """The last lines the run printed."""
        if self.output is None:
            return []
        try:
            with open(self.output, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - TAIL_BYTES))
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return []
        return text.replace("\r", "\n").splitlines()[-TAIL:]

    def stop(self) -> dict:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise SpecError("no run is going")
        try:
            os.killpg(proc.pid, signal.SIGINT)
        except (ProcessLookupError, PermissionError, AttributeError):
            proc.send_signal(signal.SIGINT)

        def finish() -> None:
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                proc.terminate()

        threading.Thread(target=finish, name="choicegraph-ui-stop", daemon=True).start()
        return self.status()

    def status(self) -> dict:
        """The run the app started: its command, whether it goes, its output, and its steps so far."""
        from ..core import runs

        if self.proc is None:
            return {"started": False}
        folder = runs.run_folder(self.root, self.name)
        going = self.running()  # asked before the files are read: what an ended run left there is final
        meta: dict = {}
        try:
            meta = json.loads((folder / "run.json").read_text())
        except (OSError, ValueError):
            pass
        if meta.get("status") == "running" and not going:
            meta["status"] = "stopped"  # the process is gone and wrote no end, as core.runs.list_runs says it
        if self.ended is None and not going:
            self.ended = time.time()
        ours = meta.get("pid") == self.proc.pid or _since(meta.get("started"), self.started)  # not the run it replaces
        return {
            "started": True,
            "name": folder.name,
            "command": " ".join(["choicegraph", *self.cmd[3:]]),
            "running": going,
            "returncode": None if going else self.proc.poll(),
            "seconds": round((self.ended or time.time()) - self.started, 1),
            "status": meta.get("status") if ours else None,
            "console": self.console(),
            "progress": summarise(folder / "progress.jsonl", going) if ours else summarise(Path("")),
        }
