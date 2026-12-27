"""The project of the docs site's demo of `choicegraph ui`, and what is recorded of it. That the demo answers as the app does is in
tests/test_browser.py."""

import json
import shutil
import sys
from pathlib import Path

import yaml

from choicegraph.ui.workspace import Workspace
from day_project import AT_HOME, FAMILY, MADE_UP, NO_ZONE, make, run
from shapefile import shapefile

DEMO = Path(__file__).resolve().parents[1] / "scripts" / "ui_demo"
MTC = Path(__file__).resolve().parents[1] / "choicegraph/extensions/activitysim/projects/mtc"
sys.path.insert(0, str(DEMO))
from record import INPUTS, RUNS, SHAPEFILE, TRY, ask, lists_of, make_project, served  # found on the path set above


def test_the_change_that_the_demo_suggests_is_there_under_the_names_it_says(tmp_path):
    # the docs site records the demo after a merge only, so a renamed row would show there first
    project = shutil.copytree(DEMO / "project", tmp_path / "project")
    package, step = TRY["step"].split(".")
    stages = yaml.safe_load((MTC / "packages" / package / "package.yaml").read_text(encoding="utf-8"))["steps"]
    others = {s: None for stage in stages.values() for s in stage if s not in (step, "trip_matrices")}
    with (project / "project.yaml").open("a", encoding="utf-8") as f:
        yaml.safe_dump({"steps": others}, f)  # the app reads all the steps there are, in 2 to 3 s for the whole starter
    model = Workspace(project).step(TRY["step"])["model"]
    row = next(r for r in model["rows"] if (r["name"], r["index"]) == (TRY["name"], TRY["index"]))
    assert float(row["values"][TRY["column"]]) != float(TRY["value"])
    sheet = model["sheet"]
    assert TRY["option"] in [c["name"] for c in sheet["columns"] if c["id"] == TRY["column"]]
    assert TRY["row"] in sheet["labels"]


def test_the_scenarios_of_the_demos_runs_are_there():
    there = {p.stem for p in (DEMO / "project" / "scenarios").glob("*.yaml")}
    assert there == {r.scenario for r in RUNS if r.scenario}


def test_the_demos_households_are_listed_in_the_order_of_the_app(tmp_path):
    project = make(tmp_path / "project")
    run(project)
    few = [NO_ZONE, MADE_UP + 3, FAMILY, MADE_UP + 2, AT_HOME]
    with served(project) as app:
        asked = lambda sort, page: app.get(ask("households", run="base", sort=sort, page=str(page)))
        said = lists_of(app, "base", few)
        for sort, rows in said["lists"].items():
            first = asked(sort, 0)
            every = [*first["rows"], *(row for page in range(1, first["pages"]) for row in asked(sort, page)["rows"])]
            listed = [row for row in every if row["id"] in few]
            rest = [row["id"] for row in rows[len(listed) :]]
            # neither had a choice between options, so the app's list has them only for who asks
            assert (rows[: len(listed)], rest) == (listed, [NO_ZONE, AT_HOME] if sort == "rare" else []), sort
        assert said["of"] == first["of"]


def test_the_demos_project_names_the_shapes_that_are_made_of_its_zones(tmp_path):
    (tmp_path / "inputs").mkdir()
    for name in INPUTS:
        (tmp_path / "inputs" / name).write_text("COUNTY,TAZ\n1,3\n1,12\n", encoding="utf-8")
    square = [(-122.41, 37.79), (-122.41, 37.8), (-122.4, 37.8), (-122.4, 37.79), (-122.41, 37.79)]
    for file, its in zip(SHAPEFILE, shapefile({12: [square], 3: [square]})):
        (tmp_path / "inputs" / file).write_bytes(its)
    make_project(tmp_path / "project", tmp_path / "inputs")
    named = yaml.safe_load((tmp_path / "project" / "project.yaml").read_text(encoding="utf-8"))["map"]["zones"]
    zones = json.loads((tmp_path / "project" / named).read_text(encoding="utf-8"))["features"]
    assert [zone["properties"] for zone in zones] == [{"zone_id": 12}, {"zone_id": 3}]
