"""`choicegraph copy STEP`: the files of one step, from a project's parent into the project."""

from pathlib import Path

import pytest

from choicegraph.cli import main
from choicegraph.core import copy_step_files
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from citydata import copy_city

MODELS = Path("packages/travel/models")


@pytest.fixture()
def child(tmp_path):
    """A project that extends the city, as `choicegraph new --extends` makes it."""
    copy_city(tmp_path / "parent")
    assert main(["new", str(tmp_path / "child"), "--extends", str(tmp_path / "parent")]) == 0
    return tmp_path / "child"


def test_a_step_brings_its_spec_and_its_coefficients(child, capsys):
    assert main(["copy", "tour_mode", "--project", str(child)]) == 0
    said = capsys.readouterr().out
    assert f"copied {MODELS / 'tour_mode.yaml'}" in said and f"copied {MODELS / 'tour_mode.csv'}" in said
    assert sorted(p.name for p in (child / MODELS).iterdir()) == ["tour_mode.csv", "tour_mode.yaml"]
    step = next(s for s in ProjectDecl.load(child).load_package("travel").steps if s.label == "tour_mode")
    assert Path(step.target) == child / MODELS / "tour_mode.yaml"


def test_a_file_the_project_has_is_left_as_it_is(child, capsys):
    (child / MODELS).mkdir(parents=True)
    (child / MODELS / "tour_mode.csv").write_text("mine")
    got = copy_step_files.copy(child, "travel.tour_mode")
    assert got.had == [MODELS / "tour_mode.csv"] and got.made == [MODELS / "tour_mode.yaml"]
    assert (child / MODELS / "tour_mode.csv").read_text() == "mine"


def test_a_starters_step_brings_its_spec_and_its_numbers_and_the_rest_stays_the_parents(tmp_path):
    main(["new", str(tmp_path / "mine"), "--extends", "mtc"])
    names = {p.name for p in copy_step_files.copy(tmp_path / "mine", "trip_destination").made}
    assert names == {"trip_destination.yaml", "trip_destination.csv"}  # not its sample's spec, nor its logsums'
    ProjectDecl.load(tmp_path / "mine").declarations()
    sample = copy_step_files.copy(tmp_path / "mine", "trip_destination_sample")  # by its own name
    assert [p.name for p in sample.made] == ["trip_destination_sample.yaml"]
    assert [p.name for p in sample.had] == ["trip_destination.csv"]
    got = copy_step_files.copy(tmp_path / "mine", "accessibility_peak")
    coefficients = next(p for p in got.made if p.name == "accessibility.csv")
    assert got.shared[coefficients] == ["accessibility_offpeak"]


@pytest.mark.parametrize(
    "name, says",
    [
        ("tour_mod", "no step tour_mod; did you mean 'tour_mode'"),
        ("travels.tour_mode", "run: names no package travels; did you mean 'travel'"),
        ("make_tours", "no file to copy; steps: in project.yaml changes its settings"),
    ],
)
def test_a_name_that_brings_nothing_says_why(child, name, says):
    with pytest.raises(SpecError, match=says):
        copy_step_files.copy(child, name)
