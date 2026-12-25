"""Ctrl-C, also when a library loses it.

Python turns Ctrl-C into a KeyboardInterrupt wherever the program is. When that is inside a call Polars makes back into
Python, the KeyboardInterrupt can come out as another error (its PanicException), or not at all. So while a command runs,
`noted` keeps that Ctrl-C was pressed: the run stops at the next step (`check`), and whatever error ends it is read as
the interrupt it was (`asked`).
"""

from __future__ import annotations

import signal
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

_asked = False


@contextmanager
def noted() -> Iterator[None]:
    """Keep whether Ctrl-C is pressed in the block; what it did before, it still does."""
    global _asked
    _asked = False
    before = signal.getsignal(signal.SIGINT)
    if not callable(before) or threading.current_thread() is not threading.main_thread():
        yield  # Ctrl-C is ignored here (a command started with nohup), or is another thread's
        return

    def note(number: int, frame: FrameType | None) -> None:
        global _asked
        _asked = True
        before(number, frame)

    signal.signal(signal.SIGINT, note)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)
        _asked = False


class Ended(KeyboardInterrupt):
    """The process was told to end (`kill`, a closed terminal), which its child processes may not know."""


@contextmanager
def when_ended() -> Iterator[None]:
    """In the block, a signal to end this process stops the work as Ctrl-C does, so that what is done is kept."""

    def end(number: int, frame: FrameType | None) -> None:
        raise Ended

    before = {}
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):  # Windows has no SIGHUP
            number = getattr(signal, name, None)
            if number is not None and signal.getsignal(number) is signal.SIG_DFL:  # nohup ignores SIGHUP
                before[number] = signal.signal(number, end)
    try:
        yield
    finally:
        for number, was in before.items():
            signal.signal(number, was)


def asked() -> bool:
    """Whether Ctrl-C was pressed since the command started."""
    return _asked


def check() -> None:
    """Stop here if Ctrl-C was pressed and nothing stopped."""
    if _asked:
        raise KeyboardInterrupt
