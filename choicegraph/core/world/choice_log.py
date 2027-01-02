"""The choice log: one record of every choice every model made.

Each row says who chose (chooser entity and key), in which model and run,
which option, with what probability, the chooser's logsum and the
weight the row carries. Micro runs log one row per chooser with the drawn
option; fractional runs log one row per chooser and option with weight x
probability, so they store probabilities instead of draws.

Columns such as tours.tour_mode are views of the log, not stored columns, so
explain, calibration and appraisal read one source:

    log.view("tour_mode")                     # key, tour_mode, prob
    log.where(model="firm_location", chosen_zone=412).shares()

Options are stored as integers: the alternative's entity key when the
alternatives are entities (buildings, zones), otherwise the position of a
named alternative, decoded through the model's labels. Why each option was
chosen is worked out from the saved run (core.saved.explain_choices), or kept as reasons
where a run asks for them: for each term of the utility, its value at the
chosen option minus its probability-weighted mean over all options.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..._closest_name import near
from ...errors import SpecError
from ...machine.files import delete
from ..reporting.colour import bare, mark
from ..reporting.text_format import count, percent, rows_of, table
from ..tables.join_parquet import link_file, stack_files
from ..tables.matrices import DEMAND_SCHEMA
from .links import link_target, linked_keys, partitioned_entities

if TYPE_CHECKING:
    from ..choices.choice import ChoiceResult
    from ..tables.matrices import OdMatrices
    from .run_tables import World

_WHOLE = re.compile(r"-?\d+")

SCHEMA = {
    "run": pl.String,
    "model": pl.String,
    "chooser": pl.String,
    "key": pl.Int64,
    "option": pl.Int64,
    "prob": pl.Float64,
    "logsum": pl.Float64,
    "weight": pl.Float64,
    # method: eet, and save: margin: the choice's utility plus error, less the runner-up's (null otherwise)
    "margin": pl.Float64,
}
# A row is held, in memory and on disk, with seven digits of these, not sixteen: random digits do not compress, and these
# columns are most of the log. They are read as SCHEMA has them, so that sums over them lose nothing more.
NARROW = dict.fromkeys(("prob", "logsum", "margin"), pl.Float32)
HELD = {**SCHEMA, **NARROW}
SKIMS_SCHEMA = {
    "run": pl.String,
    "model": pl.String,
    "store": pl.String,  # the store folder, or "in memory"
    "digest": pl.String,  # the store's manifest digest (null in memory)
    "version": pl.String,  # the skim version written during the run and laid over the store (null: none)
    "version_digest": pl.String,
    "iteration": pl.Int32,  # the version's iteration (1, 2, ... in a demand-supply loop)
}
LOOP_SCHEMA = {  # one row per loop iteration; numbers a step reports (gap, vehicle_hours) add columns
    "run": pl.String,
    "loop": pl.String,
    "iteration": pl.Int32,
    "demand_change": pl.Float64,  # sum |trips - previous average| / previous average's trips (null on the first)
    "trips": pl.Float64,  # the averaged matrices' total after the iteration
    "skim_change": pl.Float64,  # the largest change in any skim cell a step wrote (null: none written)
    "until": pl.Float64,  # the demand_change under which the loop stops (null: it has no until:)
    "converged": pl.Boolean,  # demand_change fell under until: on this iteration
}
LOOP_COLUMNS = frozenset(LOOP_SCHEMA)
SHADOW_SCHEMA = {  # one row per round of a model's shadow pricing (shadow_rounds.parquet)
    "run": pl.String,
    "model": pl.String,
    "method": pl.String,
    "iteration": pl.Int32,  # the loop's iteration the model ran in (0: outside a loop)
    "round": pl.Int32,
    "zones_off": pl.Int64,  # segment and zone pairs further from their target than the tolerance
    "worst_gap": pl.Float64,  # the largest gap, as the method measures it against its tolerance
    "converged": pl.Boolean,  # the round met the method's test
}
REASON_SCHEMA = {
    "run": pl.String,
    "model": pl.String,
    "key": pl.Int64,
    "option": pl.Int64,
    "term": pl.String,
    "value": pl.Float64,
}


def round_mark(keys, numbers) -> int:
    """One number that says which choosers chose in which round, to find later that a step has numbered them again. It is
    a sum over the choosers, so their order does not matter and the marks of a run's blocks add up."""
    mixed = np.asarray(keys, np.int64).astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)
    mixed ^= np.atleast_1d(np.asarray(numbers, np.float64)).view(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)
    mixed = (mixed ^ (mixed >> np.uint64(31))) * np.uint64(0x94D049BB133111EB)
    return int((mixed ^ (mixed >> np.uint64(29))).sum(dtype=np.uint64))


def add_marks(marks: Iterable[int]) -> int:
    """The mark of the choosers of several marks."""
    return sum(marks) % 2**64


@dataclass
class ModelInfo:
    chooser: str
    labels: list[str] | None = None  # named alternatives, decoded from option positions
    alternatives: str | None = None  # entity whose keys the options are
    kind: str = "micro"  # micro | fractional
    reasons: bool = True  # whether this model records reasons (some kinds, such as joint choices, do not)
    rounds: int | None = None  # which round each chooser was in, of a model that chooses in rounds (round_mark)


@dataclass
class ChoiceLog:
    """Every choice, held in memory or streamed to Parquet as the run goes.

    stream_to(folder) writes each model step's choices and reasons as soon as they are
    logged, partitioned by iteration and model, and keeps none of them in memory,
    so a run's memory stays at one step's worth. Reads (view, where, explain) then read
    only the partitions they need. A saved run has the same layout:

        log/choices/iteration=0/model=tour_mode/part.parquet
        log/reasons/iteration=0/model=tour_mode/part.parquet
        log/read/iteration=0/model=tour_scheduling/part.parquet     (columns that a later step writes again)
        log/windows/iteration=0/model=travel.escort_tours/part.parquet  (time windows that a step of another kind writes)
        log/models.json, log/skims.parquet

    A run in blocks ends with the same files: those of its blocks are put together (_merge).

    The loops' iterations (loop.parquet) go to `record_to`, a run's outputs folder, where that is not set beside
    the choices; their final matrices (demand.parquet) always go beside the choices. Each is written only when
    the run has a loop. The rounds of each model's shadow pricing (shadow_rounds.parquet) go beside the choices
    when a model has shadow prices.

    iteration is the skim version the step read (0: the skims from the catalog;
    1, 2, ...: versions a demand-supply loop wrote). A model step logged again
    replaces its earlier choices; with keep_iterations, choices made in
    earlier iterations are kept beside the final one.
    """

    world: World | None = None  # set by the project, for chosen_<attr> filters
    models: dict[str, ModelInfo] = field(default_factory=dict)
    keep_iterations: bool = False  # keep every iteration's choices, not just the final one
    part: bool = False  # what some rows of a run chose (_of_rows): the marks in `models` are those of the whole run

    def __post_init__(self) -> None:
        # (run, iteration, model) -> the frame of each of TABLES, or None (in memory, when not streaming)
        self._parts: dict[tuple[str, int, str], tuple[pl.DataFrame | None, ...]] = {}
        self._frame: pl.DataFrame | None = None
        self._reason_frame: pl.DataFrame | None = None
        self._skims: dict[tuple[str, str], dict] = {}  # (run, model) -> skims read
        self._loops: dict[tuple[str, str], list[dict]] = {}  # (run, loop) -> a row per iteration
        self._demand: dict[tuple[str, str], pl.DataFrame] = {}  # (run, name) -> a loop's final matrices
        self._shadow: dict[tuple[str, str, int], list[dict]] = {}  # (run, model, iteration) -> a row per round
        self._logged: set[str] = set()  # models recorded since a loop's iteration began
        self.folder: Path | None = None  # where choices are streamed to (None: in memory)
        self._record_to: Path | None = None  # where loop.parquet goes (None: beside the choices)
        self._still_there: Callable[[], None] = lambda: None  # raises once `folder` is another run's (runs.claim)
        self._before: list[tuple[Path, bool]] = []  # the logs of the phases before this block's (_read_before)

    def _stream_to(self, folder: str | Path, record: str | Path | None = None) -> None:
        """Write choices and reasons to folder as they are logged, from now on (and
        what is held so far), so they no longer stay in memory. record: where loop.parquet goes
        (a run's outputs folder; default beside the choices)."""
        folder = Path(folder)
        self._record_to = Path(record) if record is not None else None
        drop_choices(folder)  # a new run in an old run's folder starts clean
        self._write_all(folder)
        self.folder, self._parts = folder, {}
        self._write_meta()
        self._frame = self._reason_frame = None

    # ---------------------------------------------------------------- writes
    def _record(self, result: ChoiceResult, *, run: str, model: str | None = None) -> None:
        """Log a model's choices, under the name `model` (left out: the result's own)."""
        model, labels = model or result.model, result.labels
        have = self.models.get(model)
        # a step with no choosers gives None
        explains = result.reasons is not None or (have is not None and have.reasons)
        info = ModelInfo(
            result.chooser,
            None if labels is None else list(labels),
            result.alternatives,
            result.kind,
            explains,
            result.rounds,
        )
        if have is not None and (have.labels, have.alternatives, have.chooser) != (
            info.labels,
            info.alternatives,
            info.chooser,
        ):
            raise ValueError(f"model {model!r} is logged with different options or chooser than before")
        changed = have != info
        self._logged.add(model)
        self.models[model] = info
        n = len(result.keys)
        part = pl.DataFrame(
            {
                "run": pl.repeat(run, n, dtype=pl.String, eager=True),
                "model": pl.repeat(model, n, dtype=pl.String, eager=True),
                "chooser": pl.repeat(result.chooser, n, dtype=pl.String, eager=True),
                "key": np.asarray(result.keys, np.int64),
                "option": np.asarray(result.options, np.int64),
                "prob": np.asarray(result.prob, float),
                "logsum": np.asarray(result.logsum, float),
                "weight": np.asarray(result.weight, float),
                # a choice with no margin (nothing available, or drawn another way) is null
                "margin": (
                    pl.Series(np.asarray(result.margin, float), dtype=pl.Float64).fill_nan(None)
                    if result.margin is not None
                    else pl.repeat(None, n, dtype=pl.Float64, eager=True)
                ),
            },
            schema=SCHEMA,
        ).cast(HELD)  # type: ignore[arg-type]  # polars stub: invariant Mapping key union
        why = None
        if result.reasons is not None and result.reasons.height:
            why = (
                result.reasons.with_columns(pl.lit(run).alias("run"), pl.lit(model).alias("model"))
                .select(list(REASON_SCHEMA))
                .cast(REASON_SCHEMA)  # type: ignore[arg-type]  # polars stub: invariant Mapping key union
            )
        read = None if result.read is None else result.read.with_columns(run=pl.lit(run))
        used = self.world.skim_catalog.record() if self.world is not None else None
        iteration = int((used or {}).get("iteration") or 0)
        self._put((run, iteration, model), (part, why, read, None))
        self._skims.pop((run, model), None)
        if used is not None:
            self._skims[(run, model)] = used
        if self.folder is not None:
            self._write_meta(models=changed)
        self._frame = self._reason_frame = None

    def _put(self, at: tuple[str, int, str], frames: tuple[pl.DataFrame | None, ...]) -> None:
        """Hold or write the frame of each of TABLES. A re-run replaces the earlier record of the same run and model (and of
        earlier iterations too, unless keep_iterations)."""
        for k in [k for k in self._parts if self._replaces(k, at)]:
            del self._parts[k]
        if self.folder is None:
            self._parts[at] = frames
        else:
            self._drop_partitions(*at[1:])
            _write(self.folder, *at[1:], frames)

    def _record_windows(self, *, run: str, step: str, windows: list[pl.DataFrame]) -> None:
        """The time windows that a step wrote itself, not as a model's choices: `of` (their owner's table),
        `alternatives` (the table of hours), `key` (the owner) and `window`, its periods' states as the step left them."""
        used = self.world.skim_catalog.record() if self.world is not None else None
        wrote = pl.concat(windows).with_columns(run=pl.lit(run))
        at = (run, int((used or {}).get("iteration") or 0), step)
        self._put(at, (None, None, None, wrote if wrote.height else None))

    def _forget(self, run: str, model: str) -> None:
        """Drop a model's choices: a loop's last iteration did not run it. With
        keep_iterations they stay, beside the iterations that did."""
        if self.keep_iterations:
            return
        for k in [k for k in self._parts if (k[0], k[2]) == (run, model)]:
            del self._parts[k]
        self._skims.pop((run, model), None)
        if self.folder is not None:
            self._drop_partitions(0, model)
            self._write_meta(models=False)
        self._frame = self._reason_frame = None

    def _record_loop(self, *, run: str, loop: str, iteration: int, reported: dict, **row) -> None:
        """One iteration of a loop: a re-run starts the loop's rows afresh."""
        rows = [] if iteration == 1 else self._loops.get((run, loop), [])
        self._loops[(run, loop)] = [
            *rows,
            {"run": run, "loop": loop, "iteration": iteration, **row, **reported},
        ]
        if self.folder is not None:
            self._write_meta(models=False)

    def _record_shadow(self, *, run: str, model: str, method: str, iteration: int, rounds: list[dict]) -> None:
        """A model's shadow pricing rounds (round, zones_off, worst_gap, converged), so a modeller sees whether it
        settled or ran out of rounds. A model run again in the same loop iteration replaces its rows."""
        self._shadow[(run, model, iteration)] = [
            {"run": run, "model": model, "method": method, "iteration": iteration, **r} for r in rounds
        ]
        if self.folder is not None:
            self._write_meta(models=False)

    def _take_shadow(self, rounds: pl.DataFrame) -> None:
        """Hold rounds that were logged before (rows of `shadow_rounds`)."""
        for (run, model, iteration), rows in rounds.group_by("run", "model", "iteration", maintain_order=True):
            self._shadow[(str(run), str(model), int(iteration))] = rows.to_dicts()

    def _record_demand(self, run: str, matrices: "OdMatrices") -> None:
        """A loop's final averaged matrices: the demand its last assignment saw."""
        df = matrices.frame().with_columns(pl.lit(run).alias("run"), pl.lit(matrices.name).alias("name"))
        self._demand[(run, matrices.name)] = df.select(list(DEMAND_SCHEMA))
        if self.folder is not None:
            self._write_meta(models=False)

    def _replaces(self, have: tuple[str, int, str], new: tuple[str, int, str]) -> bool:
        same = have[0] == new[0] and have[2] == new[2]
        return same and (have[1] == new[1] or not self.keep_iterations)

    def _drop_partitions(self, iteration: int, model: str) -> None:
        assert self.folder is not None
        for kind in TABLES:
            for d in (self.folder / kind).glob(f"iteration=*/model={model}"):
                if not self.keep_iterations or d.parent.name == f"iteration={iteration}":
                    shutil.rmtree(d)
                    if not any(d.parent.iterdir()):
                        d.parent.rmdir()  # an iteration with no models left

    def _write_meta(self, models: bool = True) -> None:
        assert self.folder is not None
        self.folder.mkdir(parents=True, exist_ok=True)
        if models:
            (self.folder / "models.json").write_text(
                json.dumps({k: asdict(v) for k, v in self.models.items()}, indent=1), encoding="utf-8"
            )
        self._write_small(self.folder)

    def _write_small(self, folder: Path, record: Path | None = None) -> None:
        """The tables that stay small (one row per model or loop iteration): the skims read beside the
        choices, loop.parquet in `record` (default: record_to, else beside the choices) and demand.parquet beside the
        choices; the last two only when there is a loop."""
        self.skims.write_parquet(folder / "skims.parquet")
        self._save_record(record or self._record_to or folder)
        _write_or_remove(self.demand, folder / "demand.parquet")
        _write_or_remove(self.shadow_rounds, folder / "shadow_rounds.parquet")

    def _write_all(self, folder: Path) -> None:
        """Write what is held in memory to folder, in the streamed layout."""
        for (_, iteration, model), frames in self._parts.items():
            _write(folder, iteration, model, frames)

    # ---------------------------------------------------------------- reads
    @property
    def loops(self) -> pl.DataFrame:
        """Each loop iteration: demand change, total trips, the largest skim change and any
        numbers its steps reported (step.report), so a modeller sees whether it settled."""
        parts = [pl.DataFrame(rows).cast(pl.Schema(LOOP_SCHEMA)) for rows in self._loops.values()]
        frame = pl.concat([pl.DataFrame(schema=LOOP_SCHEMA), *parts], how="diagonal_relaxed")
        return frame

    @property
    def shadow_rounds(self) -> pl.DataFrame:
        """Each round of each model's shadow pricing: run, model, method, the loop iteration, round, zones_off (segment
        and zone pairs off their target by more than the tolerance), worst_gap and whether the round converged."""
        rows = [r for part in self._shadow.values() for r in part]
        return pl.DataFrame(rows, schema=SHADOW_SCHEMA) if rows else pl.DataFrame(schema=SHADOW_SCHEMA)

    @property
    def demand(self) -> pl.DataFrame:
        """The final averaged matrices of each loop: name, class, period,
        origin, destination, trips (cells with trips only)."""
        return pl.concat([pl.DataFrame(schema=DEMAND_SCHEMA), *self._demand.values()])

    def skims_read(self, run: str, model: str) -> dict | None:
        """What a model read as skims in a run (the record of `skims`), or None."""
        return self._skims.get((run, model))

    @property
    def skims(self) -> pl.DataFrame:
        """The skims each model read in each run: the store
        and its digest, so any result traces back to the exact skims it used."""
        rows = [{"run": r, "model": m, **v} for (r, m), v in self._skims.items()]
        return pl.DataFrame(rows, schema=SKIMS_SCHEMA)

    @property
    def frame(self) -> pl.DataFrame:
        """Every choice. A streamed log reads them all from disk on each call: prefer
        where(model=...) or view(), which read only their partitions."""
        if self.folder is not None:
            return self.choices()
        if self._frame is None:
            self._frame = self.choices()
        return self._frame

    @property
    def reasons(self) -> pl.DataFrame:
        if self.folder is not None:
            return self.reasons_for()
        if self._reason_frame is None:
            self._reason_frame = self.reasons_for()
        return self._reason_frame

    def choices(
        self, model: str | None = None, *, run: str | None = None, columns: Sequence[str] | None = None
    ) -> pl.DataFrame:
        """The choices of one model (default: all) in one run (default: every run logged), read from only its
        partitions. columns: the only ones to read; a log of millions of choices is large as a whole."""
        self._known(model)
        scan = self._scan("choices", model, run)
        frame = pl.DataFrame(schema=SCHEMA).lazy() if scan is None else scan
        return (frame if columns is None else frame.select(columns)).collect()

    def _of_rows(self, keys: Mapping[str, pl.Series], run: str, world: "World") -> "ChoiceLog":
        """What the choosers of some rows (keys: a table -> those of its rows) chose in one run, as a log held in memory. Only
        their rows are read, so that it is quick to ask for one household after another."""
        mine = {table: rows.cast(pl.Int64).implode() for table, rows in keys.items()}
        found: list[tuple[str, int, pl.LazyFrame]] = []  # (the model or step, which of TABLES, its rows)
        for model, info in self.models.items():
            if info.chooser not in mine:
                continue
            key = world.decl.entities[info.chooser].key
            for at, kind, column in ((0, "choices", "key"), (1, "reasons", "key"), (2, "read", key)):
                if (scan := self._scan(kind, model, run)) is not None:
                    found.append((model, at, scan.filter(pl.col(column).is_in(mine[info.chooser]))))
        for step in self._steps_with("windows"):
            if (scan := self._scan("windows", step, run)) is not None:
                whose = [(pl.col("of") == table) & pl.col("key").is_in(rows) for table, rows in mine.items()]
                found.append((step, 3, scan.filter(pl.any_horizontal(whose))))
        frames: dict[str, list[pl.DataFrame | None]] = {}
        for (name, at, _), rows in zip(found, pl.collect_all([scan for _, _, scan in found])):
            frames.setdefault(name, [None] * len(TABLES))[at] = rows
        log = ChoiceLog(world, dict(self.models), self.keep_iterations, part=True)
        log._parts = {(run, 0, name): tuple(tables) for name, tables in frames.items()}
        log._skims, log._shadow = self._skims, self._shadow
        return log

    def _steps_with(self, kind: str) -> list[str]:
        """The models or steps that have one of `TABLES`."""
        if self.folder is None:
            return list(dict.fromkeys(m for (_, _, m), p in self._parts.items() if p[TABLES.index(kind)] is not None))
        return list(dict.fromkeys(path.parent.name.removeprefix("model=") for path in self._stored(kind, None)))

    def _known(self, model: str | None) -> None:
        """Refuse the name of a model that has no choices here."""
        if model is not None and model not in self.models:
            have = f"it has {', '.join(self.models)}" if self.models else "it has none"
            raise SpecError(f"no model called {model!r} has choices in the log{near(model, self.models)}; {have}")

    def reasons_for(self, model: str | None = None) -> pl.DataFrame:
        """The reasons of one model (default: all), read from only its partitions."""
        self._known(model)
        scan = self._scan("reasons", model)
        return pl.DataFrame(schema=REASON_SCHEMA) if scan is None else scan.collect()

    def _read_by(self, model: str, run: str) -> pl.DataFrame | None:
        """What a model that chooses in rounds read of its choosers and a later step writes again, such as their
        numbers, with the key; None when there is no such column."""
        scan = self._scan("read", model, run)
        return None if scan is None else scan.drop("run").collect()

    def _windows_of(self, step: str, run: str) -> pl.DataFrame | None:
        """The time windows that a step which is no model wrote (`_record_windows`), as it left them; None when it
        wrote none."""
        scan = self._scan("windows", step, run)
        return None if scan is None else scan.collect().unique(["of", "alternatives", "key"], keep="last")

    def count(self) -> int:
        """How many choice rows the log holds, without reading them."""
        if not self._before:
            return self._own_rows()
        scan = self._scan("choices", None)
        return 0 if scan is None else int(scan.select(pl.len()).collect().item())

    def _own_rows(self, choosers: Collection[str] | None = None) -> int:
        """`count`, without the choices of the phases before this block's. choosers: the tables whose choices to count
        (None: every one)."""
        counted = {m for m, info in self.models.items() if choosers is None or info.chooser in choosers}
        if self.folder is None:
            return sum(p.height for (_, _, m), (p, *_) in self._parts.items() if m in counted and p is not None)
        files = [f for m in sorted(counted) for f in self._stored("choices", m)]
        return int(pl.scan_parquet(files).select(pl.len()).collect().item()) if files else 0

    def _read_before(self, logs: Iterable[tuple[Path, bool]]) -> None:
        """Read, with the choices of this log, those that this process's households made in the phases before its own. A
        run in blocks saves the choices of each phase apart: its log begins empty, and these are never written to it.
        logs: the folders of the logs that hold them, the oldest first, each with whether it holds others' too."""
        self._before = list(logs)

    def _made_before(self, kind: str, model: str, held: bool) -> Iterator[pl.LazyFrame]:
        """A model's rows of one of `TABLES` in those logs. held: only of the choosers that the world has."""
        chooser = self.models[model].chooser
        divided = self.world is not None and chooser in partitioned_entities(self.world.decl)
        for folder, others in self._before:
            if files := _files(folder, kind, model):
                scan = _wide(pl.scan_parquet(files), kind)
                if divided and others and held:
                    assert self.world is not None
                    keys = self.world._rows[chooser][self.world.decl.entities[chooser].key]
                    scan = scan.filter(pl.col("key").is_in(keys.implode()))
                yield scan
                if not divided:  # the choices of zones are the same in every process
                    return

    def _scan(self, kind: str, model: str | None, run: str | None = None, held: bool = True) -> pl.LazyFrame | None:
        """The rows of one of `TABLES` of one model in one run (None: all), as a scan of its partitions that reads
        nothing until collected; None when there are none. held: False for a block that looks its rows up by key, which
        then also gets rows of other blocks' choosers (`_read_before`)."""
        if self.folder is None:
            at = TABLES.index(kind)
            parts = [p[at] for (r, _, m), p in self._parts.items() if model in (None, m) and run in (None, r)]
            frames = [df for df in parts if df is not None and df.height]
            return _wide(pl.concat(frames).lazy(), kind) if frames else None
        files = self._stored(kind, model)
        scans = [_wide(pl.scan_parquet(files), kind)] if files else []
        if self._before and kind in ("choices", "reasons"):
            named = list(self.models) if model is None else [model] if model in self.models else []
            scans = [*(scan for m in named for scan in self._made_before(kind, m, held)), *scans]
        if not scans:
            return None
        scan = scans[0] if len(scans) == 1 else pl.concat(scans)
        return scan if run is None else scan.filter(pl.col("run") == run)

    def _stored(self, kind: str, model: str | None) -> list[Path]:
        """The files in `folder` of one of `TABLES` of one model (None: all)."""
        assert self.folder is not None
        self._still_there()
        return _files(self.folder, kind, model)

    def labelled(self, df: pl.DataFrame) -> pl.DataFrame:
        """Add `label`: the alternative's name, or its entity key as text."""
        parts = []
        for model, sub in df.partition_by("model", as_dict=True, maintain_order=True).items():
            info = self.models[model[0]]
            if info.labels is not None:
                sub = sub.with_columns(pl.Series("label", info.labels, pl.String).gather(sub["option"]))
            else:
                sub = sub.with_columns(pl.col("option").cast(pl.String).alias("label"))
            parts.append(sub)
        return pl.concat(parts) if parts else df.with_columns(label=pl.lit(None, pl.String))

    def _options_of(self, model: str, name: str, value) -> list[int]:
        """The options of a model that a filter leaves, as the log stores them: option="bus" the one of that name,
        chosen_<attribute>=value the rows of its alternatives' table with that value."""
        info, world = self.models[model], self.world
        if name == "option" and info.labels is not None:
            return [i for i, label in enumerate(info.labels) if str(label) == str(value)]
        if name == "option" and not _WHOLE.fullmatch(str(value)):
            return []
        if name == "option" and (world is None or info.alternatives is None):
            return [int(value)]  # a number of its own, such as the hour a trip leaves
        if world is None:
            raise SpecError("chosen_<attribute> filters need the world; open the project instead of the log alone")
        if info.alternatives is None:
            raise SpecError(f"{model}: options are named alternatives, so {name} does not apply")
        table, key = world.snapshot().table(info.alternatives), world.decl.entities[info.alternatives].key
        attribute, wanted = (key, int(value)) if name == "option" else (name.removeprefix("chosen_"), value)
        if attribute not in table.columns:
            raise SpecError(f"{info.alternatives} has no attribute {attribute!r}")
        return table.filter(pl.col(attribute) == wanted)[key].to_list()

    def _names(self, model: str) -> Names:
        """What to call a model's choosers and options."""
        info = self.models[model]
        entities = self.world.decl.entities if self.world is not None else {}
        key = entities[info.chooser].key if info.chooser in entities else "key"
        return Names(
            info.chooser, key, info.labels, entities[info.alternatives].key if info.alternatives in entities else None
        )

    def view(self, model: str, run: str | None = None, name: str | None = None) -> pl.DataFrame:
        """A model's choices as a column: key, <name>, prob (and weight for fractional runs).

        Alternatives named by whole numbers (alternatives: [0, 1, 2, 3, 4]) give
        a whole-number column, so later specs can count and compare with it.
        Micro runs give one row per chooser. Fractional runs give one row per
        chooser and option, the weight being the chooser's weight x probability.
        """
        self._known(model)
        info = self.models[model]
        df = self.choices(model, run=run, columns=["run", "model", "key", "option", "prob", "weight"])
        runs = df["run"].unique()
        if len(runs) > 1:
            raise SpecError(f"model {model!r} has choices from several runs {runs.to_list()}; pass run=")
        df = self.labelled(df)
        name = name or model
        value = pl.col("label") if info.labels is not None else pl.col("option")
        if info.labels is not None and _whole(info.labels):
            value = value.cast(pl.Int64)  # alternatives: [0, 1, 2] make a number column
        cols = ["key", value.alias(name), "prob"] + (["weight"] if info.kind == "fractional" else [])
        return df.select(cols)

    def where(self, **filters) -> "LogQuery":
        """Choices filtered by log columns or chosen attributes; model= reads
        only its partitions of a streamed log."""
        return LogQuery(self, self.choices(filters.get("model")), {}).where(**filters)

    # ---------------------------------------------------------------- storage
    def _save(self, folder: str | Path, link: bool = False, record: str | Path | None = None) -> None:
        """Write the log to folder in the streamed layout. A log streamed to that folder
        already is there and only gets its small tables (models, skims, loops, demand) written.
        link: the partitions of a streamed log are hard links to its files, not copies (a
        checkpoint; the files are never rewritten once a step has logged them).
        record: where loop.parquet goes (a run's outputs folder); left out, beside the choices."""
        folder = Path(folder)
        record = Path(record) if record is not None else None
        if self.folder is not None and folder.resolve() == self.folder.resolve():
            self._record_to = record or self._record_to
            self._write_meta()
            return
        drop_choices(folder)
        folder.mkdir(parents=True, exist_ok=True)
        if self.folder is not None:
            for kind in TABLES:
                if (self.folder / kind).exists():
                    if link:
                        shutil.copytree(self.folder / kind, folder / kind, copy_function=link_file)
                    else:
                        shutil.copytree(self.folder / kind, folder / kind)
        else:
            self._write_all(folder)
        (folder / "models.json").write_text(
            json.dumps({k: asdict(v) for k, v in self.models.items()}, indent=1), encoding="utf-8"
        )
        self._write_small(folder, record)

    def _save_record(self, record: Path) -> None:
        """Only the loops' iterations, loop.parquet in the folder `record`: what a run that keeps its results only has
        of its log."""
        _write_or_remove(self.loops, record / "loop.parquet")

    @classmethod
    def _begin_stream(
        cls, saved: Sequence[str | Path], folder: str | Path, record: str | Path | None = None
    ) -> "ChoiceLog":
        """The log of a block that carries on from saved runs, each with a share of its households: the models and skims
        the saved logs record, none of their choices (they stay there), and what the block logs streamed to `folder`."""
        log, *others = [cls.load(one, record) for one in saved]
        for other in others:
            for model, info in other.models.items():
                have = log.models.setdefault(model, info)
                have.reasons |= info.reasons  # a part with none of its choosers says False
            log._skims = {**other._skims, **log._skims}
        log.folder = None
        log._stream_to(folder)
        return log

    @classmethod
    def _carry_on(cls, whole: Path, folder: Path, record: Path, outputs: Path) -> "ChoiceLog":
        """The log of a run that carries on from a saved one: a copy at `folder`, so that it does not write into the
        saved run's. record: where the saved run's loop.parquet is; outputs: where this run's goes."""
        if folder.exists():
            shutil.rmtree(folder)
        cls.load(whole, record)._save(folder, record=outputs)
        return cls.load(folder, outputs)

    @staticmethod
    def _merge(saves: list[Path], folder: Path, record: Path, partitioned: frozenset[str], keep: bool = False) -> None:
        """Make the logs that the parts of a run in blocks streamed to `saves` one log in `folder`, with its
        loop.parquet in `record`. A model's choices, and its reasons, are one file after another in one, part.parquet,
        and the parts' own files are gone, unless they are to be read again (keep). partitioned: the tables whose rows the parts share out. The choices of any
        other (zones) are the same in every part, so the first part's are the run's. The loops, their matrices and the
        shadow pricing rounds are the same in every part, and so are the skims that a model read."""
        drop_choices(folder)
        folder.mkdir(parents=True, exist_ok=True)
        models: dict = {}
        marks: dict[str, list[int]] = {}  # model -> who was in which round, of each part it chose in
        parts: dict[Path, list[Path]] = {}  # a file of the whole log -> the parts' files of it
        for save in dict.fromkeys(saves):  # listed twice when no step of a loop is left to its blocks
            for model, info in json.loads((save / "models.json").read_bytes()).items():
                have = models.setdefault(model, info)
                have["reasons"] |= info["reasons"]  # a part with none of its choosers says False
                files = [path for kind in TABLES[:-1] for path in _files(save, kind, model)]
                if (
                    files and info["rounds"] is not None
                ):  # it chose here: a part lists the models of those before it too
                    marks.setdefault(model, []).append(info["rounds"])
                for path in files:
                    held = parts.setdefault(path.relative_to(save), [])
                    if not held or info["chooser"] in partitioned:
                        held.append(path)
            for path in _files(save, "windows", None):  # of steps, which models.json does not list
                parts.setdefault(path.relative_to(save), []).append(path)
        for file, paths in parts.items():
            if len(paths) == 1:
                (folder / file).parent.mkdir(parents=True, exist_ok=True)
                (link_file if keep else shutil.move)(paths[0], folder / file)
                continue
            stack_files(paths, folder / file)
            for path in () if keep else paths:  # one model at a time, so that the disk never holds the log twice
                delete(path)
        for model, each in marks.items():
            models[model]["rounds"] = add_marks(each) if models[model]["chooser"] in partitioned else each[0]
        (folder / "models.json").write_text(json.dumps(models, indent=1), encoding="utf-8")
        # the last part lists the shadow pricing rounds of those before it too
        for name, where, at in (("loop", record, 0), ("demand", folder, 0), ("shadow_rounds", folder, -1)):
            if (saves[at] / f"{name}.parquet").exists():
                where.mkdir(parents=True, exist_ok=True)
                shutil.copy2(saves[at] / f"{name}.parquet", where)
        skims = pl.concat([pl.read_parquet(save / "skims.parquet") for save in saves])
        skims.unique(subset=["run", "model"], keep="first", maintain_order=True).write_parquet(folder / "skims.parquet")

    @staticmethod
    def _files_of(logs: list[Path], partitioned: frozenset[str]) -> dict[str, tuple[bool, list[Path]]]:
        """model -> (whether its run is fractional, the files of its choices) of the logs that the parts of a run in
        blocks streamed to `logs`, as `_merge` puts them together: of a table that the parts do not share out, the
        first part's alone."""
        out: dict[str, tuple[bool, list[Path]]] = {}
        for log in dict.fromkeys(logs):
            for model, info in json.loads((log / "models.json").read_bytes()).items():
                if files := _files(log, "choices", model):
                    held = out.setdefault(model, (info["kind"] == "fractional", []))[1]
                    if not held or info["chooser"] in partitioned:
                        held += files
        return out

    @classmethod
    def load(cls, folder: str | Path, record: str | Path | None = None) -> "ChoiceLog":
        """A saved log. It reads from folder as it is queried, so only the partitions a
        query needs are read. record: where loop.parquet is (default: folder); demand.parquet is beside the choices."""
        folder = Path(folder)
        record = Path(record) if record is not None else folder
        log = cls(models={k: ModelInfo(**v) for k, v in json.loads((folder / "models.json").read_bytes()).items()})
        log.folder = folder
        log._record_to = None if record == folder else record
        for row in pl.read_parquet(folder / "skims.parquet").iter_rows(named=True):
            log._skims[(row.pop("run"), row.pop("model"))] = row
        if (record / "loop.parquet").exists():  # a run with no loop has neither file
            for (run, loop), rows in pl.read_parquet(record / "loop.parquet").group_by(
                "run", "loop", maintain_order=True
            ):
                log._loops[(str(run), str(loop))] = rows.to_dicts()
        if (folder / "shadow_rounds.parquet").exists():  # a run with no shadow prices has none
            log._take_shadow(pl.read_parquet(folder / "shadow_rounds.parquet"))
        if (folder / "demand.parquet").exists():
            for (run, name), rows in pl.read_parquet(folder / "demand.parquet").group_by(
                "run", "name", maintain_order=True
            ):
                log._demand[(str(run), str(name))] = rows
        return log


TABLES = ("choices", "reasons", "read", "windows")


def drop_choices(folder: Path) -> None:
    """Take what was logged of the choices out of a log's folder, and leave its small tables."""
    for kind in TABLES:
        if (folder / kind).exists():
            shutil.rmtree(folder / kind)
    (folder / "models.json").unlink(missing_ok=True)


def _write_or_remove(frame: pl.DataFrame, path: Path) -> None:
    """Write a small table. One with no rows has no file, and that of an earlier run, which this one replaces, goes."""
    if frame.height:
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(path)
    else:
        path.unlink(missing_ok=True)


def _whole(labels) -> bool:
    """Whether every alternative is named by a whole number."""
    return all(_WHOLE.fullmatch(lab) for lab in labels)


def choice_column(keys, options, labels, name: str) -> pl.DataFrame:
    """Choices just made as a column: key and <name>, the values `ChoiceLog.view` gives (the alternative's
    label, a whole number when every label is one, the option itself when the model has no labels), made
    from the result in memory without reading the log back."""
    options = np.asarray(options, np.int64)
    if labels is None:
        value = pl.Series(name, options, pl.Int64)
    else:
        names = [str(lab) for lab in labels]
        value = pl.Series(name, names, pl.String).gather(options)
        if _whole(names):
            value = value.cast(pl.Int64)  # alternatives: [0, 1, 2] make a number column
    return pl.DataFrame({"key": np.asarray(keys, np.int64), name: value})


def _write(folder: Path, iteration: int, model: str, frames: Sequence[pl.DataFrame | None]) -> None:
    """A model's frame of each of TABLES, or None, to its file."""
    for kind, df in zip(TABLES, frames, strict=True):
        if df is None:
            continue
        d = folder / kind / f"iteration={iteration}" / f"model={model}"
        d.mkdir(parents=True, exist_ok=True)
        df.write_parquet(d / "part.tmp")  # then renamed: a checkpoint's hard link to the old file keeps its content
        (d / "part.tmp").replace(d / "part.parquet")


def _wide(rows: pl.LazyFrame, kind: str) -> pl.LazyFrame:
    """The choices as SCHEMA has them, or the reasons as they are."""
    return rows.with_columns(pl.col(*NARROW).cast(pl.Float64)) if kind == "choices" else rows


def _files(folder: Path, kind: str, model: str | None) -> list[Path]:
    m = "*" if model is None else model
    found = (folder / kind).glob(f"iteration=*/model={m}/*.parquet")
    return sorted(found, key=lambda path: (int(path.parts[-3].partition("=")[2]), path))  # iteration 2 before 10


def _short(term: str, width: int = 60) -> str:
    """The start of a long expression, such as a zone size; coefficient names stay whole."""
    return f"{term[: width - 3]}..." if "(" in term and len(term) > width else term


EACH = 10  # explain lists each choice when it covers this many or fewer


@dataclass(frozen=True)
class Names:
    """What a model's choosers and options are called."""

    choosers: str  # tours
    key: str  # tour_id
    labels: list[str] | None  # the options' names, by position
    alternatives: str | None  # the key of the table the options are rows of: zone_id
    about: dict[str, str] = field(default_factory=dict)  # what to add to an option's name: start 8, end 17

    def chooser(self, key: int) -> str:
        return f"{self._one()} {key}"

    def many(self, n: float) -> str:
        """1 tour, 12 tours."""
        said = count(n)
        return f"{said} {self._one() if said == '1' else self.choosers}"

    def _one(self) -> str:
        """One of the choosers: a household, also where the key is hh_id."""
        plural = self.choosers.endswith("s") and not self.choosers.endswith(("ies", "ss"))
        return self.choosers[:-1] if plural and self.key != "key" else _noun(self.key)

    def option(self, option: int) -> str:
        if self.labels is not None:
            more = self.about.get(self.labels[option])
            return f"{self.labels[option]} ({more})" if more else self.labels[option]
        return f"{_noun(self.alternatives)} {option}" if self.alternatives else str(option)

    def raw(self, option: int) -> str:
        """An option as option= takes it."""
        return str(option) if self.labels is None else self.labels[option]

    def filter(self, name: str, value) -> str:
        """An option= or chosen_<attribute>= filter, as the options it leaves."""
        if name != "option" and name != f"chosen_{self.alternatives}":
            return f"{name.removeprefix('chosen_')} {value}"
        return str(value) if self.labels is not None else self.option(value)


def _noun(key: str) -> str:
    return key.removesuffix("_id").replace("_", " ")


@dataclass
class Explanation:
    marked: str  # the words, marked for colour (core.reporting.colour)
    terms: pl.DataFrame  # term, mean contribution toward the chosen options
    count: float

    @property
    def text(self) -> str:
        return bare(self.marked)

    def __str__(self) -> str:
        return self.text

    __repr__ = __str__


class LogQuery:
    """A filtered piece of the log. Filters on log columns (model, run,
    key, option), on the option's label (option="bus"), or on an attribute of
    the chosen alternative entity (chosen_zone=412)."""

    def __init__(self, log: ChoiceLog, frame: pl.DataFrame, filters: dict):
        self.log, self.frame, self.filters = log, frame, filters

    def where(self, **filters) -> "LogQuery":
        df = self.frame
        for k, v in filters.items():
            if k in ("model", "run", "chooser", "key"):
                df = df.filter(pl.col(k) == v)
            elif k == "option" or k.startswith("chosen_"):
                if k == "option":
                    self._known_option(df, v)
                parts = df.partition_by("model", as_dict=True, maintain_order=True).items()
                took = [sub.filter(pl.col("option").is_in(self.log._options_of(m, k, v))) for (m,), sub in parts]
                df = pl.concat(took) if took else df
            elif self.log.world is not None and (target := link_target(self.log.world.decl, k)) is not None:
                df = self._linked_to(df, target, v)
            else:
                if k == "chosen":
                    raise SpecError(f"unknown filter {k!r}; for the choosers that chose {v}, use option={v}")
                raise SpecError(
                    f"unknown filter {k!r}; use model, run, key, option, chosen_<attribute>, "
                    "or an entity the choosers link to, such as household"
                )
        return LogQuery(self.log, df, {**self.filters, **filters})

    def _known_option(self, df: pl.DataFrame, option) -> None:
        """Refuse a name that is no alternative of these models: a misspelt one would count zero choices."""
        named = [self.log.models[m].labels for m in df["model"].unique()]
        have = [str(label) for labels in named for label in labels or ()]
        if named and None not in named and str(option) not in have:
            raise SpecError(f"no alternative is called {option!r}{near(option, have)}")

    def _linked_to(self, df: pl.DataFrame, target: str, value) -> pl.DataFrame:
        """Choices whose chooser is, or links to, these target ids (household=165: the
        household, its persons, their tours), through the links."""
        world = self.log.world
        assert world is not None
        ids = value if isinstance(value, list) else [value]
        keep = []
        for (model,), sub in df.partition_by(["model"], as_dict=True, maintain_order=True).items():
            chooser = self.log.models[model].chooser
            keys = linked_keys(world, chooser, target, ids)
            if keys is None:
                raise SpecError(f"{model}: its choosers ({chooser}) do not link to {target}")
            keep.append(sub.filter(pl.col("key").is_in(pl.Series(keys, dtype=pl.Int64).implode())))
        return pl.concat(keep) if keep else df.head(0)

    # ---------------------------------------------------------------- summaries
    def count(self) -> float:
        """Weighted number of choices (in a fractional run, expected choices)."""
        return float(self.frame["weight"].sum())

    def shares(self) -> pl.DataFrame:
        df = self.log.labelled(self.frame)
        return (
            df.group_by("model", "label")
            .agg(pl.col("weight").sum())
            .with_columns((pl.col("weight") / pl.col("weight").sum().over("model")).alias("share"))
            .sort("model", "weight", "label", descending=[False, True, False])
        )

    def explain(self, top: int = 3) -> Explanation:
        """What was chosen, and the reasons the run kept for it (`save: reasons:`): each term's mean pull toward the
        option taken, its value there less its expected value over all options. Project.explain says more: it computes
        the utilities again, so it needs no reasons kept and names each choice's rivals."""
        told = self.told(top)
        if told.terms.height or not told.count:
            return told
        note = (
            f"no reasons were kept for these choices; Project.explain works them out, or run with {self.how_to_keep()}"
        )
        if not any(self.log.models[m].reasons for m in self.frame["model"].unique()):
            note = "this kind of model keeps no reasons"
        return Explanation(f"{told.marked}\n\n{mark('strong', 'Note:')} {note}.", told.terms, told.count)

    def how_to_keep(self) -> str:
        """The run option that keeps reasons for these choices: their households when the choosers are households, else
        all of them."""
        keys = self.frame["key"].unique().sort().to_list()
        if self.frame["chooser"].unique().to_list() == ["households"] and len(keys) <= 5:
            return f'--option save.reasons="{{households: {keys}}}"'
        return "--option save.reasons=all"

    def told(self, top: int = 3, reasons: pl.DataFrame | None = None) -> Explanation:
        """`explain`, without a word on reasons that are not there. reasons: in place of those the run kept."""
        df, n = self.frame, self.count()
        terms, explained = self._terms(reasons)
        text = self._head(df, n)
        if terms.height:
            pulls = [(t, v) for t, v in terms.iter_rows() if v]
            rows = [
                (mark(style, head), mark(style, ", ".join([_short(t) for t, v in pulls if v * sign > 0][:top])))
                for style, head, sign in (("more", "For it", 1), ("less", "Against it", -1))
            ]
            rows = [row for row in rows if row[1]]
            text += f"\n\nCompared with the average option:\n{rows_of(rows)}" if rows else ""
            if explained < df.height:  # save: reasons: kept a sample or households
                text += f"\n\n{mark('strong', 'Note:')} from the {explained:,} of {df.height:,} choices whose reasons {'were kept' if reasons is None else 'are worked out'}."
        return Explanation(text, terms, n)

    def _terms(self, reasons: pl.DataFrame | None) -> tuple[pl.DataFrame, int]:
        """(term, mean: its mean pull toward the option taken, the largest first; how many choices have reasons)."""
        df = self.frame
        held = [self.log.reasons_for(m) for m in df["model"].unique()] if reasons is None else [reasons]
        on = ["run", "model", "key", "option"]
        # a choice made in several iterations (keep_iterations) has one row here, of their total weight
        choices = df.group_by(on).agg(pl.col("weight").mean(), over=pl.col("weight").sum(), rows=pl.len())
        reasons = (pl.concat(held) if held else pl.DataFrame(schema=REASON_SCHEMA)).join(choices, on=on, how="inner")
        explained = choices.join(reasons.select(on).unique(), on=on, how="semi")
        # a choice that a term adds nothing to has no row for it, and counts as zero in the
        # mean over the choices of the models that have the term
        over = (
            reasons.select("term", "model")
            .unique()
            .join(explained.group_by("model").agg(pl.col("over").sum()), on="model")
            .group_by("term")
            .agg(pl.col("over").sum())
        )
        terms = (
            reasons.group_by("term")
            .agg((pl.col("value") * pl.col("weight")).sum().alias("total"))
            .join(over, on="term")
            .select("term", mean=pl.col("total") / pl.col("over"))
            .sort(pl.col("mean").abs(), "term", descending=[True, False])
        )
        return terms, int(explained["rows"].sum())

    def _head(self, df: pl.DataFrame, n: float) -> str:
        """How many chose what, with a line for each of a few choices, or for each of the options most taken."""
        models = df["model"].unique(maintain_order=True).to_list()
        if not models and self.filters.get("model") in self.log.models:  # no rows, so name the model asked about
            models = [self.filters["model"]]
        names = self.log._names(models[0]) if len(models) == 1 else Names("choosers", "key", None, None)
        what = self._describe()
        head = f"{names.many(n)} took {mark('taken', what)}." if what else f"{names.many(n)} chose."
        if 0 < df.height <= EACH:
            lines = [
                f"{f'{model}: ' if len(models) > 1 else ''}{self.log._names(model).chooser(key)} took "
                f"{mark('taken', self.log._names(model).option(option))} ({percent(prob)})"
                for model, key, option, prob in df.sort("model", "key")
                .select("model", "key", "option", "prob")
                .iter_rows()
            ]
            return f"{lines[0][0].upper()}{lines[0][1:]}." if len(lines) == 1 else "\n  ".join([head, *lines])
        if what or len(models) != 1 or not df.height:
            return head
        shares = self.shares()
        by = df.group_by("option").agg(pl.col("weight").sum()).sort("weight", "option", descending=[True, False])
        rows = [[f"  {names.option(o)}", count(w), percent(w / n)] for o, w in by.head(EACH).iter_rows()]
        more = f"\n\n{shares.height - EACH:,} more options were taken less often." if shares.height > EACH else ""
        return f"{head}\n\n{table([['', 'took it', 'share']], rows)}{more}"

    def _describe(self) -> str:
        """What the filters on the choice made leave, in words."""
        models = self.frame["model"].unique()
        names = self.log._names(models[0]) if len(models) == 1 else Names("choosers", "key", [], None)
        return " and ".join(
            names.filter(k, v) for k, v in self.filters.items() if k == "option" or k.startswith("chosen_")
        )
