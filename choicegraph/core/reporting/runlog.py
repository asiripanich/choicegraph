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
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from ...machine.shared_log import Log, open_shared
from . import colour
from .progress import FILE as EVENTS, Tell, rows_to, working

if TYPE_CHECKING:
    from .run_status import Lines

FILE = "run.log"


class Tee:
    """A stream (sys.stdout or sys.stderr) whose text also goes to the run's log, there without colours."""

    def __init__(self, stream: TextIO, log: TextIO):
        self.stream, self.log = stream, log

    def write(self, text: str) -> int:
        self.log.write(colour.plain(text))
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


def above(text: str) -> None:
    """Print what another process of the run printed: it is in the log already."""
    terminal().write(text)


class Sent:
    """In a process of a run in blocks, while the hub draws a screen: what it prints goes to `send` whole lines at a time,
    in place of the terminal. Only the main thread sends, as the pipe takes one sender; the lines of others wait for it."""

    encoding = "utf-8"

    def __init__(self, send: Callable[[str], None]) -> None:
        self.send, self._text = send, ""

    def write(self, text: str) -> int:
        self._text += text
        if "\n" in text:
            self.flush()
        return len(text)

    def flush(self) -> None:
        if threading.current_thread() is threading.main_thread():
            lines, end, rest = self._text.rpartition("\n")
            if end:
                self._text = rest
                self.send(lines + end)

    def isatty(self) -> bool:
        return False

    def __enter__(self) -> Sent:
        self._before = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = self
        return self

    def __exit__(self, *exc: object) -> None:
        sys.stdout, sys.stderr = self._before


_early: list[str] = []  # what `say` was given before the log was open


def say(line: str, show: bool = True) -> None:
    """Print the line, which may have marks (core.reporting.colour), and add it to the log, or only add it: a user who
    looks for it finds it there."""
    out = sys.stdout
    if show:
        colour.show(line)
    elif isinstance(out, Tee):
        out.log.write(f"{colour.bare(line)}\n")
    if not isinstance(out, Tee):
        _early.append(colour.bare(line))


def forget() -> None:
    """A new run begins: drop what one that never opened its log left."""
    _early.clear()


def open_log(path: str | Path) -> Log:
    """The log, to add to, a line at a time: other processes write to it too."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return open_shared(path)


@contextmanager
def logged(path: str | Path | None) -> Iterator[Log | None]:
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
def phase(
    place: str,
    path: str | Path | None,
    tell: Tell | None = None,
    lines: Lines | None = None,
    blocks: int | None = None,
) -> Iterator[None]:
    """The steps run inside are `place`'s: their rows in the log and their errors say so (core.reporting.failure). tell,
    lines, blocks: as `progress.working`."""
    with working(place, tell, lines, events=None if path is None else Path(path).parent / EVENTS, blocks=blocks):
        if path is None:
            yield
            return
        with open_log(path) as log, rows_to(log, f"{place} | "):
            yield
