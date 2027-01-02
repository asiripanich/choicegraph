"""The Explain screen of `choicegraph ui`: its four routes, the plain words that they put core.explain's days and choices in, and
what they say where there is nothing to look at."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import polars as pl
import pytest

import choicegraph
import day_project
from choicegraph.ui.compare_results import Dashboard
from choicegraph.ui.household_day import DayInWords, asks, clock, look, look_of, number
from choicegraph.ui.households import Households
from choicegraph.ui.plain_names import Words, words_for
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from day_project import AT_HOME, FAMILY, MADE_UP, NO_HOUR, NO_ZONE, ONE_HOUR, TWO_TOURS


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    root = day_project.make(tmp_path_factory.mktemp("screen") / "project")
    day_project.run(root)
    return root


@pytest.fixture(scope="module")
def app(root):
    server = App(Workspace(root), 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def no_number(name: str) -> None:
    raise AssertionError(f"{name} is no JSON: the page cannot read the answer")


def get(app: App, route: str, query: Mapping[str, object], token: bool = True) -> tuple[int, dict]:
    """The status and the JSON of a route."""
    request = urllib.request.Request(f"http://127.0.0.1:{app.port}/api/{route}?{urlencode(query)}")
    if token:
        request.add_header("X-Token", app.token)
    try:
        with urllib.request.urlopen(request) as said:
            return said.status, json.loads(said.read(), parse_constant=no_number)
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read(), parse_constant=no_number)


def ask(app: App, route: str, run: str = "base", **query: object) -> dict:
    status, said = get(app, route, {"run": run, **query})
    assert status == 200, said
    return said


# --------------------------------------------------------------------------- the list
def test_the_list_begins_with_the_rarest_choices_of_the_newest_run(app):
    assert get(app, "households", {}, token=False)[0] == 403
    said = ask(app, "households", run="")
    assert (said["run"], said["sort"], said["page"], said["find"]) == ("base", "rare", 0, "")
    assert [run["name"] for run in said["runs"]] == ["base"] and said["runs"][0]["about"] == "all households, seed 4"
    assert len(said["rows"]) == 20 and said["pages"] == 3 and 40 < said["of"] <= 46
    row = said["rows"][0]
    assert set(row) == {"id", "home", "people", "trips", "cars", "rare"}
    assert set(row["rare"]) == {"model", "title", "took", "chance", "below"}
    its = ask(app, "household", id=row["id"])
    same = [c for c in its["choices"] if c["model"] == row["rare"]["model"] and c["chance"] == row["rare"]["chance"]]
    assert {(c["title"], c["took"]) for c in same} == {(row["rare"]["title"], row["rare"]["took"])}
    assert same[0]["below"] == pytest.approx(row["rare"]["below"], abs=1e-5)


def test_the_list_by_number_and_by_trips(app):
    pages = [ask(app, "households", sort="id", page=k) for k in range(3)]
    ids = [row["id"] for said in pages for row in said["rows"]]
    assert ids == [ONE_HOUR, NO_HOUR, AT_HOME, NO_ZONE, FAMILY, TWO_TOURS, *range(MADE_UP, MADE_UP + 40)]
    assert {(said["of"], said["pages"]) for said in pages} == {(46, 3)}
    by_trips = ask(app, "households", sort="trips")["rows"]
    assert (by_trips[0]["id"], by_trips[0]["people"], by_trips[0]["trips"], by_trips[0]["home"]) == (
        FAMILY,
        3,
        11,
        "North",
    )
    assert by_trips[0]["rare"] is None


def test_households_are_found_by_their_number_or_the_place_they_live_in(app, root):
    lives = choicegraph.load(root / "runs" / "base").view("households")["home_zone"].to_list()
    zones = {"North": 11, "Centre": 12, "South": 13, "West": 15, "zone 16": 16}
    for find, homes in (
        ("7", {"North"}),
        (" 7 ", {"North"}),
        ("centre", {"Centre"}),
        ("O", {"North", "South", "zone 16"}),  # a part of the name
        ("zone 16", {"zone 16"}),  # the zone that has no name
        ("nowhere", set()),
        ("99999", set()),
        ("9" * 30, set()),
        ("(", set()),
    ):
        said = ask(app, "households", sort="id", find=find)
        assert {row["home"] for row in said["rows"]} == homes and said["find"] == find, find
        if find.strip() == "7":
            assert [row["id"] for row in said["rows"]] == [FAMILY] and (said["of"], said["pages"]) == (1, 1)
        elif homes:
            its = {zones[h] for h in homes} | ({14} if "Centre" in homes else set())
            assert said["of"] == sum(z in its for z in lives), find


def test_a_random_household_is_any_of_the_run_but_the_one_on_the_screen(app, monkeypatch):
    ids = [row["id"] for page in range(3) for row in ask(app, "households", sort="id", page=page)["rows"]]
    draws, of = [], []

    def drawn(n: int) -> int:
        of.append(n)
        return draws.pop(0)

    monkeypatch.setattr("choicegraph.ui.households.random.randrange", drawn)
    draws[:] = range(46)
    assert sorted(ask(app, "random", run="")["id"] for _ in ids) == ids and set(of) == {46}  # those without trips too
    draws[:] = [5]
    its = ask(app, "random")["id"]
    draws[:] = [5, 5, 6]
    assert ask(app, "random", but=its)["id"] not in (its, None) and not draws


# --------------------------------------------------------------------------- one household
def test_a_household_in_plain_words(app):
    said = ask(app, "household", id=FAMILY)
    assert (said["run"], said["of"], said["id"], said["home"]) == ("base", 46, FAMILY, 11)
    assert said["title"] == "2 adults and 1 child in North" and said["timed"] and said["notes"] == []
    income = next(fact for fact in said["facts"] if fact["name"] == "income")
    assert (income["says"], income["value"], income["unit"]) == ("Income", "50700", "dollars a year")
    people = said["people"]
    assert [(p["id"], p["n"], p["name"], p["about"], p["adult"]) for p in people] == [
        (71, 1, "Man, 40", "Full-time worker", True),
        (72, 2, "Woman, 38", "", True),
        (73, 3, "Girl, 9", "Child at school", False),
    ]
    assert {fact["name"]: fact["value"] for fact in people[0]["facts"]}["sex"] == "male"
    assert people[0]["trips"] == [7101, 7111, 7112, 7102, 7103, 7001, 7002]
    assert [stay["says"] for stay in people[0]["stays"]] == [
        *("Home", "Work", "Eat", "Work", "Buying something", "Home", "Social", "Home")
    ]
    assert said["places"] == {"11": "North", "12": "Centre", "13": "South", "14": "Centre", "15": "West"}


def test_the_tours_and_trips_of_a_household(app):
    said = ask(app, "household", id=FAMILY)
    tours = {tour["id"]: tour for tour in said["tours"]}
    assert tours[700]["who"] == [1, 2, 3] and tours[711]["parent"] == 710
    assert tours[710]["mode"] == {"is": "CAR", "says": "By car", "look": "car"} and tours[710]["says"] == "Work"
    trips = {trip["id"]: trip for trip in said["trips"]}
    assert trips[7001]["who"] == [1, 2, 3] and trips[7201]["who"] == [2]
    trip = trips[7102]
    assert (trip["from"], trip["to"], trip["for"], trip["out"], trip["tour"]) == (
        12,
        13,
        "Buying something",
        False,
        710,
    )
    assert (trip["minutes"], trip["late"]) == (18.0, False) and trip["arrive"] - trip["leave"] == 18
    assert trip["why"] == {"where": None, "when": "tour_scheduling:710", "how": "trip_mode_choice:7102"}
    assert trips[7101]["why"]["where"] == "workplace_location:71"
    ids = {choice["id"] for choice in said["choices"]}
    assert {c for trip in said["trips"] for c in trip["why"].values() if c} <= ids
    assert said["cars"]["owned"] == 2 and max(n for *_, n in said["cars"]["out"]) == 2


def test_the_choices_of_a_household_in_words(app):
    said = {choice["id"]: choice for choice in ask(app, "household", id=FAMILY)["choices"]}
    cars, work = said["auto_ownership:7"], said["workplace_location:71"]
    assert (cars["kind"], cars["title"], cars["took"], cars["who"], cars["look"]) == (
        "what",
        "Auto ownership",
        "2",
        [],
        None,
    )
    assert (work["kind"], work["title"], work["took"], work["zone"], work["who"]) == (
        "where",
        "Workplace location",
        "Centre",
        12,
        [1],
    )
    hours, mode = said["tour_scheduling:710"], said["trip_mode_choice:7001"]
    assert (hours["kind"], hours["took"], hours["hours"], hours["tour"]) == ("when", "8:00 to 17:00", [8.0, 17.0], 710)
    assert (mode["kind"], mode["title"], mode["took"], mode["look"]) == (
        "how",
        "Trip mode choice",
        "By car",
        "car",
    )
    assert (mode["sentence"], mode["who"], mode["tour"], mode["trip"]) == (
        "Each trip chooses how it goes.",
        [1, 2, 3],
        700,
        7001,
    )
    assert all(0 <= c["below"] <= 1 and 0 < c["chance"] <= 1 and c["stage"] == "Travel" for c in said.values())


def test_a_choice_that_a_later_step_changed_has_what_it_became_and_why(tmp_path):
    root = day_project.make_changed(tmp_path / "project")
    words = root / "packages" / "travel" / "words.yaml"
    own = "changes: {by_ferry: {why: The boat was free., first: Without it they would have gone}}\n"
    says = "steps: {trip_mode_choice: Each trip chooses how it goes., moves_job: Offices move.}\n"
    lines = [line for line in day_project.WORDS.splitlines(True) if not line.startswith("steps:")]
    words.write_text("".join(lines) + says + own, encoding="utf-8")
    day_project.run(root, others=1)
    screen = Households(Dashboard(Workspace(root)))
    said = {c["id"]: c for c in screen.household("base", FAMILY)["choices"]}
    before = "Before that, the model chose"
    assert said["trip_mode_choice:7101"]["took"] == "By car"
    assert {key: tuple(c["now"].values()) for key, c in said.items() if c["now"]} == {
        "workplace_location:71": ("West", 15, "A later step of the run, moves_job, changed it. Offices move.", before),
        "tour_scheduling:710": ("7:00 to 17:00", None, "A later step of the run changed it: looks or earlier.", before),
        "trip_mode_choice:7101": ("By bus", None, "The boat was free.", "Without it they would have gone"),
        "trip_mode_choice:7103": ("By bus", None, "The boat was free.", "Without it they would have gone"),
    }


def test_people_of_whom_less_is_known(app):
    for household, title, people in (
        (ONE_HOUR, "1 adult in Centre", ["Person 1, 25"]),  # nothing says man or woman
        (AT_HOME, "1 adult in South", ["Man, 81"]),
        (NO_ZONE, "1 person", ["Woman"]),  # of no known age, and living nowhere
        (NO_HOUR, "1 adult in North", ["Man, 33"]),
    ):
        said = ask(app, "household", id=household)
        assert said["title"] == title and [person["name"] for person in said["people"]] == people


def test_a_household_without_times(app):
    said = ask(app, "household", id=NO_HOUR)
    assert not said["timed"] and said["cars"] is None and said["people"][0]["stays"] == []
    assert [(trip["leave"], trip["arrive"], trip["late"]) for trip in said["trips"]] == [(None, None, False)] * 2
    assert said["notes"] == ["no time for trip 4101: the run has no hour for it"]


# --------------------------------------------------------------------------- one choice
@pytest.mark.parametrize("household", [FAMILY, TWO_TOURS])
def test_every_choice_of_a_household_opens(app, household):
    for c in ask(app, "household", id=household)["choices"]:
        said = ask(app, "choice", id=household, choice=c["id"])
        assert (said["run"], said["household"], said["id"], said["kind"]) == ("base", household, c["id"], c["kind"])
        assert said["why"] == "" and said["notes"] == [] and said["chance"] == pytest.approx(c["chance"], abs=1e-4)
        for options in filter(None, (said["options"], said["every"])):
            n = len(options["says"])
            assert options["says"][options["took"]] == c["took"] and sum(options["chance"]) == pytest.approx(
                1, abs=1e-3
            )
            if options["draw"] is not None:  # what the run chose had the highest of utility and draw
                totals = [u + e for u, e in zip(options["utility"], options["draw"], strict=True)]
                assert totals[options["took"]] == max(totals) and not options["lost"]
            each = [options[name] for name in ("chance", "utility", "draw", "zone", "hours", "look")]
            assert {len(values) for values in each if values is not None} == {n}
            assert all(len(part["adds"]) == n and any(part["adds"]) for part in options["parts"])
            assert (options["zone"] is None, options["hours"] is None, options["look"] is None) == (
                *(c["kind"] != "where", c["kind"] != "when", c["kind"] != "how"),
            )
        assert (said["every"] is not None) == (said["neighbours"] is not None) == (c["kind"] == "where")


def test_a_mode_with_its_parts_and_its_draws(app):
    said = ask(app, "choice", id=MADE_UP + 3, choice="trip_mode_choice:103101")
    options = said["options"]
    assert options["says"] == ["By car", "By bus", "On foot"] and options["look"] == ["car", "transit", "walk"]
    assert options["says"][options["took"]] == "On foot" and options["draw"] is not None
    # a label of the spec, the words for a coefficient, and its name
    assert [part["says"] for part in options["parts"]] == ["The way", "A car of one's own", "Bus"]
    # to six decimals, not digits, as the page adds them up
    assert all(round(v, 6) == v for v in (*options["utility"], *options["draw"]))


def test_a_place_with_every_zone_and_where_the_neighbours_went(app, root):
    said = ask(app, "choice", id=MADE_UP + 3, choice="workplace_location:1031")
    assert len(said["options"]["says"]) <= 3 and sorted(said["every"]["zone"]) == [11, 12, 13, 14, 15, 16]
    assert dict(zip(said["every"]["zone"], said["every"]["says"]))[16] == "zone 16" and said["every"]["draw"] is None
    whole = choicegraph.load(root / "runs" / "base")
    near = whole.view("households").filter(pl.col("home_zone") == 12)["household_id"]
    people = whole.view("persons").filter(pl.col("household").is_in(near.implode()))["person_id"]
    went = whole.log.choices("workplace_location").filter(pl.col("key").is_in(people.implode()))["option"]
    assert said["neighbours"]["zone"] == 12 and said["neighbours"]["of"] == len(went)
    assert dict(said["neighbours"]["took"]) == Counter(went.to_list())


def test_what_the_car_model_knows_of_the_home_zone(app):
    [known] = ask(app, "choice", id=MADE_UP + 3, choice="auto_ownership:103")["reach"]
    assert known == {
        "name": "access",
        "says": "Jobs in reach",
        "unit": "",
        "description": "how much there is in reach",
        "zone": 12,
        "value": "3",
        "higher": 0.8333,
        "values": [1.0, 3.0, 1.5, 2.0, 0.5, 0.0],
    }
    assert ask(app, "map")["ids"].index(known["zone"]) == 1  # the values are in the order of the map's zones


def test_the_map_has_every_zone_with_its_name(app):
    said = ask(app, "map")
    assert dict(zip(said["ids"], said["names"])) == {
        11: "North",
        12: "Centre",
        13: "South",
        14: "Centre",
        15: "West",
        16: "",
    }
    assert said["unit"] == "metres" and all(len(said["points"][axis]) == 6 for axis in "xy")
    # its zones are at x and y of a map that nobody can find on the earth
    assert (said["globe"], said["unplaced"]) == (None, "nothing says in which coordinates the zones are")


# --------------------------------------------------------------------------- questions that have no answer
def test_a_question_without_an_answer_says_why(app):
    for route, query, why in (
        ("household", {"run": "base", "id": 99999}, "base has no household 99999"),
        ("household", {"run": "base", "id": "seven"}, "id is a whole number, not 'seven'"),
        ("household", {"run": "base"}, "id is a whole number, not ''"),
        ("household", {"run": "none", "id": 7}, "there is no saved run 'none'"),
        ("household", {"run": "../base", "id": 7}, "a run's name is letters, digits"),
        ("households", {"run": "none"}, "there is no saved run 'none'"),
        ("households", {"run": "base", "sort": "size"}, "sort is one of rare, trips, id, not 'size'"),
        ("households", {"run": "base", "page": "two"}, "page is a whole number, not 'two'"),
        ("random", {"run": "none"}, "there is no saved run 'none'"),
        ("random", {"run": "base", "but": "seven"}, "but is a whole number, not 'seven'"),
        ("map", {"run": "none"}, "there is no saved run 'none'"),
        ("choice", {"run": "base", "id": 7}, "household 7 of base made no choice ''"),
        ("choice", {"run": "base", "id": 7, "choice": "auto_ownership:103"}, "household 7 of base made no choice"),
        ("choice", {"run": "base", "id": 99999, "choice": "auto_ownership:7"}, "base has no household 99999"),
    ):
        status, said = get(app, route, query)
        assert status == 409 and why in said["error"] and "\n" not in said["error"], (route, query)


def test_a_route_that_is_not_there(app):
    assert get(app, "household/7", {"run": "base"})[0] == 404


# --------------------------------------------------------------------------- words
def test_how_a_mode_is_drawn():
    for says, drawn in (
        *(
            ("On foot", "walk"),
            ("Walk to bus", "transit"),
            ("Park and ride", "transit"),
            ("Bus, train or ferry", "transit"),
        ),
        *(("Drive alone", "car"), ("Share, 3+", "car"), ("Taxi or ride-hail", "taxi"), ("Shared ride-hail", "taxi")),
        *(("E-bike", "bike"), ("E-scooter", "bike"), ("School bus", "transit"), ("Teleport", ""), ("Scarf", "")),
    ):
        assert look_of(says) == drawn, says


def test_a_mode_is_drawn_as_the_project_says_or_as_the_nest_it_is_in():
    options = SimpleNamespace(nests={"WALK_NEWLINE": ["WALKACCESS", "TRANSIT"], "WALK": ["NONMOTORIZED"]})

    def drawn(mode: str, **said: dict) -> str:
        words = Words(**said)
        return look(words, options, mode, words.name(mode))

    pier = {"WALK_NEWLINE": "Walk to the pier"}
    assert drawn("WALK_NEWLINE") == "transit"  # the name alone says that one walks
    assert drawn("WALK_NEWLINE", names=pier) == "walk"  # the project's words come first, and before them its `looks:`
    assert drawn("WALK_NEWLINE", names=pier, looks={"WALK_NEWLINE": "transit"}) == "transit"
    assert drawn("WALK", looks={"WALK": "zeppelin"}) == "walk"  # there is no such icon
    assert drawn("DRONE") == ""


def test_transit_that_one_walks_to_is_drawn_as_transit():
    words = words_for([Path(choicegraph.__file__).parent / "extensions" / "activitysim"])
    lines = "LOC PRM MIX COM ALLTRN PRMTRN AB BM MR CR".split()  # of MTC, SANDAG, ARC and MWCOG
    walks = [f"WALK_{line}" for line in lines]
    looks = {mode: look_of(words.name(mode)) for mode in (*walks, "SCHOOLBUS", "SCHOOL_BUS", "SCH_BUS", "WALK", "BIKE")}
    assert (looks.pop("WALK"), looks.pop("BIKE")) == ("walk", "bike") and {*looks.values()} == {"transit"}, looks


def test_people_are_named_by_the_codes_of_activitysim_where_the_project_has_none():
    its = DayInWords.__new__(DayInWords)
    its.words = words_for([Path(choicegraph.__file__).parent / "extensions" / "activitysim"])
    its.r = SimpleNamespace(run=SimpleNamespace(decl=SimpleNamespace(entities={})))
    man, girl = {"age": 36, "SEX": 1, "ptype": 1}, {"age": 9, "sex": 2, "ptype": 7}
    assert [its._name("persons", row, 1) for row in (man, girl)] == ["Man, 36", "Girl, 9"]
    assert its._about("persons", man) == "Full-time worker" and its._about("persons", {"age": 9}) == ""


def test_hours_and_numbers_as_the_page_writes_them():
    hours = {7.5: "7:30", 8.25: "8:15", 17.0: "17:00", 0.0: "0:00", 24.0: "24:00", 26.5: "2:30"}
    assert {hour: clock(hour) for hour in hours} == hours
    numbers = {0.16678: "0.1668", 7.0: "7", 27318.4: "27,318", -150700.0: "-150,700"}
    assert {value: number(value) for value in numbers} == numbers


def test_a_step_that_chooses_several_times_asks_something_else_each_time():
    """Which car a tour takes, for one person, for two and for more: the answers may differ."""
    words = words_for([Path(choicegraph.__file__).parent / "extensions" / "activitysim"])
    asked = [asks(words, "vehicle_allocation", f"vehicle_allocation_{n}") for n in ("1", "2", "3_5", "9")]
    assert len(set(asked)) == 4 and asked[-1] == asks(words, "vehicle_allocation") == "Vehicle allocation"


def test_the_car_trips_of_a_run_that_assigned_them_follow_the_roads(app, root, tmp_path, monkeypatch):
    assert ask(app, "map")["roads"] is False  # it assigned nothing
    assert "put no trips on roads" in get(app, "household/roads", {"run": "base", "id": FAMILY})[1]["error"]
    day_project.on_roads(monkeypatch)
    assert ask(app, "map")["roads"] is False  # nothing says where the nodes are
    its = day_project.screen(day_project.with_nodes(shutil.copytree(root, tmp_path / "project")))
    points = its.map_of("base")["points"]
    assert its.map_of("base")["roads"] is True
    trips = its.roads_of("base", FAMILY)["trips"]
    assert set(trips) == {"7101", "7103"}
    split = trips["7101"]
    assert [way["share"] for way in split["ways"]] == [0.7, 0.25, 0.02, 0.02] and split["rest"] == 0.01
    # on the map of the zones, whose first is at 0, 3000
    moved = lambda x, y: [round(points["x"][0] + x), round(points["y"][0] + y - 3000)]
    assert split["ways"][0]["points"] == [moved(*day_project.CORNERS[1]), moved(*day_project.CORNERS[2])]
