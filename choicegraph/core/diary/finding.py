"""The households of a run, sorted by what is worth a look: first those with the least likely choices, or those with the
most trips, or by number.

The least likely choice of each model comes first, the model with the most choices before the others, then the second of each,
and so on. By chance alone the list would hold nothing but places, as a zone among thousands always has a small one.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import cached_property

import polars as pl

from ..packages.decl import HOUSEHOLDS
from ..panels.levels import above
from .day import CARS
from .opened import OpenRun

RARE, TRIPS, NUMBER = "rare", "trips", "id"  # the ways to sort them
SORTS = (RARE, TRIPS, NUMBER)
EACH = 40  # of each model, how many of its least likely choices are listed
KEY, ROOT = "key", "household"


@dataclass(frozen=True)
class Rare:
    """The choice that a household is listed for."""

    model: str
    key: int
    option: int
    chance: float


@dataclass(frozen=True)
class Row:
    id: int
    people: int
    trips: int
    cars: int | None
    rare: Rare | None = None


class Finder:
    """Of one run. The first question reads a few columns of every table, 0.3 seconds in a run of 100,000 households; what
    comes of them stays in memory (24 bytes a household)."""

    def __init__(self, run: OpenRun) -> None:
        self.run = run

    def page(self, sort: str, page: int, size: int, among: Collection[int] | None = None) -> tuple[list[Row], int]:
        """The households on a page (from 0), and how many are in the whole list. among: of these households only."""
        first = page * size
        if sort == RARE:
            rare = self._rare if among is None else self._least(among)
            some = rare[first : first + size]
            return self._rows([key for key, _ in some], dict(some)), len(rare)
        frame = self._counts if sort == NUMBER else self._by_trips
        if among is not None:
            frame = frame.filter(pl.col(ROOT).is_in(list(among)))
        return self._rows(frame[ROOT].slice(first, size).to_list(), {}), frame.height

    def _rows(self, keys: Sequence[int], rare: dict[int, Rare]) -> list[Row]:
        found = self._counts.filter(pl.col(ROOT).is_in(keys))
        about = {row[ROOT]: row for row in found.iter_rows(named=True)}
        each = (about[key] for key in keys if key in about)
        return [Row(x[ROOT], x["people"], x["trips"], x["cars"], rare.get(x[ROOT])) for x in each]

    def neighbours(self, model: str, zone: int) -> tuple[dict[int, int], int]:
        """What those who live in this zone took of a model, by the choice log: option -> how many, the most first; and how many
        they are."""
        log, run = self.run.project.log, self.run.project.run_id
        scan = log._scan("choices", model, run)
        if scan is None:
            return {}, 0
        near = self.run.homes().filter(pl.col("zone") == zone)["household"].implode()
        keys = self._roots(log.models[model].chooser).filter(pl.col(ROOT).is_in(near))[KEY].implode()
        took = scan.filter(pl.col(KEY).is_in(keys)).select(KEY, "option").collect().unique(KEY, keep="last")
        by = took.group_by("option").len().sort("len", "option", descending=[True, False])
        return dict(by.iter_rows()), took.height

    # ------------------------------------------------------------------ what is read once
    @cached_property
    def _counts(self) -> pl.DataFrame:
        """household, people, trips and cars, a row for each household, by number."""
        t, key = self.run.tables, self.run.decl.entities[HOUSEHOLDS].key
        ids = self.run.columns.stored(HOUSEHOLDS, key)
        assert ids is not None
        out = pl.DataFrame({ROOT: ids.cast(pl.Int64)})
        for name, table in (("people", t.people), ("trips", t.trips)):
            if table is None:
                out = out.with_columns(pl.lit(0, pl.UInt32).alias(name))
                continue
            n = self._roots(table).group_by(ROOT).len(name)
            out = out.join(n, on=ROOT, how="left").with_columns(pl.col(name).fill_null(0))
        cars = self.run.columns.stored(HOUSEHOLDS, CARS) if self.run.decl.resolve_path(HOUSEHOLDS, CARS) else None
        known = cars is not None and cars.dtype.is_numeric()
        out = out.with_columns(
            cars.cast(pl.Int64).alias("cars") if known and cars is not None else pl.lit(None).alias("cars")
        )
        return out.sort(ROOT)

    @cached_property
    def _by_trips(self) -> pl.DataFrame:
        return self._counts.sort("trips", ROOT, descending=[True, False])

    @cached_property
    def _rare(self) -> list[tuple[int, Rare]]:
        return self._least()

    def _least(self, among: Collection[int] | None = None) -> list[tuple[int, Rare]]:
        """The least likely choices of each model: the first of each, then the second. A household is listed once."""
        log, name = self.run.project.log, self.run.project.run_id
        scans = {
            m: log._scan("choices", m, name) for m, info in log.models.items() if info.chooser in self.run.tables.tree
        }
        some = {model: scan for model, scan in scans.items() if scan is not None}
        if among is not None:
            tables, mine = {log.models[model].chooser for model in some}, pl.Series(list(among), dtype=pl.Int64)
            each = {t: self._roots(t).filter(pl.col(ROOT).is_in(mine.implode()))[KEY].implode() for t in tables}
            some = {m: scan.filter(pl.col(KEY).is_in(each[log.models[m].chooser])) for m, scan in some.items()}
        least = [scan.select(KEY, "option", "prob").bottom_k(EACH, by="prob") for scan in some.values()]
        sizes = [int(df.item()) for df in pl.collect_all([scan.select(pl.len()) for scan in some.values()])]
        order = {model: i for i, (_, model) in enumerate(sorted((-n, model) for model, n in zip(some, sizes)))}
        rows = [
            df.sort("prob", KEY).with_row_index("place").with_columns(pl.lit(model).alias("model"))
            for model, df in zip(some, pl.collect_all(least))
            if df.height
        ]
        if not rows:
            return []
        every = pl.concat(rows)
        roots: list[pl.DataFrame] = []
        for table in dict.fromkeys(log.models[model].chooser for model in some):
            models = [model for model in some if log.models[model].chooser == table]
            its = every.filter(pl.col("model").is_in(models))
            roots.append(its.join(self._roots(table, its[KEY]), on=KEY, how="inner"))
        listed = pl.concat(roots).with_columns(
            pl.col("model").replace_strict(order, return_dtype=pl.Int64).alias("nth")
        )
        out: dict[int, Rare] = {}
        for row in listed.sort("place", "nth").select(ROOT, "model", KEY, "option", "prob").iter_rows():
            out.setdefault(row[0], Rare(*row[1:]))
        return list(out.items())

    def _roots(self, table: str, keys: pl.Series | None = None) -> pl.DataFrame:
        """key -> household, of the rows of a table (keys: of these)."""
        tree, stored = self.run.tables.tree, self.run.columns.stored
        out: pl.DataFrame | None = None
        for at in above(tree, table):
            level, own = tree[at], stored(at, self.run.decl.entities[at].key)
            if level.link is None or own is None:
                break
            up = stored(at, level.link)
            if up is None:
                return pl.DataFrame(schema={KEY: pl.Int64, ROOT: pl.Int64})
            rows = pl.DataFrame({KEY: own.cast(pl.Int64), ROOT: up.cast(pl.Int64)})
            if out is None:
                out = rows if keys is None else rows.filter(pl.col(KEY).is_in(keys.unique().implode()))
            else:
                out = out.join(rows.rename({KEY: ROOT, ROOT: "up"}), on=ROOT, how="inner")
                out = out.select(KEY, pl.col("up").alias(ROOT))
        if out is not None:
            return out
        own = stored(table, self.run.decl.entities[table].key) if keys is None else keys.unique()
        assert own is not None
        return pl.DataFrame({KEY: own.cast(pl.Int64), ROOT: own.cast(pl.Int64)})
