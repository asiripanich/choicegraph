"""The blocks' saves of a run in blocks, put together as the run of one process saves it.

Each block saves its own run (`Project.save`, without summaries and tables): the world and
state of its households, and a choice log streamed beside them. The saves then become one
saved run in the folder `choicegraph run --out` names, by what each holds:

    tables of households (households, persons, tours, trips, ...)   stacked, block after block
    tables every block holds whole (zones, alternatives, measures)  block 0's
    choice log: a model's choices and reasons     stacked, one file for each model (block 0's where a whole table chooses)
    time windows, last choices of chains, columns python steps attached   stacked like tables
    shadow prices, skim versions, loops           block 0's (every block has the same)
    skipped households                            stacked

Rows keep no order across blocks (households are dealt out by a keyed draw), so a reader sorts by
key where it needs an order. Who writes a part of a save puts it together: core.world.choice_log for the choice log, core.saved.run_state
for what a run holds besides.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Collection
from pathlib import Path

import polars as pl

from ...errors import BlocksError
from ..packages.declarations import HOUSEHOLDS, Declarations
from ..reporting.progress import saved_steps
from ..saved import run_state, runs
from ..tables.join_parquet import stack_files
from ..world.choice_log import ChoiceLog
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout


def merge(
    saves: list[Path],
    out: Path,
    decl: Declarations,
    partitioned: frozenset[str],
    before: list[Path] | None = None,
    data: str | None = None,
    keep: bool = False,
) -> dict:
    """Write the saved run that `saves` (the folders the blocks saved to, in block order) make, into
    out, and return the first save's run.json, which the caller completes and writes.
    before: folders of choices made before the blocks began (the log of the shared phase of a run in blocks,
    core.parallel.blocks), which the blocks do not repeat: their choices go in the merged log with the blocks'.
    data: the project's data: function.
    keep: the saves stay as they are, to be read again (a pass of a loop that is kept, core.saved.kept_passes)."""
    out.mkdir(parents=True, exist_ok=True)
    where = Layout(out)
    _world([Layout(p, flat=True).world for p in saves], where.world, decl, partitioned, data)
    logs = [Layout(p, flat=True).log for p in [*(before or []), *saves]]
    ChoiceLog._merge(logs, where.log, where.record, partitioned, keep)
    metas = [runs.read(p) for p in saves]
    meta = metas[0]
    meta["views"] = run_state.views(metas)
    meta["state"] = run_state.merge(saves, [m["state"] for m in metas], out, partitioned)
    _shadow(Layout(saves[0], flat=True), where)
    return meta


# --------------------------------------------------------------------------- world
def _world(
    saves: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str], data: str | None = None
) -> None:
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
                if kind == "entity":
                    _each_key_once(name, files, decl, data)
                stack_files(files, out / kind / path.name)
            else:
                shutil.copy2(path, out / kind / path.name)
    keys: dict[str, int] = {}
    for p in saves:
        for name, k in json.loads((p / "keys.json").read_bytes()).items():
            keys[name] = max(keys.get(name, 0), int(k))
    (out / "keys.json").write_text(json.dumps(keys), encoding="utf-8")


def each_row_once(saves: list[Path], tables: Collection[str], decl: Declarations, data: str | None) -> None:
    """Raise BlocksError when two of the blocks' saves have a row with the same key in one of these tables, of those that the
    blocks divide."""
    for table in sorted(partitioned_entities(decl).intersection(tables)):
        files = [Layout(p, flat=True).world / "entity" / f"{table}.parquet" for p in saves]
        if there := [f for f in files if f.exists()]:
            _each_key_once(table, there, decl, data)


def _each_key_once(table: str, files: list[Path], decl: Declarations, data: str | None) -> None:
    """Raise BlocksError when two blocks gave a row the same key: what they made is then in the run twice."""
    key = decl.entities[table].key
    keys = pl.concat([pl.read_parquet(f, columns=[key])[key].cast(pl.Int64) for f in files])
    if keys.n_unique() == keys.len():
        return
    twice = keys.filter(keys.is_duplicated()).unique().sort()
    steps = [f"{p.name}.{step.label}" for p in decl.packages.values() for step in p.steps if table in step.adds(decl)]
    if steps:
        by = (
            f"The steps that add rows of {table}: {', '.join(steps)}. Every block runs a step for its own households, so a "
            "step makes the key of a new row from the row it is for (step.new_keys) and does not count on from the last "
            "one, and rows of no household come from a step of their own that reads no table of the households. Or give the "
            "step blocks: 1, so that it runs on every household together"
        )
    elif data is None:
        by = (
            f"No step adds rows of {table}, so its input is not the same each time it is read. Every process reads all of it: "
            f"a python: in inputs.{table} that numbers the rows does so in an order that is always the same, as after a sort"
        )
    else:
        by = (
            f"No step adds rows of {table}, so data: {data} gave them. Every process runs it for its own "
            f"households, so it makes the key of a new row from the row it is for, above every key of the file, as "
            f"10**9 + {decl.entities[HOUSEHOLDS].key}, and does not count on from the last one"
        )
    raise BlocksError(
        f"{table}: two blocks gave {twice.len():,} rows the same {key}, e.g. {', '.join(map(str, twice.head(5)))}. {by}"
        + ("" if steps else ". Or run the project in one piece, with --blocks 1")
    )


# --------------------------------------------------------------------------- small files
def _shadow(first: Layout, where: Layout) -> None:
    if first.shadow.exists():
        shutil.copytree(first.shadow, where.shadow)


def read_shadow_rounds(saves: list[Path]) -> list[pl.DataFrame]:
    """The rounds in which a phase found shadow prices, when it did: the same in every process."""
    file = Layout(saves[0], flat=True).log / "shadow_rounds.parquet"
    return [pl.read_parquet(file)] if file.exists() else []


def read_skipped(saves: list[Path]) -> list[pl.DataFrame]:
    """The households that each block skipped, of those that skipped some."""
    return [pl.read_parquet(f) for p in saves if (f := Layout(p, flat=True).skipped).exists()]


def write_skipped(frames: list[pl.DataFrame], out: Path) -> None:
    """skipped_households.parquet: the households every block skipped."""
    if frames:
        where = Layout(out)
        where.outputs.mkdir(parents=True, exist_ok=True)
        pl.concat(frames).write_parquet(where.skipped)


def read_steps(saves: list[Path]) -> pl.DataFrame:
    """The rows of the blocks' steps.csv as one: a row for each step, as the slowest block took it. The time is the
    longest, the rows, the pairs and the memory add up (a block's memory is its own, plus the shared skims it maps).
    A step is a kernel's when one block had pairs enough for it, and mixed when a block says so."""
    every = [saved_steps(Layout(p).steps) for p in saves]
    frames = [f for f in every if f.height] or every[:1]  # a block that ran no step says nothing
    base = frames[0]
    if any(f.height != base.height for f in frames):
        return base  # the blocks ran different steps: say block 0's

    def column(name: str) -> pl.DataFrame:
        return pl.DataFrame({str(i): f[name] for i, f in enumerate(frames)})

    def added(name: str) -> pl.Series:
        table = column(name)
        total = table.select(pl.sum_horizontal(pl.all()))[:, 0]
        none = table.select(pl.all_horizontal(pl.all().is_null()))[:, 0]  # a step with no value in any block
        return total.zip_with(~none, pl.Series([None] * len(total), dtype=total.dtype))

    engines = column("engine")
    engine = pl.coalesce(
        *(pl.when(pl.any_horizontal(pl.all() == e)).then(pl.lit(e)) for e in ("mixed", "kernel", "numpy"))
    )
    return base.with_columns(
        engines.select(engine)[:, 0].alias("engine"),
        added("kernel_pairs").alias("kernel_pairs"),
        added("numpy_pairs").alias("numpy_pairs"),
        column("kernel_note").select(pl.coalesce(pl.all()))[:, 0].alias("kernel_note"),
        column("seconds").select(pl.max_horizontal(pl.all()))[:, 0].alias("seconds"),
        added("rows").alias("rows"),
        added("chunks").alias("chunks"),
        added("memory_gb").alias("memory_gb"),
        added("memory_with_files_gb").alias("memory_with_files_gb"),
        added("peak_gb").alias("peak_gb"),
    )
