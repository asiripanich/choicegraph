"""run.log, in a saved run's folder: everything the run printed, and every step of every process it ran in.

    running mtc in 3 blocks, 2 at once
    -> shared
    shared phase | activitysim, 46 steps
    shared phase |     21:24:20   3  school_location             1.4      1,633   0.13 GB   0.71 GB  kernel
    block 1 |     21:24:31  12  trip_destination            9.6     12,004   0.31 GB   0.88 GB  kernel

The console of a run in blocks has a short line a step; the log has the whole table, each row headed by the phase or
block it is from, so `grep "block 1 |" run.log` is one block's. The hub and the processes append to one file, a line at a
time. A step's own prints and warnings go to both, and the traceback of a run that failed to the log.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from .progress import Tell, rows_to, working

if TYPE_CHECKING:
    from .board import Lines

FILE = "run.log"


class Tee:
    """A stream (sys.stdout or sys.stderr) whose text also goes to the run's log."""

    def __init__(self, stream: TextIO, log: TextIO):
        self.stream, self.log = stream, log

    def write(self, text: str) -> int:
        self.log.write(text)
        return self.stream.write(text)

    def flush(self) -> None:
        self.log.flush()
        self.stream.flush()

    def __getattr__(self, name: str):
        return getattr(self.stream, name)


def terminal() -> TextIO:
    """The standard output itself, past the log: for a line the log has in another form."""
    out = sys.stdout
    return out.stream if isinstance(out, Tee) else out


_early: list[str] = []  # what `say` was given before the log was open


def say(line: str, show: bool = True) -> None:
    """Print the line and add it to the log, or only add it: a user who looks for it finds it there."""
    out = sys.stdout
    if show:
        print(line, flush=True)
    elif isinstance(out, Tee):
        out.log.write(f"{line}\n")
    if not isinstance(out, Tee):
        _early.append(line)


def forget() -> None:
    """A new run begins: drop what one that never opened its log left."""
    _early.clear()


def open_log(path: str | Path) -> TextIO:
    """The log, to add to, a line at a time: other processes write to it too."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return open(path, "a", encoding="utf-8", buffering=1)


@contextmanager
def logged(path: str | Path | None) -> Iterator[TextIO | None]:
    """What this process prints also goes to the log. None: a run that is not saved has no log."""
    if path is None:
        yield None
        return
    before = sys.stdout, sys.stderr
    with open_log(path) as log:
        log.writelines(f"{line}\n" for line in _early)
        _early.clear()
        sys.stdout, sys.stderr = Tee(sys.stdout, log), Tee(sys.stderr, log)
        try:
            yield log
        finally:
            sys.stdout, sys.stderr = before


@contextmanager
def phase(place: str, path: str | Path | None, tell: Tell | None = None, lines: Lines | None = None) -> Iterator[None]:
    """The steps run inside are `place`'s: their rows in the log and their errors say so (core.failure). tell, lines: as
    `progress.working`."""
    with working(place, tell, lines):
        if path is None:
            yield
            return
        with open_log(path) as log, rows_to(log, f"{place} | "):
            yield
