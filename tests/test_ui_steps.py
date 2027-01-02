"""`choicegraph ui` step edits: settings go to steps: in project.yaml (or the project's own package.yaml, in place),
and a move or take out changes the step list, copying a starter's package.yaml only when asked."""

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.cli import main
from choicegraph.core.editing.spec_edits import EditError
from choicegraph.core.editing.step_edits import (
    TAKE_OUT,
    add_from,
    add_to_stage,
    flow,
    merge_patch,
    reorder,
    reorder_stage,
    set_file_with,
    set_step_change,
    set_step_with,
    set_value,
    stage_range,
)
from choicegraph.ui import add_step
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.removed_steps import NOTE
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


def test_a_number_with_an_exponent_is_a_number_in_a_box_as_it_is_in_the_file(child):
    assert flow("1e-3") == "'1e-3'" and load_yaml(flow(["1e-3", "2E5", 1e-9])) == ["1e-3", "2E5", 1e-9]
    ws = Workspace(child / "child")
    for typed, held in (("1e-3", 0.001), ("{a: 2e5, b: [1E-9, x]}", {"a": 2e5, "b": [1e-9, "x"]})):
        ws.edit("travel.accessibility", None, "set_setting", {"key": "x", "value": typed})
        assert load_yaml((child / "child" / "project.yaml").read_text())["steps"]["accessibility"]["with"]["x"] == held
    with pytest.raises(EditError, match="written twice"):  # as the file would be refused
        ws.edit("travel.accessibility", None, "set_setting", {"key": "x", "value": "{a: 1, a: 2}"})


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


def test_take_out_keeps_the_stage_and_the_comments_of_the_other_steps():
    out = reorder(PACKAGE, 0, None)
    assert load_yaml(out)["steps"][:2] == [{"stage": "first", "use": "x.b"}, "x.c"] and "# about c" in out
    assert reorder(PACKAGE, 2, None) == PACKAGE.replace("  # about c\n  - x.c\n", "")
    with pytest.raises(EditError, match="only step of its stage"):
        reorder(PACKAGE.replace("  - use: x.e\n", ""), 3, None)


def test_the_comments_right_above_a_step_go_where_it_goes_and_what_a_blank_line_sets_apart_stays():
    a, b, c = "  - x.a\n", "  # b: the 2023 survey\n  - use: x.b\n    # end of b\n", "  # c: ask Ana\n  - x.c\n"
    top, apart = "package: p\nsteps:\n", "\n  # evening\n\n"
    text = top + a + apart + b + c
    assert reorder(text, 1, 2) == top + a + apart + c + b
    assert reorder(text, 0, 2) == top + b + apart + c + a and reorder(text, 2, 0) == top + c + apart + a + b
    assert reorder(text[:-1], 0, 2) == top + b + apart + c + a  # with no line break at the end
    assert reorder(text, 1, None) == top + a + apart + c
    for index in range(3):
        assert load_yaml(add_from(reorder(text, index, None), text, index)) == load_yaml(text)
    assert add_from(reorder(text, 1, None), text, 1) == text and add_from(reorder(text, 2, None), text, 2) == text
    # one above a stage: line is the stage's, one under it the step's
    staged = top + "  # the day\n  - stage: day\n    # a: ask Bo\n    use: x.a\n" + b
    moved = top + "  # the day\n  - stage: day\n    # b: the 2023 survey\n    use: x.b\n    # end of b\n"
    assert reorder(staged, 0, 1) == moved + "  # a: ask Bo\n  - use: x.a\n"
    assert reorder(reorder(staged, 0, 1), 0, 1) == staged


def test_a_step_in_a_list_by_stage_keeps_its_comment_when_it_moves_or_is_put_back():
    text = "steps:\n  s:\n    # a: ask Bo\n    - a\n    - b\n\n    # c: ask Ana\n    - c\n"
    a, c = "    # a: ask Bo\n    - a\n", "    # c: ask Ana\n    - c\n"
    assert reorder_stage(text, "s", 0, 2) == f"steps:\n  s:\n    - b\n{c}\n{a}"
    for k, before in enumerate(([], ["a"], ["a", "b"])):
        gone = reorder_stage(text, "s", k, None)
        assert gone.count("#") == (2 if k == 1 else 1)
        out = add_to_stage(gone, "s", "abc"[k], before, text)
        assert load_yaml(out) == load_yaml(text) and a in out and c in out


def test_project_yaml_steps_entries_are_added_replaced_and_taken_out():
    top = "name: mine\nextends: activitysim/mtc  # the starter\n"
    a = set_step_change(top, "activitysim.cdap", {"with": {"workers": [1]}})
    assert a == top + "steps:\n  activitysim.cdap:\n    with: {workers: [1]}\n"
    b = set_step_change(a, "activitysim.free_parking", {"with": {"x": None}})
    assert b == a + "  activitysim.free_parking:\n    with: {x: null}\n"
    assert set_step_change(b, "activitysim.cdap", {"with": {"workers": [2]}}) == b.replace("[1]", "[2]")
    assert set_step_change(set_step_change(b, "activitysim.cdap", None), "activitysim.free_parking", None) == top
    listed = top + "\n# seed: 1   # other draws\n"  # as `choicegraph new` lists settings: they are not about steps:
    c = set_step_change(listed, "cdap", TAKE_OUT)
    assert c == listed + "\nsteps:\n  cdap: null\n" and set_step_change(c, "cdap", None) == listed


@pytest.fixture
def child(tmp_path):
    copy_city(tmp_path / "city")
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text("name: child\nextends: ../city\n")
    return tmp_path


def test_in_a_project_that_extends_a_setting_goes_to_project_yaml(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    step = ws.step("travel.accessibility")
    assert step["settings"]["goes_to"] == "project.yaml" and step["list"]["owned"] is False

    out = ws.edit("travel.accessibility", None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert project.read_text().endswith("steps:\n  accessibility:\n    with: {purposes: [work]}\n")
    row = rows(out["step"])["purposes"]
    assert row["value"] == ["work"] and row["written"] and row["below"] in (None, [])
    ws.edit("travel.accessibility", None, "restore_setting", {"key": "purposes"})
    assert project.read_text() == "name: child\nextends: ../city\n"


def labels(ws) -> list[str]:
    return [s["label"] for s in ws.steps()["steps"]]


def test_in_a_project_that_extends_a_move_is_one_line_of_steps_and_the_starter_is_not_copied(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    starter = (child / "city" / "packages" / "travel" / "package.yaml").read_text()
    top = "name: child\nextends: ../city\n"

    ws.edit("travel.accessibility", None, "move_step", {"to": 1})
    assert project.read_text() == top + "steps:\n  accessibility: {after: make_tours}\n"
    assert labels(ws) == ["make_tours", "accessibility", "tour_mode"]
    assert not (child / "child" / "packages").exists()
    assert (child / "city" / "packages" / "travel" / "package.yaml").read_text() == starter

    ws.edit("travel.accessibility", None, "move_step", {"to": 0})  # first: first_in its stage
    assert project.read_text() == top + "steps:\n  accessibility: {first_in: travel}\n"
    assert labels(ws) == ["accessibility", "make_tours", "tour_mode"]

    ws.edit("travel.accessibility", None, "move_step", {"to": 2})  # back where the starter has it: no line
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]

    ws.edit("travel.make_tours", None, "set_setting", {"key": "x", "value": "1"})
    ws.edit("travel.make_tours", None, "move_step", {"to": 1})  # a move keeps the step's settings
    assert project.read_text() == top + ("steps:\n  make_tours:\n    with: {x: 1}\n    after: tour_mode\n")
    ws.undo({"all": True})
    assert project.read_text() == top


@pytest.mark.slow  # reads two starters
def test_a_step_that_only_a_starter_like_the_project_has_was_not_taken_out_and_can_be_added(tmp_path):
    root = tmp_path / "own"
    assert main(["new", str(root), "--from", "mtc"]) == 0
    listed = root / "packages" / "activitysim" / "package.yaml"
    models = listed.parent / "models"
    never = {"free_parking", "vehicle_allocation", "school_escort_tour_modes", "write_trip_matrices", "trip_distances"}
    text = listed.read_text()
    for name in never:
        text = text.replace(f", {name}", "").replace(f"{name}, ", "")
        (models / f"{name}.yaml").unlink(missing_ok=True)  # school_escort_tour_modes has no file
    listed.write_text(text)
    ws = Workspace(root)
    assert not never & set(labels(ws)) and ws.steps()["taken_out"] == []
    found = add_step.ready(ws)
    assert never <= {r["name"] for r in found["own"]} | {r["name"] for g in found["others"] for r in g["rows"]}
    (row,) = [r for r in found["own"] if r["name"] == "school_escort_tour_modes"]
    assert row["after"] == "activitysim.tour_mode_choice" and row["says"]
    ws.edit("", None, "add_step", {"from": "own", "name": row["name"], "after": row["after"]})
    assert labels(ws)[labels(ws).index("tour_mode_choice") + 1] == "school_escort_tour_modes"


BY_NAME = "\n  - make_tours\n  - tour_mode   # ours\n  - accessibility\n"


@pytest.mark.parametrize("steps", [None, BY_NAME, " {all: [make_tours, tour_mode, accessibility]}   # ours\n"])
def test_a_step_that_was_taken_out_can_be_put_back_after_a_restart(tmp_path, steps):
    root = copy_city(tmp_path / "city")
    package = root / "packages" / "travel" / "package.yaml"
    if steps:  # listed by their names, in one list or by stage; None: each written out
        for name, reads, writes in (("make_tours", "persons", "tours"), ("accessibility", "log", "travel.logsum")):
            (package.parent / "models" / f"{name}.yaml").write_text(
                f"python: steps.{name}\nreads: [{reads}]\nwrites: [{writes}]\n"
            )
        package.write_text(package.read_text().partition("steps:")[0] + f"steps:{steps}")
    was, run = package.read_text(), labels(Workspace(root))
    for name in ("make_tours", "tour_mode"):
        Workspace(root).edit(f"travel.{name}", None, "take_out_step", {})
    again = Workspace(root)
    assert [t["label"] for t in again.steps()["taken_out"]] == ["tour_mode", "make_tours"]
    assert not {"tour_mode", "make_tours"} & {r["name"] for r in add_step.ready(again)["own"]}  # Put back has them
    for name in ("tour_mode", "make_tours"):
        Workspace(root).edit(f"travel.{name}", None, "put_back_step", {})
    assert package.read_text() == was and labels(Workspace(root)) == run
    assert Workspace(root).steps()["taken_out"] == []


@pytest.mark.parametrize(
    "steps", ["[make_tours, tour_mode, accessibility]", "[make_tours,\n  tour_mode, accessibility]"]
)
def test_steps_that_are_one_list_on_a_line_are_moved_taken_out_added_and_undone(tmp_path, steps):
    root = copy_city(tmp_path / "city")
    package, project = root / "packages" / "travel" / "package.yaml", root / "project.yaml"
    for name, reads, writes in (("make_tours", "persons", "tours"), ("accessibility", "log", "travel.logsum")):
        (package.parent / "models" / f"{name}.yaml").write_text(
            f"python: steps.{name}\nreads: [{reads}]\nwrites: [{writes}]\n"
        )
    top = package.read_text().partition("steps:")[0]
    was, before = f"{top}steps: {steps}   # ours\n", project.read_text()
    package.write_text(was)
    ws = Workspace(root)

    def listed() -> list[str]:
        held = package.read_text()
        assert held.startswith(f"{top}steps: [") and held.endswith("]   # ours\n")  # written as it was
        return load_yaml(held)["steps"]

    ws.edit("travel.accessibility", None, "move_step", {"index": 2, "to": 0})
    assert listed() == labels(ws) == ["accessibility", "make_tours", "tour_mode"]
    ws.undo({"all": True})
    assert package.read_text() == was
    for k, name in enumerate(["make_tours", "tour_mode", "accessibility"]):
        ws.edit(f"travel.{name}", None, "take_out_step", {})
        assert name not in listed() and len(listed()) == 2
        ws.edit(f"travel.{name}", None, "put_back_step", {})
        assert listed().index(name) == k and labels(ws) == listed()
        ws.edit(f"travel.{name}", None, "take_out_step", {})
        ws.undo({"all": True})
        assert listed() == labels(ws) == ["make_tours", "tour_mode", "accessibility"]
    again = Workspace(root)
    args = {"from": "blank", "kind": "yes_or_no", "name": "owns_ebike", "who": "persons", "after": "travel.make_tours"}
    again.edit("", None, "add_step", args)
    assert labels(again) == ["make_tours", "owns_ebike", "tour_mode", "accessibility"]
    again.edit("travel.owns_ebike", None, "move_step", {"index": 1, "to": 2})
    assert labels(again) == ["make_tours", "tour_mode", "owns_ebike", "accessibility"]
    again.undo({"all": True})
    assert project.read_text() == before and len(listed()) == 3
    for name in ("make_tours", "tour_mode"):
        again.edit(f"travel.{name}", None, "take_out_step", {})
    with pytest.raises(EditError, match="only step"):
        again.edit("travel.accessibility", None, "take_out_step", {})


WRITTEN_OUT = (
    "[{%spython: steps.make_tours, reads: [persons], writes: [tours]}, {model: models/tour_mode.yaml},"
    " {python: steps.accessibility, reads: [log], writes: [travel.logsum]}]"
)


def test_steps_written_out_on_one_line_go_and_come_back_and_what_cannot_be_edited_says_why(tmp_path):
    root = copy_city(tmp_path / "city")
    package = root / "packages" / "travel" / "package.yaml"
    top = package.read_text().partition("steps:")[0]
    was = f"{top}steps: {WRITTEN_OUT % ''}\n"
    package.write_text(was)
    ws, setting = Workspace(root), {"key": "q", "value": "1"}
    ws.edit("travel.accessibility", None, "take_out_step", {})
    assert labels(ws) == ["make_tours", "tour_mode"]
    ws.edit("travel.accessibility", None, "put_back_step", {})
    assert package.read_text() == was
    with pytest.raises(EditError, match="as a block, one step to a line"):
        ws.edit("travel.accessibility", None, "set_setting", setting)
    package.write_text(f"{top}steps: {WRITTEN_OUT % 'stage: day, '}\n")
    for op, args in (("take_out_step", {}), ("move_step", {"index": 2, "to": 1}), ("set_setting", setting)):
        with pytest.raises(EditError, match="as a block, one step to a line"):
            ws.edit("travel.accessibility", None, op, args)


@pytest.mark.parametrize("said", ["", "{", "[1]", '{"travel.tour_mode": 1}'])
def test_a_note_of_the_steps_taken_out_that_cannot_be_read_is_none(tmp_path, said):
    root = copy_city(tmp_path / "city")
    Workspace(root).edit("travel.accessibility", None, "take_out_step", {})
    (root / NOTE).write_text(said)
    ws = Workspace(root)
    assert ws.steps()["taken_out"] == []
    ws.edit("travel.tour_mode", None, "take_out_step", {})
    assert [t["label"] for t in Workspace(root).steps()["taken_out"]] == ["tour_mode"]


def test_in_a_project_that_extends_take_out_writes_null_and_put_back_drops_it(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    top = "name: child\nextends: ../city\n"
    out = ws.edit("travel.accessibility", None, "take_out_step", {})
    assert out["step"] is None
    assert project.read_text() == top + "steps:\n  accessibility: null\n"
    order = ws.steps()
    assert [s["label"] for s in order["steps"]] == ["make_tours", "tour_mode"]
    assert order["taken_out"] == [{"id": "travel.accessibility", "package": "travel", "label": "accessibility"}]
    with pytest.raises(EditError, match="does not take travel.tour_mode out"):
        ws.edit("travel.tour_mode", None, "put_back_step", {})
    ws.edit("travel.accessibility", None, "put_back_step", {})
    assert project.read_text() == top and labels(ws) == ["make_tours", "tour_mode", "accessibility"]


def test_an_entry_that_names_the_steps_package_is_found_and_keeps_its_name(child):
    project = child / "child" / "project.yaml"
    top = "name: child\nextends: ../city\nsteps:\n  travel.accessibility: null\n"
    project.write_text(top)
    ws = Workspace(child / "child")
    ws.edit("travel.make_tours", None, "set_setting", {"key": "x", "value": "1"})
    assert project.read_text() == top + "  make_tours:\n    with: {x: 1}\n"
    ws.edit("travel.accessibility", None, "put_back_step", {})
    ws.edit("travel.make_tours", None, "restore_setting", {"key": "x"})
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
    step = ws.step("travel.tour_mode_again")
    assert step["declared"]["file"] == "project.yaml" and step["list"]["owned"] is False
    ws.edit("travel.tour_mode_again", None, "move_step", {"to": 0})
    assert "    first_in: travel\n" in project.read_text() and "after:" not in project.read_text()
    ws.edit("travel.tour_mode_again", None, "take_out_step", {})
    assert project.read_text() == "name: child\nextends: ../city\n"


def test_in_a_project_that_owns_its_package_a_setting_is_written_there(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    package = root / "packages" / "travel" / "package.yaml"
    before = package.read_text()
    ws.edit("travel.accessibility", None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert package.read_text() == before.replace(
        "    writes: [travel.logsum]\n", "    writes: [travel.logsum]\n    with: {purposes: [work]}\n"
    )
    assert (root / "project.yaml").read_text().count("steps:") == 0
    ws.edit("travel.accessibility", None, "take_out_step", {"index": 2})
    assert [s["label"] for s in ws.steps()["steps"]] == ["make_tours", "tour_mode"]
    assert (root / "project.yaml").read_text().count("steps:") == 0  # its own list is edited in place
    ws.edit("travel.accessibility", None, "put_back_step", {})
    assert package.read_text() == before.replace(
        "    writes: [travel.logsum]\n", "    writes: [travel.logsum]\n    with: {purposes: [work]}\n"
    )
    ws.undo({"all": True})
    assert package.read_text() == before


def test_a_model_of_the_projects_own_that_its_list_does_not_name_can_be_put_in(tmp_path):
    root = copy_city(tmp_path / "city")
    package = root / "packages" / "travel" / "package.yaml"
    models = package.parent / "models"
    (models / "make_tours.yaml").write_text("python: steps.make_tours\nreads: [persons]\nwrites: [tours]\n")
    listed = "steps:\n  make: [make_tours]\n  mode: [tour_mode]\n"
    package.write_text(package.read_text().partition("steps:")[0] + listed)
    (models / "tour_mode_2.yaml").write_text((models / "tour_mode.yaml").read_text())
    (models / "notes.yaml").write_text("what: no step\n")
    ws = Workspace(root)
    assert ws.steps()["taken_out"] == []  # nobody took it out
    assert [r["name"] for r in add_step.ready(ws)["own"]] == ["tour_mode_2"]
    ws.edit("", None, "add_step", {"from": "own", "name": "tour_mode_2", "after": "travel.tour_mode"})
    assert package.read_text().endswith("  mode: [tour_mode, tour_mode_2]\n")
    assert ws.steps()["taken_out"] == [] and len(ws.steps()["steps"]) == 3


def test_a_step_moved_again_after_others_moved_still_takes_one_line(child):
    project = child / "child" / "project.yaml"
    ws = Workspace(project.parent)
    for _ in range(3):  # the first step down one place each time: the third move needs its line after the second's
        want = [s["label"] for s in ws.steps()["steps"]]
        ws.edit(f"travel.{want[0]}", None, "move_step", {"index": 0, "to": 1})
        want[0], want[1] = want[1], want[0]
        assert [s["label"] for s in ws.steps()["steps"]] == want
    moved = "steps:\n  tour_mode: {after: make_tours}\n  make_tours: {after: tour_mode}\n"
    assert project.read_text().endswith(moved)
    ws.undo({"all": True})
    assert project.read_text() == "name: child\nextends: ../city\n"


def test_a_move_that_only_the_step_beside_it_can_make_says_so(child):
    project = child / "child" / "project.yaml"
    was = "name: child\nextends: ../city\nsteps:\n  accessibility: {after: make_tours}\n"
    was += "  travel.count: {python: steps.count, after: accessibility, reads: [tours], writes: [tours.n]}\n"
    project.write_text(was)
    ws = Workspace(project.parent)
    assert labels(ws) == ["make_tours", "accessibility", "count", "tour_mode"]
    with pytest.raises(EditError, match="move count up instead, which gives the same order"):
        ws.edit("travel.accessibility", None, "move_step", {"to": 2})
    with pytest.raises(EditError, match="puts count right beside accessibility, so move count first"):
        ws.edit("travel.accessibility", None, "move_step", {"to": 3})
    with pytest.raises(EditError, match="this take out can't be .* so move count first"):
        ws.edit("travel.accessibility", None, "take_out_step", {})
    assert project.read_text() == was
    ws.edit("travel.count", None, "move_step", {"to": 1})
    assert labels(ws) == ["make_tours", "count", "accessibility", "tour_mode"]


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
        "    - x.d   # about d\n    # before e\n    - e\n", "    # before e\n    - e\n    - x.d   # about d\n"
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


TUNED = """\
extends: activitysim/mtc
steps:   # local changes
  trip_scheduling:
    # calibrated 2024, memo 12
    with:
      first_hour: 4   # night shift
      max_iterations: 50
      hours:   # by period
        am: [6, 7]  # the peak
        pm: 16
  free_parking: null
"""


def test_a_change_in_project_yaml_leaves_the_lines_and_comments_beside_it():
    was = {"first_hour": 4, "max_iterations": 50, "hours": {"am": [6, 7], "pm": 16}}
    out = set_step_change(TUNED, "trip_scheduling", {"with": {**was, "max_iterations": 60}})
    assert out == TUNED.replace("max_iterations: 50", "max_iterations: 60")
    out = set_step_change(TUNED, "trip_scheduling", {"with": {**was, "hours": {"am": [6], "pm": 16}, "n": None}})
    assert out == TUNED.replace("[6, 7]", "[6]").replace("        pm: 16\n", "        pm: 16\n      n: null\n")
    out = set_step_change(TUNED, "trip_scheduling", {"with": was, "after": "cdap"})
    assert out == TUNED.replace("  free_parking", "    after: cdap\n  free_parking")
    assert set_step_change(TUNED, "trip_scheduling", {"with": was}) == TUNED


def test_an_entry_that_goes_last_or_gets_another_place_keeps_its_comments():
    text = "steps:\n  # why\n  a:\n    after: b   # memo\n    # end\n  # c\n  c: null   # out\n    # more\n"
    a, c = text[len("steps:\n") : text.index("  # c\n")], text[text.index("  # c\n") :]
    assert set_step_change(text, "a", {"after": "b"}, at_end=True) == "steps:\n" + c + a
    out = set_step_change(text, "a", {"before": "d"}, at_end=True)
    assert out == "steps:\n" + c + a.replace("after: b", "before: d")
    assert set_step_change(text, "x", TAKE_OUT) == text + "  x: null\n"


def test_comments_inside_a_value_that_becomes_one_line_go_above_it():
    text = "with:\n  types:   # which\n    - a  # the first\n    - b\nmodel: m\n"
    out = set_file_with(text, {"types": ["a"]})
    assert out == "with:\n  # which\n  # the first\n  types: [a]\nmodel: m\n"
    out = set_step_change(TUNED, "trip_scheduling", TAKE_OUT)
    assert "  # calibrated 2024, memo 12\n" in out and "\n  trip_scheduling: null\n" in out


def test_the_last_change_goes_from_under_a_steps_line_with_a_comment_or_on_one_line():
    top = "name: x\n"
    commented = top + "steps:  # local changes\n  free_parking: null\n"
    gone = set_step_change(commented, "free_parking", None)
    assert gone == top + "steps: {}  # local changes\n"
    assert set_step_change(gone, "free_parking", TAKE_OUT) == commented
    assert set_step_change(top + "steps: {free_parking: null}\n", "free_parking", None) == top
    out = set_step_change(top + "steps: {a: null, b: {after: c}}  # ours\nrun: [p]\n", "a", None)
    assert out == top + "steps:  # ours\n  b: {after: c}\nrun: [p]\n"
    assert set_step_change(top + "steps:  # none yet\n", "a", TAKE_OUT) == top + "steps:  # none yet\n  a: null\n"


def test_a_block_with_of_a_package_yaml_changes_at_the_settings_that_differ():
    text = "steps:\n  - use: x.a\n    with:\n      # tuned\n      n: 1  # one\n      m: {k: 1}\n  - use: x.b\n"
    assert set_step_with(text, 0, {"n": 2, "m": {"k": 1}}) == text.replace("n: 1 ", "n: 2 ")
    assert set_step_with(text, 0, {"n": 1, "m": {"k": 1}, "o": 3}) == text.replace("{k: 1}\n", "{k: 1}\n      o: 3\n")
    with pytest.raises(EditError, match="starts with with:"):
        set_step_with("steps:\n  - with: {n: 1}\n    use: x.a\n", 0, None)


def test_an_entry_of_a_setting_changes_its_own_line():
    text = "with:\n  columns:\n    # the skims hold miles x 100\n    a: [DIST, 0.01]\n    b: SR2   # a shared taxi\nmodel: m\n"
    out = set_file_with(text, {"columns": {"a": ["DIST", 0.01], "b": "SOV"}})
    assert out == text.replace("b: SR2 ", "b: SOV ")
    assert set_value(text, ("with", "columns", "b"), "SOV") == out


def test_a_step_taken_out_of_a_list_goes_back_where_it_stood():
    for index in range(5):
        if index not in (3, 4):  # with one of two gone, the other cannot say which stage it was before
            gone = reorder(PACKAGE, index, None)
            assert load_yaml(add_from(gone, PACKAGE, index)) == load_yaml(PACKAGE)
    assert add_from(reorder(PACKAGE, 2, None), PACKAGE, 2) == PACKAGE
    for stage, k, name, before in (("first", 0, "a", []), ("first", 2, "c", ["a", "b"]), ("second", 1, "e", ["d"])):
        gone = reorder_stage(BY_STAGE, stage, k, None)
        assert load_yaml(add_to_stage(gone, stage, name, before)) == load_yaml(BY_STAGE)


def rows(step) -> dict[str, dict]:
    """The settings on the page, by name (one entry of a mapping as shadow_pricing.max_iterations)."""
    return {r["key"].removeprefix("with."): r for g in step["settings"]["groups"] for r in g["rows"]}


@pytest.mark.slow
def test_in_a_project_that_extends_mtc_shadow_prices_and_settings_go_to_project_yaml(tmp_path):
    project = tmp_path / "project.yaml"
    start = "name: kid\nextends: activitysim/mtc\n"
    project.write_text(start)
    ws = Workspace(tmp_path)
    school = "activitysim.school_location"
    said = {k: r["text"] for k, r in rows(ws.step(school)).items() if r["file"] == "project.yaml" and "shadow" in k}
    assert {k.rpartition(".")[2]: v for k, v in said.items()} == {
        "method": "simulation", "max_iterations": "10", "percent_tolerance": "5", "fail_threshold": "1",
        "target_threshold": "20",
    }  # fmt: skip
    ws.edit(school, None, "set_setting", {"key": "shadow_pricing", "path": ["max_iterations"], "value": "4"})
    assert project.read_text() == start + "steps:\n  school_location:\n    shadow_pricing: {max_iterations: 4}\n"
    (change,) = ws.changes()["groups"][0]["items"]
    assert (change["name"], change["was"], change["now"]) == ("shadow_pricing.max_iterations", "10", "4")

    ws.edit(school, None, "set_setting", {"key": "shadow_pricing", "value": "{method: simulation, max_iterations: 4}"})
    assert project.read_text() == start + (
        "steps:\n  school_location:\n    shadow_pricing: {fail_threshold: null, max_iterations: 4}\n"
    )
    out = ws.edit(school, None, "unset_setting", {"key": "shadow_pricing"})
    assert "shadow_pricing.method" not in rows(out["step"]) and "shadow_pricing: null" in project.read_text()
    ws.edit(school, None, "restore_setting", {"key": "shadow_pricing"})
    assert project.read_text() == start

    out = ws.edit("activitysim.trip_scheduling", None, "set_setting", {"key": "max_iterations", "value": "50"})
    assert rows(out["step"])["max_iterations"]["below"] == 100
    ws.edit("activitysim.cdap", None, "move_step", {"index": 8, "to": 9})
    ws.edit("activitysim.renumber_tours", None, "take_out_step", {})
    assert project.read_text() == start + (
        "steps:\n  trip_scheduling:\n    with: {max_iterations: 50}\n"
        "  cdap: {after: mandatory_tour_frequency}\n  renumber_tours: null\n"
    )
    tables = ws.step("activitysim.write_tables")["settings"]
    assert tables["tables"][0]["file"].endswith("models/write_tables.yaml")  # its tables are in its own file


@pytest.mark.slow
def test_in_a_project_that_owns_steps_listed_by_name_their_own_files_change(tmp_path):
    root = tmp_path / "own"
    assert main(["new", str(root), "--from", "mtc"]) == 0
    package = root / "packages" / "activitysim"
    listed, step = package / "package.yaml", package / "models" / "trip_scheduling.yaml"
    before, order = step.read_text(), listed.read_text()
    ws = Workspace(root)
    out = ws.edit("activitysim.trip_scheduling", None, "set_setting", {"key": "max_iterations", "value": "50"})
    assert step.read_text() == before.replace("max_iterations: 100", "max_iterations: 50")
    assert out["step"]["settings"]["goes_to"] == "packages/activitysim/models/trip_scheduling.yaml"
    at = labels(ws).index("free_parking")
    assert ws.step("activitysim.free_parking")["list"] | {"index": 0} == {
        "file": "packages/activitysim/package.yaml", "owned": True, "scope": "stage", "index": 0, "first": 2, "last": 5
    }  # fmt: skip
    ws.edit("activitysim.free_parking", None, "move_step", {"index": at, "to": at - 1})
    assert listed.read_text() == order.replace("auto_ownership, free_parking]", "free_parking, auto_ownership]")
    ws.edit("activitysim.auto_ownership", None, "take_out_step", {})
    assert listed.read_text() == order.replace("auto_ownership, free_parking]", "free_parking]")
    (item,) = [c for g in ws.changes()["groups"] if g["name"] == "Run order" for c in g["items"]]
    assert (item["name"], item["was"], item["now"]) == ("auto_ownership", "runs in long_term", "taken out")
    again = Workspace(root)  # started again, it knows from its note
    assert [t["id"] for t in again.steps()["taken_out"]] == ["activitysim.auto_ownership"]
    again.edit("activitysim.auto_ownership", None, "put_back_step", {})
    assert listed.read_text() == order.replace("auto_ownership, free_parking]", "free_parking, auto_ownership]")
    assert again.steps()["taken_out"] == []
    again.edit("activitysim.free_parking", None, "move_step", {"index": at - 1, "to": at})
    assert listed.read_text() == order

    columns = package / "models" / "trip_distances.yaml"
    was = columns.read_text()
    path = {"key": "columns", "path": ["auto_distance", "SHARED2PAY"], "value": "SOV_DIST"}
    ws.edit("activitysim.trip_distances", None, "set_setting", path)
    assert len(set(was.splitlines()) ^ set(columns.read_text().splitlines())) == 2  # one line, old and new
    (item,) = [c for g in ws.changes()["groups"] if g["step"].endswith("trip_distances") for c in g["items"]]
    assert item["name"] == "with.columns.auto_distance.SHARED2PAY"
    ws.undo({"items": [item["id"]]})
    assert columns.read_text() == was
    ws.undo({"all": True})
    assert (step.read_text(), listed.read_text()) == (before, order)
