"""Ctrl-C, also when a library loses it, and also in another process.

Python turns Ctrl-C into a KeyboardInterrupt wherever the program is. When that is inside a call Polars makes back into
Python, the KeyboardInterrupt can come out as another error (its PanicException), or not at all. So while a command runs,
`noted` keeps that Ctrl-C was pressed: the run stops at the next step (`check`), and whatever error ends it is read as
the interrupt it was (`asked`). A library that AequilibraE brings along, cysignals, puts an answer to Ctrl-C of its own
in place of Python's as it is imported: `check` puts ours back. And when the program is in code that Python runs as it
clears an object away, Python says that it ignored the KeyboardInterrupt and goes on: `noted` presses Ctrl-C again.

The browser app stops a run that goes on in a process of its own (`apart`) or in another terminal (`stop`). Elsewhere than
on Windows a signal does it. Windows has Ctrl-C for all the programs of one terminal only, so there a command that `noted`
watches also listens for another process that asks it to stop (win32.heeding).
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from _thread import start_new_thread
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from functools import partial
from types import FrameType
from typing import Any

_asked = False
_note: Callable[[int, FrameType | None], None] | None = None  # what answers Ctrl-C in a block of `noted`


def _of_a_library() -> bool:
    return getattr(signal.getsignal(signal.SIGINT), "__module__", None) == "cysignals.signals"


def answer() -> Any:
    """What answers Ctrl-C now. Python's own where that of cysignals is in place, which does nothing once it was
    replaced and put back."""
    return signal.default_int_handler if _of_a_library() else signal.getsignal(signal.SIGINT)


def _again() -> None:
    """Press Ctrl-C again, from a thread of its own: by then the main thread is past what ignored the first."""
    time.sleep(0.01)
    if _note is None:
        return  # the command is over
    if sys.platform == "win32":
        signal.raise_signal(signal.SIGINT)
    else:  # to the main thread, which it wakes from a wait
        signal.pthread_kill(threading.main_thread().ident or 0, signal.SIGINT)


@contextmanager
def noted() -> Iterator[None]:
    """Keep whether Ctrl-C is pressed in the block; what it did before, it still does."""
    global _asked, _note
    _asked = False
    before, around = answer(), _note
    if not callable(before) or threading.current_thread() is not threading.main_thread():
        yield  # Ctrl-C is ignored here (a command started with nohup), or is another thread's
        return

    def note(number: int, frame: FrameType | None) -> None:
        global _asked
        _asked = True
        before(number, frame)

    told = sys.unraisablehook

    def ignored(what: Any) -> None:
        if issubclass(what.exc_type, KeyboardInterrupt):
            start_new_thread(_again, ())  # no threading.Thread, whose locks the main thread may hold here
        else:
            told(what)

    _note = note
    signal.signal(signal.SIGINT, note)
    sys.unraisablehook = ignored
    try:
        if sys.platform == "win32":
            from . import win32

            with win32.heeding(partial(signal.raise_signal, signal.SIGINT)):
                yield
        else:
            yield
    finally:
        signal.signal(signal.SIGINT, before)
        sys.unraisablehook = told
        _asked, _note = False, around


@contextmanager
def held() -> Iterator[None]:
    """What stops the work, Ctrl-C or a signal to end, does so once the block is over, so that nothing is left half done:
    for a few quick steps, such as putting files back, or for the start of a process, which would otherwise go on with
    nobody who knows of it. An error or a Ctrl-C that leaves the block already says enough."""
    came: list[int] = []
    before: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):  # Windows has no SIGHUP
            number = getattr(signal, name, None)
            if number is None:
                continue
            does = signal.getsignal(number)
            if name == "SIGINT":
                does = _note if _note is not None and _of_a_library() else answer()
            if callable(does):  # else it is ignored, or ends this process at once
                signal.signal(number, lambda number, frame: came.append(number))
                before[number] = does
    try:
        yield
    finally:
        for number, does in before.items():
            signal.signal(number, does)
    if came:
        signal.raise_signal(max(came, key=lambda number: number != signal.SIGINT))  # to end, over Ctrl-C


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
    if _note is not None and _of_a_library() and threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, _note)


# --------------------------------------------------------------------------- another process
def apart() -> dict[str, Any]:
    """What to give `subprocess.Popen` for a process that goes on when Ctrl-C is pressed in this one's terminal."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def stop(pid: int, others: Iterable[int] = (), at_once: bool = False) -> None:
    """Stop a command that runs in another process, as Ctrl-C does; at_once: end it, whatever it is doing.
    others: the commands it started and waits for, which hear Ctrl-C with it in a terminal and are told one by one here.
    An OSError when it is over, or can't be told."""
    if sys.platform == "win32":
        from . import win32

        for one in (*others, pid):
            told = win32.end(one) if at_once else win32.ask_to_stop(one)
        if not told:
            raise OSError("it does not listen for this; press Ctrl-C where it was started")
        return
    sign = signal.SIGTERM if at_once else signal.SIGINT
    if os.getpgid(pid) == pid:  # it runs `apart`, in a group of its own with all it started
        os.killpg(pid, sign)
        return
    for one in others:
        with suppress(ProcessLookupError):
            os.kill(one, sign)
    os.kill(pid, sign)
