"""A coefficient with several numbers as one row of the Scenarios sheet (ui/scenario_numbers.py): what the page shows of it, and an
edit of all of its numbers, or of some. After each edit the numbers are compared with those that a run of the scenario reads."""

import shutil
from functools import lru_cache

import pytest

from choicegraph.core.settings import coefficient_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import scenario_sheet
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

ROW = "coefficients/tour_mode/asc"
SOME = {"low/shared_ride": -1.5, "low/train": 0.1, "low/bus": 0.3, "*/shared_ride": -1.9, "*/train": -0.2, "*/bus": -0.1, "*/ferry": 0.2, "*/walk": 0.9, "*/bike": -2.5, "high/bike": -3.0}  # fmt: skip
STUDY = "runs: 3\nvary:\n  coefficients:\n    tour_mode: {%s}\n"


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = copy_city(tmp_path_factory.mktemp("numbers") / "city")
    (root / "scenarios").mkdir()
    (root / "scenarios/one.yaml").write_text("description: a try\n", encoding="utf-8")
    return root


@pytest.fixture
def city(made, tmp_path):
    return shutil.copytree(made, tmp_path / "city")


at = lru_cache(maxsize=2)(Workspace)  # one app for the edits of a test: each start reads the whole project


def put(root, column="one", row=ROW, **args) -> dict:
    if "values" in args:
        args["values"] = {f"asc[{k}]": v for k, v in args["values"].items()}
    return at(root).edit("", "", "set_numbers", {"column": f"scenario/{column}", "row": row, **args})["sheet"]


def text(root, name="one.yaml") -> str:
    return (root / "scenarios" / name).read_text(encoding="utf-8")


def write(root, body: str, name="one.yaml") -> None:
    (root / "scenarios" / name).write_text(body, encoding="utf-8")


def sheet_of(root) -> dict:
    return scenario_sheet.sheet(Workspace(root))


def row_of(sheet: dict) -> dict:
    return next(r for r in sheet["rows"] if r["id"] == ROW)


def said(sheet: dict, column="scenario/one", what="own") -> dict:
    """What the row says of a column: a number by its keys -> its text."""
    numbers = row_of(sheet)["numbers"]
    return {numbers["names"][int(k)][4:-1]: v for k, v in numbers["said"].get(column, {what: {}})[what].items()}


def reads(root, scenario="one") -> dict[str, float]:
    """The numbers of asc that a run of the scenario reads."""
    package = ProjectDecl.load(root, scenario=scenario).load_package("travel")
    return {c.shown[4:-1]: c.value for c in coefficient_rows.cells(package, "tour_mode") if c.name == "asc"}


def test_the_row_has_each_number_by_its_keys(city):
    write(city, "coefficients: {tour_mode: {'asc[*/bus]': 1, 'asc[low/bus]': 2}}\n")
    row = row_of(sheet_of(city))
    numbers = row["numbers"]
    assert numbers["by"][-1] == "option" and numbers["every"] == "asc[*/*]"
    assert [v for v, _ in numbers["keys"][0]] == ["low", "high", "*"]  # any other comes last
    places = [f"{numbers['keys'][0][a][0]}/{numbers['keys'][1][b][0]}" for a, b in numbers["at"]]
    assert dict(zip(places, map(float, numbers["base"]))) == SOME
    assert said(sheet_of(city)) == {"*/bus": "1", "low/bus": "2"}


def test_one_value_for_all_and_then_another_one_for_some(city):
    out = put(city, all="0")
    assert text(city) == "description: a try\ncoefficients:\n  tour_mode:\n    asc[*/*]: 0\n"
    assert said(out) == dict.fromkeys(SOME, "0") and reads(city) == dict.fromkeys(SOME, 0)
    out = put(city, values={"low/bus": "-0.5"}, was={"asc[low/bus]": "0"})
    assert "    asc[*/*]: 0\n    asc[low/bus]: -0.5\n" in text(city)
    assert said(out) == {**dict.fromkeys(SOME, "0"), "low/bus": "-0.5"}
    assert reads(city) == {**dict.fromkeys(SOME, 0), "low/bus": -0.5}
    put(city, values={"low/bus": "0"})  # as all the others again, so its line goes
    assert text(city).endswith("  tour_mode:\n    asc[*/*]: 0\n")
    put(city, all="1.5")
    assert reads(city) == dict.fromkeys(SOME, 1.5)
    assert put(city, all="")["rows"] == [] and text(city) == "description: a try\n"


def test_one_that_goes_back_leaves_the_others_as_they_are(city):
    write(city, "coefficients: {tour_mode: {'asc[low/*]': 1}}\n")
    out = put(city, values={"low/train": ""})
    assert said(out) == {"low/shared_ride": "1", "low/bus": "1"}
    assert reads(city) == {**SOME, "low/shared_ride": 1, "low/bus": 1}
    put(city, values={"low/shared_ride": "", "low/bus": ""})
    assert text(city) == "constants: {}\n" and reads(city) == SOME


def test_a_number_for_any_other_key_is_a_row_of_a_csv_as_its_name_is_that_of_several(city):
    out = put(city, values={"*/train": "4"})
    assert text(city, "one_tour_mode.csv") == "name,index,value\nasc,*/train,4\n"
    assert "tour_mode: one_tour_mode.csv\n" in text(city)
    assert said(out) == {"*/train": "4"} and reads(city) == {**SOME, "*/train": 4}
    put(city, values={"*/train": "5", "low/bus": "6"})
    assert reads(city) == {**SOME, "*/train": 5, "low/bus": 6}
    put(city, values={"*/train": "", "low/bus": ""})
    assert not (city / "scenarios/one_tour_mode.csv").exists() and reads(city) == SOME


def test_many_go_to_a_csv_beside_the_values_that_the_file_has(city):
    write(city, "coefficients:\n  tour_mode:\n    b_cost: -0.5   # dearer\n    asc[low/bus]: 0.6\n")
    many = {k: str(n) for n, k in enumerate(SOME, 1)}
    out = put(city, values=many)
    assert said(out) == many and reads(city) == {k: float(v) for k, v in many.items()}
    assert "b_cost: -0.5   # dearer\n" in text(city) and "file: one_tour_mode.csv" in text(city)
    assert len(text(city, "one_tour_mode.csv").splitlines()) == 11
    out = put(city, all="2")  # one value again, and no CSV
    assert reads(city) == dict.fromkeys(SOME, 2) and not (city / "scenarios/one_tour_mode.csv").exists()
    assert row_of(out)["cells"]["scenario/one"]["text"] == "2"


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({"all": "much"}, "asc is a number, not 'much'"),
        ({"values": {"low/bus": "1", "low/train": "x"}}, "asc is a number, not 'x'"),
        ({"values": {"mid/bus": "1"}}, r"asc of tour_mode has no value asc\[mid/bus\]"),
        ({"values": {"low/bus": "1"}, "was": {"asc[low/bus]": "3"}}, "changed in the file while you typed"),
        ({"values": {}, "row": "coefficients/tour_mode/b_cost"}, "b_cost of tour_mode has no values"),
        ({"values": {}, "row": "coefficients/nothing/asc"}, "asc of nothing has no values"),
    ],
)
def test_what_is_wrong_with_one_number_writes_none(city, args, why):
    with pytest.raises(ChoicegraphError, match=why):
        put(city, **args)
    assert text(city) == "description: a try\n"


def test_a_scenario_has_the_numbers_of_the_one_that_it_starts_from(city):
    write(city, "coefficients: {tour_mode: {'asc[*/bus]': 1, 'asc[low/train]': 2}}\n")
    write(city, "extends: one\ncoefficients: {tour_mode: {'asc[low/bus]': 3}}\n", "two.yaml")
    write(city, "extends: two\n", "three.yaml")
    sheet = sheet_of(city)
    assert said(sheet, "scenario/two") == {"low/bus": "3"}
    assert said(sheet, "scenario/two", "theirs") == {"*/bus": ["1", "one"], "low/train": ["2", "one"]}
    assert said(sheet, "scenario/three", "theirs")["low/bus"] == ["3", "two"]
    out = put(city, "two", all="0")
    assert said(out, "scenario/two", "theirs") == {} and reads(city, "three") == dict.fromkeys(SOME, 0)


def test_a_study_varies_all_of_them_together_or_each_by_itself(city):
    (city / "studies").mkdir()
    file = city / "studies/far.yaml"
    file.write_text(STUDY % "'asc[*/*]': {sd: 10%}", encoding="utf-8")
    numbers = row_of(sheet_of(city))["numbers"]["said"]["study/far"]
    assert numbers["all"]["text"] == "sd 10%" and numbers["all"]["row"] == f"{ROW}[*/*]" and numbers["own"] == {}
    file.write_text(STUDY % "'asc[low/bus]': {sd: 10%}, 'asc[*/bike]': {sd: 0.2}", encoding="utf-8")
    sheet = sheet_of(city)
    (its,) = row_of(sheet)["numbers"]["said"]["study/far"]["own"].values()
    assert (its["text"], its["row"]) == ("sd 10%", f"{ROW}[low/bus]")
    apart = next(r for r in sheet["rows"] if r["id"] == f"{ROW}[*/bike]")  # of two of them: a row of its own
    assert apart["cells"]["study/far"]["text"] == "sd 0.2"


def test_the_closed_row_has_one_value_where_all_have_it_and_says_whose_it_is(city):
    write(city, "coefficients: {tour_mode: {'asc[*/*]': 1}}\n")
    write(city, "extends: one\n", "two.yaml")
    write(city, "extends: one\ncoefficients: {tour_mode: {'asc[low/bus]': 3}}\n", "three.yaml")
    row = row_of(sheet_of(city))
    assert {c: x["text"] for c, x in row["cells"].items()} == {"scenario/one": "1", "scenario/three": ""}
    assert row["below"] == {"scenario/two": {"text": "1", "from": "one"}}
