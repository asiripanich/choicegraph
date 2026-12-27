"""A use: step names its spec by default: models/<model>.yaml of its package. The bare
string form `- activitysim.school_location` is the same step as `- use: activitysim.school_location`."""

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


def test_missing_default_names_the_path_looked_for(tmp_path):
    root = _package(tmp_path, "  - use: activitysim.school_location\n", files=())
    with pytest.raises(SpecError, match="models/school_location.yaml"):
        load_package(root)
