"""Every choice behind a household's day (core.explain): which there are, what each took, how a trip leads to them, how unusual one
is among the choices of its model, and the list of households that begins with the rarest."""

import shutil
from collections import Counter, defaultdict
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import pytest

import choicegraph
import day_project
from choicegraph.core.explain import find_households, how_unusual
from choicegraph.core.explain.choices import HOW, WHAT, WHEN, WHERE, Choice, behind
from choicegraph.core.explain.day import Day, Trip
from choicegraph.core.explain.find_households import NUMBER, RARE, TRIPS, Finder
from choicegraph.core.explain.how_unusual import Rarity
from choicegraph.core.explain.option_names import Option, Options
from choicegraph.core.explain.run_to_read import OpenRun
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
)
from projects import rewrite

EVERYBODY = [ONE_HOUR, NO_HOUR, AT_HOME, NO_ZONE, FAMILY, TWO_TOURS, *range(MADE_UP, MADE_UP + 40)]


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    return day_project.run(day_project.make(tmp_path_factory.mktemp("choices") / "project"))


@pytest.fixture(scope="module")
def run(folder) -> OpenRun:
    return OpenRun(folder)


@pytest.fixture(scope="module")
def whole(folder):
    """The same run as anybody loads it, with every household."""
    return choicegraph.load(folder)


# --------------------------------------------------------------------------- the choices
def test_every_choice_of_a_household_is_there_in_the_order_of_the_run_and_only_its_own(run, whole):
    models = list(whole.log.models)
    assert models == ["auto_ownership", "workplace_location", "tour_scheduling", "tour_mode_choice", "trip_mode_choice"]
    seen = 0
    for household in (FAMILY, AT_HOME, NO_ZONE, NO_HOUR, *range(MADE_UP, MADE_UP + 40, 5)):
        rows, expected = rows_of(whole, household), []
        for model in models:
            table = whole.log.models[model].chooser
            keys = rows[table][whole.declarations.entities[table].key].to_list()
            log = whole.log.choices(model).select("key", "option", "prob").iter_rows()
            expected += [(model, *row) for row in log if row[0] in keys]
        _, chosen = chosen_by(run, household)
        assert [(c.model, c.key, c.option, c.chance) for c in chosen] == expected
        assert all(c.now is None for c in chosen)  # no step changed any since
        seen += len(expected)
    assert seen > 100


def test_what_a_choice_took_and_whom_it_is_about(run):
    _, chosen = chosen_by(run, FAMILY)
    by = {(c.model, c.key): c for c in chosen}
    column = "auto_ownership"
    assert by["auto_ownership", 7].took == Option(value="2", column=column) and by["auto_ownership", 7].kind == WHAT
    assert by["workplace_location", 71].took == Option(zone=12) and by["workplace_location", 71].kind == WHERE
    assert by["tour_scheduling", 710].took == Option(hours=(8.0, 17.0)) and by["tour_scheduling", 710].kind == WHEN
    assert by["trip_mode_choice", 7111].took == Option(value="WALK", column="trip_mode")
    assert by["tour_mode_choice", 700].kind == by["trip_mode_choice", 7111].kind == HOW
    about = {key: (c.who, c.tour, c.trip) for key, c in by.items()}
    assert about["auto_ownership", 7] == ((), None, None) and about["workplace_location", 71] == ((71,), None, None)
    assert about["tour_mode_choice", 700] == ((71, 72, 73), 700, None)
    assert about["trip_mode_choice", 7001] == ((71, 72, 73), 700, 7001)
    assert about["trip_mode_choice", 7111] == ((71,), 711, 7111)


def test_a_trip_leads_to_the_three_choices_behind_it(run):
    day, chosen = chosen_by(run, FAMILY)
    why = {
        k: tuple(None if c is None else (c.model, c.key) for c in (w.where, w.when, w.how))
        for k, w in behind(day, chosen).items()
    }
    work, hours = ("workplace_location", 71), ("tour_scheduling", 710)
    assert why[7101] == (work, hours, ("trip_mode_choice", 7101))
    assert why[7102] == (None, hours, ("trip_mode_choice", 7102))  # nothing chose the shop on the way
    assert why[7103] == (None, hours, ("trip_mode_choice", 7103))  # home is no place that was chosen
    assert why[7112] == (work, None, ("trip_mode_choice", 7112))  # back to work from lunch
    assert why[7001] == (None, None, ("trip_mode_choice", 7001))


def trip(
    key: int, to: int, tour: int | None = 10, hour: int = 8, mode: str | None = None, purpose: str | None = None
) -> Trip:
    return Trip(key, (1,), tour, 1, to, hour, None, mode, purpose, True, 1, None, float(hour), home=purpose == "home")


def picked(model: str, took: Option, tour: int | None = None, trip: int | None = None, who=(1,), chance=0.4) -> Choice:
    key = trip or tour or who[0]
    return Choice(model, key, who, tour, trip, 0, took, chance, 0.0)


@pytest.mark.parametrize(
    "to, purpose, chosen, where",
    [
        (5, None, ["person", "tour", "own"], "own"),
        (5, None, ["person", "tour"], "tour"),
        (5, None, ["person"], "person"),
        (6, None, ["person", "tour", "own"], None),  # another place than any of them took
        (1, None, ["home"], None),  # where one lives, whatever was chosen
        (1, "home", ["home"], None),
        (1, "work", ["home"], "home"),  # who works in the zone they live in goes to work all the same
        (5, None, [], None),
    ],
)
def test_the_choice_of_a_place_is_the_trips_own_or_its_tours_or_the_persons(to, purpose, chosen, where):
    at = {
        "own": picked("own", Option(zone=5), 10, 100),
        "tour": picked("tour", Option(zone=5), 10),
        "person": picked("person", Option(zone=5)),
        "home": picked("home", Option(zone=1)),
    }
    day = Day(1, [1], 1, [], {100: trip(100, to, purpose=purpose)}, {1: [100]}, {})
    found = behind(day, [at[name] for name in chosen])[100]
    assert (found.where and found.where.model) == where and found.when is None and found.how is None


@pytest.mark.parametrize("chance, when", [(0.4, "own"), (1.0, "tour")])
def test_the_hour_of_a_trip_that_had_no_other_was_chosen_with_its_tour(chance, when):
    """The first trip out leaves when its tour does: its own model had one hour to choose from."""
    hours = Option(hours=(8.0,))
    chosen = [picked("tour", Option(hours=(8.0, 17.0)), 10), picked("own", hours, 10, 100, chance=chance)]
    day = Day(
        1, [1], 1, [], {100: trip(100, 5), 101: trip(101, 5), 200: trip(200, 5, tour=20)}, {1: [100, 101, 200]}, {}
    )
    found = {k: why.when and why.when.model for k, why in behind(day, chosen).items()}
    assert found == {100: when, 101: "tour", 200: None}
    found = {k: why.when and why.when.model for k, why in behind(day, chosen[1:]).items()}
    assert found == {100: "own", 101: None, 200: None}  # there is no other


def test_a_tour_that_was_moved_since_does_not_say_when_its_trips_leave():
    """To take a child to school, say: the trip is not in the hours that the tour chose."""
    tour = picked("tour", Option(hours=(8.0, 17.0)), 10)
    for hour, when in ((8, tour), (17, tour), (7, None), (18, None)):
        day = Day(1, [1], 1, [], {100: trip(100, 5, hour=hour)}, {1: [100]}, {})
        assert behind(day, [tour])[100].when is when, hour


def test_who_takes_a_child_to_school_goes_where_the_child_does():
    school = picked("school", Option(zone=7), who=(2,))
    day = Day(1, [1, 2], 1, [], {100: trip(100, 7), 101: trip(101, 8)}, {1: [100, 101], 2: []}, {})
    found = behind(day, [school])
    assert found[100].where is school and found[101].where is None


def test_how_a_trip_goes_is_its_own_choice_or_its_tours():
    day = Day(1, [1], 1, [], {100: trip(100, 5), 101: trip(101, 5)}, {1: [100, 101]}, {})
    tour, own = (
        picked("tour", Option(value="CAR", column="tour_mode"), 10),
        picked("own", Option(value="BUS", column="trip_mode"), 10, 100),
    )
    found = behind(day, [tour, own])
    assert found[100].how is own and found[101].how is tour


def test_a_mode_that_a_later_step_changed_has_its_choice_when_that_says_so():
    own = picked("own", Option(value="BUS", column="trip_mode"), 10, 100)
    for mode, now, given in (("BUS", None, True), ("CAR", "CAR", True), ("CAR", None, False)):
        day = Day(1, [1], 1, [], {100: trip(100, 5, mode=mode)}, {1: [100]}, {})
        its = replace(own, now=now and Option(value=now, column="trip_mode"))
        assert behind(day, [its])[100].how == (its if given else None), (mode, now)


# --------------------------------------------------------------------------- what a later step of the run made of a choice
HOURS_OF = [(start, end) for start in range(5, 24) for end in range(start, 24)]  # the options of tour_scheduling


def test_what_the_run_has_in_the_place_of_a_choice(run):
    options = Options(run)
    for model, option, row, now in (
        ("trip_mode_choice", 1, {"trip_mode": "CAR"}, None),
        ("trip_mode_choice", 1, {"trip_mode": "BUS"}, Option(value="BUS", column="trip_mode")),
        ("trip_mode_choice", 1, {"trip_mode": None}, None),
        ("trip_mode_choice", 1, {}, None),
        ("trip_mode_choice", 1, {"trip_mode": "By car"}, None),  # the same thing in other words, maybe
        ("trip_mode_choice", 1, {"trip_mode": 2}, None),
        ("auto_ownership", 1, {"auto_ownership": 1.0}, None),
        ("auto_ownership", 1, {"auto_ownership": 2.0}, Option(value="2", column="auto_ownership")),
        ("workplace_location", 12, {"workplace": 12}, None),
        ("workplace_location", 12, {"workplace": 14}, Option(zone=14)),
        ("workplace_location", 12, {"workplace": 99}, None),  # there is no such zone
        ("tour_scheduling", HOURS_OF.index((8, 17)), {"start": 8, "end": 17}, None),
        ("tour_scheduling", HOURS_OF.index((8, 17)), {"start": 9, "end": 17}, Option(hours=(9.0, 17.0))),
        ("tour_scheduling", HOURS_OF.index((8, 17)), {"start": 9, "end": None}, None),
        ("tour_scheduling", HOURS_OF.index((8, 17)), {"start": 9, "end": 7}, None),
    ):
        assert options.now(model, option, row) == now, (model, row)


def test_a_yes_or_no_says_enough_of_two_options_only(folder, monkeypatch):
    run = OpenRun(another(folder, "flag", **{"models/auto_ownership": ("as: auto_ownership", "as: {no_car: 0}")}))
    said = lambda option, value: (now := Options(run).now("auto_ownership", option, {"no_car": value})) and now.value
    assert [said(0, True), said(1, True), said(0, False), said(1, False), said(1, None)] == [
        None,
        "0",
        None,
        None,
        None,
    ]
    info = run.project.log.models["auto_ownership"]
    monkeypatch.setitem(run.project.log.models, "auto_ownership", replace(info, labels=["0", "1"]))
    assert [said(0, True), said(1, True), said(0, False), said(1, False), said(1, None)] == [None, "0", "1", None, None]


def test_a_choice_that_a_later_step_changed_says_which_may_have_done_it(tmp_path):
    root = day_project.make_changed(tmp_path / "project")
    day, chosen = chosen_by(OpenRun(day_project.run(root, others=1)), FAMILY)
    changed = {(c.model, c.key): (c.now, c.by) for c in chosen if c.now}
    bus = Option(value="BUS", column="trip_mode"), ("by_ferry",)
    assert changed == {
        ("workplace_location", 71): (Option(zone=15), ("moves_job",)),
        ("tour_scheduling", 710): (Option(hours=(7.0, 17.0)), ("looks", "earlier")),
        ("trip_mode_choice", 7101): bus,
        ("trip_mode_choice", 7103): bus,
    }
    assert all(c.by == () and c.ended == c.took for c in chosen if not c.now)
    why = behind(day, chosen)[7102]  # it is in the hours that the tour has now
    assert why.when and (why.when.model, why.when.ended.hours) == ("tour_scheduling", (7.0, 17.0))


def test_a_model_changes_only_the_rows_that_it_chose_for(tmp_path):
    """A second model of the same column, for the trips of one hour: of the others no step changed anything."""
    again = day_project.MODELS["trip_mode_choice.yaml"].replace(
        "unit: trips\n", "unit: trips\nfilter: chooser.depart == 17\n"
    )
    again = again.replace("chooser.by != 'foot'", "chooser.by == 'none'").replace(
        "chooser.by != 'car'", "chooser.by != 'none'"
    )
    csv = {"in_the_evening.csv": day_project.MODELS["trip_mode_choice.csv"]}
    root = day_project.make(
        tmp_path / "project",
        day_project.STEPS + "  - in_the_evening\n  - by_ferry\n",
        {
            **day_project.MODELS,
            "in_the_evening.yaml": again,
            **csv,
            "by_ferry.yaml": day_project.CHANGED["by_ferry.yaml"],
        },
        code=day_project.CHANGES,
    )
    _, chosen = chosen_by(OpenRun(day_project.run(root, others=1)), FAMILY)
    by = {c.key: c.by for c in chosen if c.model == "trip_mode_choice" and c.now}
    assert by == {7101: ("by_ferry",), 7102: ("in_the_evening", "by_ferry"), 7103: ("in_the_evening", "by_ferry")}


def cars_of_103(option: int, chance: float, rows: pl.DataFrame) -> pl.DataFrame:
    """The choices of a car model, with another one of household 103."""
    its = pl.when(pl.col("key") == 103)
    return rows.with_columns(
        its.then(option).otherwise(pl.col("option")).cast(rows["option"].dtype).alias("option"),
        its.then(chance).otherwise(pl.col("prob")).cast(rows["prob"].dtype).alias("prob"),
    )


def again(folder: Path, name: str, took: dict[int, tuple[int, float]]) -> OpenRun:
    """A copy of the run in which household 103 chose its cars once in each iteration: iteration -> the option and its chance."""
    run = another(folder, name)
    first = run / "state" / "log" / "choices" / "iteration=0" / "model=auto_ownership"
    for iteration, (option, chance) in sorted(took.items(), reverse=True):
        to = first.parents[1] / f"iteration={iteration}" / first.name
        if iteration:
            shutil.copytree(first, to)
        rewrite(to / "part.parquet", partial(cars_of_103, option, chance))
    return OpenRun(run)


def test_a_model_that_chose_again_has_its_last_choice(folder):
    """The twelfth, whose folder comes before that of the third by its name."""
    took = {**dict.fromkeys(range(11), (0, 0.0001)), 11: (2, 0.19)}
    _, chosen = chosen_by(again(folder, "again", took), 103)
    cars = [c for c in chosen if c.model == "auto_ownership"]
    assert [(c.took.value, round(c.chance, 4)) for c in cars] == [("2", 0.19)]


def test_a_model_may_go_by_another_name_than_its_file(tmp_path):
    """`model:` of a spec names it in the choice log: what it chose is the same thing, and leads to the same step."""
    names = {
        "auto_ownership": "cars",
        "workplace_location": "work",
        "tour_scheduling": "hours",
        "trip_mode_choice": "tour_mode_choice_of_trips",  # which begins as another step does
    }
    named = {f"{step}.yaml": f"model: {name}\n{day_project.MODELS[f'{step}.yaml']}" for step, name in names.items()}
    root = day_project.make(tmp_path / "project", models={**day_project.MODELS, **named})
    run = OpenRun(day_project.run(root))
    day, chosen = chosen_by(run, FAMILY)
    kinds = dict(cars=WHAT, work=WHERE, hours=WHEN, tour_mode_choice=HOW, tour_mode_choice_of_trips=HOW)
    assert {c.model: c.kind for c in chosen} == kinds
    options, why = Options(run), behind(day, chosen)[7101]
    steps = {model: options.step(model) for model in names.values()}
    assert {model: step and step.label for model, step in steps.items()} == {v: k for k, v in names.items()}
    assert [c and (c.model, c.key) for c in (why.where, why.when, why.how)] == [
        ("work", 71),
        ("hours", 710),
        ("tour_mode_choice_of_trips", 7101),
    ]


# --------------------------------------------------------------------------- how unusual a choice is
def test_a_choice_is_set_beside_all_choices_of_its_model(run, whole):
    rare = Rarity(run.project.log, run.project.run_id)
    for model in whole.log.models:
        chances = whole.log.choices(model)["prob"].to_list()
        for chance in sorted(set(chances))[::7]:
            assert rare.below(model, chance) == pytest.approx(sum(c > chance for c in chances) / len(chances)), model
    assert rare.below("auto_ownership", 1.0) == 0.0


def test_a_long_log_is_read_by_an_even_sample(monkeypatch):
    chances = np.random.default_rng(1).random(30_000)

    class Log:
        def _scan(self, kind: str, model: str, run: str) -> pl.LazyFrame | None:
            return pl.LazyFrame({"prob": chances}) if model == "cars" else None

    monkeypatch.setattr(how_unusual, "SAMPLE", 3_000)
    rare = Rarity(cast(Any, Log()), "base")
    assert len(rare._of("cars")) == 3_000
    for chance in (0.01, 0.3, 0.9):
        assert rare.below("cars", chance) == pytest.approx((chances > chance).mean(), abs=0.03)
    assert rare.below("none", 0.5) == 0.0


# --------------------------------------------------------------------------- the list of households
def all_pages(finder: Finder, sort: str, size: int = 20) -> tuple[list, int]:
    first, of = finder.page(sort, 0, size)
    pages = [finder.page(sort, k, size)[0] for k in range(1, 1 + (of - 1) // size)]
    assert all(len(rows) == size for rows in [first, *pages[:-1]]) and finder.page(sort, 1 + of // size, size)[0] == []
    return [*first, *(row for rows in pages for row in rows)], of


def test_the_households_by_number_and_by_their_trips(run, whole):
    persons = Counter(whole.view("persons")["household"].to_list())
    home = dict(whole.view("persons").select("person_id", "household").iter_rows())
    maker = dict(whole.view("tours").select("tour_id", "person").iter_rows())
    trips = Counter(home[maker[tour]] for tour in whole.view("trips")["tour"].to_list())
    finder = Finder(run)
    rows, of = all_pages(finder, NUMBER)
    assert [row.id for row in rows] == EVERYBODY and of == len(EVERYBODY)
    assert [(row.people, row.trips) for row in rows] == [(persons[h], trips[h]) for h in EVERYBODY]
    assert all(row.rare is None for row in rows)
    rows, of = all_pages(finder, TRIPS)
    assert [row.id for row in rows] == sorted(EVERYBODY, key=lambda h: (-trips[h], h)) and of == len(EVERYBODY)


def rarest(whole) -> list[tuple[int, str, int]]:
    """Household, model and chooser as the list should have them: the least likely choice of each model, those of the model
    with the most choices first, then the second of each, and no household twice."""
    of = dict[str, dict[int, int]]()
    for household in EVERYBODY:
        for table, rows in rows_of(whole, household).items():
            of.setdefault(table, {}).update(
                dict.fromkeys(rows[whole.declarations.entities[table].key].to_list(), household)
            )
    each = {}
    for model, info in whole.log.models.items():
        rows = whole.log.choices(model).select("prob", "key").iter_rows()
        each[model] = sorted((prob, key) for prob, key in rows if key in of[info.chooser])
    models = sorted(each, key=lambda model: (-len(each[model]), model))
    out = dict[int, tuple[int, str, int]]()
    for place in range(find_households.EACH):
        for model in models:
            if place < len(each[model]):
                key = each[model][place][1]
                household = of[whole.log.models[model].chooser][key]
                out.setdefault(household, (household, model, key))
    return list(out.values())


def test_the_least_likely_of_each_model_in_turn(run, whole):
    rows, of = all_pages(Finder(run), RARE)
    assert [(row.id, row.rare.model, row.rare.key) for row in rows if row.rare] == rarest(whole) and of == len(rows)
    log = {model: whole.log.choices(model) for model in whole.log.models}
    for rare in [row.rare for row in rows if row.rare]:
        its = log[rare.model].filter(pl.col("key") == rare.key)
        assert (its["option"].item(), its["prob"].item()) == (rare.option, rare.chance)


def test_the_list_of_some_households_only(run, whole):
    some = [FAMILY, AT_HOME, 104, 121, 130]
    finder = Finder(run)
    assert [row.id for row in finder.page(NUMBER, 0, 20, some)[0]] == sorted(some)
    assert [row.id for row in finder.page(TRIPS, 0, 2, some)[0]] == [FAMILY, 104]
    rows, of = finder.page(RARE, 0, 20, some)
    assert {row.id for row in rows} == set(some) and of == 5
    for sort in (NUMBER, TRIPS, RARE):
        assert finder.page(sort, 0, 20, [8888]) == ([], 0)


def test_a_household_that_is_asked_for_is_listed_for_its_most_unusual_choice(run):
    [row], _ = Finder(run).page(RARE, 0, 20, [FAMILY])
    most = max(chosen_by(run, FAMILY)[1], key=lambda c: c.below)
    assert row.rare and (row.rare.model, row.rare.chance) == (most.model, most.chance) and most.below > 0.5


def test_a_household_that_is_asked_for_is_there_whatever_it_chose(run, tmp_path):
    """After those with an unlikely choice come the others: one that had no other option each time, and one that chose nothing."""
    rows, of = Finder(run).page(RARE, 0, 20, [NO_ZONE, AT_HOME, 104, 8888])
    assert [(row.id, row.rare is None) for row in rows] == [(104, False), (AT_HOME, True), (NO_ZONE, True)] and of == 3
    rows, of = Finder(OpenRun(trips_alone(tmp_path))).page(RARE, 0, 20)  # in this run nobody chose anything
    assert [(row.id, row.trips, row.rare) for row in rows] == [(1, 5, None)] and of == 1


def test_a_place_is_listed_alike_from_what_is_kept_and_from_the_log(run, monkeypatch):
    """A large place finds its least likely choices among those that are kept of the run, a small one in the log."""
    monkeypatch.setattr(find_households, "EACH", 3)
    lists = []
    for kept in (3, 12, 10_000):
        monkeypatch.setattr(find_households, "KEPT", kept)
        finder = Finder(run)
        lists.append([finder.page(RARE, 0, 50, some) for some in (EVERYBODY, EVERYBODY[::2], [104, 121, FAMILY])])
    assert lists[0] == lists[1] == lists[2] and len(lists[0][0][0]) == len(EVERYBODY)


def test_a_large_place_is_found_without_another_look_at_the_log(run, monkeypatch):
    """The page asks while one types, and one letter is in the name of nearly every place."""
    finder = Finder(run)
    first, asked = finder.page(RARE, 0, 50, EVERYBODY), []
    monkeypatch.setattr(run.project.log, "_scan", lambda *what: asked.append(what))
    assert finder.page(RARE, 0, 50, EVERYBODY) == first and asked == []


def test_a_choice_that_had_no_other_option_is_no_unlikely_one(run, monkeypatch):
    monkeypatch.setattr(find_households, "EACH", 1000)
    rows, _ = all_pages(Finder(run), RARE)
    assert len(rows) >= 40 and all(row.rare.chance < 1 for row in rows if row.rare)


def test_the_list_is_the_same_each_time_it_is_made(run):
    """Many choices of a model have the very same chance."""
    first = all_pages(Finder(run), RARE)
    assert all(all_pages(Finder(run), RARE) == first for _ in range(6))


def test_a_chance_of_nothing_is_no_unlikely_choice(folder):
    """A trip that found no hour has the one that was left over, and its model says a chance of 0."""
    rows, _ = all_pages(Finder(again(folder, "left_over", {0: (1, 0.0)})), RARE)
    assert all(row.rare.chance > 0 for row in rows if row.rare)


def test_the_cars_on_the_list_are_those_that_a_model_chose_or_a_formula_says(run, tmp_path):
    [row], _ = Finder(run).page(NUMBER, 0, 20, [FAMILY])
    assert row.cars == 2
    its = trips_alone(
        tmp_path,
        ('"auto_ownership": [2]', '"cars": [3]'),
        ("attrs: {auto_ownership: {}}", "attrs: {cars: {}}, derived: {auto_ownership: cars}"),
    )
    [row], _ = Finder(OpenRun(its)).page(NUMBER, 0, 20)
    assert (row.people, row.trips, row.cars) == (2, 5, 3)


def test_what_the_neighbours_took(run, whole):
    homes = dict(whole.view("households").select("household_id", "home_zone").iter_rows())
    people = dict(whole.view("persons").select("person_id", "household").iter_rows())
    took = defaultdict[int, Counter](Counter)
    for person, zone in whole.log.choices("workplace_location").select("key", "option").iter_rows():
        took[homes[people[person]]][zone] += 1
    finder = Finder(run)
    for zone in range(11, 17):
        found, of = finder.neighbours("workplace_location", zone)
        assert found == dict(took[zone]) and of == took[zone].total()
        assert list(found.values()) == sorted(found.values(), reverse=True)
    assert finder.neighbours("workplace_location", 99) == ({}, 0)
