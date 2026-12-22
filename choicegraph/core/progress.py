"""A run's progress: one row per step, with its time, the rows it logged and the memory held.

    activitysim, 44 steps
        time      step                        seconds       rows    memory      peak  engine  chunks
        21:24:20   3  school_location             1.4      1,633   0.13 GB   0.71 GB  kernel

The rows go to the standard library's logger "choicegraph.run" at level INFO, so a script
sees nothing until it asks. `choicegraph run` shows them (`rows_to`); a script does the same with

    logging.basicConfig(level=logging.INFO, format="%(message)s")

chunks is how many chunks of rows the step's sub-models worked through (chunk_mb:), blank when each took all its rows at
once. engine says what computed the step's sub-models, a compiled kernel or NumPy, and steps.csv adds
the rows each took and why a kernel was refused (kernel_report.py).

A step that raises marks its error with the step and the line of the project's own Python (core.failure), and a
process of a run in blocks tells the hub which step it is in (`working`), so that the hub can say where a process died.

A step still going after WAIT seconds says so once. Every row is also kept, printed or not:
Progress.frame(), which Project.save writes as steps.csv.

steps.csv is written when the run ends. While it runs, a saved run's folder has progress.jsonl, for a program to
follow (the `choicegraph ui` app does): one JSON object a line, appended by every process of the run (a block, the
shared phase) as it goes. Each has "event", "at" (local time), "where" (null in the run's own process, else b1, b2,
..., shared or once), "pid", "package", "step" (its number in the package), "name", "loop" and "iteration":

    start    a step began
    beat     a step still running, every BEAT seconds: "memory_gb", and "chunk" and "chunks", the chunk it is in of how many (null: not chunked)
    end      a step ended: "seconds", "rows", "chunks", "engine", "memory_gb", "peak_gb"
    stopped  a step raised: "seconds"

run.json says when the whole run has finished, failed or stopped. The run sets the environment variable PROGRESS_ENV
to the file's path, so the processes it starts write to the same file; a line is one write of under a page, which an
append keeps whole.

memory is the run's own: without the parts of files that are in memory, mostly memory-mapped
skims that other runs on the machine share. peak is the most of that own memory the process has
held (a sampler thread on Linux, the system's lifetime maximum on macOS). On macOS, memory can be far too
high: it counts memory the program has freed and the system keeps for it, unless the run
starts with MallocLargeCache=0. On Linux, and probably on macOS, it also counts memory Polars'
allocator has freed and not yet returned (about a third between steps at 50,000 households);
benchmarks/memory/ reports what is held. docs/performance.md says how to have it returned.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple, TextIO, TypeVar

import polars as pl

from . import failure, interrupt

if TYPE_CHECKING:
    from .board import Lines
    from .decl import PackageDecl
    from .runplan import PlanLoop

logger = logging.getLogger("choicegraph.run")
WAIT = 10.0  # seconds before a step that has not ended says it is running
FILE = "progress.jsonl"  # in a saved run's folder: a line a step event, for programs that follow a run
PROGRESS_ENV = "CHOICEGRAPH_PROGRESS"  # the path of the run's progress.jsonl; unset: no file is written
BEAT = 5.0  # seconds between the beat lines of a step that is running

SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "package": pl.String,
    "step": pl.Int64,  # its number in the package
    "name": pl.String,
    "loop": pl.String,
    "iteration": pl.Int64,
    "ended": pl.Datetime("ms"),
    "seconds": pl.Float64,
    "rows": pl.Int64,  # choice rows logged; null for a step that makes no choices
    "chunks": pl.Int64,  # the chunks its sub-models took their rows in; null: all rows at once
    "engine": pl.String,  # kernel, numpy or mixed: what computed its sub-models; null if nothing was computed
    "kernel_pairs": pl.Int64,  # rows or chooser x alternative pairs the kernels computed
    "numpy_pairs": pl.Int64,  # the same for NumPy: no kernel, or too few rows to pay for one
    "kernel_note": pl.String,  # why a kernel was refused, by model (kernel_report.py)
    "all_at_once": pl.String,  # why the step bound every row at once, past its chunk_mb (core.choice.all_at_once); null if it didn't
    "memory_gb": pl.Float64,
    "memory_with_files_gb": pl.Float64,
    "peak_gb": pl.Float64,
}


class _MacUsage(ctypes.Structure):  # rusage_info_v4 in macOS's sys/resource.h (flavor 4)
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *[(name, ctypes.c_uint64) for name in ("user", "system", "idle_wakeups", "wakeups", "pageins", "wired")],
        ("resident", ctypes.c_uint64),
        *[(name, ctypes.c_uint64) for name in ("footprint", "start", "exit")],
        *[(f"v1_{i}", ctypes.c_uint64) for i in range(6)],  # children's times, pageins, elapsed
        *[(f"v2_{i}", ctypes.c_uint64) for i in range(2)],  # disk io
        *[(f"v3_{i}", ctypes.c_uint64) for i in range(9)],  # cpu time by QoS, billed and serviced system time
        ("logical_writes", ctypes.c_uint64),
        ("lifetime_max_footprint", ctypes.c_uint64),
        *[(f"v4_{i}", ctypes.c_uint64) for i in range(6)],
    ]


class Memory(NamedTuple):
    """Bytes the process holds; None where the system doesn't say."""

    own: int | None = None  # without the files mapped into memory
    total: int | None = None  # with them
    peak: int | None = None  # the most own has been (not counting the mapped files)


def _mac_usage(pid: int) -> _MacUsage | None:
    usage = _MacUsage()
    if ctypes.CDLL(None).proc_pid_rusage(pid, 4, ctypes.byref(usage)) == 0:
        return usage
    return None


def own_bytes(pid: int) -> int | None:
    """Own memory of a process now: macOS's footprint; on Linux its anonymous resident memory (resident minus the
    parts of files and shared memory, which is what the skims are)."""
    if sys.platform == "win32":
        return None
    if sys.platform == "darwin":
        usage = _mac_usage(pid)
        return None if usage is None else int(usage.footprint)
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("RssAnon:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


_SAMPLE_SECONDS = 0.05
_mine: dict = {"peak": 0, "thread": None}


def _watch_self() -> None:
    """Start, once in this process, the thread that keeps the most own memory it has held (Linux has no such
    counter without the mapped files; macOS has, and `memory` reads it)."""
    if sys.platform in ("win32", "darwin") or _mine["thread"] is not None:
        return
    import threading

    def loop() -> None:
        pid = os.getpid()
        while True:
            now = own_bytes(pid) or 0
            if now > _mine["peak"]:
                _mine["peak"] = now
            time.sleep(_SAMPLE_SECONDS)

    _mine["thread"] = t = threading.Thread(target=loop, name="choicegraph-memory", daemon=True)
    t.start()


class PeakWatch:
    """The most own memory the processes alive together held: this one and its children, summed at each sample.
    `with PeakWatch() as w:` then `w.peak` (bytes, or None where the system does not say)."""

    def __init__(self) -> None:
        self.peak: int | None = None
        self._stop = threading.Event()

    def _total(self) -> int | None:
        import multiprocessing

        pids = [os.getpid()] + [p.pid for p in multiprocessing.active_children() if p.pid]
        held = [own_bytes(pid) for pid in pids]
        return None if held[0] is None else sum(h or 0 for h in held)

    def _loop(self) -> None:
        while not self._stop.wait(_SAMPLE_SECONDS):
            now = self._total()
            if now is not None and now > (self.peak or 0):
                self.peak = now

    def __enter__(self) -> "PeakWatch":
        self._thread = threading.Thread(target=self._loop, name="choicegraph-peak", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()


def memory() -> Memory:
    if sys.platform == "win32":
        return Memory()
    _watch_self()
    own = total = peak = None
    if sys.platform == "darwin":
        usage = _mac_usage(os.getpid())
        if usage is not None:
            own, total, peak = int(usage.footprint), int(usage.resident), int(usage.lifetime_max_footprint)
    else:
        try:
            with open("/proc/self/statm") as f:
                _, resident, shared = (int(x) * os.sysconf("SC_PAGE_SIZE") for x in f.read().split()[:3])
            own, total = resident - shared, resident
            _mine["peak"] = max(_mine["peak"], own)
            peak = _mine["peak"]
        except OSError:  # a Unix without /proc
            pass
    return Memory(own, total, peak)


HEARTBEAT = 120.0  # seconds between the lines a run in blocks says how far it is (heartbeat:, --heartbeat; 0: none)


def parse_heartbeat(value, where: str) -> float | None:
    """`heartbeat:` of project.yaml, or `--heartbeat`: seconds between the lines a run in blocks says how far it is, a
    number from 0 (no such lines). None when not given."""
    from ..spec import SpecError

    if value is None:
        return None
    try:
        seconds = float(value) if not isinstance(value, bool) else float("nan")
    except (TypeError, ValueError):
        seconds = float("nan")
    if not seconds >= 0 or seconds == float("inf"):  # also NaN
        raise SpecError(
            f"{where}: heartbeat: is the seconds between the lines a run in blocks says how far it is (0: none), not {value!r}"
        )
    return seconds


class At(NamedTuple):
    """The step a process is in, and the chunk of its rows it works on."""

    package: str
    name: str
    number: int  # in the package
    total: int  # the package's steps
    began: float  # time.time()
    chunk: int | None = None  # None: the step works on all its rows at once
    chunks: int | None = None
    pid: int | None = None  # the process

    @property
    def step(self) -> str:
        return f"{self.package}.{self.name}"

    @property
    def chunked(self) -> str:
        return "" if self.chunk is None else f"chunk {self.chunk:,} of {self.chunks:,}"


Tell = Callable[[At | None], None]
LoopPass = Callable[[str, "str | None"], None]
_working: dict = {"place": None, "tell": None, "lines": None, "loop_pass": None}  # what `working` set
TOLD = 0.25  # seconds between two words on the chunk a step is in


@contextmanager
def working(
    place: str | None, tell: Tell | None = None, lines: Lines | None = None, loop_pass: LoopPass | None = None
) -> Iterator[None]:
    """This process now runs the steps of `place` (block 2, the shared phase): an error raised inside says so. `tell` is
    called with each step as it starts and its chunks as they go, and with None as it ends. lines: what prints them.
    loop_pass: called with the name of a pass of a loop as it starts (and None) and as it ends (and what to say of it)."""
    before = dict(_working)
    _working.update(place=place, tell=tell, lines=lines, loop_pass=loop_pass)
    try:
        yield
    except Exception as exc:
        failure.mark(exc, place=place)
        raise
    finally:
        _working.update(before)


_now: dict = {"at": None, "chunks": 0, "inside": False, "told": 0.0}  # the step this process is in, and its chunks

T = TypeVar("T")


def counted(parts: Sequence[T]) -> Iterator[T]:
    """The chunks of a step's rows, one after another, each said as it starts: what runs through this shows as
    `chunk 34 of 123`. Chunks inside a chunk are not counted, and neither is a step's only chunk."""
    if len(parts) < 2 or _now["inside"]:
        yield from parts
        return
    _now.update(inside=True, chunks=_now["chunks"] + len(parts))
    try:
        for k, part in enumerate(parts, 1):
            _at_chunk(k, len(parts))
            yield part
    finally:
        _now["inside"] = False
        _at_chunk(None, None)


def _at_chunk(k: int | None, n: int | None) -> None:
    if _now["at"] is None:  # not in a step: a model called on its own
        return
    _now["at"] = _now["at"]._replace(chunk=k, chunks=n)
    if _working["tell"] is not None and time.time() - _now["told"] >= TOLD:
        _now["told"] = time.time()
        _working["tell"](_now["at"])


def _enter(at: At | None) -> None:
    """The process starts the step `at`, or has left the one it was in."""
    _now.update(at=at, chunks=0, inside=False, told=0.0)
    if _working["tell"] is not None:
        _working["tell"](at)


@contextmanager
def rows_to(stream: TextIO, prefix: str = "") -> Iterator[None]:
    """Print the rows of the steps run inside to `stream`, each as it comes and headed by `prefix`."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter(prefix.replace("%", "%%") + "%(message)s"))
    before = logger.level, logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before[0])
        logger.propagate = before[1]


def span(seconds: float) -> str:
    """4m 12s, or 41s under a minute."""
    s = int(seconds)
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


class Heartbeat:
    """Says `say()` every `every` seconds until cancelled."""

    def __init__(self, every: float, say) -> None:
        self.every, self.say, self._stopped = every, say, False
        self._timer: threading.Timer | None = None
        self._arm()

    def _arm(self) -> None:
        self._timer = threading.Timer(self.every, self._beat)
        self._timer.daemon = True
        self._timer.start()

    def _beat(self) -> None:
        if not self._stopped:
            self.say()
            self._arm()

    def cancel(self) -> None:
        self._stopped = True
        if self._timer is not None:
            self._timer.cancel()


def _chunk_now() -> dict[str, int | None]:
    """The chunk the step is in, for a line of progress.jsonl."""
    at = _now["at"]
    return {"chunk": None, "chunks": None} if at is None else {"chunk": at.chunk, "chunks": at.chunks}


def _chunk_text() -> str:
    at = _now["at"]
    return f", {at.chunked}" if at is not None and at.chunked else ""


def _gb(n: int | None) -> float | None:
    return None if n is None else round(n / 1e9, 3)


def size(gb: float | None) -> str:
    return f"{'' if gb is None else f'{gb:.2f} GB':>8}"


def clock() -> str:
    return time.strftime("%H:%M:%S")


class Progress:
    """The steps one project has run, each logged as it ends."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self._at: tuple[str | None, int | None] = (None, None)  # the loop running now and its iteration
        # which process of a run this is, for progress.jsonl: b1, shared, once; None: the run's own
        self.where: str | None = None

    def note(self, event: str, **fields) -> None:
        """Append one line to the run's progress.jsonl, when the run is saved (PROGRESS_ENV is set)."""
        path = os.environ.get(PROGRESS_ENV)
        if not path:
            return
        head = {"event": event, "at": datetime.now().isoformat(timespec="milliseconds"), "where": self.where}
        line = json.dumps({**head, "pid": os.getpid(), **fields}, default=str) + "\n"
        try:
            with open(path, "a") as f:
                f.write(line)
        except OSError:  # the folder was cleared or moved under the run: progress is not worth stopping it
            pass

    def package(self, pkg: "PackageDecl") -> None:
        """Head the rows of a package's steps."""
        n = len(pkg.steps)
        if not n:  # a package of tables alone
            return
        logger.info("%s, %d step%s", pkg.name, n, "" if n == 1 else "s")
        logger.info(
            "    %-8s  %-*s  %7s  %9s  %8s  %8s  %-6s  %6s",
            *("time", self._width(pkg) + 5, "step", "seconds", "rows", "memory", "peak", "engine", "chunks"),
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
        if _working["loop_pass"] is not None:
            _working["loop_pass"](f"pass {k}", None)
        try:
            yield notes
        finally:
            self._at = (None, None)
        said = "".join(f", {n}" for n in notes)
        logger.info("  pass %d done in %.1f s%s", k, time.perf_counter() - start, said)
        if _working["loop_pass"] is not None:
            _working["loop_pass"](f"pass {k}", said.removeprefix(", "))

    @contextmanager
    def step(self, pkg: "PackageDecl", i: int) -> Iterator[dict]:
        """Step i of the package. The block may set "rows", "all_at_once" and the fields of
        kernel_report.Report.row(), in the dict it gets."""
        interrupt.check()
        name = pkg.steps[i].label
        where = f"{i + 1:>3}  {name:<{self._width(pkg)}}"
        row: dict = {"rows": None}
        waiting: threading.Timer | None = None
        lines = _working["lines"]
        start = time.perf_counter()
        loop, k = self._at
        which = {"package": pkg.name, "step": i + 1, "name": name, "loop": loop, "iteration": k}
        beat: Heartbeat | None = None
        try:  # from the start line on: a run stopped before the step does anything still says it stopped
            _enter(At(pkg.name, name, i + 1, len(pkg.steps), time.time(), pid=os.getpid()))
            self.note("start", **which)
            beat = (
                Heartbeat(BEAT, lambda: self.note("beat", **which, memory_gb=_gb(memory().own), **_chunk_now()))
                if os.environ.get(PROGRESS_ENV)
                else None
            )
            if lines is None and logger.isEnabledFor(logging.INFO):  # a process of a run in blocks: its hub says so
                waiting = threading.Timer(
                    WAIT, lambda: logger.info("    %s  %s  running%s", clock(), where, _chunk_text())
                )
                waiting.daemon = True
                waiting.start()
            yield row
        except BaseException as exc:
            if not isinstance(exc, KeyboardInterrupt):  # Polars' PanicException is no Exception
                place = _working["place"] or (None if k is None else f"pass {k}")
                failure.mark(exc, step=f"{pkg.name}.{name}", number=i + 1, total=len(pkg.steps), place=place)
            logger.info("    %s  %s  stopped after %.1f s", clock(), where, time.perf_counter() - start)
            self.note("stopped", **which, seconds=round(time.perf_counter() - start, 3))
            if lines is not None:
                lines.stopped(pkg, name, time.perf_counter() - start)
            raise
        finally:
            if waiting is not None:
                waiting.cancel()
            if beat is not None:
                beat.cancel()
        chunks = _now["chunks"] or None
        _enter(None)
        seconds, held = time.perf_counter() - start, memory()
        row = {
            **which,
            **{"ended": datetime.now(), "seconds": round(seconds, 3), "rows": row["rows"], "chunks": chunks},
            **{k: row.get(k) for k in ("engine", "kernel_pairs", "numpy_pairs", "kernel_note", "all_at_once")},
            **{"memory_gb": _gb(held.own), "memory_with_files_gb": _gb(held.total), "peak_gb": _gb(held.peak)},
        }
        self.rows.append(row)
        self.note(
            "end",
            **which,
            **{k: row[k] for k in ("seconds", "rows", "chunks", "engine", "memory_gb", "peak_gb")},
        )
        rows = "" if row["rows"] is None else f"{row['rows']:,}"
        sizes = f"{size(row['memory_gb'])}  {size(row['peak_gb'])}"
        engine = f"{row['engine'] or '':<6}  {'' if chunks is None else f'{chunks:,}':>6}"
        logger.info("    %s  %s  %7.1f  %9s  %s  %s", clock(), where, seconds, rows, sizes, engine)
        if lines is not None:
            lines.ended(pkg, name, seconds, row["memory_gb"], chunks)

    def frame(self) -> pl.DataFrame:
        return pl.DataFrame(self.rows, schema=SCHEMA)

    def slowest(self, n: int = 3) -> str:
        """The steps that took longest, each over all its passes."""
        total: dict[str, float] = {}
        for row in self.rows:
            total[row["name"]] = total.get(row["name"], 0.0) + row["seconds"]
        top = sorted(total.items(), key=lambda x: -x[1])[:n]
        return ", ".join(f"{name} {seconds:.1f} s" for name, seconds in top)
