"""A run's progress: one row per step, with its time, the rows it logged and the memory held.

    activitysim, 44 steps
        time      step                        seconds       rows    memory      peak  engine
        21:24:20   3  school_location             1.4      1,633   0.13 GB   0.71 GB  kernel

The rows go to the standard library's logger "choicegraph.run" at level INFO, so a script
sees nothing until it asks. `choicegraph run` shows them; a script does the same with

    logging.basicConfig(level=logging.INFO, format="%(message)s")

engine says what computed the step's sub-models, a compiled kernel or NumPy, and steps.csv adds
the rows each took and why a kernel was refused (kernel_report.py).

A step still going after WAIT seconds says so once. Every row is also kept, printed or not:
Progress.frame(), which Project.save writes as steps.csv.

memory is the run's own: without the parts of files that are in memory, mostly memory-mapped
skims that other runs on the machine share. peak is the most the process has held so far and
counts those too, since the system keeps no peak without them. On macOS, memory can be far too
high: it counts memory the program has freed and the system keeps for it, unless the run
starts with MallocLargeCache=0. On Linux, and probably on macOS, it also counts memory Polars'
allocator has freed and not yet returned (about a third between steps at 50,000 households);
benchmarks/memory/ reports what is held. docs/performance.md says how to have it returned.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple

import polars as pl

if TYPE_CHECKING:
    from .decl import PackageDecl
    from .runplan import PlanLoop

logger = logging.getLogger("choicegraph.run")
WAIT = 10.0  # seconds before a step that has not ended says it is running

SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "package": pl.String,
    "step": pl.Int64,  # its number in the package
    "name": pl.String,
    "loop": pl.String,
    "iteration": pl.Int64,
    "ended": pl.Datetime("ms"),
    "seconds": pl.Float64,
    "rows": pl.Int64,  # choice rows logged; null for a step that makes no choices
    "engine": pl.String,  # kernel, numpy or mixed: what computed its sub-models; null if nothing was computed
    "kernel_pairs": pl.Int64,  # rows or chooser x alternative pairs the kernels computed
    "numpy_pairs": pl.Int64,  # the same for NumPy: no kernel, or too few rows to pay for one
    "kernel_note": pl.String,  # why a kernel was refused, by model (kernel_report.py)
    "all_at_once": pl.String,  # why the step bound every row at once, past its chunk_mb (core.choice.all_at_once); null if it didn't
    "memory_gb": pl.Float64,
    "memory_with_files_gb": pl.Float64,
    "peak_gb": pl.Float64,
}


class _MacUsage(ctypes.Structure):  # rusage_info_v0 in macOS's sys/resource.h
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *[(name, ctypes.c_uint64) for name in ("user", "system", "idle_wakeups", "wakeups", "pageins", "wired")],
        ("resident", ctypes.c_uint64),
        *[(name, ctypes.c_uint64) for name in ("footprint", "start", "exit")],
    ]


class Memory(NamedTuple):
    """Bytes the process holds; None where the system doesn't say."""

    own: int | None = None  # without the files mapped into memory
    total: int | None = None  # with them
    peak: int | None = None  # the most total has been


def memory() -> Memory:
    if sys.platform == "win32":
        return Memory()
    import os
    import resource

    own = total = None
    if sys.platform == "darwin":
        usage = _MacUsage()
        if ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 0, ctypes.byref(usage)) == 0:
            own, total = int(usage.footprint), int(usage.resident)
    else:
        try:
            with open("/proc/self/statm") as f:
                _, resident, shared = (int(x) * os.sysconf("SC_PAGE_SIZE") for x in f.read().split()[:3])
            own, total = resident - shared, resident
        except OSError:  # a Unix without /proc
            pass
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is in bytes on macOS, KB elsewhere
    return Memory(own, total, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit)


def _gb(n: int | None) -> float | None:
    return None if n is None else round(n / 1e9, 3)


def _size(gb: float | None) -> str:
    return f"{'' if gb is None else f'{gb:.2f} GB':>8}"


def _clock() -> str:
    return time.strftime("%H:%M:%S")


class Progress:
    """The steps one project has run, each logged as it ends."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self._at: tuple[str | None, int | None] = (None, None)  # the loop running now and its iteration

    def package(self, pkg: "PackageDecl") -> None:
        """Head the rows of a package's steps."""
        n = len(pkg.steps)
        if not n:  # a package of tables alone
            return
        logger.info("%s, %d step%s", pkg.name, n, "" if n == 1 else "s")
        logger.info(
            "    %-8s  %-*s  %7s  %9s  %8s  %8s  %-6s",
            *("time", self._width(pkg) + 5, "step", "seconds", "rows", "memory", "peak", "engine"),
        )

    @staticmethod
    def _width(pkg: "PackageDecl") -> int:
        return max((len(s.label) for s in pkg.steps), default=0)

    @contextmanager
    def iteration(self, loop: "PlanLoop", k: int) -> Iterator[list[str]]:
        """One pass of a loop. The block may append to the list it gets: what to say at its end."""
        notes: list[str] = []
        logger.info("  %s, pass %d of at most %d", loop.name, k, loop.max_iterations)
        start, self._at = time.perf_counter(), (loop.name, k)
        try:
            yield notes
        finally:
            self._at = (None, None)
        said = "".join(f", {n}" for n in notes)
        logger.info("  pass %d done in %.1f s%s", k, time.perf_counter() - start, said)

    @contextmanager
    def step(self, pkg: "PackageDecl", i: int) -> Iterator[dict]:
        """Step i of the package. The block may set "rows", "all_at_once" and the fields of
        kernel_report.Report.row(), in the dict it gets."""
        name = pkg.steps[i].label
        where = f"{i + 1:>3}  {name:<{self._width(pkg)}}"
        row: dict = {"rows": None}
        waiting = None
        if logger.isEnabledFor(logging.INFO):
            waiting = threading.Timer(WAIT, lambda: logger.info("    %s  %s  running", _clock(), where))
            waiting.daemon = True
            waiting.start()
        start = time.perf_counter()
        try:
            yield row
        except BaseException:
            logger.info("    %s  %s  stopped after %.1f s", _clock(), where, time.perf_counter() - start)
            raise
        finally:
            if waiting is not None:
                waiting.cancel()
        seconds, held, (loop, k) = time.perf_counter() - start, memory(), self._at
        row = {
            **{"package": pkg.name, "step": i + 1, "name": name, "loop": loop, "iteration": k},
            **{"ended": datetime.now(), "seconds": round(seconds, 3), "rows": row["rows"]},
            **{k: row.get(k) for k in ("engine", "kernel_pairs", "numpy_pairs", "kernel_note", "all_at_once")},
            **{"memory_gb": _gb(held.own), "memory_with_files_gb": _gb(held.total), "peak_gb": _gb(held.peak)},
        }
        self.rows.append(row)
        rows = "" if row["rows"] is None else f"{row['rows']:,}"
        sizes = f"{_size(row['memory_gb'])}  {_size(row['peak_gb'])}"
        logger.info("    %s  %s  %7.1f  %9s  %s  %-6s", _clock(), where, seconds, rows, sizes, row["engine"] or "")

    def frame(self) -> pl.DataFrame:
        return pl.DataFrame(self.rows, schema=SCHEMA)

    def slowest(self, n: int = 3) -> str:
        """The steps that took longest, each over all its passes."""
        total: dict[str, float] = {}
        for row in self.rows:
            total[row["name"]] = total.get(row["name"], 0.0) + row["seconds"]
        top = sorted(total.items(), key=lambda x: -x[1])[:n]
        return ", ".join(f"{name} {seconds:.1f} s" for name, seconds in top)
