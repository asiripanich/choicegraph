"""A run's progress: one row per step, with its time, the rows it logged and the memory held.

    activitysim, 44 steps
        time      step                        seconds       rows    memory      peak  engine
        21:24:20   3  school_location             1.4      1,633   0.13 GB   0.71 GB  kernel

The rows go to the standard library's logger "choicegraph.run" at level INFO, so a script
sees nothing until it asks. `choicegraph run` shows them (`rows_to`); a script does the same with

    logging.basicConfig(level=logging.INFO, format="%(message)s")

engine says what computed the step's sub-models, a compiled kernel or NumPy, and steps.csv adds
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
    beat     a step still running, every BEAT seconds: "memory_gb"
    end      a step ended: "seconds", "rows", "engine", "memory_gb", "peak_gb"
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
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple, TextIO

import polars as pl

from . import failure

if TYPE_CHECKING:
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


console = logging.getLogger("choicegraph.console")  # what a block says to the console: one short line a step (Compact)
HEARTBEAT = (
    120.0  # seconds between the lines a step that runs long says "still running" (heartbeat:, --heartbeat; 0: none)
)


def parse_heartbeat(value, where: str) -> float | None:
    """`heartbeat:` of project.yaml, or `--heartbeat`: seconds between the lines a block says while a step runs long, a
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
            f"{where}: heartbeat: is the seconds between the lines a long step says it is running (0: none), not {value!r}"
        )
    return seconds


At = tuple[str, int, int]  # a step running now: package.step, its number, the package's steps
_working: dict = {"place": None, "tell": None}  # what `working` set


@contextmanager
def working(place: str | None, tell: Callable[[At | None], None] | None = None) -> Iterator[None]:
    """This process now runs the steps of `place` (block 2, the shared phase): an error raised inside says so. `tell` is
    called with each step as it starts, and with None as it ends."""
    before = dict(_working)
    _working.update(place=place, tell=tell)
    try:
        yield
    except Exception as exc:
        failure.mark(exc, place=place)
        raise
    finally:
        _working.update(before)


@contextmanager
def rows_to(stream: TextIO, prefix: str = "", log: logging.Logger = logger) -> Iterator[None]:
    """Print the rows of the steps run inside to `stream`, each as it comes and headed by `prefix`. log: the table's
    logger, or `console` for a block's short lines."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter(prefix.replace("%", "%%") + "%(message)s"))
    before = log.level, log.propagate
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        yield
    finally:
        log.removeHandler(handler)
        log.setLevel(before[0])
        log.propagate = before[1]


def _span(seconds: float) -> str:
    """4m 12s, or 41s under a minute."""
    s = int(seconds)
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


class Compact:
    """How a block says its steps on the console: a line when a step ends, `b2  12/45  trip_destination  96.3 s  3.55 GB
    block 4m 12s`, and one every HEARTBEAT seconds while a step runs. The block's whole table (rows, peak, engine) is
    kept by the logger "choicegraph.run" in the run's run.log (core.runlog). `expected` is how long a block that has ended took:
    it adds an estimate of the time left."""

    def __init__(self, label: str, expected: float | None = None, heartbeat: float | None = None) -> None:
        self.label, self.expected = label, expected
        self.heartbeat = HEARTBEAT if heartbeat is None else heartbeat
        self.began = time.perf_counter()

    def _where(self, pkg: "PackageDecl", i: int) -> str:
        total = len(pkg.steps)
        return f"{_clock()}  {self.label}  {i + 1:>{len(str(total))}}/{total}  {pkg.steps[i].label:<{Progress._width(pkg)}}"

    def _block(self) -> str:
        spent = time.perf_counter() - self.began
        text = f"block {_span(spent):>6}"
        if self.expected is not None:
            text += f"   eta ~{max(1, round(max(self.expected - spent, 0) / 60))}m"
        return text

    def ended(self, pkg: "PackageDecl", i: int, seconds: float, held: float | None) -> str:
        return f"{self._where(pkg, i)}  {seconds:7.1f} s  {_size(held)}  {self._block()}"

    def running(self, pkg: "PackageDecl", i: int, seconds: float) -> str:
        return f"{self._where(pkg, i)}  ...running {_span(seconds)}  {self._block()}"

    def stopped(self, pkg: "PackageDecl", i: int, seconds: float) -> str:
        return f"{self._where(pkg, i)}  stopped after {seconds:.1f} s  {self._block()}"


class _Heartbeat:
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
        self.compact: Compact | None = None  # set in a block: its steps go to the console as short lines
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
        waiting: threading.Timer | _Heartbeat | None = None
        start = time.perf_counter()
        loop, k = self._at
        which = {"package": pkg.name, "step": i + 1, "name": name, "loop": loop, "iteration": k}
        beat: _Heartbeat | None = None
        here = (f"{pkg.name}.{name}", i + 1, len(pkg.steps))
        tell = _working["tell"] or (lambda _: None)
        try:  # from the start line on: a run stopped before the step does anything still says it stopped
            tell(here)
            self.note("start", **which)
            beat = (
                _Heartbeat(BEAT, lambda: self.note("beat", **which, memory_gb=_gb(memory().own)))
                if os.environ.get(PROGRESS_ENV)
                else None
            )
            if self.compact is not None:
                if self.compact.heartbeat > 0 and console.isEnabledFor(logging.INFO):
                    waiting = _Heartbeat(
                        self.compact.heartbeat,
                        lambda: console.info(self.compact.running(pkg, i, time.perf_counter() - start)),
                    )
            elif logger.isEnabledFor(logging.INFO):
                waiting = threading.Timer(WAIT, lambda: logger.info("    %s  %s  running", _clock(), where))
                waiting.daemon = True
                waiting.start()
            yield row
        except BaseException as exc:
            if isinstance(exc, Exception):
                place = _working["place"] or (None if k is None else f"pass {k}")
                failure.mark(exc, step=here[0], number=here[1], total=here[2], place=place)
            logger.info("    %s  %s  stopped after %.1f s", _clock(), where, time.perf_counter() - start)
            self.note("stopped", **which, seconds=round(time.perf_counter() - start, 3))
            if self.compact is not None:
                console.info(self.compact.stopped(pkg, i, time.perf_counter() - start))
            raise
        finally:
            if waiting is not None:
                waiting.cancel()
            if beat is not None:
                beat.cancel()
        tell(None)
        seconds, held = time.perf_counter() - start, memory()
        row = {
            **which,
            **{"ended": datetime.now(), "seconds": round(seconds, 3), "rows": row["rows"]},
            **{k: row.get(k) for k in ("engine", "kernel_pairs", "numpy_pairs", "kernel_note", "all_at_once")},
            **{"memory_gb": _gb(held.own), "memory_with_files_gb": _gb(held.total), "peak_gb": _gb(held.peak)},
        }
        self.rows.append(row)
        self.note(
            "end",
            **which,
            **{k: row[k] for k in ("seconds", "rows", "engine", "memory_gb", "peak_gb")},
        )
        rows = "" if row["rows"] is None else f"{row['rows']:,}"
        sizes = f"{_size(row['memory_gb'])}  {_size(row['peak_gb'])}"
        logger.info("    %s  %s  %7.1f  %9s  %s  %-6s", _clock(), where, seconds, rows, sizes, row["engine"] or "")
        if self.compact is not None:
            console.info(self.compact.ended(pkg, i, seconds, row["memory_gb"]))

    def frame(self) -> pl.DataFrame:
        return pl.DataFrame(self.rows, schema=SCHEMA)

    def slowest(self, n: int = 3) -> str:
        """The steps that took longest, each over all its passes."""
        total: dict[str, float] = {}
        for row in self.rows:
            total[row["name"]] = total.get(row["name"], 0.0) + row["seconds"]
        top = sorted(total.items(), key=lambda x: -x[1])[:n]
        return ", ".join(f"{name} {seconds:.1f} s" for name, seconds in top)
