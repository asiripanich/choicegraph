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
key where it needs an order. Who writes a part of a save puts it together: core.world.log for the choice log, core.saved.state
for what a run holds besides.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl

from ..packages.decl import Declarations
from ..saved import runs, state
from ..world.layout import Layout
from ..world.log import ChoiceLog
from ..tables.stack import stack_files


def merge(
    saves: list[Path], out: Path, decl: Declarations, partitioned: frozenset[str], before: list[Path] | None = None
) -> dict:
    """Write the saved run that `saves` (the folders the blocks saved to, in block order) make, into
    out, and return the first save's run.json, which the caller completes and writes.
    before: folders of choices made before the blocks began (the log of the shared phase of a run in blocks,
    core.parallel.blocks), which the blocks do not repeat: their choices go in the merged log with the blocks'."""
    out.mkdir(parents=True, exist_ok=True)
    where = Layout(out)
    _world([Layout(p, flat=True).world for p in saves], where.world, decl, partitioned)
    ChoiceLog._merge([Layout(p, flat=True).log for p in [*(before or []), *saves]], where.log, where.record)
    metas = [runs.read(p) for p in saves]
    meta = metas[0]
    views: dict[tuple[str, str], dict] = {}
    for view in (v for m in metas for v in m["views"]):
        views.setdefault((view["entity"], view["column"]), view)
    meta["views"] = list(views.values())
    meta["state"] = state.merge(saves, [m["state"] for m in metas], out, partitioned)
    _shadow(Layout(saves[0], flat=True), where)
    return meta


# --------------------------------------------------------------------------- world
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


# --------------------------------------------------------------------------- small files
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


def read_steps(saves: list[Path]) -> pl.DataFrame | None:
    """The rows of the blocks' steps.csv as one: a row for each step, as the slowest block took it. The time is the
    longest, the rows and the memory add up (a block's memory is its own, plus the shared skims it maps).
    None when no block ran a step."""
    counts = {"rows": pl.Int64, "chunks": pl.Int64}  # read as such when a run left all of it blank
    files = [f for p in saves if (f := Layout(p).steps).exists()]
    frames = [pl.read_csv(f, try_parse_dates=True, schema_overrides=counts) for f in files]
    if not frames:
        return None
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

    return base.with_columns(
        column("seconds").select(pl.max_horizontal(pl.all()))[:, 0].alias("seconds"),
        added("rows").alias("rows"),
        added("chunks").alias("chunks"),
        added("memory_gb").alias("memory_gb"),
        added("memory_with_files_gb").alias("memory_with_files_gb"),
        added("peak_gb").alias("peak_gb"),
    )
