"""`every_core`: a Numba loop that runs on every core, one call at a time in a process.

Numba shares such a loop out over threads with what the machine has: TBB, OpenMP, or its own `workqueue`. On a Mac that is most
often `workqueue`, as Numba does not find an OpenMP library there, and `workqueue` ends the whole process when two threads each
start a loop. Two threads do: Polars works out the columns of a table side by side, and the figures of the dashboard are added up
in blocks. So a call waits for the one before it, which is on every core already. A loop never calls another, nor Python, so
the one that has its turn always ends.
"""

from __future__ import annotations

import functools
import os
import threading
from collections.abc import Callable
from typing import Any

import numba

from .cache import guard_saves

guard_saves()
_turn = threading.Lock()  # held while a loop is on every core


def _free() -> None:
    """In a process that a script forked during a loop: the lock came along, the thread that would let go of it did not."""
    global _turn
    _turn = threading.Lock()


if hasattr(os, "register_at_fork"):  # not on Windows, which has no fork
    os.register_at_fork(after_in_child=_free)


def every_core(loop: Callable) -> Callable:
    """Compile `loop`, whose `numba.prange` is shared out over the cores. Every loop with a `prange` is made with this."""
    # Numba keys what it keeps on the file of `loop`, so a change of these options reaches a kept kernel only once that file changes too.
    compiled = numba.njit(parallel=True, cache=True, nogil=True)(loop)

    @functools.wraps(loop)
    def in_turn(*args: Any) -> Any:
        with _turn:
            return compiled(*args)

    in_turn.dispatcher = compiled  # type: ignore[attr-defined]  # what Numba made, for runtime.warm
    return in_turn
