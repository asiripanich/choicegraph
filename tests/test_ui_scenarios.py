"""The Scenarios sheet (ui/scenario_sheet.py): what every scenario changes side by side, a cell of it, and whole scenarios."""

import threading
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

from choicegraph.core.settings import coefficient_rows, extends, groups
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import scenario_sheet, settings_pages
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

CONSTANTS = "fuel: 18.29    # cents a kilometre\nwait_by_area: {1: 5.5, 2: 9.5}\n"
DEARER = """# Fuel at 25 cents.
description: dearer fuel
constants:
  fuel: 25   # as in 2008
coefficients:
  tour_mode:
    b_cost: -0.5
"""
TRAINS = "coefficients:\n  tour_mode: trains.csv\n"
FUTURE = """constants: {fuel: 22, wait_by_area: {1: 4}}
coefficients: {tour_mode: {'asc[low/train]': 0.4, b_cost: -0.3}}
"""
ROWS = 'name,index,value\n# trains are liked\nasc,low/train,-1\n"asc",*/train,-1.2\n'
KINDS, ALTS = ("low", "mid", "high"), ("shared_ride", "train", "bus", "ferry", "walk", "bike")
SKIMS = ("CAR_FAR", "BUS_FAR", "BUS_WAIT")


@pytest.fixture
def city(tmp_path):
    """The test city with two constants and two scenarios, one of them with its coefficients in a CSV."""
    root = copy_city(tmp_path / "city")
    (root / "constants.yaml").write_text(CONSTANTS, encoding="utf-8")
    (root / "scenarios").mkdir()
    for name, text in {"dearer.yaml": DEARER, "trains.yaml": TRAINS, "trains.csv": ROWS}.items():
        (root / "scenarios" / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def region(tmp_path):
    """The test city with its zones and skims from files, which are not there, and one scenario."""
    root = copy_city(tmp_path / "region")
    project = root / "project.yaml"
    told = project.read_text(encoding="utf-8").replace(
        "data: data.py:build", "inputs: {zones: land_use.csv}\nskims: skims.omx"
    )
    project.write_text(told, encoding="utf-8")
    (root / "scenarios").mkdir()
    (root / "scenarios" / "dearer_driving.yaml").write_text("description: driving costs more\n", encoding="utf-8")
    return root


at = lru_cache(maxsize=2)(Workspace)  # one app for the edits of a test: each start reads the whole project


def do(root: Path, op: str, column: str = "", **args) -> dict:
    return at(root).edit("", "", op, {"column": f"scenario/{column}", **args})


def put(root: Path, column: str, row: str, value: str, **more) -> dict:
    return do(root, "set_cell", column, row=row, value=value, **more)


def cells(sheet: dict) -> dict[str, dict[str, str]]:
    """What each scenario says of each row; the studies are in test_ui_study_columns.py."""
    said = {
        r["id"]: {c.split("/")[1]: x["text"] for c, x in r["cells"].items() if c[:5] != "study"} for r in sheet["rows"]
    }
    return {row: its for row, its in said.items() if its}


def text(root: Path, name: str) -> str:
    return (root / "scenarios" / name).read_text(encoding="utf-8")


def test_a_row_for_each_thing_that_some_scenario_changes_with_what_the_project_has(city):
    sheet = scenario_sheet.sheet(Workspace(city))
    assert cells(sheet) == {
        "constants/fuel": {"dearer": "25"},
        "coefficients/tour_mode/b_cost": {"dearer": "-0.5"},
        "coefficients/tour_mode/asc": {"trains": ""},  # some of its numbers: tests/test_ui_scenario_numbers.py
    }
    fuel, cost, asc = sheet["rows"]
    assert (fuel["base"], fuel["says"], fuel["there"]) == ("18.29", "cents a kilometre", True)
    assert fuel["cells"]["scenario/dearer"]["note"] == "as in 2008"
    assert cost["base"] == "-0.35" and "numbers" not in cost
    assert (asc["name"], asc["base"], asc["unit"]) == ("asc", "-3 to 0.9", "10 numbers")
    dearer, trains = sheet["columns"]
    assert (dearer["name"], dearer["says"], dearer["owned"], dearer["from"]) == ("dearer", "dearer fuel", True, None)
    assert trains["says"] == ""
    offers = sheet["offers"]
    assert [o["name"] for o in offers["constants"]] == ["fuel", "wait_by_area", "wait_by_area[1]", "wait_by_area[2]"]
    assert "tour_mode" in [o["model"] for o in offers["coefficients"]] and not offers["scales"]
    assert [o["name"] for o in offers["options"]] == ["households", "firms"]


def test_the_coefficients_that_a_row_can_be_of_come_for_one_model(city):
    found = scenario_sheet.numbers(Workspace(city), "tour_mode")["coefficients"]
    by_name = {c["name"]: [r["name"] for r in c["rows"]] for c in found}
    assert by_name["b_cost"] == ["b_cost"] and by_name["asc"][:2] == ["asc[*/*]", "asc[low/shared_ride]"]
    with pytest.raises(ChoicegraphError, match="no model 'nothing'"):
        scenario_sheet.numbers(Workspace(city), "nothing")


def test_a_cell_writes_the_lines_that_it_is_about_and_an_empty_one_takes_them_out(city):
    out = put(city, "dearer", "constants/fuel", "30", was="25")
    assert text(city, "dearer.yaml") == DEARER.replace("fuel: 25 ", "fuel: 30 ")
    assert cells(out["sheet"])["constants/fuel"] == {"dearer": "30"}
    assert out["changes"]["groups"][0]["items"][0]["was"] == "25"
    put(city, "dearer", "constants/wait_by_area[2]", "4")
    put(city, "dearer", "coefficients/tour_mode/asc[*/train]", "-2")
    put(city, "dearer", "options/households", "500")
    assert "  wait_by_area:\n    2: 4\n" in text(city, "dearer.yaml")
    assert "    asc[*/train]: -2\noptions:\n  households: 500\n" in text(city, "dearer.yaml")
    put(city, "dearer", "constants/wait_by_area[2]", "")
    put(city, "dearer", "coefficients/tour_mode/asc[*/train]", "")
    put(city, "dearer", "options/households", "")
    assert text(city, "dearer.yaml") == DEARER.replace("fuel: 25 ", "fuel: 30 ")


def test_the_last_cell_out_leaves_a_scenario_that_changes_nothing(city):
    (city / "scenarios/dearer.yaml").write_text("constants:\n  fuel: 25\n", encoding="utf-8")
    put(city, "dearer", "constants/fuel", "")
    assert text(city, "dearer.yaml") == "constants: {}\n" and not scenario_sheet.problems(Workspace(city))


def test_a_row_of_a_csv_is_changed_there_and_the_last_one_takes_the_csv(city):
    put(city, "trains", "coefficients/tour_mode/asc[low/train]", "-0.7")
    assert text(city, "trains.csv") == ROWS.replace("low/train,-1\n", "low/train,-0.7\n")
    put(city, "trains", "coefficients/tour_mode/asc[low/train]", "")
    assert text(city, "trains.csv") == ROWS.replace("asc,low/train,-1\n", "")
    put(city, "trains", "coefficients/tour_mode/b_cost", "-0.4")
    assert text(city, "trains.yaml") == "coefficients:\n  tour_mode: {file: trains.csv, b_cost: -0.4}\n"
    put(city, "trains", "coefficients/tour_mode/asc[*/train]", "")
    assert not (city / "scenarios/trains.csv").exists()
    assert text(city, "trains.yaml") == "coefficients:\n  tour_mode: {b_cost: -0.4}\n"
    out = put(city, "trains", "coefficients/tour_mode/b_cost", "")
    assert text(city, "trains.yaml") == "constants: {}\n" and "trains" in [c["name"] for c in out["sheet"]["columns"]]
    put(city, "trains", "options/households", "90")
    assert text(city, "trains.yaml") == "options:\n  households: 90\n"  # the empty constants: has done its work


@pytest.mark.parametrize(
    ("row", "value", "why"),
    [
        ("coefficients/tour_mode/b_cost", "much", "b_cost is a number, not 'much'"),
        ("coefficients/tour_mode/b_cots", "1", "b_cots"),
        ("constants/petrol", "1", "petrol"),
        ("elsewhere/petrol", "1", "no row 'elsewhere/petrol'"),
        ("constants/fuel", "26", "changed in the file while you typed: it is 25 now, not 24"),
    ],
)
def test_what_a_run_would_not_read_is_refused_and_nothing_is_written(city, row, value, why):
    more = {"was": "24"} if value == "26" else {}
    with pytest.raises(ChoicegraphError, match=why):
        put(city, "dearer", row, value, **more)
    assert text(city, "dearer.yaml") == DEARER


def test_skims_are_read_times_a_number(region):
    put(region, "dearer_driving", "skims/*_FAR", "1.1")
    assert "skims:\n  times:\n    '*_FAR': 1.1\n" in text(region, "dearer_driving.yaml")
    put(region, "dearer_driving", "skims/*_FAR", "")
    assert "skims" not in text(region, "dearer_driving.yaml")


def test_skims_of_other_files_are_still_read_times_the_number(region):
    file = region / "scenarios" / "dearer_driving.yaml"
    file.write_text(file.read_text(encoding="utf-8") + "skims: {times: {'*_FAR': 1.1}}\n", encoding="utf-8")
    out = put(region, "dearer_driving", "skim files/skims", "skims_2050")
    assert {"skims/*_FAR", "skim files/skims"} <= {r["id"] for r in out["sheet"]["rows"]}
    assert "skims: [skims_2050, {times: {'*_FAR': 1.1}}]\n" in text(region, "dearer_driving.yaml")
    out = put(region, "dearer_driving", "skim files/skims", "")
    assert cells(out["sheet"])["skims/*_FAR"] == {"dearer_driving": "1.1"}
    assert "2050]" not in text(region, "dearer_driving.yaml")


def test_a_table_is_read_from_another_file(region):
    out = put(region, "dearer_driving", "inputs/zones", "land_use_2050.csv")
    table = next(r for r in out["sheet"]["rows"] if r["id"] == "inputs/zones")
    assert table["cells"]["scenario/dearer_driving"]["text"] == "land_use_2050.csv" and table["base"]


def test_a_scenario_that_scales_a_skim_keeps_what_the_project_scales(region):
    project = region / "project.yaml"
    said = project.read_text(encoding="utf-8")
    project.write_text(said.replace("skims.omx", "[skims.omx, {times: {'*_WAIT': 0.9}}]"), encoding="utf-8")
    out = put(region, "dearer_driving", "skims/*_FAR", "1.1")
    assert cells(out["sheet"]) == {"skims/*_FAR": {"dearer_driving": "1.1"}}
    scaling = ProjectDecl.load(region, scenario="dearer_driving").scaling
    assert scaling is not None and scaling.within(["A_FAR", "A_WAIT", "A_COST"]) == {"A_WAIT": 0.9, "A_FAR": 1.1}
    out = put(region, "dearer_driving", "skims/BUS_WAIT", "1.2")
    assert next(r for r in out["sheet"]["rows"] if r["id"] == "skims/BUS_WAIT")["base"] == "0.9"


def test_a_scenario_of_the_project_that_this_one_extends_is_copied_at_its_first_edit(city, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("name: child\nextends: ../city\n", encoding="utf-8")
    assert [c["owned"] for c in scenario_sheet.sheet(Workspace(child))["columns"]] == [False, False]
    out = put(child, "trains", "coefficients/tour_mode/asc[low/train]", "-0.7")
    assert text(child, "trains.csv") == ROWS.replace("low/train,-1\n", "low/train,-0.7\n")
    assert text(child, "trains.yaml") == TRAINS == text(city, "trains.yaml") and text(city, "trains.csv") == ROWS
    assert [c["owned"] for c in out["sheet"]["columns"]] == [False, True]
    with pytest.raises(ChoicegraphError, match="copy it"):
        do(child, "rename_scenario", "dearer", name="other")
    with pytest.raises(ChoicegraphError, match="can't be deleted here"):
        do(child, "delete_scenario", "dearer")


def test_what_a_scenario_changes_is_named_and_put_together(city):
    do(city, "name_parts", "dearer", parts={"driving": ["constants.fuel"], "all fares": ["b_cost", "fuel"]})
    with_parts = DEARER + "parts:\n  driving: constants.fuel\n  all fares: [b_cost, fuel]\n"
    assert text(city, "dearer.yaml") == with_parts
    do(city, "name_parts", "dearer", parts={"driving": ["constants.fuel"]})
    assert text(city, "dearer.yaml") == DEARER + "parts:\n  driving: constants.fuel\n"
    do(city, "name_parts", "dearer", parts={})
    assert text(city, "dearer.yaml") == DEARER
    with pytest.raises(ChoicegraphError, match="the results have a column of that name"):
        do(city, "name_parts", "dearer", parts={"all": ["fuel"]})


def test_the_project_is_described_beside_its_scenarios(city):
    project = city / "project.yaml"
    was = project.read_text(encoding="utf-8")
    is_ = lambda words: at(city).edit("", "", "describe_scenario", {"column": "project", "value": words})["sheet"][
        "says"
    ]
    said = lambda line: project.read_text(encoding="utf-8") == was.replace("name: city\n", f"name: city\n{line}")
    assert is_(" 2023, as\ncounted ") == "2023, as counted" and said("description: 2023, as counted\n")
    assert (
        is_("2050") == "2050" and said("description: '2050'\n") and extends.resolve(city).raw["description"] == "2050"
    )
    assert is_("") == "" and said("")
    project.write_text(was.replace("name: city\n", ""), encoding="utf-8")
    assert is_("today") == "today" and "\ndescription: today\n" in project.read_text(encoding="utf-8")
    project.write_text(was + "description: 2023\n", encoding="utf-8")  # as somebody writes it by hand
    assert scenario_sheet.sheet(Workspace(city))["says"] == "2023"


def test_a_scenario_is_made_copied_described_renamed_and_deleted(city):
    out = do(city, "new_scenario", name="empty")
    assert text(city, "empty.yaml") == "constants: {}\n" and out["name"] == "empty"
    do(city, "describe_scenario", "empty", value="nothing: yet")
    assert text(city, "empty.yaml") == "description: 'nothing: yet'\nconstants: {}\n"
    do(city, "describe_scenario", "dearer", value="much dearer fuel")
    assert text(city, "dearer.yaml") == DEARER.replace("dearer fuel", "much dearer fuel")
    do(city, "new_scenario", name="more_trains", like="scenario/trains")
    assert text(city, "more_trains.yaml") == "coefficients:\n  tour_mode: more_trains.csv\n"
    assert text(city, "more_trains.csv") == ROWS
    (city / "studies").mkdir()
    (city / "studies/both.yaml").write_text("scenarios: [dearer, trains]   # two\nruns: 2\n", encoding="utf-8")
    do(city, "rename_scenario", "trains", name="rail")
    assert (city / "studies/both.yaml").read_text(encoding="utf-8").startswith("scenarios: [dearer, rail]   # two\n")
    assert not (city / "scenarios/trains.csv").exists() and text(city, "rail.csv") == ROWS
    with pytest.raises(ChoicegraphError, match="the study both runs rail"):
        do(city, "delete_scenario", "rail")
    out = do(city, "delete_scenario", "more_trains")
    assert not list((city / "scenarios").glob("more_trains*"))
    assert [c["name"] for c in out["sheet"]["columns"]] == ["dearer", "empty", "rail", "both"]


@pytest.fixture
def tree(city):
    """The test city with 2050, a toll in 2050, and trains that people like on top of that toll."""
    (city / "scenarios/2050.yaml").write_text(FUTURE, encoding="utf-8")
    (city / "scenarios/toll.yaml").write_text("extends: 2050\nconstants: {fuel: 30}\n", encoding="utf-8")
    liked = "extends: toll\ncoefficients: {tour_mode: {'asc[*/train]': 0.5}}\n"
    (city / "scenarios/liked.yaml").write_text(liked, encoding="utf-8")
    return city


def below(sheet: dict, name: str) -> dict[str, tuple[str, str]]:
    """What a scenario has from those that it starts from: a row -> the value and whose it is."""
    its = {r["id"]: r["below"].get(f"scenario/{name}") for r in sheet["rows"]}
    return {row: (x["text"], x["from"]) for row, x in its.items() if x}


def test_a_scenario_has_what_the_ones_that_it_starts_from_say_with_the_name_of_the_nearest(tree):
    sheet = scenario_sheet.sheet(Workspace(tree))
    waits, cost = ("constants/wait_by_area[1]", ("4", "2050")), ("coefficients/tour_mode/b_cost", ("-0.3", "2050"))
    assert below(sheet, "2050") == below(sheet, "dearer") == {}
    assert below(sheet, "toll") == dict([waits, cost, ("coefficients/tour_mode/asc", ("", "2050"))])
    assert below(sheet, "liked") == dict([waits, cost, ("constants/fuel", ("30", "toll"))])
    heads = {c["name"]: (c["extends"], c["starts"], c["children"]) for c in sheet["columns"]}
    assert heads["2050"] == ("", ["dearer", "trains"], ["toll"])
    assert heads["toll"] == ("2050", ["2050", "dearer", "trains"], ["liked"])
    assert heads["liked"] == ("toll", ["2050", "toll", "dearer", "trains"], [])


def test_a_scenario_stands_before_those_that_start_from_it(tree):
    (tree / "scenarios/also.yaml").write_text("extends: 2050\n", encoding="utf-8")
    sheet = scenario_sheet.sheet(Workspace(tree))
    in_order = [("2050", 1), ("also", 2), ("toll", 2), ("liked", 3), ("dearer", 1), ("trains", 1)]
    assert [(c["name"], c["depth"]) for c in sheet["columns"]] == in_order
    # what makes a year stands first, and the coefficients last
    (tree / "scenarios/also.yaml").write_text("extends: liked\noptions: {households: 10}\n", encoding="utf-8")
    sheet = scenario_sheet.sheet(Workspace(tree))
    assert list(dict.fromkeys(r["part"] for r in sheet["rows"])) == ["constants", "options", "coefficients"]
    # a circle, and one that starts from what is not there, are shown too
    (tree / "scenarios/2050.yaml").write_text("extends: also\n" + FUTURE, encoding="utf-8")
    (tree / "scenarios/dearer.yaml").write_text("extends: nobody\n" + DEARER, encoding="utf-8")
    names = [(c["name"], c["depth"]) for c in scenario_sheet.sheet(Workspace(tree))["columns"]]
    assert names == [("dearer", 1), ("trains", 1), ("2050", 1), ("toll", 2), ("liked", 3), ("also", 4)]


def test_a_scenario_is_made_from_another_and_let_go_again(tree):
    do(tree, "new_scenario", name="rail", extends="2050")
    assert text(tree, "rail.yaml") == "extends: 2050\n"
    out = do(tree, "start_scenario", "rail", extends="toll")
    assert text(tree, "rail.yaml") == "extends: toll\n" and below(out["sheet"], "rail")["constants/fuel"] == (
        "30",
        "toll",
    )
    do(tree, "start_scenario", "dearer", extends="2050")  # what it is stays the first line
    assert text(tree, "dearer.yaml") == DEARER.replace("dearer fuel\n", "dearer fuel\nextends: 2050\n")
    do(tree, "start_scenario", "dearer", extends="")
    assert text(tree, "dearer.yaml") == DEARER
    out = do(tree, "start_scenario", "rail", extends="")
    assert text(tree, "rail.yaml") == "constants: {}\n" and below(out["sheet"], "rail") == {}


@pytest.mark.parametrize(
    ("column", "extends", "why"),
    [
        ("2050", "2050", "2050 is this scenario itself"),
        ("2050", "liked", "liked is a scenario that starts from 2050"),
        ("toll", "2051", "2051"),
        ("modes", "2050", "holds what the calibration modes found"),
    ],
)
def test_what_a_scenario_cannot_start_from_is_refused(tree, column, extends, why):
    (tree / "scenarios/modes.yaml").write_text("# written by choicegraph calibrate\n" + DEARER, encoding="utf-8")
    with pytest.raises(ChoicegraphError, match=why):
        do(tree, "start_scenario", column, extends=extends)


def test_a_scenario_that_others_start_from_takes_them_to_its_new_name_and_stays(tree):
    (tree / "studies").mkdir()
    (tree / "studies/both.yaml").write_text("scenarios: [2050, toll]\nruns: 2\n", encoding="utf-8")
    do(tree, "rename_scenario", "2050", name="2051")
    assert text(tree, "toll.yaml") == "extends: 2051\nconstants: {fuel: 30}\n"
    assert (tree / "studies/both.yaml").read_text(encoding="utf-8") == "scenarios: [2051, toll]\nruns: 2\n"
    do(tree, "rename_scenario", "2051", name="1e3")  # a number to YAML too, but another one than its text
    assert text(tree, "toll.yaml").startswith("extends: '1e3'\n")
    (tree / "studies/both.yaml").unlink()
    with pytest.raises(ChoicegraphError, match="toll starts from 1e3: say whether it stays"):
        do(tree, "delete_scenario", "1e3")


def of_a_run(root: Path, name: str) -> dict:
    """What a run of a scenario reads: the numbers, the options and the files."""
    decl = ProjectDecl.load(root, scenario=name)
    package = decl.load_package("travel")
    numbers = {(c.name, c.index, c.alt): c.value for c in coefficient_rows.cells(package, "tour_mode")}
    # a kind of household that a file has no row for has the number of all of them
    every = {
        (kind, alt): numbers.get(("asc", kind, alt), numbers.get(("asc", "*", alt))) for kind in KINDS for alt in ALTS
    }
    others = {key: value for key, value in numbers.items() if key[0] != "asc"}
    times = decl.scaling.within(SKIMS) if decl.scaling is not None else {}
    return {"constants": decl.constants.values, "options": decl.options, "inputs": decl.inputs, "skims": decl.skims,
            "times": times, "asc": every, "coefficients": others}  # fmt: skip


def test_a_scenario_that_goes_leaves_what_it_changes_to_those_that_start_from_it(tree):
    toll, liked = of_a_run(tree, "toll"), of_a_run(tree, "liked")
    out = do(tree, "delete_scenario", "2050", others="keep")
    assert text(tree, "toll.yaml") == (
        "constants: {fuel: 30, wait_by_area: {1: 4}}\n"
        "coefficients:\n  tour_mode:\n    asc[low/train]: 0.4\n    b_cost: -0.3\n"
    )
    assert [c["name"] for c in out["sheet"]["columns"]] == ["dearer", "toll", "liked", "trains"]
    assert (of_a_run(tree, "toll"), of_a_run(tree, "liked")) == (toll, liked)
    do(tree, "delete_scenario", "toll", others="keep")
    # its own asc[*/train] left nothing of asc[low/train], so that isn't written
    assert text(tree, "liked.yaml").startswith("coefficients: {tour_mode: {'asc[*/train]': 0.5, b_cost: -0.3}}\n")
    assert "low" not in text(tree, "liked.yaml") and of_a_run(tree, "liked") == liked


def test_what_it_changes_for_a_group_of_people_stays_too(tree):
    for name, said in {
        "older.yaml": "groups:\n  old: {constants: {fuel: 1}, skims: {times: {'*_fare': 0}}}\n  rich: {constants: {fuel: 2}}\n",
        "later.yaml": "extends: older\ngroups:\n  old: {constants: {fuel: 3}}\n",
    }.items():
        (tree / "scenarios" / name).write_text(said, encoding="utf-8")

    def of(name: str) -> dict:
        return groups.written(ProjectDecl.load(tree, scenario=name).scenario.groups, None)

    before = of("later")
    assert before["old"] == {"constants": {"fuel": 3}, "skims": {"times": {"*_fare": 0}}} and [*before] == [
        "old",
        "rich",
    ]
    do(tree, "delete_scenario", "older", others="keep")
    assert "extends" not in text(tree, "later.yaml") and of("later") == before


SEGMENTS = """old:
  description: people of 65 or over
  persons: age >= 65
poor: {households: income < 30000}
drives: {tours: tour_mode == 'drive'}
"""


@pytest.fixture
def grouped(city):
    """The city with segments, and a scenario that changes something for one of them."""
    (city / "segments.yaml").write_text(SEGMENTS, encoding="utf-8")
    (city / "scenarios" / "free.yaml").write_text(
        "constants: {fuel: 20}\ngroups:\n  old:  # from their birthday on\n    skims: {times: {'*_fare': 0}}\n",
        encoding="utf-8",
    )
    return city


def test_a_change_for_a_group_has_a_row_under_that_for_everybody(grouped):
    waits = "skims: {times: {'*_wait': 2, '*_fare': 1.5}}\n"  # the city has no store to read, which the sheet needs not know
    (grouped / "scenarios" / "waits.yaml").write_text(waits, encoding="utf-8")
    out = put(grouped, "free", "constants/fuel@old", "5")
    rows = {r["id"]: r for r in out["sheet"]["rows"]}
    names = [*rows]
    assert names.index("skims/*_fare@old") == names.index("skims/*_fare") + 1
    assert names.index("constants/fuel@old") == names.index("constants/fuel") + 1
    its = rows["constants/fuel@old"]
    assert (its["name"], its["group"], its["base"], its["there"], its["whose"]) == ("fuel", "old", "18.29", True, True)
    assert its["path"] == ("groups", "old", "constants", "fuel") and its["not"]["study"]
    assert not rows["coefficients/tour_mode/b_cost"]["whose"]
    assert its["cells"]["scenario/free"]["path"] == ["groups", "old", "constants", "fuel"]
    assert [(g["name"], bool(g["not"])) for g in out["sheet"]["offers"]["groups"]] == [
        ("old", False),
        ("poor", False),
        ("drives", True),
    ]


def test_a_cell_of_a_group_is_written_under_groups_and_goes_with_all_that_it_leaves_empty(grouped):
    put(grouped, "dearer", "skims/*_fare@poor", "0.5")
    put(grouped, "dearer", "constants/fuel@poor", "9")
    assert text(grouped, "dearer.yaml").startswith(DEARER)
    said = yaml.safe_load(text(grouped, "dearer.yaml"))
    assert said["groups"] == {"poor": {"skims": {"times": {"*_fare": 0.5}}, "constants": {"fuel": 9}}}
    put(grouped, "dearer", "skims/*_fare@poor", "")
    put(grouped, "dearer", "constants/fuel@poor", "")
    assert text(grouped, "dearer.yaml") == DEARER


@pytest.mark.parametrize(
    ("row", "value", "why"),
    [
        ("constants/fuel@young", "1", "no segment 'young'"),
        ("constants/fuel@drives", "1", "filter over tours"),
        ("constants/fuel@old", "{1: 2}", "one number for a group"),
        ("skims/*_fare@old", "free", "is a number"),
    ],
)
def test_what_a_group_cannot_have_is_refused(grouped, row, value, why):
    before = text(grouped, "trains.yaml")
    with pytest.raises(ChoicegraphError, match=why):
        put(grouped, "trains", row, value)
    assert text(grouped, "trains.yaml") == before


def test_a_scenario_has_the_groups_of_the_one_that_it_starts_from(grouped):
    do(grouped, "new_scenario", name="later", extends="free")
    sheet = put(grouped, "later", "constants/fuel", "30")["sheet"]
    assert below(sheet, "later") == {"skims/*_fare@old": ("0", "free")}
    sheet = put(grouped, "later", "skims/*@old", "0.5")["sheet"]  # which stands for all of *_fare
    assert below(sheet, "later") == {}


def test_the_rows_of_its_csv_go_to_a_csv_that_is_called_as_the_one_that_stays(tree):
    files = {
        "rail.yaml": "extends: trains\nconstants: {fuel: 30}\n",
        "tram.yaml": "extends: trains\ncoefficients: {tour_mode: tram.csv}\n",
        "tram.csv": "name,index,value\n# trams\nasc,low/train,0.7\n",
    }
    for name, said in files.items():
        (tree / "scenarios" / name).write_text(said, encoding="utf-8")
    rail, tram = of_a_run(tree, "rail"), of_a_run(tree, "tram")
    do(tree, "delete_scenario", "trains", others="keep")
    assert text(tree, "rail.yaml") == "constants: {fuel: 30}\ncoefficients:\n  tour_mode: rail.csv\n"
    assert text(tree, "rail.csv") == ROWS and not (tree / "scenarios/trains.csv").exists()
    assert text(tree, "tram.csv").startswith("name,index,value\n# trams\nasc,low/train,0.7\n")
    assert (of_a_run(tree, "rail"), of_a_run(tree, "tram")) == (rail, tram)


@pytest.mark.parametrize(
    ("gone", "stays"),
    [
        # without the first, a pattern of the second would stand for numbers that the first switched off, or gave two of
        ("{'asc[low/*]': 999}", "{'asc[*/train]': 0.5}"),
        ("{'mu[*]': 0.5}", "{mu: 0.9}"),
        ("{'asc[low|high/bus]': 2}", "{'asc[low/*]': 1}"),
        ("{'asc[*/*]': 1}", "{'asc[low/train]': 2, b_cost: -1}"),
    ],
)
def test_the_coefficients_stay_the_same_where_a_pattern_would_stand_for_others(tree, gone, stays):
    for name, said in {"first": gone, "second": stays}.items():
        below = "extends: first\n" if name == "second" else ""
        (tree / f"scenarios/{name}.yaml").write_text(f"{below}coefficients: {{tour_mode: {said}}}\n", encoding="utf-8")
    before = of_a_run(tree, "second")
    do(tree, "delete_scenario", "first", others="keep")
    assert of_a_run(tree, "second") == before and "extends" not in text(tree, "second.yaml")


def test_the_files_and_the_skims_of_a_scenario_that_goes_stay_too(region):
    files = {
        "2050": "inputs: {zones: {file: 2050/land_use.csv, rename: {AREA: area}}}   # of the plan\n"
        "skims: [2050.omx, {times: {'*_FAR': 1.2, BUS_WAIT: 0.5}}]\n",
        "toll": "extends: 2050\ninputs: {zones: {rename: {AREA: zone_area}}}\nskims: {times: {BUS_*: 1.1}}\n",
        "roads": "extends: 2050\nskims: roads.omx\n",
    }
    for name, said in files.items():
        (region / f"scenarios/{name}.yaml").write_text(said, encoding="utf-8")
    before = {name: of_a_run(region, name) for name in ("toll", "roads")}
    do(region, "delete_scenario", "2050", others="keep")
    assert {name: of_a_run(region, name) for name in before} == before
    assert before["toll"]["times"] == {"CAR_FAR": 1.2, "BUS_FAR": 1.1, "BUS_WAIT": 1.1}
    assert before["roads"]["times"] == {}  # other files are read as they are
    assert "land_use.csv" in text(region, "toll.yaml") and "zone_area" in text(region, "toll.yaml")


def test_a_scenario_goes_with_those_that_start_from_it_unless_a_study_runs_one(tree):
    (tree / "studies").mkdir()
    (tree / "studies/both.yaml").write_text("scenarios: [liked]\nruns: 2\n", encoding="utf-8")
    with pytest.raises(ChoicegraphError, match="the study both runs liked; take it out there first"):
        do(tree, "delete_scenario", "2050", others="too")
    (tree / "studies/both.yaml").unlink()
    out = do(tree, "delete_scenario", "2050", others="too")
    assert [c["name"] for c in out["sheet"]["columns"]] == ["dearer", "trains"]
    assert sorted(p.name for p in (tree / "scenarios").iterdir()) == ["dearer.yaml", "trains.csv", "trains.yaml"]


def test_a_copy_can_start_from_another_one(tree):
    do(tree, "new_scenario", name="toll_today", like="scenario/toll", extends="")
    assert text(tree, "toll_today.yaml") == "constants: {fuel: 30}\n"
    do(tree, "new_scenario", name="toll_dearer", like="scenario/toll", extends="dearer")
    assert text(tree, "toll_dearer.yaml") == "extends: dearer\nconstants: {fuel: 30}\n"


@pytest.mark.parametrize("name", ["", "a b", "../x", "x.yaml", "dearer"])
def test_a_name_that_cannot_be_a_scenarios_is_refused(city, name):
    with pytest.raises(ChoicegraphError, match="name is made of|already"):
        do(city, "new_scenario", name=name)


def test_the_scenario_of_a_calibration_says_so_keeps_its_name_and_its_copy_is_ones_own(city):
    made = "# written by choicegraph calibrate\n# run: modes_run\n" + DEARER
    (city / "scenarios/modes.yaml").write_text(made, encoding="utf-8")
    assert scenario_sheet.sheet(Workspace(city))["columns"][1]["from"]["run"] is None  # its run is not there
    (city / "runs/modes_run").mkdir(parents=True)
    head = scenario_sheet.sheet(Workspace(city))["columns"][1]
    assert head["from"] == {"kind": "calibration", "name": "modes", "run": "modes_run"}
    with pytest.raises(ChoicegraphError, match="holds what the calibration modes found"):
        do(city, "rename_scenario", "modes", name="other")
    out = do(city, "new_scenario", name="mine", like="scenario/modes")
    assert "written by" not in text(city, "mine.yaml")
    assert next(c for c in out["sheet"]["columns"] if c["name"] == "mine")["from"] is None


def test_a_scenario_that_a_run_would_not_read_is_shown_with_the_reason(city):
    (city / "scenarios/broken.yaml").write_text("constants:\n  petrol: 3\n", encoding="utf-8")
    sheet = scenario_sheet.sheet(Workspace(city))
    row = next(r for r in sheet["rows"] if r["id"] == "constants/petrol")
    assert not row["there"] and "petrol" in scenario_sheet.problems(Workspace(city))["scenario/broken"]


def test_the_sheet_is_read_while_an_edit_makes_its_answer(city, monkeypatch):
    """The page asks for the sheet, and an edit begins before it is made: neither waits for the other for ever."""
    ws, page = Workspace(city), settings_pages.page
    ws.state()
    asked, edits = threading.Event(), threading.Event()

    def slow(*args):
        if threading.current_thread() is reads:
            asked.set()
            edits.wait(5)
        return page(*args)

    def edit():
        with ws._at_once():  # as every edit answers
            edits.set()
            scenario_sheet.sheet(ws)

    monkeypatch.setattr(settings_pages, "page", slow)
    reads = threading.Thread(target=scenario_sheet.sheet, args=[ws], daemon=True)
    writes = threading.Thread(target=edit, daemon=True)
    reads.start()
    assert asked.wait(5)
    writes.start()
    for thread in (reads, writes):
        thread.join(5)
        assert not thread.is_alive()


def test_a_scenario_with_its_own_copy_of_a_model_has_no_cell_for_the_projects_numbers(city):
    models = city / "scenarios" / "own" / "travel" / "models"
    models.mkdir(parents=True)
    for file in ("tour_mode.yaml", "tour_mode.csv"):
        (models / file).write_text((city / "packages/travel/models" / file).read_text(encoding="utf-8"), "utf-8")
    (city / "scenarios/own.yaml").write_text("specs: own\n", encoding="utf-8")
    (city / "scenarios/onward.yaml").write_text("extends: own\n", encoding="utf-8")
    rows = scenario_sheet.sheet(Workspace(city))["rows"]
    row = next(r for r in rows if r["id"] == "coefficients/tour_mode/b_cost")
    why = "own has its own copy of this model: change the coefficient in scenarios/own/travel/models/tour_mode.csv"
    assert {c: w for c, w in row["not"].items() if w} == {"scenario/own": why, "scenario/onward": why}


def test_a_cell_of_a_list_takes_it_without_brackets(city):
    constants = city / "constants.yaml"
    constants.write_text(constants.read_text(encoding="utf-8") + "active: [WALK, BIKE]\n", encoding="utf-8")
    for typed, means in (("WALK, TAXI", ["WALK", "TAXI"]), ("BIKE", ["BIKE"]), ("[TAXI]", ["TAXI"])):
        put(city, "dearer", "constants/active", typed)
        assert yaml.safe_load(text(city, "dearer.yaml"))["constants"]["active"] == means
