"""The project of the docs site's demo of `choicegraph ui`. That the demo answers as the app does is in tests/test_browser.py."""

import sys
from pathlib import Path

from choicegraph.ui.workspace import Workspace

DEMO = Path(__file__).resolve().parents[1] / "scripts" / "ui_demo"
sys.path.insert(0, str(DEMO))
from record import RUNS, TRY  # found on the path set above


def test_the_change_that_the_demo_suggests_is_there_under_the_names_it_says():
    # the docs site records the demo after a merge only, so a renamed row would show there first
    model = Workspace(DEMO / "project").step(TRY["step"])["model"]
    row = next(r for r in model["rows"] if (r["name"], r["index"]) == (TRY["name"], TRY["index"]))
    assert float(row["values"][TRY["column"]]) != float(TRY["value"])
    sheet = model["sheet"]
    assert TRY["option"] in [c["name"] for c in sheet["columns"] if c["id"] == TRY["column"]]
    assert TRY["row"] in sheet["labels"]


def test_the_scenarios_of_the_demos_runs_are_there():
    there = {p.stem for p in (DEMO / "project" / "scenarios").glob("*.yaml")}
    assert there == {r.scenario for r in RUNS if r.scenario}
