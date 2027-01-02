"""Every choice behind a household's day, from the choice log, in the order the run made them."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

import polars as pl

from ..packages.declarations import HOUSEHOLDS
from ..project import Project
from .day import MODE, TOUR_MODE, Day, Trip
from .how_unusual import Rarity
from .option_names import Option, Options
from .run_to_read import OpenRun

ONLY = 0.9995  # a chance above this: there was nothing else to choose
WHERE, WHEN, HOW, WHAT = "where", "when", "how", "what"  # what a choice is about


@dataclass(frozen=True)
class Choice:
    model: str  # its name in the choice log
    key: int  # of the row that chose
    who: tuple[int, ...]  # the people it is about; (): the household as one
    tour: int | None
    trip: int | None
    option: int  # as the log has it
    took: Option
    chance: float
    below: float  # the share of the model's choices in the run that had a higher chance (core.explain.how_unusual)
    now: Option | None = None  # what the run ended with in its place, where a later step changed it (Options.now)
    by: tuple[str, ...] = ()  # the steps that may have done it, in the order of the run

    @property
    def ended(self) -> Option:
        """What the run ended with."""
        return self.now or self.took

    @property
    def kind(self) -> str:
        if self.took.zone is not None:
            return WHERE
        if self.took.hours is not None:
            return WHEN
        return HOW if self.took.column in (MODE, TOUR_MODE) else WHAT


@dataclass(frozen=True)
class Behind:
    """The choices that a trip comes from; None where the log has none. where: the place it goes to."""

    where: Choice | None
    when: Choice | None
    how: Choice | None


def of_household(run: OpenRun, part: Project, day: Day, options: Options, rarity: Rarity) -> list[Choice]:
    """The household's choices. day: of the same household."""
    log = part.log
    about = {table: _about(run, part, day, table) for table in run.tables.tree}
    ended = dict[str, dict[int, dict[str, object]]]()  # the rows of each table, as the run ended with them
    out = []
    for model, info in log.models.items():
        if info.chooser not in about:
            continue
        if info.chooser not in ended:
            key_of = run.decl.entities[info.chooser].key
            ended[info.chooser] = {row[key_of]: row for row in run.rows(part, info.chooser).iter_rows(named=True)}
        rows = log.choices(model, columns=["key", "option", "prob"])
        # a model that chose again in a later iteration has its last choice
        for key, option, prob in rows.unique("key", keep="last", maintain_order=True).iter_rows():
            who, tour, trip = about[info.chooser].get(key, ((), None, None))
            took, now = options.of(model, option), options.now(model, option, ended[info.chooser].get(key, {}))
            out.append(Choice(model, key, who, tour, trip, option, took, prob, rarity.below(model, prob), now))
    return _with_who_changed_them(out, options)


def _with_who_changed_them(chosen: Sequence[Choice], options: Options) -> list[Choice]:
    """The choices, each that a later step changed with the steps that may have done it: most often there is one."""
    if all(c.now is None for c in chosen):
        return [*chosen]
    chose = {(step.label, c.key) for c in chosen if (step := options.step(c.model)) is not None}

    def by(c: Choice) -> tuple[str, ...]:
        found = options.changers(c.model)
        return tuple(dict.fromkeys(label for label, own in found if not own or (label, c.key) in chose))

    return [c if c.now is None else replace(c, by=by(c)) for c in chosen]


def behind(day: Day, choices: Sequence[Choice]) -> dict[int, Behind]:
    """trip -> the choices that say where it goes, when it leaves and how it is made. Each is the trip's own, or its tour's, or,
    of a place one goes to every day, the person's; who takes a child to school goes where the child does. A trip home goes to no
    place that was chosen."""
    own, tours, people = dict[tuple, Choice](), dict[tuple, Choice](), dict[tuple, Choice]()
    anybody = dict[int, Choice]()  # a place -> who goes there every day
    for c in choices:
        if c.trip is not None:
            own[c.kind, c.trip] = c
        elif c.tour is not None:
            tours[c.kind, c.tour] = c
        elif (zone := c.ended.zone) is not None:
            people.update({(person, zone): c for person in c.who})
            anybody.setdefault(zone, c)

    def where(trip: Trip) -> Choice | None:
        if trip.destination == day.zone and (trip.purpose is None or trip.home):
            return None
        if trip.destination is None:
            return None
        usual = (people.get((person, trip.destination)) for person in trip.who)
        its, of = own.get((WHERE, trip.id)), tours.get((WHERE, trip.tour))
        return _that(trip.destination, (its, of, *usual, anybody.get(trip.destination)))

    def when(trip: Trip) -> Choice | None:
        its, of = own.get((WHEN, trip.id)), tours.get((WHEN, trip.tour))
        if of is not None and not _holds(of, trip):  # the tour was moved since, to take a child to school
            of = None
        return its if its is not None and (its.chance < ONLY or of is None) else of

    def how(trip: Trip) -> Choice | None:
        its = own.get((HOW, trip.id))
        if its is None:
            return tours.get((HOW, trip.tour))
        # one that a later step changed says so itself; without that word it is no reason for another mode
        return its if trip.mode in (None, its.ended.value) else None

    return {k: Behind(where(trip), when(trip), how(trip)) for k, trip in day.trips.items()}


def _holds(c: Choice, trip: Trip) -> bool:
    """Whether the hours that a tour chose are those of its trip."""
    hours = c.ended.hours
    return trip.clock is None or hours is None or hours[0] <= trip.clock <= hours[-1]


def _that(zone: int, choices: Iterable[Choice | None]) -> Choice | None:
    return next((c for c in choices if c is not None and c.ended.zone == zone), None)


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
