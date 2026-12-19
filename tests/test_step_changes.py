"""steps: in project.yaml: change one step of a package without copying its package.yaml."""

from pathlib import Path

import pytest
import yaml

from choicegraph.core import extends, step_changes
from choicegraph.core.graph import describe
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.spec import SpecError
from citydata import copy_city


def child_of(parent: Path, folder: Path, **top) -> Path:
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text(yaml.safe_dump({"extends": str(parent), **top}, sort_keys=False))
    return folder


def steps_of(project: Path) -> dict:
    return {s.label: s for s in ProjectDecl.load(project).declarations().packages["travel"].steps}


@pytest.fixture()
def parent(tmp_path):
    return copy_city(tmp_path / "parent")


def test_merge_is_json_merge_patch():
    step = {"use": "x.y", "with": {"a": 1, "b": {"c": 2, "d": 3}, "e": [1, 2]}}
    got = step_changes.merge(step, {"with": {"a": None, "b": {"c": 5}, "e": [9]}, "description": "new"})
    assert got == {"use": "x.y", "with": {"b": {"c": 5, "d": 3}, "e": [9]}, "description": "new"}
    assert step == {"use": "x.y", "with": {"a": 1, "b": {"c": 2, "d": 3}, "e": [1, 2]}}  # not changed in place
    assert step_changes.apply("x.y", {"with": {"a": 1}}) == {"use": "x.y", "with": {"a": 1}}  # the bare form


def test_a_child_changes_one_step_and_the_others_stay_the_parents(tmp_path, parent):
    before = steps_of(parent)
    child = child_of(
        parent,
        tmp_path / "c",
        steps={"travel.tour_mode": {"chunk_mb": 64}, "travel.make_tours": {"description": "one tour a worker"}},
    )
    after = steps_of(child)
    assert after["tour_mode"].options["chunk_mb"] == 64 and "chunk_mb" not in before["tour_mode"].options
    assert after["make_tours"].options["description"] == "one tour a worker"
    assert after["make_tours"].options["writes"] == before["make_tours"].options["writes"]
    assert after["accessibility"].options == before["accessibility"].options
    assert [s.label for s in after.values()] == [s.label for s in before.values()]  # same steps, same order
    lines = extends.report(ProjectDecl.load(child).chain, ["travel"], ProjectDecl.load(child).step_changes)
    assert lines[-1] == "packages/travel: steps: changes tour_mode, make_tours"


def test_a_changed_step_is_checked_as_package_yaml_would_be(tmp_path, parent):
    child = child_of(parent, tmp_path / "c", steps={"travel.make_tours": {"writes": None}})
    with pytest.raises(SpecError, match=r"writes: is missing"):
        ProjectDecl.load(child).declarations()


def test_a_change_that_names_no_step_is_an_error_lint_reports(tmp_path, parent):
    child = child_of(parent, tmp_path / "c", steps={"travel.tour_mod": {"chunk_mb": 64}})
    with pytest.raises(
        SpecError, match=r"steps: travel.tour_mod: package travel has no step 'tour_mod'; closest: tour_mode"
    ):
        ProjectDecl.load(child).declarations()
    assert any("has no step 'tour_mod'" in p for p in describe(child).problems)


@pytest.mark.parametrize(
    "steps, match",
    [
        ({"tour_mode": {"chunk_mb": 64}}, r"name the step as <package>.<step>"),
        ({"trvel.tour_mode": {"chunk_mb": 64}}, r"'trvel' is not under packages:; closest: travel"),
        ({"travel.tour_mode": None}, r"give what changes as a mapping"),
        ({"travel.tour_mode": {"model": "models/other.yaml"}}, r"can't set model: it changes a step's settings"),
        ({"travel.tour_mode": {"stage": "later"}}, r"can't set stage"),
        (["travel.tour_mode"], r"steps: maps <package>.<step> to what changes"),
    ],
)
def test_a_badly_written_change_says_how_to_write_it(tmp_path, parent, steps, match):
    child = child_of(parent, tmp_path / "c", steps=steps)
    with pytest.raises(SpecError, match=match):
        ProjectDecl.load(child)


def test_along_extends_each_projects_change_applies_after_its_parents(tmp_path, parent):
    mid = child_of(
        parent,
        tmp_path / "mid",
        steps={"travel.make_tours": {"description": "mid", "skims": ["DIST"]}, "travel.tour_mode": {"chunk_mb": 64}},
    )
    top = child_of(mid, tmp_path / "top", steps={"travel.make_tours": {"skims": None}})
    got = steps_of(top)
    assert got["make_tours"].options["description"] == "mid" and "skims" not in got["make_tours"].options
    assert got["tour_mode"].options["chunk_mb"] == 64
    resolved = extends.resolve(top)
    assert resolved.origins["steps.travel.make_tours"] == "project.yaml"
    assert resolved.origins["steps.travel.tour_mode"] == str(mid)


def test_the_mtc_starter_drops_one_setting_without_a_copy_of_its_package_yaml(tmp_path):
    child = tmp_path / "c"
    child.mkdir()
    change = {"steps": {"activitysim.school_location": {"with": {"shadow_pricing": None}}}}
    (child / "project.yaml").write_text("extends: activitysim/mtc\n" + yaml.safe_dump(change))
    got = {s.label: s for s in ProjectDecl.load(child).declarations().packages["activitysim"].steps}
    assert "shadow_pricing" not in got["school_location"].options["with"]
    assert got["workplace_location"].options["with"]["shadow_pricing"]["method"] == "simulation"


def test_a_saved_runs_config_reads_the_same_changed_steps(tmp_path, parent):
    from choicegraph.core import runs

    child = child_of(parent, tmp_path / "c", steps={"travel.tour_mode": {"chunk_mb": 64}})
    config = runs.write_config(ProjectDecl.load(child), tmp_path / "run")
    assert not (config / "packages" / "travel" / "package.yaml").read_text().count("chunk_mb")  # copied as it is
    again = ProjectDecl.load(child, config=config).declarations().packages["travel"].steps
    assert next(s for s in again if s.label == "tour_mode").options["chunk_mb"] == 64
