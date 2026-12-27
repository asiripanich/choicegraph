"""steps: in project.yaml: change one step of a package without copying its package.yaml."""

from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages import step_changes
from choicegraph.core.settings import extends
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from citydata import child_of


def steps_of(project: Path) -> dict:
    return {s.label: s for s in ProjectDecl.load(project).declarations().packages["travel"].steps}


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


@pytest.mark.parametrize(
    "change, says",
    [
        (
            {"descripton": None},
            "descripton: null takes a setting out, and the step has no descripton:; did you mean 'desc",
        ),
        ({"with": {"share": None}}, "with: share: null takes a setting out, and the step has no share:"),
        ({"shadow_pricing": {"dampng": None}}, "no shadow_pricing: block"),
    ],
)
def test_a_null_for_a_setting_the_step_does_not_have_is_refused(tmp_path, parent, change, says):
    child = child_of(parent, tmp_path / "c", steps={"travel.tour_mode": {"description": "modes"}})
    low = child_of(child, tmp_path / "low", name="low", steps={"travel.tour_mode": {**change, "chunk_mb": 5}})
    (problem,) = describe(low).problems
    if "descripton" in change:  # the parent's change gives it one: near only looks at the step's own file
        says = says.partition(";")[0]
    assert says in problem and problem.startswith(f"{low / 'project.yaml'}:")


def test_a_null_takes_out_what_a_parents_change_gave(tmp_path, parent):
    mid = child_of(parent, tmp_path / "mid", steps={"tour_mode": {"description": "modes", "chunk_mb": 5}})
    low = child_of(mid, tmp_path / "low", name="low", steps={"tour_mode": {"description": None}})
    assert "description" not in steps_of(low)["tour_mode"].options and steps_of(low)["tour_mode"].options["chunk_mb"]


def test_a_null_budget_is_a_value_and_not_a_setting_taken_out(tmp_path, parent):
    child = child_of(parent, tmp_path / "c", steps={"tour_mode": {"chunk_mb": None}})
    (child / "local.yaml").write_text("chunk_mb: 64\n")
    assert describe(child).problems == []
    cg = choicegraph.open(child)
    steps = cg.declarations.packages["travel"].steps
    budgets = {s.label: cg._step_chunk_mb(s) for s in steps}
    assert budgets["tour_mode"] is None and budgets["make_tours"] == 64


def test_a_mistake_in_a_change_is_placed_at_its_line_of_project_yaml(tmp_path, parent):
    first = {"travel.make_tours": {"description": "tours"}}
    for k, (name, change) in enumerate(
        (
            ("travel.tour_mode", {"chunk_mb": "lots"}),
            ("travel.again", {"model": "models/nope.yaml", "after": "travel.tour_mode"}),
        )
    ):
        child = child_of(parent, tmp_path / f"c{k}", steps={**first, name: change})
        with pytest.raises(SpecError) as error:
            ProjectDecl.load(child).declarations()
        (problem,) = describe(child).problems
        assert str(error.value).startswith(f"{child / 'project.yaml'}:5: ")
        assert (problem.file, problem.line) == (str(child / "project.yaml"), 5)


@pytest.mark.parametrize(
    "above, both",
    [
        ({"description": "mine"}, False),
        ({"after": "make_tours"}, False),
        ({"reads": []}, False),
        ({"chunk_mb": "few"}, True),
    ],
)
def test_a_mistake_in_a_parents_change_is_placed_in_the_parents_project_yaml(tmp_path, parent, above, both):
    mid = child_of(parent, tmp_path / "mid", steps={"travel.tour_mode": {"chunk_mb": "lots"}})
    top = child_of(mid, tmp_path / "top", name="top", steps={"tour_mode": above})  # its step is a line further down
    at, other = f"{mid / 'project.yaml'}:3", f"{top / 'project.yaml'}:4"
    with pytest.raises(SpecError, match="chunk_mb: is a memory budget") as error:
        ProjectDecl.load(top).declarations()
    said = str(error.value)
    if both:  # either can be at fault
        assert said.startswith(f"{other}: ") and said.endswith(f"({at} gives it settings too)")
    else:
        assert said.startswith(f"{at}: ") and str(top) not in said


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
        ({"trvel.tour_mode": {"chunk_mb": 64}}, r"run: names no package 'trvel'; closest: travel"),
        ({"tour_mode": {"chunk_mb": 1}, "travel.tour_mode": {"chunk_mb": 2}}, r"travel.tour_mode is there twice"),
        ({"travel.tour_mode": {}}, r"give what changes as a mapping"),
        ({"travel.tour_mode": {"model": "models/other.yaml"}}, r"a step this adds needs a place"),
        ({"travel.tour_mode": {"stage": "later"}}, r"can't set stage; to run the step somewhere else, give after:"),
        ({"travel.tour_mode": {"after": "travel.a", "before": "travel.b"}}, r"give one place, not after and before"),
        ({"travel.tour_mode": {"after": "landuse.x"}}, r"a step moves only within its package \(travel\)"),
        ({"travel.tour_mode": {"with": {"shadow_pricing": None}}}, r"shadow_pricing"),
        (["travel.tour_mode"], r"steps: maps a step to what changes in it"),
    ],
)
def test_a_badly_written_change_says_how_to_write_it(tmp_path, parent, steps, match):
    child = child_of(parent, tmp_path / "c", steps=steps)
    with pytest.raises(SpecError, match=match):
        ProjectDecl.load(child)


def test_a_step_is_named_alone_when_one_package_has_it(tmp_path, parent):
    child = child_of(
        parent, tmp_path / "c", steps={"tour_mode": {"chunk_mb": 64}, "accessibility": {"before": "make_tours"}}
    )
    after = steps_of(child)
    assert after["tour_mode"].options["chunk_mb"] == 64
    assert list(after).index("accessibility") == list(after).index("make_tours") - 1
    top = child_of(child, tmp_path / "top", steps={"travel.tour_mode": {"chunk_mb": 8}})  # either name is that step
    assert steps_of(top)["tour_mode"].options["chunk_mb"] == 8


def test_a_step_name_two_packages_have_needs_its_package():
    listed = {n: step_changes.Names(["tour_mode"], lambda label: False) for n in ("travel", "landuse")}
    with pytest.raises(SpecError, match="write travel.tour_mode or landuse.tour_mode"):
        step_changes.full_names({"tour_mode": None}, lambda: listed)
    with pytest.raises(SpecError, match="no package of run: has a step 'tour_mod'; closest: tour_mode"):
        step_changes.full_names({"tour_mod": None}, lambda: listed)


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
    change = {"steps": {"activitysim.school_location": {"shadow_pricing": None}}}
    (child / "project.yaml").write_text("extends: activitysim/mtc\n" + yaml.safe_dump(change))
    got = {s.label: s for s in ProjectDecl.load(child).declarations().packages["activitysim"].steps}
    assert "shadow_pricing" not in got["school_location"].options
    assert got["workplace_location"].options["shadow_pricing"]["method"] == "simulation"


def test_a_saved_runs_config_reads_the_same_changed_steps(tmp_path, parent):
    from choicegraph.core.saved import runs

    child = child_of(parent, tmp_path / "c", steps={"travel.tour_mode": {"chunk_mb": 64}})
    config = runs.write_config(ProjectDecl.load(child), tmp_path / "run")
    assert not (config / "packages" / "travel" / "package.yaml").read_text().count("chunk_mb")  # copied as it is
    again = ProjectDecl.load(child, config=config).declarations().packages["travel"].steps
    assert next(s for s in again if s.label == "tour_mode").options["chunk_mb"] == 64


def labels_of(project: Path) -> list[str]:
    return [s.label for s in ProjectDecl.load(project).declarations().packages["travel"].steps]


def test_null_takes_a_step_out_and_lint_says_so(tmp_path, parent):
    child = child_of(parent, tmp_path / "c", steps={"travel.accessibility": None})
    assert labels_of(child) == ["make_tours", "tour_mode"]
    decl = ProjectDecl.load(child)
    assert (
        extends.report(decl.chain, ["travel"], decl.step_changes)[-1]
        == "packages/travel: steps: takes out accessibility"
    )


def test_lint_says_that_steps_goes_over_the_projects_own_files(tmp_path, parent):
    """Who reads package.yaml or the step's file there would take it for the last word. A child has no such file."""

    def note(project: Path) -> list[str]:
        return [n for n in describe(project).notes if "own files" in n]

    changes = {"tour_mode": {"chunk_mb": 64}, "travel.accessibility": {"before": "make_tours"}}
    assert note(child_of(parent, tmp_path / "c", steps=changes)) == []
    project = parent / "project.yaml"
    at = len(project.read_text().splitlines())
    project.write_text(project.read_text() + yaml.safe_dump({"steps": changes}, sort_keys=False))
    said = "steps: goes over the project's own files: places accessibility; changes tour_mode"
    assert note(parent) == [f"{project}:{at + 2}: {said}"]
    assert note(child_of(parent, tmp_path / "d")) == []  # the parent's own lint says it
    # a step that steps: adds goes over nothing
    adds = "steps: {tour_mode_again: {model: models/tour_mode.yaml, after: tour_mode}}\n"
    project.write_text(project.read_text().partition("steps:")[0] + adds)
    assert note(parent) == []


def test_after_before_and_first_in_move_a_step_within_its_package(tmp_path, parent):
    assert labels_of(parent) == ["make_tours", "tour_mode", "accessibility"]
    child = child_of(parent, tmp_path / "a", steps={"travel.make_tours": {"after": "travel.tour_mode"}})
    assert labels_of(child) == ["tour_mode", "make_tours", "accessibility"]
    child = child_of(parent, tmp_path / "b", steps={"travel.accessibility": {"before": "travel.make_tours"}})
    assert labels_of(child) == ["accessibility", "make_tours", "tour_mode"]
    child = child_of(
        parent,
        tmp_path / "c",
        steps={"travel.accessibility": {"first_in": "travel.travel", "description": "first"}},
    )
    got = steps_of(child)
    assert list(got) == ["accessibility", "make_tours", "tour_mode"]
    assert got["accessibility"].options["description"] == "first"  # a move can change settings too
    assert got["accessibility"].file.endswith("package.yaml")  # still the step package.yaml wrote
    decl = ProjectDecl.load(child)
    assert (
        extends.report(decl.chain, ["travel"], decl.step_changes)[-1] == "packages/travel: steps: places accessibility"
    )


def test_a_moved_step_takes_the_stage_of_where_it_lands(tmp_path, parent):
    package = parent / "packages" / "travel" / "package.yaml"
    text = package.read_text().replace(
        "  - python: steps.accessibility", "  - stage: publish\n    python: steps.accessibility"
    )
    package.write_text(text)
    assert {s.label: s.stage for s in steps_of(parent).values()}["accessibility"] == "publish"
    child = child_of(parent, tmp_path / "a", steps={"travel.tour_mode": {"first_in": "travel.publish"}})
    got = steps_of(child)
    assert list(got) == ["make_tours", "tour_mode", "accessibility"]
    assert got["tour_mode"].stage == "publish" and got["make_tours"].stage == "travel"
    child = child_of(parent, tmp_path / "b", steps={"travel.tour_mode": {"first_in": "travel.publsh"}})
    with pytest.raises(SpecError, match=r"first_in: package travel has no stage 'publsh'; closest: publish"):
        ProjectDecl.load(child).declarations()


def test_a_name_that_is_no_step_adds_one_where_it_says(tmp_path, parent):
    models = parent / "packages" / "travel" / "models"
    (models / "tour_mode_again.yaml").write_text((models / "tour_mode.yaml").read_text())
    child = child_of(
        parent,
        tmp_path / "c",
        steps={"travel.tour_mode_again": {"model": "models/tour_mode_again.yaml", "after": "travel.tour_mode"}},
    )
    got = steps_of(child)
    assert list(got) == ["make_tours", "tour_mode", "tour_mode_again", "accessibility"]
    added = got["tour_mode_again"]
    assert added.file == str(child / "project.yaml") and added.line == 3  # where it is written, for lint and the graph
    decl = ProjectDecl.load(child)
    assert (
        extends.report(decl.chain, ["travel"], decl.step_changes)[-1] == "packages/travel: steps: adds tour_mode_again"
    )
    # a project that extends this one and changes the step does not write it
    top = child_of(child, tmp_path / "top", name="top", steps={"travel.tour_mode_again": {"description": "again"}})
    assert steps_of(top)["tour_mode_again"].file == str(child / "project.yaml")


def test_an_added_step_goes_by_its_own_label(tmp_path, parent):
    child = child_of(
        parent, tmp_path / "c", steps={"travel.again": {"model": "models/tour_mode.yaml", "after": "travel.tour_mode"}}
    )
    with pytest.raises(SpecError, match=r"steps: travel.again: the step it adds goes by 'tour_mode'"):
        ProjectDecl.load(child).declarations()


def test_a_change_cant_say_which_step_an_existing_one_is(tmp_path, parent):
    child = child_of(
        parent,
        tmp_path / "c",
        steps={"travel.tour_mode": {"model": "models/tour_mode.yaml", "after": "travel.make_tours"}},
    )
    with pytest.raises(SpecError, match=r"has a step 'tour_mode' already, and a change can't say which step it is"):
        ProjectDecl.load(child).declarations()


def test_moves_apply_in_the_order_steps_writes_them(tmp_path, parent):
    child = child_of(
        parent,
        tmp_path / "c",
        steps={"travel.tour_mode": None, "travel.accessibility": {"after": "travel.tour_mode"}},
    )
    with pytest.raises(SpecError, match=r"after: package travel has no step 'tour_mode' here"):
        ProjectDecl.load(child).declarations()


def test_a_childs_place_replaces_the_parents_and_a_child_can_bring_a_step_back(tmp_path, parent):
    mid = child_of(
        parent,
        tmp_path / "mid",
        steps={"travel.make_tours": {"after": "travel.accessibility"}, "travel.tour_mode": None},
    )
    assert labels_of(mid) == ["accessibility", "make_tours"]
    top = child_of(
        mid,
        tmp_path / "top",
        steps={
            "travel.make_tours": {"before": "travel.accessibility"},
            "travel.tour_mode": {"after": "travel.make_tours"},
        },
    )
    assert labels_of(top) == ["make_tours", "tour_mode", "accessibility"]
    again = child_of(mid, tmp_path / "again", steps={"travel.make_tours": None})
    assert labels_of(again) == ["accessibility"]


def test_a_step_moves_beside_one_whose_label_has_a_dot():
    items = [step_changes.Item(label, "s", {}, "") for label in ("od_matrices.trips", "a", "b")]
    moved, _ = step_changes.arrange("travel", items, {"b": {"before": "travel.od_matrices.trips"}})
    assert [i.label for i in moved] == ["b", "od_matrices.trips", "a"]


@pytest.mark.parametrize("change", ["tour_mod: {chunk_mb: 64}", "tour_mode: {python: steps.other}"])
def test_a_wrong_change_is_placed_in_the_project_that_makes_it(parent, tmp_path, change):
    path = parent / "project.yaml"
    line = path.read_text().count("\n") + 2
    with path.open("a") as f:
        f.write(f"steps:\n  {change}\n")
    child = tmp_path / "placed"
    child.mkdir()
    (child / "project.yaml").write_text(f"extends: {parent}\n")
    for project in (parent, child):
        with pytest.raises(SpecError, match="steps: ") as e:
            choicegraph.open(project)
        assert f"{Path(parent.name) / 'project.yaml'}:{line}: " in str(e.value)
