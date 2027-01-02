"""A run's progress: one row per step, with its time, the rows it logged and the memory held.

    activitysim, 44 steps
        time      step                        seconds       rows    memory      peak  engine  chunks
        21:24:20   3  school_location             1.4      1,633   0.13 GB   0.71 GB  kernel

The rows go to the standard library's logger "choicegraph.run" at level INFO, so a script
sees nothing until it asks. `choicegraph run` shows them (`rows_to`); a script does the same with

    logging.basicConfig(level=logging.INFO, format="%(message)s")

chunks is how many chunks of rows the step's sub-models worked through (chunk_mb:), blank when each took all its rows at
once. engine says what computed the step's sub-models, a compiled kernel or NumPy, and steps.csv adds
the rows each took and why a kernel was refused (kernels/engine_used.py).

A step that raises marks its error with the step and the line of the project's own Python (core.reporting.failure), and
a process of a run in blocks tells the hub which step it is in (`working`), so that the hub can say where a process
died.

A step still going after WAIT seconds says so once. Every row is also kept, printed or not:
Progress.frame(), which Project.save writes as steps.csv.

steps.csv is written when the run ends. While it runs, a saved run's folder has progress.jsonl, for a program to
follow (the `choicegraph ui` app does): one JSON object a line, appended by every process of the run as it goes. Each
has "event", "at" (local time), "where" (null in a run in one piece, else what run.log calls the process: "block 2",
"shared phase, process 1 of 2", "pass 3, block 1", "pass 3, once"; in `choicegraph calibrate`, "calibration pass 2"), "pid", "package", "step" (its number in the package), "name",
"loop" and "iteration", and in a block "blocks", how many of them the step runs in:

    start    a step began
    beat     a step still running, every BEAT seconds: "memory_gb", and "chunk" and "chunks", the chunk it is in of how many (null: not chunked)
    end      a step ended: "seconds", "rows", "chunks", "engine", "memory_gb", "peak_gb"
    stopped  a step raised: "seconds"
    pass     a pass of a loop ended ("loop" and "iteration", and no step): "seconds", "demand_change" (null: the first pass, or
             nothing to measure), "converged"

run.json says when the whole run has finished, failed or stopped. A line is one write of under a page, which an append
keeps whole.

memory is the process's own, without the files mapped into it, and peak the most of that it has held (machine.memory).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TextIO, TypeVar

import polars as pl

from ...errors import SpecError
from ...machine import interrupt
from ...machine.memory import memory
from ...machine.shared_log import open_shared
from . import colour, failure, text_format
from .colour import mark

if TYPE_CHECKING:
    from ..packages.declarations import PackageDecl
    from ..packages.run_order import PlanLoop
    from ..steps.loop import LoopState
    from .run_status import Lines

logger = logging.getLogger("choicegraph.run")
WAIT = 10.0  # seconds before a step that has not ended says it is running
LONG = 10.0  # seconds a step takes before it is worth a line of its own in a run in blocks, and stands out in the table
FILE = "progress.jsonl"  # in a saved run's folder: a line a step event, for programs that follow a run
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
    "kernel_note": pl.String,  # why a kernel was refused, by model (kernels/engine_used.py)
    "all_at_once": pl.String,  # why the step bound every row at once, past its chunk_mb (core.choices.chunks.all_at_once); null if it didn't
    "memory_gb": pl.Float64,
    "memory_with_files_gb": pl.Float64,
    "peak_gb": pl.Float64,
    "taken_from": pl.String,  # the run that ran the step, of one that carries on from another; null for the run's own steps
}


def saved_steps(file: Path) -> pl.DataFrame:
    """The rows of a saved run's steps.csv, as `Progress.frame` had them; none when it has no such file."""
    if not file.exists():
        return pl.DataFrame(schema=SCHEMA)
    had = pl.read_csv(file, schema_overrides=SCHEMA)
    lacks = [pl.lit(None, kind).alias(name) for name, kind in SCHEMA.items() if name not in had.columns]
    return had.with_columns(lacks).select(list(SCHEMA))


def taken_steps(steps: pl.DataFrame, run: str) -> pl.DataFrame:
    """The rows of steps.csv as a run that carries on from this one has them."""
    return steps.with_columns(pl.col("taken_from").fill_null(run))


HEARTBEAT = 120.0  # seconds between the lines a run in blocks says how far it is (heartbeat:, --heartbeat; 0: none)


def parse_heartbeat(value, where: str) -> float | None:
    """`heartbeat:` of local.yaml, or `--heartbeat`: seconds between the lines a run in blocks says how far it is, a
    number from 0 (no such lines). None when not given."""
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
_working: dict = {  # what `working` set
    "place": None, "tell": None, "lines": None, "loop_pass": None, "events": None, "blocks": None
}  # fmt: skip
TOLD = 0.25  # seconds between two words on the chunk a step is in


@contextmanager
def working(
    place: str | None,
    tell: Tell | None = None,
    lines: Lines | None = None,
    loop_pass: LoopPass | None = None,
    events: Path | None = None,
    blocks: int | None = None,
) -> Iterator[None]:
    """This process now runs the steps of `place` (block 2, the shared phase): an error raised inside says so. `tell` is
    called with each step as it starts and its chunks as they go, and with None as it ends. lines: what prints them.
    loop_pass: called with the name of a pass of a loop as it starts (and None) and as it ends (and what to say of it).
    events: the run's progress.jsonl. blocks: how many blocks run these steps, in a process that is one of them."""
    before = dict(_working)
    _working.update(place=place, tell=tell, lines=lines, loop_pass=loop_pass, events=events, blocks=blocks)
    try:
        yield
    except Exception as exc:
        failure.mark(exc, place=place)
        raise
    finally:
        _working.update(before)


@contextmanager
def within(place: str) -> Iterator[None]:
    """The steps run inside are `place`'s, in a process that `working` told the rest: a pass of a calibration."""
    with working(place, *(_working[k] for k in ("tell", "lines", "loop_pass", "events", "blocks"))):
        yield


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


def _row(text: str) -> None:
    """Log a row. The record's message has no marks, as any script may listen; its `marked` has them."""
    logger.info("%s", colour.bare(text), extra={"marked": text})


class _Coloured(logging.StreamHandler):
    def emit(self, record: logging.LogRecord) -> None:
        colour.show(getattr(record, "marked", None) or self.format(record), self.stream)


@contextmanager
def rows_to(stream: TextIO, prefix: str = "", coloured: bool = False) -> Iterator[None]:
    """Print the rows of the steps run inside to `stream`, each as it comes and headed by `prefix`. coloured: in colour
    where `stream` is a terminal; never in the run's log."""
    handler = _Coloured(stream) if coloured else logging.StreamHandler(stream)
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


def _note(event: str, **fields) -> None:
    """Append one line to the run's progress.jsonl, when the run is saved."""
    if _working["events"] is None:
        return
    head = {"event": event, "at": datetime.now().isoformat(timespec="milliseconds"), "where": _working["place"]}
    of = {} if _working["blocks"] is None else {"blocks": _working["blocks"]}
    line = json.dumps({**head, "pid": os.getpid(), **of, **fields}, default=str) + "\n"
    try:
        with open_shared(_working["events"]) as f:
            f.write(line)
    except OSError:  # the folder was cleared or moved under the run: progress is not worth stopping it
        pass


def passed(loop: str, row: Mapping, seconds: float) -> None:
    """A pass of a loop has ended, for a program that follows the run. row: what `LoopState.row` says of it."""
    said = {k: row[k] for k in ("iteration", "demand_change", "converged")}
    _note("pass", loop=loop, seconds=round(seconds, 3), **said)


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
        self.before = pl.DataFrame(schema=SCHEMA)  # the rows of the saved run that the project was opened from

    def note(self, text: str) -> None:
        """A line about the run among its rows, and so in run.log."""
        _row(f"  {text_format.note(text)}")

    def package(self, pkg: "PackageDecl") -> None:
        """Head the rows of a package's steps."""
        n = len(pkg.steps)
        if not n:  # a package of tables alone
            return
        _row(f"{mark('strong', pkg.name)}, {n} step{'' if n == 1 else 's'}")
        heads = (
            f"{'time':<8}  {'step':<{self._width(pkg) + 5}}  {'seconds':>7}  {'rows':>9}  {'memory':>8}  {'peak':>8}"
        )
        _row(f"    {mark('quiet', f'{heads}  engine  chunks')}")

    @staticmethod
    def _width(pkg: "PackageDecl") -> int:
        return max((len(s.label) for s in pkg.steps), default=0)

    @contextmanager
    def iteration(self, loop: "PlanLoop", k: int) -> Iterator[list[str]]:
        """One pass of a loop. The block may append to the list it gets: what to say at its end."""
        notes: list[str] = []
        _row(f"  {mark('strong', f'{loop.name}, pass {k}')} of at most {loop.max_iterations}")
        start = time.perf_counter()
        if _working["loop_pass"] is not None:
            _working["loop_pass"](f"pass {k}", None)
        yield notes
        said = "".join(f", {n}" for n in notes)
        _row(f"  {mark('good', f'pass {k} done')} in {time.perf_counter() - start:.1f} s{said}")
        if _working["loop_pass"] is not None:
            _working["loop_pass"](f"pass {k}", said.removeprefix(", "))

    @contextmanager
    def step(self, pkg: "PackageDecl", i: int, running: "LoopState | None" = None) -> Iterator[dict]:
        """Step i of the package, in the loop that is running (None: in no loop). The block may set "rows",
        "all_at_once" and the fields of kernels.engine_used.Report.row(), in the dict it gets."""
        interrupt.check()
        name = pkg.steps[i].label
        where = f"{i + 1:>3}  {name:<{self._width(pkg)}}"
        row: dict = {"rows": None}
        waiting: threading.Timer | None = None
        lines = _working["lines"]
        start = time.perf_counter()
        loop, k = (None, None) if running is None else (running.loop.name, running.iteration)
        which = {"package": pkg.name, "step": i + 1, "name": name, "loop": loop, "iteration": k}
        beat: Heartbeat | None = None
        try:  # from the start line on: a run stopped before the step does anything still says it stopped
            _enter(At(pkg.name, name, i + 1, len(pkg.steps), time.time(), pid=os.getpid()))
            _note("start", **which)
            if _working["events"] is not None:
                beat = Heartbeat(BEAT, lambda: _note("beat", **which, memory_gb=_gb(memory().own), **_chunk_now()))
            if lines is None and logger.isEnabledFor(logging.INFO):  # a process of a run in blocks: its hub says so
                waiting = threading.Timer(
                    WAIT, lambda: _row(f"    {mark('quiet', f'{clock()}  {where}  running{_chunk_text()}')}")
                )
                waiting.daemon = True
                waiting.start()
            yield row
        except BaseException as exc:
            if not isinstance(exc, KeyboardInterrupt):  # Polars' PanicException is no Exception
                place = _working["place"] or (None if k is None else f"pass {k}")
                failure.mark(exc, step=f"{pkg.name}.{name}", number=i + 1, total=len(pkg.steps), place=place)
            stopped = mark("bad", f"stopped after {time.perf_counter() - start:.1f} s")
            _row(f"    {mark('quiet', clock())}  {where}  {stopped}")
            _note("stopped", **which, seconds=round(time.perf_counter() - start, 3))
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
            "ended": datetime.now(),
            "seconds": round(seconds, 3),
            "rows": row["rows"],
            "chunks": chunks,
            **{k: row.get(k) for k in ("engine", "kernel_pairs", "numpy_pairs", "kernel_note", "all_at_once")},
            "memory_gb": _gb(held.own),
            "memory_with_files_gb": _gb(held.total),
            "peak_gb": _gb(held.peak),
        }
        self.rows.append(row)
        _note("end", **which, **{k: row[k] for k in ("seconds", "rows", "chunks", "engine", "memory_gb", "peak_gb")})
        rows = "" if row["rows"] is None else f"{row['rows']:,}"
        sizes = f"{size(row['memory_gb'])}  {size(row['peak_gb'])}"
        engine = f"{row['engine'] or '':<6}  {'' if chunks is None else f'{chunks:,}':>6}"
        took = mark("strong", f"{seconds:7.1f}") if seconds >= LONG else f"{seconds:7.1f}"
        rest = mark("quiet", f"{sizes}  {engine}")  # what the machine did, beside what the step did
        _row(f"    {mark('quiet', clock())}  {where}  {took}  {rows:>9}  {rest}")
        if lines is not None:
            lines.ended(pkg, name, seconds, row["memory_gb"], chunks)

    def frame(self) -> pl.DataFrame:
        return pl.concat([self.before, pl.DataFrame(self.rows, schema=SCHEMA)])

    def slowest(self, n: int = 3) -> str:
        """The steps that took longest, each over all its passes."""
        total: dict[str, float] = {}
        for row in self.rows:
            total[row["name"]] = total.get(row["name"], 0.0) + row["seconds"]
        top = sorted(total.items(), key=lambda x: -x[1])[:n]
        return ", ".join(f"{name} {seconds:.1f} s" for name, seconds in top)
