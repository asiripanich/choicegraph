"""The project of the docs site's demo of `choicegraph ui`, and what is recorded of it. That the demo answers as the app does is in
tests/test_browser.py."""

import json
import shutil
import struct
import sys
from pathlib import Path

import pytest
import yaml

from choicegraph.ui.workspace import Workspace
from day_project import AT_HOME, FAMILY, MADE_UP, NO_ZONE, make, run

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


SQUARE = [(-122.41, 37.79), (-122.41, 37.8), (-122.4 + 1 / 3e6, 37.8), (-122.4, 37.79), (-122.41, 37.79)]


def shapefile(zones: dict[int, list[list[tuple[float, float]]]]) -> tuple[bytes, bytes]:
    """The .shp and the .dbf of these zones, each with its outlines."""
    shapes, rows = b"\0" * 100, b""
    for n, (zone, rings) in enumerate(zones.items(), start=1):
        points = [xy for ring in rings for xy in ring]
        begins = [sum(map(len, rings[:k])) for k in range(len(rings))]
        shape = struct.pack(f"<I4dII{len(rings)}I", 5, 0, 0, 0, 0, len(rings), len(points), *begins)
        shape += b"".join(struct.pack("<2d", *xy) for xy in points)
        shapes += struct.pack(">II", n, len(shape) // 2) + shape
        rows += f" abcd{zone:>6}".encode()
    column = lambda name, wide: name.ljust(16, b"\0") + bytes([wide]) + b"\0" * 15
    columns = column(b"COUNTY", 4) + column(b"TAZ1454", 6) + b"\r"
    return shapes, struct.pack("<4xIHH20x", len(zones), 32 + len(columns), 11) + columns + rows


def test_the_demos_project_names_the_shapes_that_are_made_of_its_zones(tmp_path):
    (tmp_path / "inputs").mkdir()
    for name in INPUTS:
        (tmp_path / "inputs" / name).write_text("COUNTY,TAZ\n1,3\n1,12\n", encoding="utf-8")

    def made(name: str, zones: dict) -> Path:
        for file, its in zip(SHAPEFILE, shapefile(zones)):
            (tmp_path / "inputs" / file).write_bytes(its)
        make_project(tmp_path / name, tmp_path / "inputs")
        return tmp_path / name

    project = made("project", {400: [SQUARE, SQUARE], 12: [SQUARE], 3: [SQUARE[::-1]]})  # 400 is no zone of the project
    named = yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["map"]["zones"]
    zones = json.loads((project / named).read_text(encoding="utf-8"))["features"]
    assert [zone["properties"] for zone in zones] == [{"zone_id": 12}, {"zone_id": 3}]
    assert zones[0]["geometry"]["coordinates"] == [[[round(x, 6), y] for x, y in SQUARE]]
    with pytest.raises(ValueError, match="zone 3 has 2 outlines"):
        made("islands", {3: [SQUARE, SQUARE]})
