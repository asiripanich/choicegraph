"""The steps the activitysim extension ships whole (steps.py): the starters list them by name, and lint checks their
settings before a run."""

import re
from pathlib import Path

import pytest
import yaml

import choicegraph
from blockdata import plan_of, whole_run
from choicegraph.core.launch import RunRequest
from choicegraph.core.packages.extensions import package_roots
from choicegraph.core.packages.phases import BLOCKS, SHARED
from choicegraph.core.parallel import blocks
from choicegraph.core.project import load
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.steps.steps import PythonStep
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim import STEPS
from projects import write_project

STARTERS = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects"


@pytest.mark.parametrize("starter", ["mtc", "sandag"])
def test_a_starter_lists_the_extensions_steps_and_no_python_of_its_own(starter):
    package = STARTERS / starter / "packages" / "activitysim"
    raw = yaml.safe_load((package / "package.yaml").read_text())["steps"]
    names = [name for stage in raw.values() for name in stage]
    assert set(names) & set(STEPS)
    assert not [f for f in (package / "models").glob("*.yaml") if re.search("^python:", f.read_text(), re.M)]
    steps = load_package(package_roots([STARTERS / starter], "activitysim")).steps
    assert [s.label.removeprefix("od_matrices.") for s in steps] == names
    for step in steps:
        if isinstance(step, PythonStep):  # an extension step: what it touches comes from the step, not package.yaml
            assert step.options["use"].partition(".")[2] in STEPS and step.options["writes"] is not None


def test_a_step_says_what_it_reads_writes_and_the_skims_it_needs_from_its_settings():
    columns = {"auto_distance": {"DRIVEALONEFREE": "SOV_DIST", "DRIVE_LOC": ["DRV_LOC_WLK_DDIST", 0.01]}}
    step = STEPS["trip_distances"]
    options = step.options({"columns": columns}, lambda rel: None, "here")
    assert step.writes(options) == ["trips.auto_distance"]
    assert step.skims is not None and step.skims(options) == ["SOV_DIST", "DRV_LOC_WLK_DDIST"]
    tours = STEPS["school_escort_tours"]
    assert tours.reads({"drop_off_order": "am", "pick_up_order": "pm"})[:2] == ["persons.am", "persons.pm"]


def accessible(**changes) -> dict:
    """Settings of disaggregate_accessibility that are right, but for the changes."""
    right = {"templates": {}, "origins": {"link": "hh.home"}, "columns": {"a": {"step": "s"}}, "nearest": {"skim": "D"}}
    return {**right, **changes}


@pytest.mark.parametrize(
    ("name", "given", "match"),
    [
        ("initialize_vehicles", {"cars": 1}, r"initialize_vehicles takes no with:; unknown: cars"),
        ("school_escort_tours", {"drop_off_order": "am"}, r"with: takes drop_off_order:.*; missing: pick_up_order"),
        ("scale_operating_cost", {"mean": -1}, r"mean: is a number above 0"),
        ("trip_purpose_and_destination", {"purposes": "p"}, r"unknown: purposes"),
        ("trip_purpose_and_destination", {"purpose": "p", "destination": "d", "max_iterations": 0}, r"is 1 or more"),
        ("trip_distances", {"columns": {"d": {"WALK": 3}}}, r"columns: \(new trips column"),
        ("write_trip_matrices", {"matrices": "m", "filez": {}}, r"unknown: \['filez'\]"),
        ("nearest_external_station", {"stations": "s", "nearest": {}}, r"nearest: names the skim"),
        (
            "disaggregate_accessibility",
            {"templates": {}, "origins": {"link": "home"}, "columns": {}, "nearest": {"skim": "D"}},
            r"names a link",
        ),
        (
            "disaggregate_accessibility",
            {"templates": {}, "origins": {"link": "hh.home"}, "columns": {"a": {}}, "nearest": {"skim": "D"}},
            r"columns: maps each households column to \{step: ...\}",
        ),
        ("disaggregate_accessibility", accessible(origins={"link": "hh.home", "sise": 5}), "origins: 'sise' .*'size'"),
        ("disaggregate_accessibility", accessible(nearest={"skim": "D", "perod": "MD"}), "nearest: 'perod' .*'period'"),
        (
            "disaggregate_accessibility",
            accessible(columns={"a": {"step": "s", "wher": {"tour_type": "shopping"}}}),
            "columns: a: 'wher' .*'where'",
        ),
        ("disaggregate_accessibility", accessible(columns={"a": {"step": "s", "where": "shopping"}}), "maps a column"),
    ],
)
def test_settings_are_checked_when_the_package_is_read(name, given, match):
    with pytest.raises(SpecError, match=match):
        STEPS[name].options(given, lambda rel: None, "p.steps[3]")


@pytest.mark.slow  # lints every MTC model, about 6 s
def test_lint_names_the_step_a_retry_or_a_matrix_file_points_at(tmp_path):
    from choicegraph.core.lint.graph import describe

    project = tmp_path / "p"
    project.mkdir()
    changes = {
        "activitysim.trip_purpose_and_destination": {"with": {"purpose": "trip_purpos"}},
        "activitysim.write_trip_matrices": {"with": {"matrices": "trip_matrix"}},
        "activitysim.trip_distances": {"with": {"columns": {"d": {"DRIVEALONFREE": "SOV_DIST"}}}},
    }
    (project / "project.yaml").write_text("extends: activitysim/mtc\n" + yaml.safe_dump({"steps": changes}))
    every = describe(project).problems
    problems = [p for p in every if "trip_purpos" in p or "trip_matrix" in p]
    at = [(p.file, p.line) for p in problems]  # one problem for each, at the setting to change
    assert sorted(at) == [(str(project / "project.yaml"), line) for line in (8, 11)]
    assert any("with: purpose: 'trip_purpos' is not a model step of the project" in p for p in problems), problems
    wrong = "columns: d: 'DRIVEALONFREE' is not a mode of the trips; did you mean 'DRIVEALONEFREE'?"
    assert any(wrong in p for p in every), every
    assert any("no od_matrices step is named 'trip_matrix'" in p for p in problems), problems


VEHICLES = """
entities:
  households: {key: household_id, attrs: [cars]}
  vehicles:
    key: vehicle_id
    attrs: [vehicle_num, auto_operating_cost]
    links: {household: {to: households}}
"""

VEHICLE_DATA = """
import polars as pl

def build(world, households=None, **_):
    hh = pl.DataFrame({"household_id": list(range(1, 41)), "cars": [1] * 40})
    hh = world.sample("households", hh, households)
    world.add("households", hh)
    ids = hh["household_id"].to_list()
    vehicles = pl.DataFrame({"vehicle_id": [10 * h + 1 for h in ids], "vehicle_num": [1] * len(ids),
        "auto_operating_cost": [float(h) for h in ids]})
    world.add("vehicles", vehicles)
    world.link("vehicles.household", vehicles["vehicle_id"], ids)
"""

SCALE = """  - use: activitysim.scale_operating_cost
    with: {mean: 32.5}
  - python: steps.flag
    reads: [vehicles]
    writes: [vehicles.dear]
"""
FLAG = "def flag(vehicles):\n    return vehicles.with_columns(dear=vehicles['auto_operating_cost'] > 40)\n"


def test_the_operating_costs_are_scaled_on_every_household_together(tmp_path):
    plan = plan_of(write_project(tmp_path, VEHICLE_DATA, VEHICLES, SCALE, code=FLAG))
    assert not plan.problems and [s.phase for s in plan.steps] == [SHARED, BLOCKS]
    assert plan.steps[0].why == "a mean of all vehicles"
    assert plan.shared_alone == "" and plan.shared_processes(4) == 4  # which add the costs up


@pytest.mark.slow
@pytest.mark.parametrize("at_once", [1, 2])
def test_the_operating_costs_of_a_run_in_blocks_are_those_of_one_piece(tmp_path, at_once):
    project = write_project(tmp_path / "p", VEHICLE_DATA, VEHICLES, SCALE, code=FLAG)
    one = whole_run(project, tmp_path / "one").view("vehicles")
    assert one["auto_operating_cost"].mean() == pytest.approx(32.5)
    blocks.run(RunRequest(project, quiet=True), plan_of(project), 2, at_once, out=tmp_path / "two")
    assert load(tmp_path / "two").view("vehicles").sort("vehicle_id").equals(one.sort("vehicle_id"))
