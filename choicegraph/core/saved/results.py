"""What a finished run says, read from its folder: its summaries, what the roads and the transit lines carry, the trips
in its matrices, and what it cost.

`choicegraph compare` puts two runs' results side by side (core.compare_many), and a study draws the range of each result
over many runs (core.saved.study_ranges). Neither loads a model.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.declarations import Declarations
from ..settings.project_settings import ProjectDecl
from ..tables.summaries import Summary
from ..world.run_folder_layout import Layout
from . import runs

MANY = 24  # a table with more rows is by zone or the like: its rows are in a CSV, not in what is printed
ZERO_WHEN_MISSING = {"count", "sum", "share"}  # these are 0 in a row that a run lacks (zero_where_missing)
VALUES = {*ZERO_WHEN_MISSING, "mean", "min", "max"}  # columns that never name a row
SECONDS, MEMORY, SKIPPED = "seconds", "peak memory (GB)", "households skipped"  # what a run cost, and left out


@dataclass
class Results:
    """The results of one run. Each is read when it is first asked for."""

    folder: Path
    meta: dict = field(repr=False)  # its run.json

    @classmethod
    def of(cls, folder: str | Path, reader: str) -> Results:
        """Those of the run in `folder`, which must have finished. reader: who asks, for the message."""
        meta = runs.read(folder)
        if meta.get("status") != "finished":
            raise SpecError(f"{folder}: the run is {runs.status(meta) or 'not finished'}; {reader} reads finished runs")
        return cls(Path(folder), meta)

    @property
    def name(self) -> str:
        return str(self.meta.get("name") or self.folder.name)

    @cached_property
    def summaries(self) -> dict[str, pl.DataFrame]:
        """The summaries the run wrote: outputs/<package>/summaries/<name>.csv."""
        out: dict[str, pl.DataFrame] = {}
        for path in sorted((self.folder / "outputs").glob("*/summaries/*.csv")):
            out.setdefault(path.stem, pl.read_csv(path, infer_schema_length=None))
        return out

    @cached_property
    def declarations(self) -> Declarations | None:
        """What the run declared, as its own config/ has it; None when that cannot be read. A scenario changes numbers and data,
        never a table, a step or a summary, so the run's scenario is not read."""
        config = self.folder / runs.CONFIG
        try:
            root = runs.project_of(self.folder, self.meta)
            decl = ProjectDecl.load(root, config if config.is_dir() else None, flow=self.meta.get("flow"))
            return decl.declarations(self.meta.get("packages"))
        except (SpecError, OSError):
            return None

    @cached_property
    def declared(self) -> dict[str, Summary]:
        """The summaries the run declared, by name (empty when its settings cannot be read)."""
        if self.declarations is None:
            return {}
        packages = self.declarations.packages
        return {s.name: s for p in self.meta.get("packages") or packages for s in packages[p].summaries.values()}

    @cached_property
    def matrices(self) -> dict[tuple[str, str], float]:
        """The total of every matrix in the .omx files the packages wrote: (file, matrix) -> total."""
        out = {}
        for path in sorted((self.folder / "outputs").glob("*/*.omx")):
            of = path.stat()
            totals = _matrix_totals(path, of.st_mtime_ns, of.st_size)
            out.update({(f"{path.parent.name}/{path.name}", name): total for name, total in totals.items()})
        return out

    def links(self) -> pl.DataFrame | None:
        """What the road assignment wrote, a row for each link and period (links.parquet); None: the run has none. Read each
        time, as it is large."""
        return self._written("links.parquet")

    def pieces(self) -> pl.DataFrame | None:
        """What the transit assignment wrote, a row for each piece of a line and period (transit.parquet)."""
        return self._written("transit.parquet")

    def road_users(self) -> pl.DataFrame | None:
        """Who drives on each link, where the run says so: vehicles by period, split and value (road_users.parquet)."""
        return self._written("road_users.parquet")

    def transit_users(self) -> pl.DataFrame | None:
        """Who rides on each piece of a line (transit_users.parquet)."""
        return self._written("transit_users.parquet")

    def _written(self, name: str) -> pl.DataFrame | None:
        files = sorted((self.folder / "outputs").glob(f"*/{name}"))
        return pl.concat([pl.read_parquet(p) for p in files], how="diagonal_relaxed") if files else None

    @cached_property
    def roads(self) -> pl.DataFrame | None:
        """period, measure, value: vehicle distance and vehicle hours by period (and over all of them, period "all")
        from the links.parquet the road assignment wrote: volume times distance, and volume times time (minutes)
        over 60."""
        links = self.links()
        if links is None:
            return None
        measures = {"vehicle_hours": pl.col("volume") * pl.col("time") / 60}
        if "distance" in links.columns:
            measures = {"vehicle_distance": pl.col("volume") * pl.col("distance"), **measures}
        by = links.group_by("period", maintain_order=True).agg(**{k: v.sum() for k, v in measures.items()})
        total = by.select(pl.lit("all").alias("period"), pl.exclude("period").sum())
        wide = pl.concat([by, total])
        return wide.unpivot(index="period", variable_name="measure", value_name="value")

    @cached_property
    def transit(self) -> pl.DataFrame | None:
        """period, type, measure, value: boardings, passenger hours (load times minutes over 60) and passenger
        distance (load times distance) by period and line type, and over all of them ("all"), from the
        transit.parquet the transit assignment wrote."""
        pieces = self.pieces()
        if pieces is None:
            return None
        measures = {"boardings": pl.col("boardings"), "passenger_hours": pl.col("load") * pl.col("minutes") / 60}
        if "distance" in pieces.columns:
            measures["passenger_distance"] = pl.col("load") * pl.col("distance")
        sums = [v.sum().alias(k) for k, v in measures.items()]
        by = pieces.group_by("period", "type", maintain_order=True).agg(sums)
        wide = pl.concat(
            [
                by,
                pieces.group_by("period", maintain_order=True)
                .agg(sums)
                .select("period", pl.lit("all").alias("type"), *measures),
                pieces.group_by("type", maintain_order=True)
                .agg(sums)
                .select(pl.lit("all").alias("period"), "type", *measures),
                pieces.select(pl.lit("all").alias("period"), pl.lit("all").alias("type"), *sums),
            ]
        )
        return wide.unpivot(index=["period", "type"], variable_name="measure", value_name="value")

    @cached_property
    def costs(self) -> dict[str, float | None]:
        """What the run took, the households it skipped, and how many passes each of its loops took."""
        out = {
            SECONDS: self.meta.get("seconds"),
            MEMORY: self.meta.get("peak_gb"),
            SKIPPED: (self.meta.get("skipped") or {}).get("households"),
        }
        path = Layout(self.folder).outputs / "loop.parquet"
        if path.exists():
            log = pl.read_parquet(path, columns=["loop", "iteration"])
            passes = log.group_by("loop", maintain_order=True).agg(pl.col("iteration").max())
            out.update({f"loop passes: {loop}": float(n) for loop, n in passes.iter_rows()})
        return out

    def skipped(self) -> set[int]:
        """The households the run left out."""
        path = Layout(self.folder).skipped
        if not path.exists():
            return set()
        return set(pl.read_parquet(path, columns=["household"])["household"].to_list())

    def totals(self, matrices: bool = True) -> dict[str, float | None]:
        """measure -> the run's one number: what it cost, the roads' and the transit lines' totals and, with
        `matrices`, the trips in them (seconds to read, for a run that has a hundred). The summaries of one row, which
        are totals too, are not among them."""
        out = dict(self.costs)
        if self.roads is not None:
            for _, measure, value in self.roads.filter(pl.col("period") == "all").iter_rows():
                out[measure.replace("_", " ")] = value
        if self.transit is not None:
            whole = self.transit.filter((pl.col("period") == "all") & (pl.col("type") == "all"))
            for _, _, measure, value in whole.iter_rows():
                out[f"transit {measure.replace('_', ' ')}"] = value
        if matrices and self.matrices:
            out["trips in the matrices"] = sum(self.matrices.values())
        return out


@lru_cache(maxsize=512)
def _matrix_totals(path: Path, changed: int, size: int) -> dict[str, float]:
    """The total of every matrix in an .omx file. It takes seconds to read those of a run, and one base stands beside many
    runs, so they are remembered while the file is as it was: changed and size are its time and size."""
    import h5py

    out = {}
    with h5py.File(path, "r") as f:
        for name, data in f["data"].items():
            cells = data[()]
            total = float(cells.sum())  # several times faster than nansum, and a run has 100 of them
            out[name] = float(np.nansum(cells)) if np.isnan(total) else total
    return out


def key_columns(summary: Summary | None, *tables: pl.DataFrame) -> list[str]:
    """The columns that name the rows of a summary: by:, within: and share_of:, and a histogram's lo and hi. Those of a
    Python summary (or None) are its text columns, with as many of its whole numbers as it takes to tell its rows
    apart, or, with no text, a first column of whole numbers that has no repeats (a zone's id). [] when its rows have
    no name. tables: the summary as each run wrote it."""
    if summary is not None and summary.kind == "share_of":
        return [*summary.by, str(summary.share_of)]
    if summary is not None and summary.kind == "stat":
        return list(summary.by)
    if summary is not None and summary.kind == "bins":
        return [*summary.by, "lo", "hi"]
    first = tables[0]
    whole = [c for c in first.columns if all(c in df.columns and df[c].dtype.is_integer() for df in tables)]
    whole = [c for c in whole if c not in VALUES]

    def tell(keys: list[str]) -> bool:
        return all(set(keys) <= set(df.columns) and not df.select(keys).is_duplicated().any() for df in tables)

    text = [c for c in first.columns if not first[c].dtype.is_numeric()]
    if text:
        for n in range(len(whole) + 1):
            if tell([*text, *whole[:n]]):
                return [*text, *whole[:n]]
        return []
    several = first.width > 1 and any(df.height > 1 for df in tables)  # the only row of a table needs no name
    return whole[:1] if several and whole[:1] == first.columns[:1] and tell(whole[:1]) else []


def within(summary: Summary | None) -> list[str]:
    """The columns of a summary whose rows each share out one whole: a share's within:, a histogram's by:. [] when its shares
    are of all it counts."""
    return list(summary.by) if summary is not None and summary.kind in ("share_of", "bins") else []


def zero_where_missing(
    numbers: np.ndarray, shares: np.ndarray, whole: np.ndarray, lacks: np.ndarray | None = None
) -> np.ndarray:
    """What several runs have in the rows of a table (rows x runs, NaN where a run lacks the row), with 0 for what they
    lack. A share of nobody is no number: a run that has no share at all in a group keeps NaN there. shares: which of the
    rows are shares; whole: the group that each row is a share of, numbered from 0. lacks: which rows each run lacks, where
    a NaN can be a number of its own. The rows are counts, sums or shares."""
    lacks = np.isnan(numbers) if lacks is None else lacks.copy()
    of = whole[shares]
    some = np.zeros((of.max(initial=-1) + 1, numbers.shape[1]), bool)
    np.logical_or.at(some, of, ~np.isnan(numbers[shares]))
    lacks[shares] &= some[of]
    return np.where(lacks, 0.0, numbers)


def groups_of(rows: Iterable[tuple]) -> np.ndarray:
    """The rows that are alike, as the number of their group, from 0."""
    seen: dict[tuple, int] = {}
    return np.array([seen.setdefault(row, len(seen)) for row in rows], int)


def value_shown(values: list[str], stat: str | None = None) -> str:
    """The one value of a summary to show where there is room for one: its `stat`, else its share, else the statistic
    that stands beside its count."""
    if stat in values:
        assert stat is not None
        return stat
    return next((v for v in ("share", "sum", "mean", "min", "max", "count") if v in values), values[0])
