"""A command that the app starts in a child process, as from a shell, and that is no run: its page shows what it prints until
it has ended. One at a time of each, and none beside a run that the app started. `choicegraph estimate` (run_estimation.py),
`choicegraph compare activitysim` (compare_activitysim.py) and the project's own commands that bring files (fetch_files.py) go this way; runs
go through run_queue.py. A browser tab starts none: there it says so (scripts/ui_tab/app_in_tab.py has a way of its own for `estimate`).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from ..errors import SpecError
from ..machine import interrupt
from .commands import ONE_PROCESS
from .run_queue import STOP_WAIT, Runner


class Child:
    """The one that the app started last, if any. what: what the page calls it. beside: those of the project, of which one goes
    at a time; it adds itself."""

    def __init__(self, root: Path, runner: Runner, what: str, beside: list[Child]) -> None:
        self.root, self.runner, self.what, self.beside = root, runner, what, beside
        beside.append(self)
        self.proc: subprocess.Popen | None = None
        self.name = ""
        self.command = ""  # as one types it
        self.output: Path | None = None  # what it prints
        self.started = 0.0
        self.ended: float | None = None
        self.told_to_stop = False
        self.shell = False  # whether a shell runs it
        self._lock = threading.Lock()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def went_well(self, code: int | None) -> bool:
        """Whether one that ended with this exit code did its work."""
        return code == 0

    def begin(self, name: str, args: Sequence[str] | str, command: str) -> dict:
        """Start `choicegraph *args`, or a text as a shell takes it, once nothing else goes."""
        shell = isinstance(args, str)
        if not self.runner.several:
            raise SpecError(ONE_PROCESS.format(f"it can't start {self.what} {name}".strip()))
        with self._lock:
            refuse_beside(self.beside)
            if self.runner.running():
                raise SpecError("a run is still going; stop it first")
            out = tempfile.NamedTemporaryFile(prefix="choicegraph-ui-", suffix=".txt", delete=False)
            self.output = Path(out.name)
            with out:  # a file, not a pipe: it goes on writing when the app stops
                self.proc = subprocess.Popen(
                    args if shell else [sys.executable, "-P", "-m", "choicegraph", *args],
                    shell=shell,
                    cwd=self.root,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env={**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"},
                    **interrupt.apart(),
                )
            self.name, self.command = name, command
            self.started, self.ended, self.told_to_stop, self.shell = time.time(), None, False, shell
        return self.status()

    def stop(self) -> dict:
        """Stop it, as Ctrl-C does; it is ended when it goes on for STOP_WAIT seconds."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise SpecError(f"no {self.what.removeprefix('the ')} is going")
        self.told_to_stop = True
        try:
            interrupt.stop(proc.pid, at_once=self.shell and sys.platform == "win32")  # a shell there does not listen
        except OSError:  # it is over, or so new that it does not listen yet
            proc.terminate()

        def insist() -> None:
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                proc.kill()

        threading.Thread(target=insist, name="choicegraph-ui-stop", daemon=True).start()
        return self.status()

    def status(self) -> dict:
        """status: none, running, finished, failed or stopped; lines: what it printed; seconds: so far, or in all."""
        if self.proc is None:
            return {"status": "none"}
        going, code = self.running(), self.proc.poll()
        if self.ended is None and not going:
            self.ended = time.time()
        lines = [] if self.output is None else Runner._tail(self.output)
        ended = "stopped" if self.told_to_stop else "failed"
        return {
            "status": "running" if going else "finished" if self.went_well(code) else ended,
            "name": self.name,
            "seconds": round((self.ended or time.time()) - self.started, 1),
            "lines": lines,
            "command": self.command,
        }


def refuse_beside(those: list[Child]) -> None:
    """Says no while one of them goes."""
    for one in those:
        if one.running():
            raise SpecError(f"{one.what} {one.name}".rstrip() + " is still going; stop it first")
