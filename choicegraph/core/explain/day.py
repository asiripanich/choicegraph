"""A household's day: its people, their tours, the trips of each person in order, where they stay in between, and how many of
the household's cars are out.

What a day is read from has ActivitySim's names. A project that calls something else gives it the name here with a
derived column in entities.yaml:

    trips        depart         the hour it leaves
                 outbound       true on the way out of its tour, false on the way back
                 trip_num       1, 2, ... along the way out, and again along the way back
                 trip_mode      how it is made
                 purpose        what it is for
                 escort_participants  the children in the car, the same words on the driver's trip and on each child's
    tours        tour_type      what the tour is for
                 tour_category  atwork for one made from the workplace, during another tour
                 tour_mode
                 car            which of the household's cars it takes, from 1: it leaves again once it is back
    households   auto_ownership the cars it owns

Some derived columns of `trips` say what no model of a project chooses, so a project adds them for this:

    minutes      how long the trip takes, with the mode that was chosen; without it every trip is drawn ten minutes long
    uses_car     true for a trip that takes one of the household's cars away for certain; without it no car is counted
    clock        the hour at which its period begins, where the periods are not the hours of the day (core.explain.run_to_read)
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

import polars as pl

from ...data import key_text
from ..compare_results.row_kinds import CLOCK, DEPART
from ..packages.declarations import HOUSEHOLDS
from ..project import Project
from .departure_minutes import Leg, Placed, placed
from .run_to_read import OpenRun

OUTBOUND, NUMBER, MODE, PURPOSE = "outbound", "trip_num", "trip_mode", "purpose"
RIDERS = "escort_participants"
MINUTES, USES_CAR = "minutes", "uses_car"
KIND, CATEGORY, TOUR_MODE, CAR = "tour_type", "tour_category", "tour_mode", "car"
CARS = "auto_ownership"
HOME = "home"  # what a stay at home is for
FIRST, MIDNIGHT = 4 * 60, 24 * 60  # a day is drawn from four in the morning, or from its first trip, to midnight


@dataclass(frozen=True)
class Trip:
    id: int
    who: tuple[int, ...]  # the people who make it, by their keys
    tour: int | None
    origin: int | None
    destination: int | None
    hour: int | None  # as the run has it
    minutes: float | None
    mode: str | None
    purpose: str | None
    outbound: bool
    number: int
    uses_car: bool | None  # None: the project does not say
    clock: float | None  # the hour of the day at which its period begins; None: not known
    at: Placed | None = None
    riders: str | None = None  # the children in the car of an escort trip, the driver's or a child's own
    home: bool = False  # whether its purpose is home, by its name or by what `codes:` says of it


@dataclass(frozen=True)
class Tour:
    id: int
    who: tuple[int, ...]
    kind: str | None
    category: str | None
    mode: str | None
    zone: int | None  # where it goes
    parent: int | None  # the tour it is made from
    car: int | None = None  # which of the household's cars it takes; None or 0: none, or the project does not say


@dataclass(frozen=True)
class Stay:
    """From one trip to the next, in minutes after midnight."""

    start: int
    end: int
    zone: int | None
    purpose: str | None
    by: int | None = None  # the trip that ended there; None: where they are as the day begins


@dataclass
class Day:
    key: int
    people: list[int]
    zone: int | None  # where they live
    tours: list[Tour]
    trips: dict[int, Trip]
    order: dict[int, list[int]]  # person -> the trips they make, in order
    stays: dict[int, list[Stay]]  # person -> where they are; {} where the run has no hours of the day
    owned: int | None = None  # cars; None where the project does not say
    out: list[tuple[int, int, int]] | None = None  # [from, to, how many]: the cars that are away for certain
    notes: list[str] = field(default_factory=list)  # what is not there, and why


def read(run: OpenRun, part: Project) -> Day:
    """The day of the household whose rows `part` has."""
    t, notes, key = run.tables, list[str](), int(part._keys(HOUSEHOLDS)[0])
    people = [] if t.people is None else sorted(part._keys(t.people).to_list())
    zone = _home(run, part)
    tours = _tours(run, part)
    trips = _trips(run, part, {tour.id: tour for tour in tours}, notes)
    order = {person: _in_order(person, tours, trips) for person in people}
    legs = {k: Leg(round(x.clock * 60), x.minutes, run.lasts[x.clock]) for k, x in trips.items() if x.clock is not None}
    stays: dict[int, list[Stay]] = {}
    if t.trips is None:
        notes.append("this project has no trips from zone to zone, so there is no day to draw, only the choices")
    elif len(legs) == len(trips):
        times = placed(legs, [*order.values(), *_same_car(tours, trips)], _in_one_car(trips.values()))
        trips = {k: replace(trip, at=times[k]) for k, trip in trips.items()}
        stays = {person: _stays(zone, [trips[k] for k in order[person]], tours) for person in people}
    elif trips:
        notes.append(
            f"no time for {_named(set(trips) - set(legs))}: the run has no hour for it"
            if run.hours
            else "the periods of this run are not the hours of the day, so its trips have no time: a derived column "
            f"`{CLOCK}` on {t.trips} in entities.yaml says at what hour each period begins"
        )
    cars = run.rows(part, HOUSEHOLDS, (CARS,))
    owned = _int(cars[CARS][0]) if CARS in cars.columns else None
    known = not trips or any(trip.uses_car is not None for trip in trips.values())
    out = _cars_out(zone, tours, trips, order) if stays and known and owned is not None else None
    return Day(key, people, zone, tours, trips, order, stays, owned, out, notes)


# --------------------------------------------------------------------------- the rows
def _home(run: OpenRun, part: Project) -> int | None:
    if not run.tables.home:
        return None
    path = ".".join(run.tables.home)
    rows = part._following(HOUSEHOLDS, {path}) if "." in path else run.rows(part, HOUSEHOLDS)
    return _int(rows[path][0])


def _tours(run: OpenRun, part: Project) -> list[Tour]:
    t = run.tables
    if t.tours is None:
        return []
    rows = run.rows(part, t.tours, (KIND, CATEGORY, TOUR_MODE, CAR))
    party: dict[int, list[int]] = {}
    if t.party is not None:
        pairs = part.world.snapshot().links(f"{t.tours}.{t.party}")
        for tour, person in pairs.select("source", "target").sort("source", "target").iter_rows():
            party.setdefault(tour, []).append(person)
    person, zone, parent = t.link(t.tours, *(t.person_of(t.tours) or ())), t.link(t.tours, "destination"), t.parent
    out = []
    for row in rows.sort(rows.columns[0]).iter_rows(named=True):
        key = row[run.decl.entities[t.tours].key]
        own, over = _int(row.get(person or "")), _int(row.get(parent or ""))
        out.append(
            Tour(
                key,
                tuple(party.get(key) or ([] if own is None else [own])),
                _text(row.get(KIND)),
                _text(row.get(CATEGORY)),
                _text(row.get(TOUR_MODE)),
                _int(row.get(zone or "")),
                None if over == key else over,  # as some files say of a tour that has none
                _int(row.get(CAR)),
            )
        )
    return out


def _trips(run: OpenRun, part: Project, tours: Mapping[int, Tour], notes: list[str]) -> dict[int, Trip]:
    t = run.tables
    if t.trips is None:
        return {}
    rows = run.rows(part, t.trips, (DEPART, OUTBOUND, NUMBER, MODE, PURPOSE, RIDERS, USES_CAR))
    if MINUTES in run.decl.entities[t.trips].derived:  # on its own, as it reads the skims, which may be gone
        rows = _beside(rows, run.rows(part, t.trips, (MINUTES,), notes), MINUTES)
    elif rows.height and MINUTES not in rows.columns:
        notes.append(
            f"every trip is drawn ten minutes long: a derived column `{MINUTES}` on {t.trips} in entities.yaml says how "
            "long each takes"
        )
    key, tour = run.decl.entities[t.trips].key, next(iter(t.tour_of(t.trips) or ()), None)
    person = next(iter(t.person_of(t.trips) or ()), None) if tour is None else None
    codes = {} if (about := run.decl.entities[t.trips].attrs.get(PURPOSE)) is None else about.codes
    homes = {HOME, *(key_text(code) for code, said in codes.items() if str(said).lower() == HOME)}
    out, strange = {}, []
    for i, row in enumerate(rows.iter_rows(named=True)):
        of, own = _int(row.get(tour or "")), _int(row.get(person or ""))
        under = None if of is None else tours.get(of)
        who = under.who if under is not None else () if own is None else (own,)
        hour, minutes = _int(row.get(DEPART)), _number(row.get(MINUTES))
        if minutes is None or not 0 <= minutes <= MIDNIGHT:  # as skims may say where there is no way
            minutes = None
            strange += [row[key]] if row.get(MINUTES) is not None else []
        out[row[key]] = Trip(
            row[key],
            who,
            of,
            _int(row.get("origin")),
            _int(row.get("destination")),
            hour,
            minutes,
            _text(row.get(MODE)),
            _text(row.get(PURPOSE)),
            row.get(OUTBOUND) is None or bool(row[OUTBOUND]),  # 0 and 1 in some files
            i if row.get(NUMBER) is None else int(row[NUMBER]),
            row.get(USES_CAR),
            None if hour is None else run.hours.get(hour),
            riders=_text(row.get(RIDERS)) or None,
            home=(_text(row.get(PURPOSE)) or "").lower() in homes,
        )
    if strange:
        notes.append(f"no travel time for {_named(strange)}: `{MINUTES}` is no number from 0 to {MIDNIGHT} there")
    return out


def _beside(rows: pl.DataFrame, more: pl.DataFrame, name: str) -> pl.DataFrame:
    """The rows with a column of the same table read apart; without it when it could not be worked out."""
    return rows.with_columns(more[name]) if name in more.columns else rows


# --------------------------------------------------------------------------- the day of each person
def _in_order(person: int, tours: Sequence[Tour], trips: Mapping[int, Trip]) -> list[int]:
    """The trips that a person makes: their tours by the hour these begin, and a tour from the workplace between the two halves
    of the tour that it is made from."""
    mine = [trip for trip in trips.values() if person in trip.who]
    known = {tour.id for tour in tours}
    of: dict[int | None, list[Trip]] = {}
    for trip in mine:
        of.setdefault(trip.tour if trip.tour in known else None, []).append(trip)
    ours = [tour for tour in tours if tour.id in of]
    subs: dict[int, list[Tour]] = {}
    for tour in ours:
        if tour.parent in of:
            subs.setdefault(tour.parent or 0, []).append(tour)

    def when(tour: Tour) -> tuple:
        return _hours(tour, of[tour.id])

    def halves(tour: Tour) -> list[int]:
        legs = _legs(of[tour.id])
        during = [k for sub in sorted(subs.get(tour.id, ()), key=when) for k in halves(sub)]
        return [*(x.id for x in legs if x.outbound), *during, *(x.id for x in legs if not x.outbound)]

    main = sorted((tour for tour in ours if tour.parent not in of), key=when)
    loose = sorted(of.get(None, ()), key=lambda trip: (trip.hour or 0, trip.number, trip.id))  # under no tour
    return [*(k for tour in main for k in halves(tour)), *(trip.id for trip in loose)]


def _same_car(tours: Sequence[Tour], trips: Mapping[int, Trip]) -> list[tuple[int, int]]:
    """The trip that brings a car home and the one that takes it next, often another person's. The minutes have to know, or a
    car that comes home and leaves again in one hour may be drawn in two places."""
    of: dict[int, list[list[Trip]]] = {}
    for tour in sorted(tours, key=lambda tour: _hours(tour, trips.values())):
        its = _legs(trip for trip in trips.values() if trip.tour == tour.id)
        if tour.car and its:
            of.setdefault(tour.car, []).append(its)
    turns = [turn for its in of.values() for turn in zip(its, its[1:])]
    return [(back[-1].id, out[0].id) for back, out in turns if (back[-1].hour or 0) <= (out[0].hour or 0)]


def _in_one_car(trips: Iterable[Trip]) -> list[list[int]]:
    """The trips that are one ride: the driver's to a school, and that of each child in the car. The run has a trip for each
    of them, where a tour made together has one for all."""
    of: dict[tuple, list[int]] = {}
    for trip in trips:
        if trip.riders is not None:
            of.setdefault((trip.riders, trip.outbound, trip.clock, trip.destination), []).append(trip.id)
    return sorted(sorted(ride) for ride in of.values())


def _legs(trips: Iterable[Trip]) -> list[Trip]:
    """The trips of a tour, the way out before the way back."""
    return sorted(trips, key=lambda trip: (not trip.outbound, trip.number, trip.id))


def _hours(tour: Tour, trips: Iterable[Trip]) -> tuple[int, int, bool, int]:
    """What the tours of a household go by, one after another. Of two in the same hours, the one that only brings children home
    comes last: somebody has taken them there before."""
    its = [trip for trip in trips if trip.tour == tour.id]
    hours, ways = [trip.hour for trip in its if trip.hour is not None], {trip.outbound for trip in its if trip.riders}
    return min(hours, default=0), max(hours, default=0), ways == {False}, tour.id


def _stays(home: int | None, trips: Iterable[Trip], tours: Sequence[Tour]) -> list[Stay]:
    """Where a person is before, between and after their trips, and what for: what the trip that ended there was for."""
    each = {tour.id: tour for tour in tours}
    out = list[Stay]()
    since, zone = FIRST, home
    purpose: str | None = HOME
    by: int | None = None
    for trip in trips:
        assert trip.at is not None
        out.append(Stay(min(since, trip.at.leave), trip.at.leave, zone, purpose, by))
        since, zone, by = trip.at.arrive, trip.destination, trip.id
        tour = None if trip.tour is None else each.get(trip.tour)
        # the purpose of a trip to the end of a tour from work only says that it is such a tour
        purpose = tour.kind if tour is not None and trip.purpose == tour.category else trip.purpose
    return [*out, Stay(since, max(since, MIDNIGHT), zone, purpose, by)]


def _cars_out(
    home: int | None, tours: Sequence[Tour], trips: Mapping[int, Trip], order: Mapping[int, Sequence[int]]
) -> list[tuple[int, int, int]]:
    """How many of the household's cars are away, from when to when. A tour with a trip that takes one has it from its first
    trip to its last, parked or not; a tour from the workplace goes with the car that is there. Trips that are under no tour
    are one from when a person leaves home until they are back."""
    known = {tour.id for tour in tours}
    outings = [[x for x in trips.values() if x.tour == tour.id] for tour in tours if tour.parent not in known]
    for day in order.values():
        loose = [trips[k] for k in day if trips[k].tour not in known]
        while loose:
            back = next((n for n, trip in enumerate(loose, 1) if trip.destination == home), len(loose))
            outings.append(loose[:back])
            loose = loose[back:]
    away: list[tuple[int, int]] = []
    for its in outings:
        if any(trip.uses_car for trip in its):
            away.append((min(x.at.leave for x in its if x.at), max(x.at.arrive for x in its if x.at)))
    out = list[tuple[int, int, int]]()
    ends = sorted({minute for span in away for minute in span})
    for a, b in zip(ends, ends[1:]):
        n = sum(start <= a and b <= end for start, end in away)
        if n and out and out[-1][1:] == (a, n):
            out[-1] = (out[-1][0], b, n)
        elif n:
            out.append((a, b, n))
    return out


# --------------------------------------------------------------------------- values
def _int(value: object) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _number(value: object) -> float | None:
    if isinstance(value, int | float) and math.isfinite(value):
        return float(value)
    return None


def _named(trips: Collection[int]) -> str:
    """trip 12, or trips 12, 15, 17: the first five."""
    return f"{'trip' if len(trips) == 1 else 'trips'} {', '.join(map(str, sorted(trips)[:5]))}"


def _text(value: object) -> str | None:
    return None if value is None else key_text(value)
