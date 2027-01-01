"""Every name that a formula can read, what may be typed for it and how it shows (ui/vocabulary.py): the answer to GET names."""

import re
from pathlib import Path

import pytest

import choicegraph
import leg_departures_project
from choicegraph.expressions import function_names
from choicegraph.ui.vocabulary import FUNCTIONS, names_of
from choicegraph.ui.words import plain_name
from choicegraph.ui.workspace import Workspace
from citydata import child_of, copy_city

MODE = "travel.tour_mode"
SPEC = "packages/travel/models/tour_mode.yaml"
MTC = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/mtc"
ROOT = Path(__file__).resolve().parents[1]


def by(rows: list[dict]) -> dict[str, dict]:
    return {r["name"]: r for r in rows}


def city(folder: Path, *lines: tuple[str, str]) -> Workspace:
    """The city with some lines of its mode choice written another way: (as it is, as it is to be)."""
    spec = copy_city(folder) / SPEC
    text = spec.read_text(encoding="utf-8")
    for was, now in lines:
        assert was in text
        text = text.replace(was, now)
    spec.write_text(text, encoding="utf-8")
    return Workspace(folder)


@pytest.fixture(scope="module")
def names(tmp_path_factory) -> dict:
    return names_of(city(tmp_path_factory.mktemp("names") / "city"), MODE, None)


@pytest.fixture(scope="module")
def cars(tmp_path_factory) -> dict:
    """The names for how many cars a household has, in a project that starts from the MTC starter and has no data yet."""
    ws = Workspace(child_of(MTC, tmp_path_factory.mktemp("names") / "region"))
    return {
        **names_of(ws, "activitysim.auto_ownership", None),
        "model": ws.step("activitysim.auto_ownership")["model"],
        "ws": ws,
    }


def test_a_place_says_what_may_be_typed_for_it_and_where_it_leads(names):
    places = by(names["places"])
    assert (places["chooser"]["table"], places["chooser"]["typed"]) == ("tours", ["tour", "chooser"])
    assert (places["orig"]["typed"], places["orig"]["says"]) == (["home", "orig"], "the home zone")
    assert places["od"]["table"] == "skims" and places["od"]["near"]
    # the spec reads hh.cars, so a new name of theirs begins with hh. as well, whatever is typed
    assert places["hh"]["table"] == "households" and set(places["hh"]["typed"]) == {"hh", "household"}
    assert "household" not in places
    prepared = by(
        names["prepared"]["places"]
    )  # there the choosers' own columns have no place, and another's is the way to it
    assert prepared[""]["table"] == "tours" and "hh" in prepared["person.household"]["typed"]


def test_each_picture_that_a_name_can_have_is_drawn_and_the_docs_list_them(names):
    """The page draws a table for a picture that it does not know, so a slip would not show."""
    page = (Path(choicegraph.__file__).parent / "ui/static/pills.js").read_text(encoding="utf-8")
    drawn = set(re.findall(r'^  (\w+): "M', page, re.MULTILINE))
    assert names["whose"]["skims"]["icon"] == "pins"
    assert {look["icon"] for look in names["whose"].values()} <= drawn
    listed = re.search(r"its picture \((.+?)\)", (ROOT / "docs/ui.md").read_text(encoding="utf-8")).group(1)
    assert set(re.findall(r"`(\w+)`", listed)) == drawn - {"lock", "spark"}  # those are for what is no table's


def test_a_column_says_what_it_holds_and_how_it_is_worked_out(names):
    homes, people = by(names["columns"]["households"]), by(names["columns"]["persons"])
    assert homes["cars"]["holds"] == "number" and "made" not in homes["cars"]
    assert homes["income_group"]["codes"] == {"'low'": "Low", "'mid'": "Mid", "'high'": "High"}
    assert (people["licensed_adult"]["holds"], people["licensed_adult"]["word"]) == ("yes", "licensed adult")
    assert people["licensed_adult"]["made"] == "age >= 17 and has_licence"
    assert (
        by(names["columns"]["tours"])["income_group"]["codes"] == homes["income_group"]["codes"]
    )  # the same by a link


def test_the_names_that_a_spec_makes_are_there_and_whose_data_they_are(names):
    own = by(names["own"])
    assert own["income_scale"]["whose"] == "households"  # it reads theirs alone
    assert own["cost"]["several"] and "whose" not in own["cost"]  # one for each option, of skims and of zones
    assert [e["name"] for e in names["each"]] == [
        "fare",
        "ivt",
        "transfers",
        "wait",
    ]  # od[alt].fare is bus_fare for the bus
    assert names["keys"] == ["income_group"]


def test_a_prepared_column_gives_texts_or_counts(tmp_path):
    lines = ("utilities:\n", "prepare:\n  derived:\n    kind: where(person.age < 18, 'child', 'adult')\n\nutilities:\n")
    ws = city(tmp_path / "city", lines, ("  - p.b_pass * transit_pass\n", "  - p.b_pass * (chooser.kind == 'child')\n"))
    kind = by(names_of(ws, MODE, None)["own"])["chooser.kind"]
    assert kind["codes"] == {"'child'": "Child", "'adult'": "Adult"} and kind["whose"] == "persons"
    assert ws.step(MODE)["model"]["names"]["chooser.kind"]["codes"] == kind["codes"]


def test_a_name_that_no_file_has_is_told_apart(tmp_path):
    lines = "  - p.b_pass * hh.boats\n  - p.b_pass * chooser.home_zone\n  - p.b_pass * c.nothing\n"
    names = city(tmp_path / "city", ("  - p.b_pass * transit_pass\n", lines)).step(MODE)["model"]["names"]
    assert [names[n]["nowhere"] for n in ("hh.boats", "c.nothing")] == [True, True]
    assert [names[n]["nowhere"] for n in ("hh.cars", "chooser.home_zone", "income_scale")] == [False, False, False]


@pytest.mark.slow  # it reads the whole MTC starter
def test_a_household_that_chooses_is_called_by_its_plain_words(cars):
    places, columns, model = by(cars["places"]), cars["columns"], cars["model"]
    assert places["chooser"]["typed"] == ["hh", "household", "chooser"]
    assert model["names"]["chooser.num_workers"]["word"] == "workers"
    assert cars["whose"]["households"]["icon"] == "house"
    assert by(columns["households"])["num_workers"]["holds"] == "count"  # so few values that a list can have them
    assert (
        by(columns["persons"])["ptype"]["codes"]["1"] == "full-time worker"
    )  # of its members, which a formula can count
    assert {r["name"]: r["table"] for r in cars["prepared"]["rows"]} == {"members": "persons", "vehicles": "vehicles"}


@pytest.mark.slow  # it reads the whole MTC starter
def test_an_accessibility_says_which_way_it_goes_though_its_spec_names_no_destination(cars):
    ws, step = cars["ws"], "activitysim.accessibility_peak"
    assert {"dest", "od", "do"} <= {*by(names_of(ws, step, None)["places"])}
    said = ws.step(step)["model"]["names"]
    assert [said[f"{leg}.SOVTOLL_TIME"]["word"].rpartition(", ")[2] for leg in ("od", "do")] == ["there", "back"]


def test_a_column_is_empty_until_the_steps_that_fill_it_have_run(tmp_path):
    """Its own, those it is worked out from, and the rows that it counts."""
    root = copy_city(tmp_path / "city") / "packages/travel"
    owns = "  - model: models/owns.yaml\n"
    spec = "model: owns\nunit: persons\nalternatives: [none, one]\nutilities: ['p.asc[alt]']\ncoefficients: owns.csv\n"
    root.joinpath("models/owns.yaml").write_text(spec, encoding="utf-8")
    root.joinpath("models/owns.csv").write_text("name,index,value,none,one\nasc,,,,-1\n", encoding="utf-8")
    package, entities = root / "package.yaml", root / "entities.yaml"
    text, first = package.read_text(encoding="utf-8"), "steps:\n"
    late = "  - python: steps.score\n    reads: [persons]\n    writes: [persons.score]\n"
    package.write_text(text.replace(first, first + owns + late), encoding="utf-8")
    more = "      busy: count(tours) > 0\n      good: score > 1\n      ready: age > 3\n"
    text = entities.read_text(encoding="utf-8")
    for was, now in (
        ("      licensed_adult:", f"{more}      licensed_adult:"),
        ("{to: persons}", "{to: persons, back: tours}"),
    ):
        assert was in text
        text = text.replace(was, now)
    entities.write_text(text, encoding="utf-8")

    def people(step: str) -> dict[str, list[str] | None]:
        listed = by(names_of(Workspace(tmp_path / "city"), step, None)["columns"]["persons"])
        return {name: listed[name].get("late") for name in ("busy", "good", "score", "ready") if name in listed}

    assert people("travel.owns") == {"busy": ["make_tours"], "good": ["score"], "ready": None}
    assert people(MODE) == {"busy": None, "good": None, "score": None, "ready": None}


@pytest.mark.slow
def test_a_column_that_a_later_step_fills_is_empty_in_a_starter(cars):
    late = {c["name"]: c["late"] for c in cars["columns"]["households"] if c.get("late")}
    assert late["auto_ownership"] == ["auto_ownership"]
    assert late["num_hh_Van"] == ["initialize_vehicles", "vehicle_type_choice"]  # as they run
    assert "num_workers" not in late and "income" not in late


def test_every_function_that_an_expression_knows_is_explained():
    assert set(FUNCTIONS) == {*function_names(), "count", "sum", "any", "mean", "skim"} | {"left", "to_number"}
    for name, (written, says) in FUNCTIONS.items():
        assert written.startswith(f"{name}(") and says


def test_a_name_without_words_shows_tidied():
    assert plain_name("coef_age_16_plus_asc") == "Age 16 plus constant"
    assert plain_name("origTNCWait") == "Orig TNC wait"
    assert plain_name("hh_size-class") == "Household size-class"


def test_a_model_opens_whose_tables_are_not_all_declared(tmp_path):
    """Check says what is missing; the page and the list of names are there while it is put right."""
    models = tmp_path / "packages" / "p" / "models"
    models.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("name: small\nrun: [p]\n")
    (models.parent / "package.yaml").write_text("package: p\nsteps:\n  - model: models/m.yaml\n")
    entities = "entities:\n  tours:\n    key: tour_id\n    attrs: {miles: float}\n"
    (models / "m.csv").write_text("name,index,value\nlate,,1\n")
    (models / "tdd.csv").write_text("start,end\n5,6\n6,7\n")
    spec = "unit: tours\nalternatives_from: tdd\nalternatives: [tdd]\nfiles: {tdd: tdd.csv}\ncoefficients: m.csv\n"
    terms = "utilities:\n  - p.late * alt.start * chooser.miles\n"
    for text, held in (
        (spec + terms, entities),
        (spec + terms, "entities: {}\n"),
        (spec.replace("alternatives_from: tdd\nalternatives: [tdd]", "alternatives: [a, b]") + terms, entities),
    ):
        (models / "m.yaml").write_text("model: m\n" + text)
        (models.parent / "entities.yaml").write_text(held)
        ws = Workspace(tmp_path)
        shown = ws.step("p.m")["model"]
        assert {n["whose"] for n in shown["brief"].values() if "whose" in n} <= {*shown["whose"]}
        listed = names_of(ws, "p.m", None)
        assert {o["whose"] for o in listed["own"]} | {p["table"] for p in listed["places"]} <= {*listed["whose"]}


def test_a_model_whose_alternatives_are_a_grid_of_numbers_opens_and_has_its_names(tmp_path):
    ws = Workspace(leg_departures_project.make(tmp_path))
    assert ws.step("travel.tdc")["model"]
    assert by(names_of(ws, "travel.tdc", None)["places"])["chooser"]["table"] == "trips"


def test_a_time_of_day_that_the_spec_says_itself_is_a_word_with_a_clock(cars):
    ws = cars["ws"]
    model = ws.step("activitysim.school_location")["model"]
    period = next(p for p in model["parts"] if p["name"] == "od.period")
    said = model["names"][period["tokens"][0]["ref"]]
    assert (said["kind"], said["label"], said["word"]) == ("fixed", "MD", "Midday")
    assert model["whose"][said["whose"]]["icon"] == "clock"
    names = names_of(ws, "activitysim.school_location", None)
    assert names["whose"]["fixed"]["icon"] == "clock"
