"""The blocks' saves of a run in blocks, put together as the run of one process saves it.

Each block saves its own run (`Project.save`, without summaries and tables): the world and
state of its households, and a choice log streamed beside them. The saves then become one
saved run in the folder `choicegraph run --out` names, by what each holds:

    tables of households (households, persons, tours, trips, ...)   stacked, block after block
    tables every block holds whole (zones, alternatives, measures)  block 0's
    choice log: a model's choices and reasons     one file per block in the model's folder
    time windows, last choices of chains, columns python steps attached   stacked like tables
    shadow prices, skim versions, loops           block 0's (every block has the same)
    skipped households                            stacked

Rows keep no order across blocks (households are dealt out by a keyed draw), so a reader sorts by
key where it needs an order. A choice file keeps its block in its name: log/choices/iteration=0/model=M/block-2.parquet.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl

from ..errors import DataError
from .decl import WEIGHT, Declarations
from . import runs
from . import state as state_files
from .layout import Layout
from .log import TABLES
from .store import _stack

SMALL = ("skims.parquet", "loop.parquet", "demand.parquet", "shadow_rounds.parquet")


def merge(
    saves: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str], before: list[Path] | None = None
) -> dict:
    """Write the saved run that `saves` (the folders the blocks saved to, in block order) make, into
    out, and return the first save's run.json, which the caller completes and writes.
    before: folders of choices made before the blocks began (the log of the shared phase of a run in blocks, core.blocks),
    which the blocks do not repeat: their choices go in the merged log with the blocks'."""
    out.mkdir(parents=True, exist_ok=True)
    where = Layout(out)
    _world([Layout(p, flat=True).world for p in saves], where.world, decl, partitioned)
    _log([Layout(p, flat=True) for p in [*(before or []), *saves]], where)
    metas = [runs.read(p) for p in saves]
    meta = metas[0]
    views: dict[tuple[str, str], dict] = {}
    for view in (v for m in metas for v in m["views"]):
        views.setdefault((view["entity"], view["column"]), view)
    meta["views"] = list(views.values())
    meta["state"] = _state(saves, out, [m["state"] for m in metas], partitioned)
    meta["state"]["skim_versions"] = state_files.rebase(meta["state"]["skim_versions"], saves[0], out)
    _shadow(Layout(saves[0], flat=True), where)
    return meta


# --------------------------------------------------------------------------- world
def stack_frames(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Frames of one table, one after another: the weight column in all of them or none, and one type
    for each column (an Enum with the labels of every save; the wider of two integer types)."""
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


def stack_files(files: list[Path], target: Path, fill: bool = False) -> None:
    """The parquet files one after another in target, as stack_frames would stack their tables, without holding a
    table in memory: every column has one type, the weight is in every file or none, and the rows are written
    as they are read. fill: a column that a file lacks is null in its rows, not an error."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if len(files) == 1:
        shutil.copy2(files[0], target)
        return
    schemas = [pl.read_parquet_schema(f) for f in files]
    names = list(dict.fromkeys(c for sc in schemas for c in sc))
    weighted = WEIGHT in names
    types: dict[str, pl.DataType] = {}
    for c in names:
        found = [(f, sc[c]) for f, sc in zip(files, schemas) if c in sc]
        kinds = {t for _, t in found}
        if len(kinds) == 1:
            types[c] = found[0][1]
        elif any(isinstance(t, pl.Enum) for _, t in found):
            labels: list[str] = []
            for f, t in found:
                names_ = (
                    t.categories.to_list()
                    if isinstance(t, pl.Enum)
                    else [
                        x
                        for x in pl.read_parquet(f, columns=[c])[c].unique(maintain_order=True).to_list()
                        if x is not None
                    ]
                )
                labels += [x for x in names_ if x not in labels]
            types[c] = pl.Enum(labels)
        else:  # the wider of two integer types, a float for an integer and a float: as stacking would give
            empty = [pl.DataFrame(schema={c: t}) for _, t in found]
            types[c] = pl.concat(empty, how="vertical_relaxed")[c].dtype
    lazies = []
    for f, sc in zip(files, schemas):
        lazy = pl.scan_parquet(f)
        if weighted and WEIGHT not in sc:
            lazy = lazy.with_columns(pl.lit(1.0).alias(WEIGHT))
        have = {*sc, *([WEIGHT] if weighted else [])}
        if not fill and have != set(names):
            raise DataError(f"{f}: its columns differ from the other blocks' ({sorted(set(names) ^ have)})")
        lazies.append(lazy.select([(pl.col(c) if c in have else pl.lit(None).alias(c)).cast(types[c]) for c in names]))
    pl.concat(lazies, how="vertical").sink_parquet(target)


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


def _world(saves: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str]) -> None:
    for kind in ("entity", "link", "measure"):
        for file in sorted({f.name for p in saves for f in (p / kind).glob("*.parquet")}):
            (out / kind).mkdir(parents=True, exist_ok=True)  # a folder only when it holds a table
            # a block that made no joint tour has no such table
            files = [p / kind / file for p in saves if (p / kind / file).exists()]
            path, name = files[0], files[0].stem
            if kind == "entity":
                split = name in partitioned
            elif kind == "link":
                split = name in decl.links and decl.links[name].source in partitioned
            else:
                split = False
            if split:
                stack_files(files, out / kind / path.name)
            else:
                shutil.copy2(path, out / kind / path.name)
    keys: dict[str, int] = {}
    for p in saves:
        for name, k in json.loads((p / "keys.json").read_text()).items():
            keys[name] = max(keys.get(name, 0), int(k))
    (out / "keys.json").write_text(json.dumps(keys))


# --------------------------------------------------------------------------- the choice log
def _log(saves: list[Layout], where: Layout) -> None:
    out = where.log
    for kind in TABLES:
        if (out / kind).exists():
            shutil.rmtree(out / kind)
        for rank, save in enumerate(p.log for p in saves):
            for path in sorted((save / kind).glob("iteration=*/model=*/*.parquet")):
                target = out / kind / path.parent.parent.name / path.parent.name / f"block-{rank}.parquet"
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
    models: dict = {}
    for p in saves:
        for name, info in json.loads((p.log / "models.json").read_text()).items():
            models.setdefault(name, info)
    out.mkdir(parents=True, exist_ok=True)
    (out / "models.json").write_text(json.dumps(models, indent=1))
    for (
        name
    ) in SMALL:  # the same in every block: the skims read, the loops' passes, the matrices (when there is a loop)
        if (saves[0].log / name).exists():
            target = where.record if name == "loop.parquet" else out
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saves[0].log / name, target / name)
    skims = [pl.read_parquet(p.log / "skims.parquet") for p in saves]  # what each save's models read
    if len(skims) > 1:
        pl.concat(skims).unique(subset=["run", "model"], keep="first", maintain_order=True).write_parquet(
            out / "skims.parquet"
        )


# --------------------------------------------------------------------------- state
_TIMETABLE_ARRAYS = ("owners", "alt_ids", "starts", "ends", "periods", "windows")


def _state(saves: list[Path], out: Path, states: list[dict], partitioned: frozenset[str]) -> dict:
    """Put the saves' state files together in out, and return what its run.json says of them. states: what the saves'
    say. A step may return early in a block where it has nothing to do, so an attached table, a timetable or a chain is
    put together from the saves that have it."""
    state = out / "state"
    for old in ("extra", "chains"):  # an earlier save of this folder; state/world and state/log are the new run's
        shutil.rmtree(state / old, ignore_errors=True)
    (state / "timetables.npz").unlink(missing_ok=True)
    extra: dict[str, list[Path]] = {}
    chains: dict[tuple, list[Path]] = {}
    timetables: dict[tuple, list[list[np.ndarray]]] = {}
    n = len(_TIMETABLE_ARRAYS)
    for folder, saved in zip((p / "state" for p in saves), states):
        for entity in saved["extra"]:
            extra.setdefault(entity, []).append(folder / "extra" / f"{entity}.parquet")
        for c, key in enumerate(saved["chains"]):
            chains.setdefault(tuple(key), []).append(folder / "chains" / f"{c}.parquet")
        if saved["timetables"]:
            with np.load(folder / "timetables.npz") as z:
                for t, key in enumerate(saved["timetables"]):
                    timetables.setdefault(tuple(key), []).append([z[f"arr_{t * n + k}"] for k in range(n)])
    for entity, files in extra.items():
        stack_files(files if entity in partitioned else files[:1], state / "extra" / f"{entity}.parquet", fill=True)
    arrays: list[np.ndarray] = []
    for key, found in timetables.items():
        owners, *alternatives, windows = found[0]
        if key[0] in partitioned:
            owners, windows = (np.concatenate([own[k] for own in found]) for k in (0, -1))
        arrays += [owners, *alternatives, windows]
    if arrays:
        state.mkdir(parents=True, exist_ok=True)
        np.savez(state / "timetables.npz", *arrays)
    for c, (key, files) in enumerate(chains.items()):
        (state / "chains").mkdir(parents=True, exist_ok=True)
        frames = [pl.read_parquet(f) for f in (files if key[0] in partitioned else files[:1])]
        stack_frames(frames).sort("key").write_parquet(state / "chains" / f"{c}.parquet")  # a Chain's keys are sorted
    return {**states[0], "extra": list(extra), "timetables": list(timetables), "chains": list(chains)}


def _shadow(first: Layout, where: Layout) -> None:
    if first.shadow.exists():
        if where.shadow.exists():
            shutil.rmtree(where.shadow)
        shutil.copytree(first.shadow, where.shadow)


def read_skipped(saves: list[Path]) -> list[pl.DataFrame]:
    """The households that each block skipped, of those that skipped some."""
    return [pl.read_parquet(f) for p in saves if (f := Layout(p, flat=True).skipped).exists()]


def write_skipped(frames: list[pl.DataFrame], out: Path) -> None:
    """skipped_households.parquet: the households every block skipped."""
    if frames:
        where = Layout(out)
        where.outputs.mkdir(parents=True, exist_ok=True)
        pl.concat(frames).write_parquet(where.skipped)


def read_steps(path: Path) -> pl.DataFrame:
    """A steps.csv, a column of counts read as such when a run left all of it blank."""
    return pl.read_csv(path, try_parse_dates=True, schema_overrides={"rows": pl.Int64, "chunks": pl.Int64})


def merge_steps(saves: list[Path], out: Path) -> None:
    """steps.csv: a row for each step, as the slowest block took it: the time is the longest, the rows
    and the memory add up (a block's memory is its own, plus the shared skims it maps)."""
    frames = [read_steps(f) for p in saves if (f := Layout(p).steps).exists()]
    if not frames:
        return
    base = frames[0]
    if any(f.height != base.height for f in frames):
        base.write_csv(Layout(out).steps)  # the blocks ran different steps: say block 0's
        return

    def column(name: str) -> pl.DataFrame:
        return pl.DataFrame({str(i): f[name] for i, f in enumerate(frames)})

    def added(name: str) -> pl.Series:
        table = column(name)
        total = table.select(pl.sum_horizontal(pl.all()))[:, 0]
        none = table.select(pl.all_horizontal(pl.all().is_null()))[:, 0]  # a step with no value in any block
        return total.zip_with(~none, pl.Series([None] * len(total), dtype=total.dtype))

    merged = base.with_columns(
        column("seconds").select(pl.max_horizontal(pl.all()))[:, 0].alias("seconds"),
        added("rows").alias("rows"),
        added("chunks").alias("chunks"),
        added("memory_gb").alias("memory_gb"),
        added("memory_with_files_gb").alias("memory_with_files_gb"),
        added("peak_gb").alias("peak_gb"),
    )
    merged.write_csv(Layout(out).steps)
