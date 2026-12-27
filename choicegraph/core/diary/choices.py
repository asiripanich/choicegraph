"""Every choice behind a household's day, from the choice log, in the order the run made them."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import polars as pl

from ..packages.decl import HOUSEHOLDS
from ..project import Project
from .day import Day
from .opened import OpenRun
from .options import Option, Options
from .rarity import Rarity

ONLY = 0.9995  # a chance above this: there was nothing else to choose


@dataclass(frozen=True)
class Choice:
    model: str  # its name in the choice log
    table: str  # what chose: a row of this table, by its key
    key: int
    who: tuple[int, ...]  # the people it is about; (): the household as one
    tour: int | None
    trip: int | None
    option: int  # as the log has it
    took: Option
    chance: float
    below: float  # the share of the model's choices in the run that had a higher chance (core.diary.rarity)


def of_household(run: OpenRun, part: Project, day: Day, options: Options, rarity: Rarity) -> list[Choice]:
    """The household's choices. day: of the same household."""
    keys = {table: part._keys(table) for table in run.tables.tree}
    rows = run.project.log.of_choosers(keys, run.project.run_id)
    about = {table: _about(run, part, day, table) for table in run.tables.tree}
    out = []
    for model, key, option, prob in rows.iter_rows():
        table = run.project.log.models[model].chooser
        who, tour, trip = about[table].get(key, ((), None, None))
        took, below = options.of(model, option), rarity.below(model, prob)
        out.append(Choice(model, table, key, who, tour, trip, option, took, prob, below))
    return out


def _about(
    run: OpenRun, part: Project, day: Day, table: str
) -> Mapping[int, tuple[tuple[int, ...], int | None, int | None]]:
    """The key of each row of the table -> the people it is about, its tour and its trip."""
    t = run.tables
    if table == HOUSEHOLDS:
        return {}
    if table == t.people:
        return {person: ((person,), None, None) for person in day.people}
    if table == t.tours:
        return {tour.id: (tour.who, tour.id, None) for tour in day.tours}
    if table == t.trips:
        return {trip.id: (trip.who, trip.tour, trip.id) for trip in day.trips.values()}
    rows, key = part.world.snapshot().columns(table, set()), run.decl.entities[table].key
    person, tour = (_one(part, rows, table, way) for way in (t.person_of(table), t.tour_of(table)))
    return {k: (() if p is None else (p,), o, None) for k, p, o in zip(rows[key], person, tour)}


def _one(part: Project, rows: pl.DataFrame, table: str, way: tuple[str, ...] | None) -> list[int | None]:
    """The key that each row reaches by these links; None where there are none."""
    if not way:
        return [None] * rows.height
    path = ".".join(way)
    found = rows[path] if len(way) == 1 else part.world.snapshot().path_values(table, rows, [path])[path]
    return found.to_list()
