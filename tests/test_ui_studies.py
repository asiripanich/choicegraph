"""A study as a column of the Scenarios sheet (ui/study_cells.py): what a cell says, what typing in one writes, and what is
refused with the study's own reason."""

import shutil

import pytest
import yaml

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.core.settings.uncertain_numbers import parse
from choicegraph.errors import SpecError
from choicegraph.ui import settings, study_cells
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

FILE = "studies/fares.yaml"
STUDY = """# asked by the board
description: how far could it move?
runs: 8   # a first look
scenarios: [cheap]
vary:
  constants:
    walk_limit: {from: -20%, to: +50%, name: walking}   # our guess
    # the bus company's plans
    fares[bus]: {values: [0.5, 1]}
  coefficients:
    tour_mode: {b_cost: {sd: 10%}}
"""


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    city = copy_city(tmp_path_factory.mktemp("studies") / "city")
    (city / "constants.yaml").write_text("walk_limit: 3\nfree: 0\nfares: {train: 1.0, bus: 0.8}\n")
    for folder in ("scenarios", "studies"):
        (city / folder).mkdir()
    (city / "scenarios/cheap.yaml").write_text("constants: {fares: {train: 0.4}}\n")
    (city / FILE).write_text(STUDY)
    return city


@pytest.fixture
def ws(made, tmp_path):
    return Workspace(shutil.copytree(made, tmp_path / "city"))


def put(ws, row, text, file=FILE):
    settings.write(ws, study_cells.set_cell(ws, file, row, text))
    return (ws.root / file).read_text()


# ---------------------------------------------------------------------- the text of a range
@pytest.mark.parametrize(
    ("text", "entry"),
    [
        ("-20% to +50%", {"from": "-20%", "to": "+50%"}),
        ("15 to 25, likely 18", {"from": 15, "likely": 18, "to": 25}),
        ("sd 10%", {"sd": "10%"}),
        ("20 sd 2", {"mean": 20, "sd": 2}),
        ("low, high", {"values": ["low", "high"]}),
        ("-10%, 0%, +10%", {"values": ["-10%", "0%", "+10%"]}),
        ("true, false", {"values": [True, False]}),
        ("as tour_mode.b_cost", {"as": "tour_mode.b_cost"}),
    ],
)
def test_a_range_is_said_as_it_is_typed(text, entry):
    assert study_cells.entry_of(text) == entry and study_cells.text_of(entry) == text


def test_other_ways_to_type_a_range():
    for text, same in [
        ("±10%", "-10% to +10%"),
        ("+-10%", "-10% to +10%"),
        ("from  -20%  to +50%", "-20% to +50%"),
        ("\N{MINUS SIGN}20% to +50%", "-20% to +50%"),
        ("mean 20, sd 2", "20 sd 2"),
        ("[1, 2, 6]", "1, 2, 6"),
        ("5 or 50", "5, 50"),
    ]:
        assert study_cells.text_of(study_cells.entry_of(text)) == same
    for entry in (
        {"from": "-10%", "likely": "0%", "to": "+40%"},
        {"sd": 2},
        {"mean": 3, "sd": 0.5},
        {"values": [1, 2]},
    ):
        assert study_cells.entry_of(parse(entry, "f").said) == entry  # as the reports say a range
    assert study_cells.entry_of("sd 10% called fuel") == {"sd": "10%", "name": "fuel"}
    for text in ("5", "+10%", "1,", "±10", "as fuel called gas", "high"):
        with pytest.raises(EditError, match="is no range|write a percent|is called what"):
            study_cells.entry_of(text)


# ---------------------------------------------------------------------- the cells of a study
def test_the_cells_of_a_study(ws):
    assert study_cells.cells(ws, FILE) == {
        "constants/walk_limit": {"text": "-20% to +50%", "note": "called walking", "called": "walking"},
        "constants/fares[bus]": {"text": "0.5, 1", "note": "", "called": ""},
        "coefficients/tour_mode/b_cost": {"text": "sd 10%", "note": "", "called": ""},
    }


def test_a_cell_changes_its_entry_and_every_other_line_stays(ws):
    assert put(ws, "constants/walk_limit", "2 to 4") == STUDY.replace("from: -20%, to: +50%", "from: 2, to: 4")
    said = put(ws, "options/firms", "5, 50")
    assert said.endswith("tour_mode: {b_cost: {sd: 10%}}\n  options:\n    firms: {values: [5, 50]}\n")
    said = put(ws, "coefficients/tour_mode/b_pass", "as b_cost")
    assert "tour_mode: {b_cost: {sd: 10%}, b_pass: {as: b_cost}}" in said
    assert "walking" not in put(ws, "constants/walk_limit", "") and "bus company" in said
    assert set(study_cells.cells(ws, FILE)) == {
        "constants/fares[bus]", "coefficients/tour_mode/b_cost", "coefficients/tour_mode/b_pass", "options/firms",
    }  # fmt: skip


def test_the_changes_of_a_study_are_listed_and_taken_back(ws):
    put(ws, "constants/walk_limit", "2 to 4")
    [group] = ws.changes()["groups"]
    assert group["name"] == "Study fares" and group["kind"] == "study"
    ws.undo({"step": "page:studies/fares"})
    assert (ws.root / FILE).read_text() == STUDY


@pytest.mark.parametrize(
    ("row", "text", "why"),
    [
        ("constants/walk_limit", "20% to 50%", "give its sign"),
        ("constants/walk_limits", "-20% to +50%", "walk_limit"),
        ("constants/free", "-20% to +50%", "a percent of 0 is 0"),
        ("constants/fares", "0.1 to 0.2", "2 numbers that differ"),
        ("coefficients/tour_mode/b_costs", "sd 10%", "b_cost"),
        ("constants/walk_limit", "as nothing", "no input 'nothing'"),
        ("options/firms", "5 to 50", "an option takes values"),
        ("inputs/firms", "a.csv, b.csv", "can't vary an input file; make a scenario"),
    ],
)
def test_what_a_study_can_not_vary_is_refused_with_the_reason_and_nothing_is_written(ws, row, text, why):
    with pytest.raises((EditError, SpecError), match=why):
        put(ws, row, text)
    assert (ws.root / FILE).read_text() == STUDY


def test_a_study_begins_with_its_first_range_and_needs_one(ws):
    file = "studies/walking.yaml"
    assert put(ws, "constants/walk_limit", "±10%", file) == (
        "runs: 100\nvary:\n  constants:\n    walk_limit: {from: -10%, to: +10%}\n"
    )
    with pytest.raises(EditError, match="needs a number that varies"):
        put(ws, "constants/walk_limit", "", file)
    settings.set_key(ws, "", file, {"path": ["runs"], "value": "12", "was": 100})
    settings.set_text(ws, "", file, {"text": None})
    assert not (ws.root / file).exists() and ws.changes()["total"] == 0


def test_what_a_study_says_besides_its_ranges(ws):
    rows = {r["path"][-1]: r for r in study_cells.head(ws, FILE)}
    assert list(rows) == ["description", "runs", "scenarios", "keep"]  # no estimation left its errors here
    assert rows["runs"]["value"] == 8 and rows["runs"]["note"] == "" and not rows["keep"]["written"]
    assert rows["scenarios"]["control"] == {"kind": "names", "choices": ["cheap"]}
    for path, value, why in [
        (["runs"], "0", "must be 1 or more"),
        (["runs"], "", "runs"),
        (["scenarios"], ["cheep"], "cheap"),
    ]:
        with pytest.raises((EditError, SpecError), match=why):
            settings.set_key(ws, "", FILE, {"path": path, "value": value})
    settings.set_key(ws, "", FILE, {"path": ["scenarios"], "value": None})
    assert (ws.root / FILE).read_text() == STUDY.replace("scenarios: [cheap]\n", "")
    assert yaml.safe_load((ws.root / FILE).read_text())["runs"] == 8
