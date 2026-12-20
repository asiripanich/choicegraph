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


def test_in_a_project_that_extends_a_setting_goes_to_project_yaml_and_a_move_copies_the_list_when_asked(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    starter = (child / "city" / "packages" / "travel" / "package.yaml").read_text()
    step = ws.step("travel:accessibility")
    assert step["settings"]["goes_to"] == "project.yaml" and step["list"]["owned"] is False

    out = ws.edit("travel:accessibility", None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert project.read_text().endswith("steps:\n  travel.accessibility:\n    with: {purposes: [work]}\n")
    (row,) = out["step"]["settings"]["rows"]
    assert row["value"] == "[work]" and row["changed"] and row["restorable"]
    ws.edit("travel:accessibility", None, "restore_setting", {"key": "purposes"})
    assert project.read_text() == "name: child\nextends: ../city\n"

    with pytest.raises(EditError, match="step list of this project's own"):
        ws.edit("travel:accessibility", None, "move_step", {"to": 1})
    ws.edit("travel:accessibility", None, "move_step", {"to": 1, "copy": True})
    copy = child / "child" / "packages" / "travel" / "package.yaml"
    assert [s["label"] for s in ws.steps()["steps"]] == ["make_tours", "accessibility", "tour_mode"]
    assert copy.exists() and (child / "city" / "packages" / "travel" / "package.yaml").read_text() == starter
    assert ws.step("travel:accessibility")["list"]["owned"]
    ws.undo(everything=True)
    assert not (child / "child" / "packages").exists()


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
    ws.undo(everything=True)
    assert package.read_text() == before
