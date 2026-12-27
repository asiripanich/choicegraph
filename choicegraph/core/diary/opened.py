"""A saved run, open to read one household after another."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from functools import cached_property
from pathlib import Path

import polars as pl

from ...errors import DataError, SpecError
from ..dashboard.about import DAY, About
from ..packages.decl import HOUSEHOLDS
from ..panels.source import OfFolder, SkimsOfRun
from ..project import Project
from ..saved import runs
from ..tables import expr as cexpr
from .tables import Tables

DEPART, CLOCK = "depart", "clock"  # columns of the trips: the period one leaves in, and the hour at which that begins
PERIODS = 200  # more than a day has, in periods of a quarter of an hour


class OpenRun:
    """`project` is the run's own, loaded without its tables. A household is read from the run's files when it is asked for,
    which takes a tenth of a second in a run of 100,000."""

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder).absolute()
        self.meta = runs.read(self.folder)
        try:
            self.project = Project._load(self.folder, only={})
        except SpecError as exc:  # its own copy of the settings is as the choicegraph of that day read them
            raise SpecError(
                f"{self.folder.name} was made with settings that this choicegraph can't read, so run it again: {exc}"
            ) from exc
        self.decl = self.project.declarations
        self.tables = Tables.of(self.decl)
        if not self.tables.tree:
            raise SpecError(f"{self.folder.name}: this project has no table of households to look at")
        if self.project._mode != "micro":
            raise SpecError(
                f"{self.folder.name} is a fractional run: everybody in it takes a share of every option, so nobody has a "
                "day to look at. Run it without --mode fractional"
            )
        self.skims = SkimsOfRun.given_to(self.project, self.meta.get("state") or {})
        self.columns = OfFolder(self.folder, self.project)  # a column of every household at once, as Compare reads them
        self.about = About.of(self.decl)

    @cached_property
    def hours(self) -> Mapping[int, float]:
        """Each period of the run's schedules -> the hour of the day at which it begins, 7.5 for half past seven. A run that counts
        in hours needs nothing for it. One that counts otherwise has a derived column `clock` on its trips, of `depart`
        alone; without it nothing says when its trips are, and this is empty."""
        formula = "" if self.tables.trips is None else self.decl.entities[self.tables.trips].derived.get(CLOCK, "")
        if formula:
            periods = pl.DataFrame({DEPART: range(PERIODS)})
            try:
                hour = cexpr.to_polars(cexpr.parse(formula), constants=self.decl.constants).cast(pl.Float64)
                begins = periods.select(hour.alias(CLOCK))[CLOCK].to_list()
            except pl.exceptions.PolarsError as exc:
                raise SpecError(
                    f"{CLOCK} of {self.tables.trips} says at what hour each period begins, from {DEPART} alone: {formula} "
                    f"does not ({str(exc).splitlines()[0]})"
                ) from None
            return {period: hour for period, hour in enumerate(begins) if hour is not None and math.isfinite(hour)}
        return {hour: float(hour) for hour in range(DAY + 1)} if self.about.clock else {}

    @cached_property
    def lasts(self) -> Mapping[float, int]:
        """The hour at which a period begins -> how many minutes it lasts: up to the next one, as the periods of a day may have
        different lengths. The last one is as long as the one before it."""
        begins = sorted(set(self.hours.values()))
        out = {hour: round(60 * (then - hour)) for hour, then in zip(begins, begins[1:])}
        return {**out, **dict.fromkeys(begins[-1:], out[begins[-2]] if out else 60)}

    @property
    def changed(self) -> bool:
        """Whether the folder holds another run by now, or none."""
        return not runs.is_run(self.folder) or runs.read(self.folder).get("key") != self.meta.get("key")

    def household(self, key: int) -> Project:
        """The run with the rows of one household only, and what belongs to it."""
        part = self.project._of_household(key)
        if not part._keys(HOUSEHOLDS).len():
            raise SpecError(f"{self.folder.name} has no household {key}")
        return part

    def lend_skims(self, part: Project) -> None:
        """Give the rows of a household the skims of the run, whole, so that its models can be called again. Raises DataError where
        they are not there any more, or are others."""
        if self.skims is not None:
            part.world.skim_catalog = self.skims.catalog()

    def homes(self, keys: Sequence[int] | None = None) -> pl.DataFrame:
        """household and zone: where each household lives, of those that live in one. keys: of these households only."""
        out, table = pl.DataFrame(schema={"household": pl.Int64, "zone": pl.Int64}), HOUSEHOLDS
        for i, name in enumerate(self.tables.home):
            link = self.decl.link(table, name)
            own, to = (self.columns.stored(table, column) for column in (self.decl.entities[table].key, name))
            if link is None or own is None or to is None:
                return out.clear()
            rows = pl.DataFrame({"household": own.cast(pl.Int64), "zone": to.cast(pl.Int64)})
            if i:  # from a building, say, to the zone it stands in
                out = out.join(rows.rename({"household": "zone", "zone": "at"}), on="zone")
                out = out.select("household", pl.col("at").alias("zone"))
            else:
                out = rows if keys is None else rows.filter(pl.col("household").is_in(keys))
            table = link.target
        return out.drop_nulls()

    def rows(
        self, part: Project, table: str, derived: Iterable[str] = (), notes: list[str] | None = None
    ) -> pl.DataFrame:
        """A table of the household, as stored, with those of these derived columns that entities.yaml has. One that can't be
        worked out is left out, and `notes` says why: most often the run's skims are not there any more."""
        wanted = {name for name in derived if name in self.decl.entities[table].derived}
        try:
            return part.view(table, wanted)
        except (SpecError, DataError, pl.exceptions.PolarsError) as exc:
            if not wanted:
                raise
            if notes is not None:
                notes.append(f"{table}: no {', '.join(sorted(wanted))}: {str(exc).splitlines()[0]}")
            return part.view(table, set())
