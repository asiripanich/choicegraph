"""The households of a run, sorted by what is worth a look: first those with the least likely choices, or those with the
most trips, or by number.

The least likely choice of each model comes first, the model with the most choices before the others, then the second of each,
and so on. By chance alone the list would hold nothing but places, as a zone among thousands always has a small one.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import cached_property, reduce

import polars as pl

from ..packages.declarations import HOUSEHOLDS
from ..result_tables.filter_reach import above
from .choices import ONLY
from .day import CARS
from .how_unusual import Rarity
from .run_to_read import OpenRun

RARE, TRIPS, NUMBER = "rare", "trips", "id"  # the ways to sort them
SORTS = (RARE, TRIPS, NUMBER)
EACH = 40  # of each model, how many of its least likely choices are listed
KEPT = 100 * EACH  # how many are kept, for a place with a hundredth of the households to have as many of its own there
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
    comes of them stays in memory (24 bytes a household, and 0.2 MB a model)."""

    def __init__(self, run: OpenRun, rarity: Rarity | None = None) -> None:
        self.run = run
        self.rarity = rarity or Rarity(run.project.log, run.project.run_id)

    def page(self, sort: str, page: int, size: int, among: Collection[int] | None = None) -> tuple[list[Row], int]:
        """The households on a page (from 0), and how many are in the whole list. among: of these households only."""
        first, frame = page * size, self._by_trips if sort == TRIPS else self._counts
        if among is not None:
            frame = frame.filter(pl.col(ROOT).is_in(list(among)))
        if sort != RARE:
            return self._rows(frame[ROOT].slice(first, size).to_list(), {}), frame.height
        rare = self._rare if among is None else self._least(among)
        keys = list(rare)
        # who was asked for is there whatever they chose, and a run in which nothing was chosen has households too
        if among is not None or not rare:
            keys += [key for key in frame[ROOT].to_list() if key not in rare]
        return self._rows(keys[first : first + size], rare), len(keys)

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
        near = self.run.homes().filter(pl.col("zone") == zone)["household"]
        keys = self._roots(log.models[model].chooser, among=near)[KEY].implode()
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
            out = out.join(n, on=ROOT, how="left", maintain_order="left").with_columns(pl.col(name).fill_null(0))
        cars = self.run.columns.stored(HOUSEHOLDS, CARS)  # chosen by a model or, below, worked out by a formula
        if cars is None and CARS in self.run.decl.entities[HOUSEHOLDS].derived:
            cars = self.run.columns.worked_out(HOUSEHOLDS, CARS)
        known = cars is not None and cars.dtype.is_numeric()
        out = out.with_columns(
            cars.cast(pl.Int64).alias("cars") if known and cars is not None else pl.lit(None).alias("cars")
        )
        return out.sort(ROOT)

    @cached_property
    def _by_trips(self) -> pl.DataFrame:
        return self._counts.sort("trips", ROOT, descending=[True, False])

    @cached_property
    def _rare(self) -> dict[int, Rare]:
        return self._least()

    def _least(self, among: Collection[int] | None = None) -> dict[int, Rare]:
        """The least likely choices of each model: the first of each, then the second. A household is listed once: for the choice
        that comes first, or, of the few that were asked for, for the one that is the most unusual for its model."""
        if not self._sizes:
            return {}
        found, nth = self._kept, {model: i for i, model in enumerate(self._sizes)}
        if among is not None:
            mine = pl.Series(list(among), dtype=pl.Int64)
            found = found.filter(pl.col(ROOT).is_in(mine.implode()))
            n = dict(found.group_by("model").len().iter_rows())
            few = [model for model, size in self._sizes.items() if size > KEPT and n.get(model, 0) < EACH]
            if few:  # a small place, or one that a model hardly chose for
                found = pl.concat([found.filter(~pl.col("model").is_in(few)), self._unlikely(few, EACH, mine)])
        listed = found.sort("prob", KEY).with_columns(
            pl.int_range(pl.len()).over("model").alias("place"),
            pl.col("model").replace_strict(nth, return_dtype=pl.Int64).alias("nth"),
        )
        listed = listed.filter(pl.col("place") < EACH).sort("place", "nth")
        out: dict[int, Rare] = {}
        for household, *rest in listed.select(ROOT, "model", KEY, "option", "prob").iter_rows():
            rare, have = Rare(*rest), out.get(household)
            if have is None or (among is not None and self._below(rare) > self._below(have)):
                out[household] = rare
        return out

    @cached_property
    def _sizes(self) -> dict[str, int]:
        """How many choices each model made for households and what belongs to them, the most first."""
        log, name = self.run.project.log, self.run.project.run_id
        scans = {m: log._scan("choices", m, name) for m, x in log.models.items() if x.chooser in self.run.tables.tree}
        some = {model: scan.select(pl.len()) for model, scan in scans.items() if scan is not None}
        sizes = {model: int(df.item()) for model, df in zip(some, pl.collect_all(list(some.values())))}
        return dict(sorted(sizes.items(), key=lambda it: (-it[1], it[0])))

    @cached_property
    def _kept(self) -> pl.DataFrame:
        return self._unlikely(list(self._sizes), KEPT)

    def _unlikely(self, models: Sequence[str], n: int, among: pl.Series | None = None) -> pl.DataFrame:
        """The n least likely choices of each of these models, with the household of each. among: of these households only."""
        log, name = self.run.project.log, self.run.project.run_id
        tables = {model: log.models[model].chooser for model in models}
        roots = {} if among is None else {t: self._roots(t, among=among) for t in dict.fromkeys(tables.values())}
        # one that had no other option is not unlikely, nor is a chance of 0: the hour that was left for a trip that found none
        free = pl.col("prob").is_between(0, ONLY, closed="none")
        least = []
        for model, table in tables.items():
            scan = log._scan("choices", model, name)
            assert scan is not None
            rows = scan.filter(free if among is None else free & pl.col(KEY).is_in(roots[table][KEY].implode()))
            least.append(rows.select(pl.lit(model).alias("model"), KEY, "option", "prob").bottom_k(n, by=["prob", KEY]))
        found, out = pl.concat(pl.collect_all(least)), []
        for table in dict.fromkeys(tables.values()):
            its = found.filter(pl.col("model").is_in([model for model in models if tables[model] == table]))
            of = self._roots(table, its[KEY]) if among is None else roots[table]
            out.append(its.join(of, on=KEY, how="inner"))
        return pl.concat(out)

    def _below(self, rare: Rare) -> float:
        return self.rarity.below(rare.model, rare.chance)

    def _roots(self, table: str, keys: pl.Series | None = None, among: pl.Series | None = None) -> pl.DataFrame:
        """key -> household, of the rows of a table. keys: of these. among: of those that belong to these households."""
        tree, stored = self.run.tables.tree, self.run.columns.stored
        levels: list[pl.DataFrame] = []  # from the table up: each row, and the one that it is under
        for at in above(tree, table):
            level, own = tree[at], stored(at, self.run.decl.entities[at].key)
            if level.link is None or own is None:
                break
            up = stored(at, level.link)
            if up is None:
                return pl.DataFrame(schema={KEY: pl.Int64, ROOT: pl.Int64})
            levels.append(pl.DataFrame({KEY: own.cast(pl.Int64), ROOT: up.cast(pl.Int64)}))
        if not levels:
            own = stored(table, self.run.decl.entities[table].key) if keys is None else keys.unique()
            assert own is not None
            levels = [pl.DataFrame({KEY: own.cast(pl.Int64), ROOT: own.cast(pl.Int64)})]
        if keys is not None:
            levels[0] = levels[0].filter(pl.col(KEY).is_in(keys.unique().implode()))
        if among is None:
            return reduce(_under, levels)
        levels[-1] = levels[-1].filter(pl.col(ROOT).is_in(among.implode()))
        return reduce(lambda over, rows: _under(rows, over), reversed(levels))  # from the few, not from all trips


def _under(rows: pl.DataFrame, over: pl.DataFrame) -> pl.DataFrame:
    """Each row, and what the one that it is under is under."""
    out = rows.join(over.rename({KEY: ROOT, ROOT: "up"}), on=ROOT, how="inner")
    return out.select(KEY, pl.col("up").alias(ROOT))
