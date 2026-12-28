"""Starting, watching and stopping an estimation from the app: `choicegraph estimate NAME` in a child process, as from a shell.

An estimation is no run: its folder holds the fit and no tables, and it prints a line for each model. So the page shows
those lines, and once it has ended the report of its files (estimation_setup.py). One at a time, and none beside a run that
the app started.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ..errors import SpecError
from ..machine import interrupt
from .runner import STOP_WAIT, Runner


class Estimating:
    """The estimation that the app started last, if any."""

    def __init__(self, root: Path, runner: Runner) -> None:
        self.root, self.runner = root, runner
        self.proc: subprocess.Popen | None = None
        self.name = ""
        self.output: Path | None = None  # what it prints
        self.started = 0.0
        self.ended: float | None = None
        self.told_to_stop = False
        self._lock = threading.Lock()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, name: str) -> dict:
        from ..core.estimation import estimation
        from ..core.settings.project_decl import ProjectDecl

        with self._lock:
            if self.running():
                raise SpecError(f"the estimation {self.name} is still going; stop it first")
            if self.runner.running():
                raise SpecError("a run is still going; stop it first")
            estimation.read(
                ProjectDecl.load(self.root).chain, name
            )  # refused here, not in the child, when it does not read
            cmd = [sys.executable, "-P", "-m", "choicegraph", "estimate", name, str(self.root)]
            out = tempfile.NamedTemporaryFile(prefix="choicegraph-ui-estimate-", suffix=".txt", delete=False)
            self.output = Path(out.name)
            with out:  # a file, not a pipe: it goes on writing when the app stops
                self.proc = subprocess.Popen(
                    cmd,
                    cwd=self.root,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env={**os.environ, "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"},
                    **interrupt.apart(),
                )
            self.name, self.started, self.ended, self.told_to_stop = name, time.time(), None, False
        return self.status()

    def stop(self) -> dict:
        """Stop it, as Ctrl-C does; it is ended when it goes on for STOP_WAIT seconds."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise SpecError("no estimation is going")
        self.told_to_stop = True
        try:
            interrupt.stop(proc.pid)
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
        status = "running" if going else "finished" if code == 0 else "stopped" if self.told_to_stop else "failed"
        return {
            "status": status,
            "name": self.name,
            "seconds": round((self.ended or time.time()) - self.started, 1),
            "lines": lines,
            "command": f"choicegraph estimate {self.name}",
        }
