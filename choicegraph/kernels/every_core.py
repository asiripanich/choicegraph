"""`every_core`: a Numba loop that runs on every core, one call at a time in a process.

Numba shares such a loop out over threads with what the machine has: TBB, OpenMP, or its own `workqueue`. On a Mac that is most
often `workqueue`, as Numba does not find an OpenMP library there, and `workqueue` ends the whole process when two threads each
start a loop. Two threads do: Polars works out the columns of a table side by side, and the figures of the dashboard are added up
in blocks. So a call waits for the one before it, which loses nothing: that one is on every core already.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable
from typing import Any

import numba

_turn = threading.Lock()  # held while a loop is on every core


def every_core(loop: Callable) -> Callable:
    """Compile `loop`, whose `numba.prange` is shared out over the cores. Every loop with a `prange` is made with this."""
    compiled = numba.njit(parallel=True, cache=True, nogil=True)(loop)

    @functools.wraps(loop)
    def in_turn(*args: Any) -> Any:
        with _turn:
            return compiled(*args)

    in_turn.dispatcher = compiled  # type: ignore[attr-defined]  # what Numba made, for runtime.warm
    return in_turn
