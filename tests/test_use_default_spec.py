"""A use: step names its spec by default: models/<model>.yaml of its package. The bare
string form `- activitysim.school_location` is the same step as `- use: activitysim.school_location`."""

from pathlib import Path

import pytest

from choicegraph.core.steps.package_files import load_package
from choicegraph.core.steps.steps import ModelStep
from choicegraph.errors import SpecError


def _package(tmp_path, steps: str, files=("school_location",)):
    root = tmp_path / "pkg"
    (root / "models").mkdir(parents=True)
    for f in files:
        (root / "models" / f"{f}.yaml").write_text("")
    (root / "package.yaml").write_text(f"package: pkg\nsteps:\n{steps}")
    return root


def test_use_without_spec_reads_the_default_file(tmp_path):
    root = _package(tmp_path, "  - use: activitysim.school_location\n")
    (step,) = load_package(root).steps
    assert isinstance(step, ModelStep) and step.label == "school_location"
    assert step.target == str((root / "models" / "school_location.yaml").resolve())


def test_bare_string_is_the_same_step(tmp_path):
    long_form = load_package(_package(tmp_path / "a", "  - use: activitysim.school_location\n")).steps
    short = load_package(_package(tmp_path / "b", "  - activitysim.school_location\n")).steps
    assert [(s.label, type(s), _file(s.target)) for s in short] == [
        (s.label, type(s), _file(s.target)) for s in long_form
    ]


def test_spec_still_names_a_file_otherwise(tmp_path):
    root = _package(
        tmp_path,
        "  - use: activitysim.school_location\n    spec: models/other.yaml\n",
        files=("school_location", "other"),
    )
    (step,) = load_package(root).steps
    assert step.target == str((root / "models" / "other.yaml").resolve())


def test_missing_default_names_the_path_looked_for(tmp_path):
    root = _package(tmp_path, "  - use: activitysim.school_location\n", files=())
    with pytest.raises(SpecError, match="models/school_location.yaml"):
        load_package(root)


def _file(target: str) -> str:
    return Path(target).name
