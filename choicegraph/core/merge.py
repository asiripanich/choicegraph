"""The parts of a run split across workers, put together as the run of one process saves it.

Each worker saves its own run (`Project.save`, without summaries and tables): the world and
state of its households, and a choice log streamed beside them. The parts then become one
saved run in the folder `choicegraph run --out` names, by what each holds:

    tables of households (households, persons, tours, trips, ...)   stacked, worker after worker
    tables every worker holds whole (zones, alternatives, measures)  worker 0's
    choice log: a model's choices and reasons     one file per worker in the model's folder
    time windows, last choices of chains, columns python steps attached   stacked like tables
    shadow prices, skim versions, loops           worker 0's (every worker has the same)
    skipped households                            stacked

Rows keep no order across workers (households are dealt out by a keyed draw), so a reader sorts by
key where it needs an order. A choice file keeps its worker in its name: log/choices/iteration=0/model=M/part-2.parquet.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl

from .decl import WEIGHT, Declarations
from . import state as state_files
from .layout import Layout
from .log import TABLES
from .store import _stack

SMALL = ("skims.parquet", "loop.parquet", "demand.parquet")


def merge(parts: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str]) -> dict:
    """Write the saved run that `parts` (the folders the workers saved to, in worker order) make, into
    out, and return the first part's run.json, which the caller completes and writes."""
    out.mkdir(parents=True, exist_ok=True)
    where = Layout(out)
    _world([Layout(p, flat=True).world for p in parts], where.world, decl, partitioned)
    _log([Layout(p, flat=True) for p in parts], where)
    meta = json.loads((parts[0] / "run.json").read_text())
    meta["state"] = _state(parts, out, meta["state"], partitioned)
    meta["state"]["skim_versions"] = state_files.rebase(meta["state"]["skim_versions"], parts[0], out)
    _shadow(Layout(parts[0], flat=True), where)
    return meta


# --------------------------------------------------------------------------- world
def stack_frames(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Frames of one table, one after another: the weight column in all of them or none, and one type
    for each column (an Enum with the labels of every part; the wider of two integer types)."""
    if len(frames) == 1:
        return frames[0]
    if any(WEIGHT in f.columns for f in frames):
        frames = [f if WEIGHT in f.columns else f.with_columns(pl.lit(1.0).alias(WEIGHT)) for f in frames]
    for c in frames[0].columns:
        columns = [f[c] for f in frames if c in f.columns]
        if len({col.dtype for col in columns}) > 1 and any(isinstance(col.dtype, pl.Enum) for col in columns):
            labels = _all_labels(columns)
            if labels is not None:
                frames = [f.with_columns(f[c].cast(pl.Enum(labels))) if c in f.columns else f for f in frames]
    return _stack(frames)


def _all_labels(columns: list[pl.Series]) -> list[str] | None:
    """The labels of Enum columns together, in order of appearance; None unless every column is an Enum or text."""
    labels: list[str] = []
    for col in columns:
        if isinstance(col.dtype, pl.Enum):
            names = col.dtype.categories.to_list()
        elif col.dtype == pl.String:
            names = [x for x in col.unique(maintain_order=True).to_list() if x is not None]
        else:
            return None
        labels += [x for x in names if x not in labels]
    return labels


def _world(parts: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str]) -> None:
    for kind in ("entity", "link", "measure"):
        (out / kind).mkdir(parents=True, exist_ok=True)
        for path in sorted((parts[0] / kind).glob("*.parquet")):
            name = path.stem
            if kind == "entity":
                split = name in partitioned
            elif kind == "link":
                split = name in decl.links and decl.links[name].source in partitioned
            else:
                split = False
            if split:
                stack_frames([pl.read_parquet(p / kind / path.name) for p in parts]).write_parquet(
                    out / kind / path.name
                )
            else:
                shutil.copy2(path, out / kind / path.name)
    keys: dict[str, int] = {}
    for p in parts:
        for name, k in json.loads((p / "keys.json").read_text()).items():
            keys[name] = max(keys.get(name, 0), int(k))
    (out / "keys.json").write_text(json.dumps(keys))


# --------------------------------------------------------------------------- the choice log
def _log(parts: list[Layout], where: Layout) -> None:
    out = where.log
    for kind in TABLES:
        if (out / kind).exists():
            shutil.rmtree(out / kind)
        for rank, part in enumerate(p.log for p in parts):
            for path in sorted((part / kind).glob("iteration=*/model=*/*.parquet")):
                target = out / kind / path.parent.parent.name / path.parent.name / f"part-{rank}.parquet"
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
    models: dict = {}
    for p in parts:
        for name, info in json.loads((p.log / "models.json").read_text()).items():
            models.setdefault(name, info)
    out.mkdir(parents=True, exist_ok=True)
    (out / "models.json").write_text(json.dumps(models, indent=1))
    where.record.mkdir(parents=True, exist_ok=True)
    for name in SMALL:  # the same in every worker: the skims read, the loops' passes, the matrices
        shutil.copy2(parts[0].log / name, (out if name == "skims.parquet" else where.record) / name)


# --------------------------------------------------------------------------- state
_TIMETABLE_ARRAYS = ("owners", "alt_ids", "starts", "ends", "periods", "windows")


def _state(parts: list[Path], out: Path, saved: dict, partitioned: frozenset[str]) -> dict:
    state = out / "state"
    for old in ("extra", "chains"):  # an earlier save of this folder; state/world and state/log are the new run's
        shutil.rmtree(state / old, ignore_errors=True)
    (state / "timetables.npz").unlink(missing_ok=True)
    for entity in saved["extra"]:
        (state / "extra").mkdir(parents=True, exist_ok=True)
        frames = [pl.read_parquet(p / "state" / "extra" / f"{entity}.parquet") for p in parts]
        merged = stack_frames(frames) if entity in partitioned else frames[0]
        merged.write_parquet(state / "extra" / f"{entity}.parquet")
    if saved["timetables"]:
        state.mkdir(parents=True, exist_ok=True)
        loaded = []
        for p in parts:
            with np.load(p / "state" / "timetables.npz") as z:
                loaded.append({k: z[k] for k in z.files})
        arrays: list[np.ndarray] = []
        n = len(_TIMETABLE_ARRAYS)
        for t, key in enumerate(saved["timetables"]):
            own = [f"arr_{t * n + k}" for k in range(n)]
            if key[0] in partitioned:
                owners = np.concatenate([z[own[0]] for z in loaded])
                windows = np.concatenate([z[own[5]] for z in loaded])
                arrays += [owners, *(loaded[0][own[k]] for k in range(1, 5)), windows]
            else:
                arrays += [loaded[0][name] for name in own]
        np.savez(state / "timetables.npz", *arrays)
    for c, key in enumerate(saved["chains"]):
        (state / "chains").mkdir(parents=True, exist_ok=True)
        frames = [pl.read_parquet(p / "state" / "chains" / f"{c}.parquet") for p in parts]
        merged = stack_frames(frames) if key[0] in partitioned else frames[0]
        merged.write_parquet(state / "chains" / f"{c}.parquet")
    return saved


def _shadow(first: Layout, where: Layout) -> None:
    if first.shadow.exists():
        if where.shadow.exists():
            shutil.rmtree(where.shadow)
        shutil.copytree(first.shadow, where.shadow)


def merge_skipped(parts: list[Path], out: Path) -> None:
    """skipped_households.parquet: the households every worker skipped."""
    frames = [
        pl.read_parquet(p / "skipped_households.parquet") for p in parts if (p / "skipped_households.parquet").exists()
    ]
    if frames:
        Layout(out).results.mkdir(parents=True, exist_ok=True)
        pl.concat(frames).write_parquet(Layout(out).results / "skipped_households.parquet")


def merge_steps(parts: list[Path], out: Path) -> None:
    """steps.csv: a row for each step, as the slowest worker took it: the time is the longest, the rows
    and the memory add up (a worker's memory is its own, plus the shared skims it maps)."""
    frames = [pl.read_csv(p / "steps.csv", try_parse_dates=True) for p in parts if (p / "steps.csv").exists()]
    if not frames:
        return
    base = frames[0]
    if any(f.height != base.height for f in frames):
        base.write_csv(out / "steps.csv")  # the workers ran different steps: say worker 0's
        return

    def column(name: str) -> pl.DataFrame:
        return pl.DataFrame({str(i): f[name] for i, f in enumerate(frames)})

    def added(name: str) -> pl.Series:
        table = column(name)
        total = table.select(pl.sum_horizontal(pl.all()))[:, 0]
        none = table.select(pl.all_horizontal(pl.all().is_null()))[:, 0]  # a step with no value in any worker
        return total.zip_with(~none, pl.Series([None] * len(total), dtype=total.dtype))

    merged = base.with_columns(
        column("seconds").select(pl.max_horizontal(pl.all()))[:, 0].alias("seconds"),
        added("rows").alias("rows"),
        added("memory_gb").alias("memory_gb"),
        added("memory_with_files_gb").alias("memory_with_files_gb"),
        added("peak_gb").alias("peak_gb"),
    )
    merged.write_csv(out / "steps.csv")
