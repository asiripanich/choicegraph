"""A run's progress: one log line when a step starts and one when it ends.

The lines go to the standard library's logger "choicegraph.run" at level INFO, so a script
sees nothing until it asks. `choicegraph run` shows them; a script does the same with

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

An end line gives the step's seconds and, from the operating system, the memory the process
holds now and the most it has held so far. Both count pages of memory-mapped skims that are
in memory, which other runs on the machine share.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger("choicegraph.run")


class _MacUsage(ctypes.Structure):  # rusage_info_v0 in macOS's sys/resource.h
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *[(name, ctypes.c_uint64) for name in ("user", "system", "idle_wakeups", "wakeups", "pageins", "wired")],
        ("resident", ctypes.c_uint64),
        *[(name, ctypes.c_uint64) for name in ("footprint", "start", "exit")],
    ]


def memory() -> tuple[int | None, int | None]:
    """(bytes of memory the process holds now, the most it has held); None where unknown."""
    if sys.platform == "win32":
        return None, None
    import os
    import resource

    now = None
    if sys.platform == "darwin":
        usage = _MacUsage()
        if ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 0, ctypes.byref(usage)) == 0:
            now = int(usage.resident)
    else:
        try:
            with open("/proc/self/statm") as f:
                now = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except OSError:  # a Unix without /proc
            pass
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is in bytes on macOS, KB elsewhere
    return now, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit


def _memory_text() -> str:
    now, peak = memory()
    parts = [f"{n / 1e9:.2f} GB {what}" for n, what in ((now, "in memory"), (peak, "peak")) if n is not None]
    return "".join(f", {p}" for p in parts)


@contextmanager
def timed(what: str) -> Iterator[list[str]]:
    """Log `what` at its start and its end. The block may append to the list it gets: what
    to say at the end besides time and memory."""
    notes: list[str] = []
    if not logger.isEnabledFor(logging.INFO):
        yield notes
        return
    logger.info("%s: start", what)
    start = time.perf_counter()
    try:
        yield notes
    except BaseException:
        logger.info("%s: stopped after %.1f s%s", what, time.perf_counter() - start, _memory_text())
        raise
    said = "".join(f", {n}" for n in notes)
    logger.info("%s: done in %.1f s%s%s", what, time.perf_counter() - start, said, _memory_text())
