"""A household's day read out of a saved run (core.explain): its people, the trips of each in their order and at their minute, and
where everybody is in between. tests/test_explain_every_choice.py has the choices behind it."""

import random
from pathlib import Path

import polars as pl
import pytest

import cdap_project
import choicegraph
import dashboard_project
import day_project
from choicegraph.cli import main as cli
from choicegraph.core.explain.choices import WHEN
from choicegraph.core.explain.day import Day, Stay, read
from choicegraph.core.explain.departure_minutes import STAY, Leg, Placed, placed
from choicegraph.core.explain.run_to_read import OpenRun
from choicegraph.core.result_tables.day_tables import Tables
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from day_project import (
    AT_HOME,
    FAMILY,
    MADE_UP,
    NO_HOUR,
    NO_ZONE,
    ONE_HOUR,
    TWO_TOURS,
    another,
    chosen_by,
    rows_of,
    trips_alone,
    wrong_with,
)
from projects import rewrite, write_project

MINUTES = "      minutes: skim('MINUTES', 'ALL', origin, destination)\n"


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    return day_project.run(day_project.make(tmp_path_factory.mktemp("day") / "project"))


@pytest.fixture(scope="module")
def run(folder) -> OpenRun:
    return OpenRun(folder)


def day_of(run: OpenRun, household: int) -> Day:
    return read(run, run.household(household))


def at(day: Day, trip: int) -> Placed:
    """When a trip leaves and arrives."""
    found = day.trips[trip].at
    assert found is not None
    return found


# --------------------------------------------------------------------------- the tables
def test_the_tables_are_told_by_how_they_hang_together(run):
    t = run.tables
    assert (t.people, t.tours, t.trips, t.zones, t.home) == ("persons", "tours", "trips", "zones", ("home_zone",))
    assert (t.party, t.parent) == ("participants", "parent_tour")
    assert t.person_of("persons") == () and t.person_of("trips") == ("tour", "person")
    assert t.tour_of("tours") == () and t.tour_of("trips") == ("tour",)
    assert t.person_of("households") is None and t.tour_of("persons") is None


HOMES = """
entities:
  zones: {key: zone_id}
  parcels: {key: parcel_id, links: {zone: {to: zones}}}
  dwellings: {key: dwelling_id, links: {parcel: {to: parcels}}}
  households: {key: household_id, links: {home: {to: dwellings}}}
  members: {key: member_id, links: {household: {to: households}}}
  journeys: {key: journey_id, links: {member: {to: members}, origin: {to: zones}, destination: {to: zones}}}
"""


def test_a_home_is_found_through_a_dwelling_and_its_parcel_and_trips_need_no_tours(tmp_path):
    t = Tables.of(ProjectDecl.load(write_project(tmp_path, "", HOMES)).declarations())
    assert (t.people, t.tours, t.trips, t.zones) == ("members", None, "journeys", "zones")
    assert t.home == ("home", "parcel", "zone")
    assert t.party is None and t.parent is None and t.tour_of("journeys") is None


def test_a_project_whose_trips_go_nowhere_has_people_and_no_day(tmp_path):
    t = Tables.of(ProjectDecl.load(dashboard_project.make(tmp_path)).declarations())
    assert (t.people, t.tours, t.trips, t.zones, t.home) == ("persons", None, None, "zones", ("home_zone",))


def test_a_run_without_households_is_refused(tmp_path):
    entities = "entities:\n  firms: {key: firm_id}\n"
    data = "import polars as pl\n\ndef build(world, **_):\n    world.add('firms', pl.DataFrame({'firm_id': [1]}))\n"
    folder = day_project.run(write_project(tmp_path, data, entities, project="seed: 1\n"))
    with pytest.raises(SpecError, match="base: this project has no table of households to look at"):
        OpenRun(folder)


# --------------------------------------------------------------------------- the minutes of a trip
def test_no_random_day_has_two_trips_at_once_or_one_outside_its_hour():
    """Up to 14 trips of up to four people, alone or together, with every length and slot."""
    for seed in range(400):
        r = random.Random(seed)
        slot, people = r.choice([15, 30, 60, 60, 180]), [list[int]() for _ in range(r.randint(1, 4))]
        legs, key = dict[int, Leg](), 0
        for hour in sorted(r.randrange(240 // slot, 1440 // slot) for _ in range(r.randint(1, 14))):
            key += r.randint(1, 50)
            legs[key] = Leg(hour * slot, r.choice([None, r.uniform(0, 5), r.uniform(5, 40), r.uniform(40, 200)]), slot)
            for its in [p for p in people if r.random() < 0.5] or [r.choice(people)]:
                its.append(key)
        at = placed(legs, people)
        assert at == placed(dict(reversed(legs.items())), people[::-1]), "the order of the rows says nothing"
        could = {k: float(leg.start) for k, leg in legs.items()}  # the first minute that those before it leave free
        for a, b in [pair for _ in legs for its in people for pair in zip(its, its[1:])]:
            assert at[b].leave >= at[a].arrive + STAY, (seed, a, b)
            could[b] = max(could[b], could[a] + at[a].arrive - at[a].leave + STAY)
        for k, leg in legs.items():
            leave, arrive, over = at[k].leave, at[k].arrive, leg.start + leg.slot
            assert leg.start <= leave and at[k].late == (leave >= over) == (could[k] > over - 1), (seed, k)
            assert arrive > leave and (leg.takes is None or abs(arrive - leave - max(1, leg.takes)) <= 0.5), (seed, k)


def test_who_rides_in_one_car_leaves_and_arrives_at_one_minute():
    """However many trips the driver and the children have in that hour, before the ride and after it."""
    for seed in range(200):
        r = random.Random(seed)
        legs, days, rides = dict[int, Leg](), [list[int]() for _ in range(3)], list[list[int]]()
        for hour in sorted(r.choices(range(6, 20), k=8)):
            who = r.sample(days, r.choice([1, 1, 2, 3]))
            ride = r.sample(range(len(legs), len(legs) + 3), len(who))  # a trip for each of them, in any order
            legs |= {
                k: Leg(60 * hour, r.choice([None, 12.0]) if len(who) == 1 else 25.0)
                for k in range(len(legs), len(legs) + 3)
            }
            for day, key in zip(who, ride):
                day.append(key)
            rides.append(ride)
        at = placed(legs, days, rides)
        assert all(len({at[key] for key in ride}) == 1 for ride in rides), seed
        assert all(at[b].leave >= at[a].arrive + STAY for day in days for a, b in zip(day, day[1:])), seed


def test_rides_that_no_car_can_make_at_once_stay_apart():
    """Two trips that somebody makes one after the other, or that others make in turns."""
    legs = {k: Leg(8 * 60, 10.0) for k in range(4)}
    assert placed(legs, [[0, 1], [2, 3]], [[0, 1]]) == placed(legs, [[0, 1], [2, 3]])
    at = placed(
        legs, [[0, 1], [2, 3]], [[0, 3], [1, 2]]
    )  # the first of one is the last of the other, and the other way round
    assert at[0] == at[3] and at[1].leave >= at[0].arrive + STAY and at[3].leave >= at[2].arrive + STAY


def test_trips_of_no_known_length_all_fit_into_their_hour():
    for n in (3, 6, 11):
        at = placed({k: Leg(8 * 60) for k in range(n)}, [list(range(n))])
        assert not any(x.late for x in at.values()), n
        assert all(x.arrive - x.leave == 10 for x in at.values()) == (n <= 3), n  # ten minutes while there is room


# --------------------------------------------------------------------------- a day
def test_a_day_holds_together(run):
    for household in (FAMILY, ONE_HOUR, TWO_TOURS, NO_ZONE, AT_HOME, *range(MADE_UP, MADE_UP + 40, 8)):
        day = day_of(run, household)
        assert day.key == household and set(day.order) == set(day.stays) == set(day.people)
        assert wrong_with(day) == [] and day.notes == [], household
        for person, stays in day.stays.items():
            assert stays[0].start == 4 * 60 and stays[-1].end >= 24 * 60, person
            assert stays[0].purpose == "home"


def test_a_person_goes_from_trip_to_trip_with_the_lunch_inside_the_day_at_work(run):
    day = day_of(run, FAMILY)
    assert day.people == [71, 72, 73] and day.zone == 11
    assert day.order[71] == [7101, 7111, 7112, 7102, 7103, 7001, 7002]
    # the trip to lunch says "atwork": what for is what its tour is for
    assert [(stay.zone, stay.purpose, stay.by) for stay in day.stays[71]] == [
        (11, "home", None),
        (12, "work", 7101),
        (14, "eat", 7111),
        (12, "work", 7112),
        (13, "shop", 7102),
        (11, "home", 7103),
        (15, "social", 7001),
        (11, "home", 7002),
    ]
    assert day.order[72] == [7201, 7202, 7001, 7002] and day.order[73] == [7301, 7302, 7001, 7002]


def test_who_goes_together_and_what_the_tours_are(run):
    day = day_of(run, FAMILY)
    together = {k: trip.who for k, trip in day.trips.items() if len(trip.who) > 1}
    assert together == {7001: (71, 72, 73), 7002: (71, 72, 73)}
    tours = {tour.id: tour for tour in day.tours}
    assert tours[700].who == (71, 72, 73) and tours[710].who == (71,)
    assert {k: tour.parent for k, tour in tours.items() if tour.parent is not None} == {711: 710}
    assert (tours[710].kind, tours[710].category, tours[710].zone) == ("work", "mandatory", 12)
    trip = day.trips[7102]
    assert (trip.tour, trip.origin, trip.destination, trip.hour, trip.outbound, trip.number) == (
        710,
        12,
        13,
        17,
        False,
        1,
    )
    assert (trip.mode, trip.purpose, trip.uses_car, trip.clock) == ("CAR", "shop", True, 17.0)
    assert trip.minutes == pytest.approx(10 + 2 * 4)  # as the skims have it: the zones are four apart


def test_the_tours_of_a_person_go_by_their_hours_and_not_by_their_numbers(run):
    assert day_of(run, TWO_TOURS).order[91] == [9111, 9112, 9101, 9102]  # tour 911 is before tour 910


def test_trips_that_have_no_room_in_their_hour_are_late(run):
    day = day_of(run, ONE_HOUR)
    assert day.order[31] == [3101, 3102, 3103, 3104, 3105, 3106] and {trip.hour for trip in day.trips.values()} == {9}
    assert [at(day, k).late for k in day.order[31]] == [False, False, False, True, True, True]
    assert at(day, 3104).leave == at(day, 3103).arrive + STAY  # as soon as they can


def test_a_household_that_stays_at_home_and_one_that_lives_nowhere(run):
    day = day_of(run, AT_HOME)
    assert day.trips == {} and day.order == {51: []} and day.stays == {51: [Stay(240, 1440, 13, "home")]}
    assert day.owned == 0 and day.out == []
    day = day_of(run, NO_ZONE)
    assert day.zone is None and day.stays == {61: [Stay(240, 1440, None, "home")]}


def test_a_trip_without_an_hour_leaves_the_day_without_times(run):
    day = day_of(run, NO_HOUR)
    assert day.stays == {} and day.out is None and [trip.at for trip in day.trips.values()] == [None, None]
    assert day.notes == ["no time for trip 4101: the run has no hour for it"]
    assert day.order == {41: [4101, 4102]}


def test_the_cars_that_are_away_minute_by_minute(run):
    for household in (FAMILY, *range(MADE_UP, MADE_UP + 40, 8)):
        check_the_cars_away(day_of(run, household))


def check_the_cars_away(day: Day) -> None:
    spans = []  # a car is away from the first trip of a tour that takes it to the last
    for tour in day.tours:
        its = [trip for trip in day.trips.values() if trip.tour == tour.id]
        if tour.parent is None and any(trip.mode == "CAR" for trip in its):
            spans.append((min(at(day, trip.id).leave for trip in its), max(at(day, trip.id).arrive for trip in its)))
    assert day.out is not None
    for minute in range(24 * 60):
        away = sum(a <= minute < b for a, b in spans)
        assert next((n for a, b, n in day.out if a <= minute < b), 0) == away, minute
    assert all(n > 0 for *_, n in day.out)


def test_a_car_is_back_before_somebody_else_takes_it(folder):
    """Where the tours say that they share one (`car`): the shopping leaves in the hour in which the worker comes home."""

    def day(name: str, car: str) -> Day:
        links = "      parent_tour: {to: tours, missing: ok}\n"
        run = another(folder, name, entities=(links, f"{links}    derived:\n      car: {car}\n"))
        rewrite(run / "state/world/entity/trips.parquet", lambda df: df.with_columns(depart=later(df["depart"].dtype)))
        return day_of(OpenRun(run), FAMILY)

    def later(as_: pl.DataType) -> pl.Expr:
        trip = pl.col("trip_id")
        return pl.when(trip == 7201).then(17).when(trip == 7202).then(18).otherwise("depart").cast(as_)

    two, one = day("two", "where(tour_id == 720, 2, 1)"), day("one", "where(tour_category == 'atwork', 0, 1)")
    assert at(two, 7201).leave < at(two, 7103).arrive  # each with a car of their own
    assert at(one, 7201).leave >= at(one, 7103).arrive + STAY and wrong_with(one) == []


def with_riders(folder: Path, name: str, riders: str, hour: int, *trips: int) -> OpenRun:
    """A copy of the run with the children in the car of its trips, and with these trips in this hour."""
    derived = f"{MINUTES}      escort_participants: {riders}\n"
    run = another(folder, name, entities=(MINUTES, derived))
    depart = pl.when(pl.col("trip_id").is_in(trips)).then(hour).otherwise("depart")
    file = run / "state/world/entity/trips.parquet"
    rewrite(file, lambda df: df.with_columns(depart=depart.cast(df["depart"].dtype)))
    return OpenRun(run)


def test_a_child_who_is_driven_leaves_and_arrives_with_the_driver(folder):
    """The run has a trip for each of them, and nothing but the children in the car says that it is one ride."""
    apart = day_of(with_riders(folder, "apart", "where(trip_id < 0, '73', '')", 15, 7202, 7302), FAMILY)
    assert at(apart, 7202) != at(apart, 7302)
    ride = day_of(with_riders(folder, "ride", "where(trip_id in [7202, 7302], '73', '')", 15, 7202, 7302), FAMILY)
    assert at(ride, 7202) == at(ride, 7302) and wrong_with(ride) == []
    assert ride.stays[72][2].start == ride.stays[73][2].start == at(ride, 7202).arrive
    check_the_cars_away(ride)


def test_who_brings_children_home_in_the_hour_of_another_tour_does_it_last(folder):
    run = with_riders(folder, "last", "where(trip_id == 9102, '73', '')", 14, 9111, 9112, 9101, 9102)
    assert day_of(run, TWO_TOURS).order[91] == [9111, 9112, 9101, 9102]
    run = with_riders(folder, "first", "where(trip_id == 9112, '73', '')", 14, 9111, 9112, 9101, 9102)
    assert day_of(run, TWO_TOURS).order[91] == [9101, 9102, 9111, 9112]


def test_a_household_read_on_its_own_is_that_of_the_whole_run(folder, run):
    """A household read on its own has the rows, the columns that choices and formulas made, the links and the choices of the
    same household in the whole run."""
    whole = choicegraph.load(folder)
    for household in (FAMILY, NO_ZONE, MADE_UP + 3):
        part, rows = run.household(household), rows_of(whole, household)
        for table, expected in rows.items():
            assert part.view(table).select(expected.columns).equals(expected), table
        pairs = (
            whole.world.snapshot()
            .links("tours.participants")
            .filter(pl.col("source").is_in(rows["tours"]["tour_id"].implode()))
        )
        assert part.world.snapshot().links("tours.participants").equals(pairs)
        for model, info in whole.log.models.items():
            keys = rows[info.chooser][whole.declarations.entities[info.chooser].key]
            its = whole.log.choices(model).filter(pl.col("key").is_in(keys.implode()))
            assert part.log.choices(model).equals(its), model


def test_the_tables_of_no_household_are_read_once_for_all_of_them(folder):
    """A table of a million jobs would else be in memory for each household that is open."""
    run = OpenRun(folder)
    one, two = (run.household(key).world._rows for key in (FAMILY, AT_HOME))
    assert one["zones"] is two["zones"] and one["persons"] is not two["persons"]


@pytest.mark.slow
def test_a_run_in_blocks_has_the_same_households(folder):
    """Its blocks of households run one beside the other, and their tables are put together."""
    root = folder.parents[1]
    assert cli(["run", str(root), "--name", "blocks", "--blocks", "3", "--no-compile", "-q"]) in (0, None)
    whole, blocks = OpenRun(folder), OpenRun(root / "runs" / "blocks")
    for household in (FAMILY, AT_HOME, NO_HOUR, *range(MADE_UP, MADE_UP + 40, 3)):
        assert chosen_by(blocks, household) == chosen_by(whole, household)


# --------------------------------------------------------------------------- a run that says less, or something else
def test_a_run_without_minutes_or_cars_draws_ten_minutes_and_says_so(folder):
    lines = MINUTES + "      uses_car: trip_mode == 'CAR'\n"
    run = OpenRun(another(folder, "bare", entities=(lines, "      late: depart > 20\n")))
    day = day_of(run, FAMILY)
    assert {at(day, k).arrive - at(day, k).leave for k in day.trips} == {10} and wrong_with(day) == []
    assert day.notes == [
        "every trip is drawn ten minutes long: a derived column `minutes` on trips in entities.yaml says how long each takes"
    ]
    assert day.out is None and day.owned == 2
    day = day_of(run, ONE_HOUR)
    assert not any(at(day, k).late for k in day.trips)  # six in an hour are drawn shorter


def test_trips_that_are_under_no_tour_with_their_minutes_in_a_plain_column(tmp_path):
    """They go by their hour and their number in the day, and a car is away until the one who took it is home again."""
    day = day_of(OpenRun(trips_alone(tmp_path)), 1)
    assert day.order == {1: [21, 23, 22], 2: [24, 25]} and wrong_with(day) == []
    assert day.owned == 2 and day.out == [(at(day, 21).leave, at(day, 22).arrive, 1)]
    assert at(day, 21).arrive - at(day, 21).leave == 20 and day.notes == []


def test_minutes_that_make_no_sense_are_not_known(folder):
    """As skims may have them for two zones without a way from one to the other: infinite, too many, or below nothing."""
    minutes = (
        "where(origin.zone_id == 11, 10 / (origin.jobs * 0), where(origin.zone_id == 12, 999999, 0 - origin.jobs))"
    )
    run = OpenRun(another(folder, "senseless", entities=(MINUTES, f"      minutes: {minutes}\n")))
    day = day_of(run, FAMILY)
    assert {trip.origin for trip in day.trips.values()} >= {11, 12, 13}
    assert {trip.minutes for trip in day.trips.values()} == {None} and wrong_with(day) == []
    assert len(day.notes) == 1 and "7001, 7002" in day.notes[0]


def test_a_project_without_trips_has_choices_and_no_day(tmp_path):
    """Nobody is drawn at home all day, as nothing says so."""
    run = OpenRun(day_project.run(cdap_project.make(tmp_path / "project")))
    homes = run.columns.stored("households", "household_id")
    assert homes is not None
    day, chosen = chosen_by(run, homes[0])
    assert day.people and chosen and (day.trips, day.stays, day.out) == ({}, {}, None)
    assert len(day.notes) == 1 and "no trips" in day.notes[0]


HALVES = {"models/tour_scheduling": ("start: 5..23, end: start..23", "start: 5..47, end: start..47")}


def test_a_run_whose_periods_are_not_hours_has_no_times_until_it_says_when_they_begin(folder):
    day = day_of(OpenRun(another(folder, "halves", **HALVES)), FAMILY)
    assert day.stays == {} and day.order[71] == [7101, 7111, 7112, 7102, 7103, 7001, 7002]
    assert (
        len(day.notes) == 1 and "`clock` on trips in entities.yaml says at what hour each period begins" in day.notes[0]
    )
    clock = (MINUTES, f"{MINUTES}      clock: 4 + depart / 2\n")
    run = OpenRun(another(folder, "halves_said", entities=clock, **HALVES))
    day = day_of(run, FAMILY)
    assert day.notes == [] and wrong_with(day, slot=30) == []
    assert day.trips[7101].clock == 8.0 and day.trips[7001].clock == 13.5
    windows = [(start, end) for start in range(5, 48) for end in range(start, 48)]  # what the options are now
    its = next(c for c in chosen_by(run, FAMILY)[1] if c.key == 710 and c.kind == WHEN)
    assert its.took.hours == tuple(4 + period / 2 for period in windows[its.option])


def test_five_parts_of_a_day_are_no_hours_either(folder):
    """Their numbers could be those of the hours from one to five in the morning."""
    parts = {"models/tour_scheduling": ("start: 5..23, end: start..23", "start: 1..5, end: start..5")}
    day = day_of(OpenRun(another(folder, "parts", **parts)), FAMILY)
    assert day.stays == {} and "the periods of this run are not the hours of the day" in day.notes[0]


def test_the_periods_of_a_day_may_have_different_lengths(folder):
    """Some models have five: here one from six, one from nine and one from four in the afternoon."""
    clock = "where(depart < 9, 6, where(depart < 16, 9, 16))"
    run = OpenRun(another(folder, "five", entities=(MINUTES, f"{MINUTES}      clock: {clock}\n")))
    day = day_of(run, FAMILY)
    assert not any(at(day, k).late for k in day.trips) and wrong_with(day, {6: 180, 9: 420, 16: 420}) == []


def test_a_clock_that_leaves_periods_out(folder):
    clock = "where(depart > 8, depart, 0 / 0)"
    run = OpenRun(another(folder, "from_nine", entities=(MINUTES, f"{MINUTES}      clock: {clock}\n")))
    assert day_of(run, FAMILY).notes == ["no time for trips 7101, 7301: the run has no hour for it"]
    assert wrong_with(day_of(run, ONE_HOUR)) == [] and day_of(run, ONE_HOUR).notes == []
    run = OpenRun(another(folder, "never", entities=(MINUTES, f"{MINUTES}      clock: 24 / (depart * 0)\n")))
    assert day_of(run, FAMILY).stays == {}


@pytest.mark.parametrize("name, clock", [("number", "depart + trip_num"), ("text", "\"'nine'\"")])
def test_a_clock_that_says_no_hour_from_the_period_alone_is_refused(folder, name, clock):
    run = OpenRun(another(folder, name, entities=(MINUTES, f"{MINUTES}      clock: {clock}\n")))
    with pytest.raises(SpecError, match="clock of trips says at what hour each period begins, from depart alone"):
        day_of(run, FAMILY)
