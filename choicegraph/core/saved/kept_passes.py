"""The passes of a loop, kept to debug it: `save: {passes: all}`, or a list of them, or `{last: N}`.

    runs/NAME/state/passes/<k>/            pass k, as a saved run that stopped after the loop's last step: tables, choices,
                                           the trip matrices as summed (log/demand_raw.parquet) and averaged
                                           (log/demand.parquet), and the road times it read and wrote
    runs/NAME/state/passes/<loop>/<k>/     the same, of a run with several loops
    runs/NAME/outputs/loop_changes.csv     each model's choices in a pass beside those in the pass before
    runs/NAME/outputs/loop_trips_moved.csv the trips of each class and period, likewise, before they are averaged

The two tables compare a pass with the one just before it, whether or not that one is kept. A pass is not a
checkpoint: it can be loaded and explained, not carried on from. core.project saves the passes of a run on one
process and core.parallel.loop_passes those of a run in blocks.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ...machine.files import delete
from ..packages.run_order import name_in_list
from ..tables.matrices import DEMAND_SCHEMA, OdMatrices
from ..world.run_folder_layout import Layout
from . import runs

META = "loop_pass"  # run.json of a saved pass: {loop:, iteration:}
CHANGES = "loop_changes.csv"
MOVED = "loop_trips_moved.csv"
_BEFORE = ".before"  # what the pass before chose and summed, until the loop ends
# what a choice is compared by: who chose, what, and with how much of them (1 but in a fractional run, its probability)
COLUMNS = ("key", "option", "p")


def root(run: str | Path) -> Path:
    """Where a run keeps its passes."""
    return Layout(run).state / "passes"


def run_of(folder: Path) -> Path:
    """The run that a saved pass lies in: folder/../../.. or, with the loop's name, one more."""
    where = next((p for p in Path(folder).resolve().parents if p.name == "passes"), None)
    return Path(folder) if where is None else where.parents[1]


def of_loop(run: str | Path, loop: str, several: bool) -> Path:
    """Where a run keeps the passes of one loop. several: the run has more than one."""
    return root(run) / loop if several else root(run)


def saved(folder: Path) -> list[int]:
    """The passes kept in a folder of passes."""
    found = folder.glob("*/run.json") if folder.is_dir() else ()
    return sorted(int(p.parent.name) for p in found if p.parent.name.isdigit())


def drop_old(folder: Path, k: int, last: int | None) -> None:
    """With {last: N}, once pass k is saved: delete the passes before the last N."""
    if last is not None:
        for old in saved(folder):
            if old <= k - last:
                delete(folder / str(old))


def find(run: Path, model: str, k: int) -> Path:
    """The folder of pass k of the loop that runs `model`, of a saved run, whether or not the run finished."""
    where = root(run)
    loops = sorted(p for p in where.iterdir() if p.is_dir() and not p.name.startswith(".")) if where.is_dir() else []
    if not loops:
        raise SpecError(f"{run} kept no passes of a loop: run it with --option save.passes=all (save: in project.yaml)")
    if all(p.name.isdigit() for p in loops):
        folders = [where]
    else:  # several loops: that of the model first
        folders = sorted(loops, key=lambda p: not _runs(p, model))
    folder = folders[0] / str(k)
    if k not in saved(folders[0]):
        have = ", ".join(map(str, saved(folders[0]))) or "none"
        raise SpecError(f"{run} has no pass {k}; the passes it kept: {have}")
    return folder


def _runs(folder: Path, model: str) -> bool:
    """Whether the loop of a folder of passes runs a step of this name."""
    kept = saved(folder)
    if not kept:
        return False
    plan = (runs.read(folder / str(kept[0])).get("state") or {}).get("plan") or {}
    loop = (plan.get("loops") or {}).get(folder.name) or {}
    return any(name_in_list(str(step)) == model for step in loop.get("steps", ()))


def write_demand(log: Path, run: str, averages: dict[str, OdMatrices], raw: dict[str, OdMatrices]) -> None:
    """A pass's trip matrices beside its choices: demand.parquet the averages that its supply step read (what the log of a
    finished run holds), demand_raw.parquet the sums before they were averaged."""
    for file, matrices in (("demand", averages), ("demand_raw", raw)):
        frames = [
            m.frame().with_columns(pl.lit(run).alias("run"), pl.lit(name).alias("name")).select(list(DEMAND_SCHEMA))
            for name, m in matrices.items()
        ]
        if frames:
            log.mkdir(parents=True, exist_ok=True)
            pl.concat(frames).write_parquet(log / f"{file}.parquet")


def compared(scan: pl.LazyFrame, fractional: bool) -> pl.DataFrame:
    """A model's logged choices as the columns that two passes are compared by."""
    p = pl.col("prob") if fractional else pl.lit(1.0)
    return scan.select("key", "option", p.cast(pl.Float64).alias("p")).collect()


class Changes:
    """What each pass of one loop chose and summed beside the pass before, written as the loop goes."""

    def __init__(self, run: str | Path, loop: str) -> None:
        self.loop = loop
        self.before = root(run) / _BEFORE / loop
        self.outputs = Layout(run).outputs
        self.choices: list[pl.DataFrame] = []
        self.trips: list[pl.DataFrame] = []
        delete(self.before)

    def add(self, k: int, choices: Iterable[tuple[str, pl.DataFrame]], raw: dict[str, OdMatrices]) -> None:
        """Pass k, once its steps have run. choices: (model, `compared` frame) of each model that chose in it; raw: the
        matrices it summed. The passes are given in order, from 1."""
        here = self.before / "choices"
        here.mkdir(parents=True, exist_ok=True)
        gone = {f.stem for f in here.glob("*.parquet")}
        rows = []
        for model, now in choices:
            file = here / f"{model}.parquet"
            if k > 1:
                then = pl.read_parquet(file) if model in gone else now.clear()
                rows.append(_changed(self.loop, k, model, then, now))
            now.write_parquet(file)
            gone.discard(model)
        for model in sorted(gone):  # chose in the pass before, and not in this one
            file = here / f"{model}.parquet"
            then = pl.read_parquet(file)
            rows.append(_changed(self.loop, k, model, then, then.clear()))
            file.unlink()
        if rows:
            self.choices.append(pl.concat(rows))
        for name, matrices in raw.items():
            file = self.before / f"{name}.npz"
            if k > 1 and file.exists():
                self.trips.append(_moved(self.loop, k, name, OdMatrices.load(file), matrices))
            matrices.save(file)
        if k > 1:
            self._write(CHANGES, self.choices)
            self._write(MOVED, self.trips)

    def close(self) -> None:
        delete(self.before)
        if (top := self.before.parent).is_dir() and not any(top.iterdir()):
            top.rmdir()

    def _write(self, name: str, frames: list[pl.DataFrame]) -> None:
        """The table with this loop's rows, after those of the loops before it."""
        if not frames:
            return
        ours = pl.concat(frames)
        path = self.outputs / name
        if path.exists():
            others = pl.read_csv(path, schema_overrides=ours.schema).filter(pl.col("loop") != self.loop)
            ours = pl.concat([others, ours])
        if "changed" in ours and (ours["changed"] == ours["changed"].floor()).all():
            ours = ours.with_columns(pl.col("changed").cast(pl.Int64))  # drawn choices are counted, not shared out
        path.parent.mkdir(parents=True, exist_ok=True)
        ours.write_csv(path)


def _changed(loop: str, k: int, model: str, then: pl.DataFrame, now: pl.DataFrame) -> pl.DataFrame:
    """One model's row of loop_changes.csv. A chooser's share of each option is its part of the chooser's p, and what
    changed is half the sum of the differences: 1 where a drawn choice is another one, 0 where it is the same."""

    def shares(df: pl.DataFrame, name: str) -> pl.DataFrame:
        each = df.group_by("key", "option").agg(pl.col("p").sum())
        return each.select("key", "option", (pl.col("p") / pl.col("p").sum().over("key")).alias(name))

    both = then.select("key").unique().join(now.select("key").unique(), on="key")
    a, b = shares(then, "then"), shares(now, "now")
    joined = a.join(b, on=["key", "option"], how="full", coalesce=True).join(both, on="key", how="semi")
    moved = joined.select((pl.col("then").fill_null(0) - pl.col("now").fill_null(0)).abs().sum()).item() / 2
    choosers = both.height
    return pl.DataFrame(
        {
            "loop": [loop],
            "iteration": [k],
            "model": [model],
            "choosers": [choosers],
            "changed": [round(float(moved), 3)],
            "share": [float(moved) / choosers if choosers else None],
            "new": [now["key"].n_unique() - choosers],
            "gone": [then["key"].n_unique() - choosers],
        },
        schema_overrides={"share": pl.Float64},
    )


def _moved(loop: str, k: int, name: str, then: OdMatrices, now: OdMatrices) -> pl.DataFrame:
    """The rows of loop_trips_moved.csv of one set of matrices: for each class and period the trips summed in this pass,
    and how many differ, cell by cell, from those of the pass before."""
    rows: dict[str, list] = {c: [] for c in ("loop", "iteration", "name", "class", "period", "trips", "moved", "share")}
    for key in sorted(set(then.sparse) | set(now.sparse)):
        a, b = then.sparse.get(key), now.sparse.get(key)
        cells = np.union1d(*(c.cell if c is not None else np.zeros(0, np.int32) for c in (a, b)))
        x, y = np.zeros(len(cells)), np.zeros(len(cells))
        for held, into in ((a, x), (b, y)):
            if held is not None:
                into[np.searchsorted(cells, held.cell)] = held.trips
        moved, base = float(np.abs(y - x).sum()), float(x.sum())
        values = (loop, k, name, *key, float(y.sum()), moved, moved / base if base else None)
        for column, value in zip(rows, values):
            rows[column].append(value)
    return pl.DataFrame(rows, schema_overrides={"share": pl.Float64})
