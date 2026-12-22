"""`choicegraph ui` step edits: settings go to steps: in project.yaml (or the project's own package.yaml, in place),
and a move or take out changes the step list, copying a starter's package.yaml only when asked."""

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.ui.edits import EditError
from choicegraph.cli import main
from choicegraph.ui.step_edits import (
    flow,
    merge_patch,
    reorder,
    reorder_stage,
    set_file_with,
    set_step_change,
    set_step_with,
    stage_range,
)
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
    assert project.read_text().endswith("steps:\n  accessibility:\n    with: {purposes: [work]}\n")
    (row,) = rows(out["step"]).values()
    assert row["value"] == "[work]" and row["was"] == ""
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
    assert project.read_text() == top + "steps:\n  accessibility: {after: make_tours}\n"
    assert labels(ws) == ["make_tours", "accessibility", "tour_mode"]
    assert not (child / "child" / "packages").exists()
    assert (child / "city" / "packages" / "travel" / "package.yaml").read_text() == starter

    ws.edit("travel:accessibility", None, "move_step", {"to": 0})  # first: first_in its stage
    assert project.read_text() == top + "steps:\n  accessibility: {first_in: travel}\n"
    assert labels(ws) == ["accessibility", "make_tours", "tour_mode"]

    ws.edit("travel:accessibility", None, "move_step", {"to": 2})  # back where the starter has it: no line
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]

    ws.edit("travel:make_tours", None, "set_setting", {"key": "x", "value": "1"})
    ws.edit("travel:make_tours", None, "move_step", {"to": 1})  # a move keeps the step's settings
    assert project.read_text() == top + ("steps:\n  make_tours:\n    with: {x: 1}\n    after: tour_mode\n")
    ws.undo({"all": True})
    assert project.read_text() == top


def test_in_a_project_that_extends_take_out_writes_null_and_put_back_drops_it(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    top = "name: child\nextends: ../city\n"
    out = ws.edit("travel:accessibility", None, "take_out_step", {})
    assert out["step"] is None
    assert project.read_text() == top + "steps:\n  accessibility: null\n"
    order = ws.steps()
    assert [s["label"] for s in order["steps"]] == ["make_tours", "tour_mode"]
    assert order["taken_out"] == [{"id": "travel:accessibility", "package": "travel", "label": "accessibility"}]
    with pytest.raises(EditError, match="does not take travel.tour_mode out"):
        ws.edit("travel:tour_mode", None, "put_back_step", {})
    ws.edit("travel:accessibility", None, "put_back_step", {})
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]


def test_an_entry_that_names_the_steps_package_is_found_and_keeps_its_name(child):
    project = child / "child" / "project.yaml"
    top = "name: child\nextends: ../city\nsteps:\n  travel.accessibility: null\n"
    project.write_text(top)
    ws = Workspace(child / "child")
    ws.edit("travel:make_tours", None, "set_setting", {"key": "x", "value": "1"})
    assert project.read_text() == top + "  make_tours:\n    with: {x: 1}\n"
    ws.edit("travel:accessibility", None, "put_back_step", {})
    ws.edit("travel:make_tours", None, "restore_setting", {"key": "x"})
    assert project.read_text() == "name: child\nextends: ../city\n"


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
    assert "    first_in: travel\n" in project.read_text() and "after:" not in project.read_text()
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
    ws.undo({"all": True})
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
        .endswith("steps:\n  tour_mode: {after: make_tours}\n  make_tours: {after: tour_mode}\n")
    )
    ws.undo({"all": True})
    assert (child / "project.yaml").read_text() == "name: child\nextends: ../city\n"


BY_STAGE = """\
# the order
steps:
  first: [a, b,   # b is second
          c]
  second:
    - x.d   # about d
    # before e
    - e
    - {use: x.f}
"""


def test_in_a_list_by_stage_the_names_change_places_and_the_rest_stays():
    assert reorder_stage(BY_STAGE, "first", 2, 0) == BY_STAGE.replace("[a, b, ", "[c, a, ").replace("  c]", "  b]")
    assert reorder_stage(BY_STAGE, "first", 0, None) == BY_STAGE.replace("[a, b,", "[b,")
    assert reorder_stage("steps: {s: [a, b]}\n", "s", 1, None) == "steps: {s: [a]}\n"
    got = reorder_stage(BY_STAGE, "second", 0, 1)
    assert got == BY_STAGE.replace(
        "    - x.d   # about d\n    # before e\n    - e\n", "    - e\n    # before e\n    - x.d   # about d\n"
    )
    assert reorder_stage(BY_STAGE, "second", 2, None) == BY_STAGE.replace("    - {use: x.f}\n", "")
    with pytest.raises(EditError, match="only step"):
        reorder_stage("steps: {s: [a]}\n", "s", 0, None)
    with pytest.raises(EditError, match="inside its stage"):
        reorder_stage(BY_STAGE, "first", 0, 3)


def test_a_setting_in_the_steps_own_file_changes_one_line():
    spec = "# why\nmodel: m\nunit: trips\n"
    with_one = set_file_with(spec, {"n": 1})
    assert with_one == "# why\nwith: {n: 1}\nmodel: m\nunit: trips\n"
    assert set_file_with(with_one, {"n": 2, "m": [1]}) == with_one.replace("{n: 1}", "{n: 2, m: [1]}")
    assert set_file_with(with_one, None) == spec
    assert set_file_with("link: tour\n\n" + spec, {"n": 1}) == "link: tour\nwith: {n: 1}\n\n" + spec
    block = "with:\n  # why 5\n  n: 5   # hours\n  types:\n    - a\n    - b\nmodel: m\n"
    assert set_file_with(block, {"n": 6, "types": ["a", "b"]}) == block.replace("n: 5 ", "n: 6 ")
    assert set_file_with(block, {"n": 5, "types": ["a"], "add": 1}) == block.replace(
        "  types:\n    - a\n    - b\n", "  types: [a]\n  add: 1\n"
    )
    assert set_file_with(block, {"n": 5}) == block.replace("  types:\n    - a\n    - b\n", "")


def rows(step) -> dict[str, dict]:
    """The settings on the page, by name (one entry of a mapping as shadow_pricing.max_iterations): what the box holds
    and what it was before the project changed it."""
    cells = [c for g in step["settings"]["groups"] for r in g["rows"] for c in r["cells"] if "key" in c]
    return {".".join([c["key"], *c["path"]]): c for c in cells}


@pytest.mark.slow
def test_in_a_project_that_extends_mtc_shadow_prices_and_settings_go_to_project_yaml(tmp_path):
    project = tmp_path / "project.yaml"
    start = "name: kid\nextends: activitysim/mtc\n"
    project.write_text(start)
    ws = Workspace(tmp_path)
    school = "activitysim:school_location"
    said = {k.rpartition(".")[2]: c["value"] for k, c in rows(ws.step(school)).items()}
    assert said == {"method": "simulation", "max_iterations": "10", "fail_threshold": "1"}
    ws.edit(school, None, "set_setting", {"key": "shadow_pricing", "path": ["max_iterations"], "value": "4"})
    assert project.read_text() == start + "steps:\n  school_location:\n    shadow_pricing: {max_iterations: 4}\n"
    (change,) = ws.changes()["groups"][0]["items"]
    assert (change["name"], change["was"], change["now"]) == ("shadow_pricing.max_iterations", "10", "4")

    ws.edit(school, None, "set_setting", {"key": "shadow_pricing", "value": "{method: simulation, max_iterations: 4}"})
    assert project.read_text() == start + (
        "steps:\n  school_location:\n    shadow_pricing: {fail_threshold: null, max_iterations: 4}\n"
    )
    out = ws.edit(school, None, "unset_setting", {"key": "shadow_pricing"})
    assert rows(out["step"])["shadow_pricing"]["value"] == "" and "shadow_pricing: null" in project.read_text()
    ws.edit(school, None, "restore_setting", {"key": "shadow_pricing"})
    assert project.read_text() == start

    out = ws.edit("activitysim:trip_scheduling", None, "set_setting", {"key": "max_iterations", "value": "50"})
    assert rows(out["step"])["max_iterations"]["was"] == "100"
    ws.edit("activitysim:cdap", None, "move_step", {"index": 8, "to": 9})
    ws.edit("activitysim:renumber_tours", None, "take_out_step", {})
    assert project.read_text() == start + (
        "steps:\n  trip_scheduling:\n    with: {max_iterations: 50}\n"
        "  cdap: {after: mandatory_tour_frequency}\n  renumber_tours: null\n"
    )
    tables = ws.step("activitysim:write_tables")["settings"]
    assert tables["groups"][1]["file"].endswith("models/write_tables.yaml")  # its tables are in its own file


@pytest.mark.slow
def test_in_a_project_that_owns_steps_listed_by_name_their_own_files_change(tmp_path):
    root = tmp_path / "own"
    assert main(["new", str(root), "--from", "mtc", "--copy"]) == 0
    package = root / "packages" / "activitysim"
    listed, step = package / "package.yaml", package / "models" / "trip_scheduling.yaml"
    before, order = step.read_text(), listed.read_text()
    ws = Workspace(root)
    out = ws.edit("activitysim:trip_scheduling", None, "set_setting", {"key": "max_iterations", "value": "50"})
    assert step.read_text() == before.replace("max_iterations: 100", "max_iterations: 50")
    assert out["step"]["settings"]["goes_to"] == "packages/activitysim/models/trip_scheduling.yaml"
    at = labels(ws).index("free_parking")
    assert ws.step("activitysim:free_parking")["list"] | {"index": 0} == {
        "file": "packages/activitysim/package.yaml", "owned": True, "scope": "stage", "index": 0, "first": 2, "last": 5
    }  # fmt: skip
    ws.edit("activitysim:free_parking", None, "move_step", {"index": at, "to": at - 1})
    assert listed.read_text() == order.replace("auto_ownership, free_parking]", "free_parking, auto_ownership]")
    ws.edit("activitysim:auto_ownership", None, "take_out_step", {})
    assert listed.read_text() == order.replace("auto_ownership, free_parking]", "free_parking]")
    ws.undo({"all": True})
    assert (step.read_text(), listed.read_text()) == (before, order)
