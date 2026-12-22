"""`choicegraph ui` step edits: settings go to steps: in project.yaml (or the project's own package.yaml, in place),
and a move or take out changes the step list, copying a starter's package.yaml only when asked."""

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.ui.edits import EditError
from choicegraph.ui.step_edits import flow, merge_patch, reorder, set_step_change, set_step_with, stage_range
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

PACKAGE = """\
package: p
steps:
  - stage: first
    use: x.a
    with: {n: 1, m: [1, 2]}   # a comment kept
  - use: x.b
  # about c
  - x.c
  - stage: second
    use: x.d
  - use: x.e
"""


def test_merge_patch_turns_a_wanted_value_into_the_smallest_change():
    assert merge_patch({"a": 1, "b": {"x": 1, "y": 2}}, {"b": {"x": 1}, "c": 3}) == {
        "a": None,
        "b": {"y": None},
        "c": 3,
    }
    assert flow({"method": "simulation", "n": None}) == "{method: simulation, n: null}" and flow(10) == "10"


def test_a_setting_is_written_on_the_with_line_and_its_comment_stays():
    out = set_step_with(PACKAGE, 0, {"n": 2, "m": [1, 2]})
    assert out == PACKAGE.replace("with: {n: 1, m: [1, 2]}", "with: {n: 2, m: [1, 2]}")
    assert set_step_with(PACKAGE, 0, None) == PACKAGE.replace("    with: {n: 1, m: [1, 2]}   # a comment kept\n", "")
    assert set_step_with(PACKAGE, 1, {"k": "v"}) == PACKAGE.replace(
        "  - use: x.b\n", "  - use: x.b\n    with: {k: v}\n"
    )
    assert "  - use: x.c\n    with: {k: 1}\n" in set_step_with(PACKAGE, 2, {"k": 1})  # a bare step becomes a mapping


def test_moves_stay_in_the_stage_and_the_stage_line_goes_to_the_new_first_step():
    assert stage_range(PACKAGE, 1) == (0, 2) and stage_range(PACKAGE, 4) == (3, 4)
    out = reorder(PACKAGE, 0, 2)
    assert load_yaml(out)["steps"][:3] == [
        {"stage": "first", "use": "x.b"},
        "x.c",
        {"use": "x.a", "with": {"n": 1, "m": [1, 2]}},
    ]
    assert "# about c" in out and "# a comment kept" in out
    out = reorder(PACKAGE, 4, 3)
    assert load_yaml(out)["steps"][3:] == [{"stage": "second", "use": "x.e"}, {"use": "x.d"}]
    with pytest.raises(EditError, match="inside its stage"):
        reorder(PACKAGE, 1, 3)


def test_take_out_keeps_the_stage_and_the_comments():
    out = reorder(PACKAGE, 0, None)
    assert load_yaml(out)["steps"][:2] == [{"stage": "first", "use": "x.b"}, "x.c"] and "# about c" in out
    assert reorder(PACKAGE, 2, None) == PACKAGE.replace("  - x.c\n", "")
    with pytest.raises(EditError, match="only step of its stage"):
        reorder(PACKAGE.replace("  - use: x.e\n", ""), 3, None)


def test_project_yaml_steps_entries_are_added_replaced_and_taken_out():
    top = "name: mine\nextends: activitysim/mtc  # the starter\n"
    a = set_step_change(top, "activitysim.cdap", {"with": {"workers": [1]}})
    assert a == top + "steps:\n  activitysim.cdap:\n    with: {workers: [1]}\n"
    b = set_step_change(a, "activitysim.free_parking", {"with": {"x": None}})
    assert b == a + "  activitysim.free_parking:\n    with: {x: null}\n"
    assert set_step_change(b, "activitysim.cdap", {"with": {"workers": [2]}}) == b.replace("[1]", "[2]")
    assert set_step_change(set_step_change(b, "activitysim.cdap", None), "activitysim.free_parking", None) == top


@pytest.fixture
def child(tmp_path):
    copy_city(tmp_path / "city")
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text("name: child\nextends: ../city\n")
    return tmp_path


def test_in_a_project_that_extends_a_setting_goes_to_project_yaml(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    step = ws.step("travel:accessibility")
    assert step["settings"]["goes_to"] == "project.yaml" and step["list"]["owned"] is False

    out = ws.edit("travel:accessibility", None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert project.read_text().endswith("steps:\n  travel.accessibility:\n    with: {purposes: [work]}\n")
    (row,) = out["step"]["settings"]["rows"]
    assert row["value"] == "[work]" and row["changed"] and row["restorable"]
    ws.edit("travel:accessibility", None, "restore_setting", {"key": "purposes"})
    assert project.read_text() == "name: child\nextends: ../city\n"


def labels(ws) -> list[str]:
    return [s["label"] for s in ws.steps()["steps"]]


def test_in_a_project_that_extends_a_move_is_one_line_of_steps_and_the_starter_is_not_copied(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    starter = (child / "city" / "packages" / "travel" / "package.yaml").read_text()
    top = "name: child\nextends: ../city\n"

    ws.edit("travel:accessibility", None, "move_step", {"to": 1})
    assert project.read_text() == top + "steps:\n  travel.accessibility: {after: travel.make_tours}\n"
    assert labels(ws) == ["make_tours", "accessibility", "tour_mode"]
    assert not (child / "child" / "packages").exists()
    assert (child / "city" / "packages" / "travel" / "package.yaml").read_text() == starter

    ws.edit("travel:accessibility", None, "move_step", {"to": 0})  # first: first_in its stage
    assert project.read_text() == top + "steps:\n  travel.accessibility: {first_in: travel.travel}\n"
    assert labels(ws) == ["accessibility", "make_tours", "tour_mode"]

    ws.edit("travel:accessibility", None, "move_step", {"to": 2})  # back where the starter has it: no line
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]

    ws.edit("travel:make_tours", None, "set_setting", {"key": "x", "value": "1"})
    ws.edit("travel:make_tours", None, "move_step", {"to": 1})  # a move keeps the step's settings
    assert project.read_text() == top + (
        "steps:\n  travel.make_tours:\n    with: {x: 1}\n    after: travel.tour_mode\n"
    )
    ws.undo(everything=True)
    assert project.read_text() == top


def test_in_a_project_that_extends_take_out_writes_null_and_put_back_drops_it(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    top = "name: child\nextends: ../city\n"
    out = ws.edit("travel:accessibility", None, "take_out_step", {})
    assert out["step"] is None
    assert project.read_text() == top + "steps:\n  travel.accessibility: null\n"
    order = ws.steps()
    assert [s["label"] for s in order["steps"]] == ["make_tours", "tour_mode"]
    assert order["taken_out"] == [{"id": "travel:accessibility", "package": "travel", "label": "accessibility"}]
    with pytest.raises(EditError, match="does not take travel.tour_mode out"):
        ws.edit("travel:tour_mode", None, "put_back_step", {})
    ws.edit("travel:accessibility", None, "put_back_step", {})
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]


def test_a_step_the_project_adds_is_taken_out_by_dropping_its_entry(child):
    project = child / "child" / "project.yaml"
    project.write_text(
        "name: child\nextends: ../city\nsteps:\n  travel.tour_mode_again:\n"
        "    model: models/tour_mode_again.yaml\n    after: travel.tour_mode\n"
    )
    models = child / "city" / "packages" / "travel" / "models"
    (models / "tour_mode_again.yaml").write_text((models / "tour_mode.yaml").read_text())
    ws = Workspace(child / "child")
    assert labels(ws) == ["make_tours", "tour_mode", "tour_mode_again", "accessibility"]
    step = ws.step("travel:tour_mode_again")
    assert step["declared"]["file"] == "project.yaml" and step["list"]["owned"] is False
    ws.edit("travel:tour_mode_again", None, "move_step", {"to": 0})
    assert "    first_in: travel.travel\n" in project.read_text() and "after:" not in project.read_text()
    ws.edit("travel:tour_mode_again", None, "take_out_step", {})
    assert project.read_text() == "name: child\nextends: ../city\n"


def test_in_a_project_that_owns_its_package_a_setting_is_written_there(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    package = root / "packages" / "travel" / "package.yaml"
    before = package.read_text()
    ws.edit("travel:accessibility", None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert package.read_text() == before.replace(
        "    writes: [travel.logsum]\n", "    writes: [travel.logsum]\n    with: {purposes: [work]}\n"
    )
    assert (root / "project.yaml").read_text().count("steps:") == 0
    ws.edit("travel:accessibility", None, "take_out_step", {"index": 2})
    assert [s["label"] for s in ws.steps()["steps"]] == ["make_tours", "tour_mode"]
    assert (root / "project.yaml").read_text().count("steps:") == 0  # its own list is edited in place
    ws.undo(everything=True)
    assert package.read_text() == before


def test_a_step_moved_again_after_others_moved_still_takes_one_line(tmp_path):
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    ws = Workspace(child)
    for _ in range(3):  # the first step down one place each time: the third move needs its line after the second's
        want = [s["label"] for s in ws.steps()["steps"]]
        ws.edit(f"travel:{want[0]}", None, "move_step", {"index": 0, "to": 1})
        want[0], want[1] = want[1], want[0]
        assert [s["label"] for s in ws.steps()["steps"]] == want
    assert (
        (child / "project.yaml")
        .read_text()
        .endswith(
            "steps:\n  travel.tour_mode: {after: travel.make_tours}\n  travel.make_tours: {after: travel.tour_mode}\n"
        )
    )
    ws.undo(everything=True)
    assert (child / "project.yaml").read_text() == "name: child\nextends: ../city\n"
