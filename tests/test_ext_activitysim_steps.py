"""The steps the activitysim extension ships whole (steps.py): the starters list them by name, and lint checks their
settings before a run."""

import re
from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.packages.extensions import package_roots
from choicegraph.core.steps.steps import PythonStep
from choicegraph.extensions.activitysim import STEPS
from choicegraph.errors import SpecError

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
    assert tours.reads({"order": "time_to_school"})[0] == "persons.time_to_school"


@pytest.mark.parametrize(
    ("name", "given", "match"),
    [
        ("initialize_vehicles", {"cars": 1}, r"initialize_vehicles takes no with:; unknown: cars"),
        ("school_escort_tours", {}, r"with: takes order:.*; missing: order"),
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
    }
    (project / "project.yaml").write_text("extends: activitysim/mtc\n" + yaml.safe_dump({"steps": changes}))
    problems = [p for p in describe(project).problems if "trip_purpos" in p or "trip_matrix" in p]
    assert any("with: purpose: 'trip_purpos' is not a model step of the project" in p for p in problems), problems
    assert any("with: matrices: no od_matrices step sums 'trip_matrix'" in p for p in problems), problems
