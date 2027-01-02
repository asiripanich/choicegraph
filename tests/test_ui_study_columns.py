"""The studies in the Scenarios sheet (ui/scenario_sheet.py, ui/study_cells.py): their columns, a range typed in a cell, what a
study says besides its ranges, and whole studies."""

import json
import shutil
from functools import lru_cache

import pytest

from choicegraph.errors import ChoicegraphError
from choicegraph.ui import scenario_sheet
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

FARES = """# asked by the board
description: how far could it move?
runs: 8   # a first look
scenarios: [cheap]
vary:
  constants:
    walk_limit: {from: -20%, to: +50%, name: walking}
"""


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    city = copy_city(tmp_path_factory.mktemp("columns") / "city")
    (city / "constants.yaml").write_text("walk_limit: 3   # km\nfares: {train: 1.0, bus: 0.8}\n")
    for folder in ("scenarios", "studies"):
        (city / folder).mkdir()
    (city / "scenarios/cheap.yaml").write_text("constants: {fares: {train: 0.4}}\n")
    (city / "studies/fares.yaml").write_text(FARES)
    return city


@pytest.fixture
def city(made, tmp_path):
    return shutil.copytree(made, tmp_path / "city")


at = lru_cache(maxsize=2)(Workspace)  # one app for the edits of a test: each start reads the whole project


def do(root, op, study="fares", **args):
    return at(root).edit("", "", op, {"column": f"study/{study}", **args})


def text(root, study="fares"):
    return (root / f"studies/{study}.yaml").read_text(encoding="utf-8")


def study_of(sheet, name="fares"):
    return next(c for c in sheet["columns"] if c["id"] == f"study/{name}")


def test_a_study_is_a_column_after_the_scenarios(city):
    folder = city / "runs/fares"
    folder.mkdir(parents=True)
    done = {"base_000": {"status": "finished"}, "base_001": {"status": "failed"}}
    (folder / "study.json").write_text(json.dumps({"runs": done, "wanted": ["base_000", "base_001", "base_002"]}))
    sheet = scenario_sheet.sheet(at(city))
    assert [c["id"] for c in sheet["columns"]] == ["scenario/cheap", "study/fares"]
    fares = study_of(sheet)
    assert (fares["says"], fares["owned"], fares["saved"]) == ("how far could it move?", True, {"done": 1, "of": 3})
    assert [(s["path"], s["value"]) for s in fares["settings"]] == [
        (["runs"], 8), (["scenarios"], ["cheap"]), (["keep"], "results"),
    ]  # fmt: skip
    train, walking = sorted(sheet["rows"], key=lambda r: r["id"])
    assert train["id"] == "constants/fares[train]" and list(train["cells"]) == ["scenario/cheap"]
    assert walking["base"] == "3" and walking["cells"] == {
        "study/fares": {
            "text": "-20% to +50%", "note": "called walking", "called": "walking", "file": "studies/fares.yaml",
            "path": ["vary", "constants", "walk_limit"],
        }
    }  # fmt: skip


def test_a_range_is_typed_in_a_cell(city):
    sheet = do(city, "set_cell", row="constants/walk_limit", value="2 to 4", was="-20% to +50%")["sheet"]
    assert "walk_limit: {from: 2, to: 4, name: walking}" in text(city)
    with pytest.raises(ChoicegraphError, match="changed in the file while you typed"):
        do(city, "set_cell", row="constants/walk_limit", value="2 to 5", was="-20% to +50%")
    sheet = do(city, "set_cell", row="constants/fares", value="±10%", was="")["sheet"]
    whole = next(r for r in sheet["rows"] if r["id"] == "constants/fares")
    assert (whole["base"], whole["unit"], whole["there"]) == ("0.8 to 1", "2 numbers", True)
    assert "one by one" in whole["not"]["scenario"] and not whole["not"]["study"]
    do(city, "set_cell", row="constants/walk_limit", value="", was="2 to 4")
    assert "walk_limit" not in text(city)


def test_a_new_study_begins_with_its_first_range(city):
    with pytest.raises(ChoicegraphError, match="no studies/walking.yaml"):  # it was deleted meanwhile
        do(city, "set_cell", "walking", row="constants/walk_limit", value="±10%")
    sheet = do(city, "set_cell", "walking", row="constants/walk_limit", value="±10%", was="", new=True)["sheet"]
    assert study_of(sheet, "walking")["settings"][0]["value"] == 100
    assert text(city, "walking") == "runs: 100\nvary:\n  constants:\n    walk_limit: {from: -10%, to: +10%}\n"
    for name, why in [("fares", "has a study fares"), ("cheap", "another name"), ("a b", "no column")]:
        with pytest.raises(ChoicegraphError, match=why):
            do(city, "set_cell", name, row="constants/walk_limit", value="±10%", new=True)


def test_what_a_study_says_besides_its_ranges_is_set(city):
    do(city, "set_study", path=["runs"], value="20", was=8)
    do(city, "set_study", path=["scenarios"], value=[], was=["cheap"])
    do(city, "set_study", path=["keep"], value="runs", was=None)
    do(city, "describe_scenario", value="walking and\n fares")
    assert (
        text(city)
        == FARES.replace("runs: 8 ", "runs: 20 ")
        .replace("scenarios: [cheap]\n", "")
        .replace("how far could it move?", "walking and fares")
        + "keep: runs\n"
    )
    for path, value, was, why in [
        (["runs"], "30", 8, "changed in the file"), (["runs"], "0", 20, "1 or more"), (["vary"], {}, None, "no vary"),
    ]:  # fmt: skip
        with pytest.raises(ChoicegraphError, match=why):
            do(city, "set_study", path=path, value=value, was=was)


def test_a_study_is_copied_renamed_and_deleted(city):
    app = at(city)
    out = app.edit("", "", "new_scenario", {"name": "more", "like": "study/fares"})
    assert out["name"] == "more" and text(city, "more") == FARES
    sheet = do(city, "rename_scenario", "more", name="most")["sheet"]
    assert [c["name"] for c in sheet["columns"]] == ["cheap", "fares", "most"] and text(city, "most") == FARES
    do(city, "delete_scenario", "most")
    assert not (city / "studies/most.yaml").exists() and app.changes()["total"] == 0
    with pytest.raises(ChoicegraphError, match="the study fares runs cheap"):
        app.edit("", "", "delete_scenario", {"column": "scenario/cheap"})


def test_a_study_of_the_starter_is_copied_at_its_first_edit(made, tmp_path):
    city = tmp_path / "own"
    city.mkdir()
    shutil.copytree(made, tmp_path / "starter")
    (city / "project.yaml").write_text("extends: ../starter\n")
    fares = study_of(scenario_sheet.sheet(at(city)))
    assert not fares["owned"] and fares["says"] == "how far could it move?"
    with pytest.raises(ChoicegraphError, match="can't be deleted here"):
        do(city, "delete_scenario")
    do(city, "set_study", path=["runs"], value="9", was=8)
    assert text(city) == FARES.replace("runs: 8", "runs: 9")
    at(city).undo({"all": True})
    do(city, "set_cell", row="constants/walk_limit", value="sd 10%", was="-20% to +50%")
    assert text(city) == FARES.replace("from: -20%, to: +50%", "sd: 10%")


def test_a_study_whose_run_would_not_start_says_why(city):
    at(city)
    (city / "studies/fares.yaml").write_text(FARES.replace("walk_limit:", "walk_limits:"))
    (city / "studies/typing.yaml").write_text("runs: 8\nvary: {constants\n")  # being written by hand
    assert study_of(scenario_sheet.sheet(at(city)), "typing")["settings"] == []
    why = scenario_sheet.problems(at(city))
    assert "walk_limits" in why["study/fares"] and "typing.yaml" in why["study/typing"] and len(why) == 2
