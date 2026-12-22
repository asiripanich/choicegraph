"""What a project changes, one change at a time, and taking changes back: one, a model's, all, and back again."""

import pytest

from choicegraph.ui.changes import changes_between, same, without
from choicegraph.ui.edits import EditError
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

MODE, ACCESS = "travel:tour_mode", "travel:accessibility"
CSV = "packages/travel/models/tour_mode.csv"

ROWS = "name,index,value,a,note\n# constants\nasc,low,,1.0,\nasc,high,,2.0,\nb_cost,,-0.50,,per dollar\nb_time,,1,,\n"
SPEC = """\
model: m
prepare:
  derived:
    old: age > 65   # retired
sample: 30
utilities:
  - p.a * x
  # about b
  - p.b * y
  - p.c * z
"""


def said(base: str, now: str, suffix: str) -> list[tuple]:
    return [(c.kind, c.name, c.was, c.now) for c in changes_between(base, now, suffix)]


def test_changes_of_a_csv_are_its_numbers_and_rows_and_a_number_written_another_way_is_none():
    now = ROWS.replace("-0.50", "-0.5").replace("high,,2.0", "high,,2.5").replace("b_time,,1,,\n", "b_new,,0,,\n")
    assert said(ROWS, now, ".csv") == [
        ("number", "asc", "2.0", "2.5"), ("row", "b_new", None, "0"), ("row", "b_time", "1", None),
    ]  # fmt: skip


def test_each_change_of_a_csv_is_taken_back_alone():
    now = (
        ROWS.replace("high,,2.0", "high,,2.5").replace("b_cost,,-0.50,,per dollar\n", "").replace("low,,1.0", "low,,9")
    )
    changes = changes_between(ROWS, now, ".csv")
    for c in changes:
        left = without(ROWS, now, ".csv", [c.id])
        assert [x.id for x in changes_between(ROWS, left, ".csv")] == [x.id for x in changes if x.id != c.id]
    assert without(ROWS, now, ".csv", [c.id for c in changes]) == ROWS


def test_changes_of_a_spec_are_its_entries_and_terms_and_go_back_with_their_comments():
    now = (
        SPEC.replace("age > 65", "age > 70").replace("sample: 30\n", "").replace("  # about b\n  - p.b * y\n", "")
        + "  - p.d * w\n"
    )
    now = now.replace("  derived:\n", "  derived:\n    young: age < 18\n")
    assert said(SPEC, now, ".yaml") == [
        ("entry", "prepare.derived.young", None, "age < 18"), ("entry", "prepare.derived.old", "age > 65", "age > 70"),
        ("entry", "sample", "30", None), ("term", "term 2", "p.b * y", None), ("term", "term 3", None, "p.d * w"),
    ]  # fmt: skip
    changes = changes_between(SPEC, now, ".yaml")
    for c in changes:
        left = without(SPEC, now, ".yaml", [c.id])
        assert len(changes_between(SPEC, left, ".yaml")) == len(changes) - 1
    back = without(SPEC, now, ".yaml", [c.id for c in changes])
    assert changes_between(SPEC, back, ".yaml") == [] and "# retired" in back


def test_a_comment_added_by_hand_keeps_a_copy_from_being_the_same():
    assert same(ROWS, ROWS.replace("-0.50", "-0.5"), ".csv") and not same(ROWS, ROWS + "# mine\n", ".csv")


@pytest.fixture
def ws(tmp_path):
    """A project that extends a copy of the city and owns none of its files."""
    copy_city(tmp_path / "city")
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text("name: child\nextends: ../city\n")
    return Workspace(tmp_path / "child")


def set_number(ws: Workspace, name: str, value: str) -> dict:
    row = next(r for r in ws.step(MODE)["model"]["rows"] if r["name"] == name)
    cell = {"line": row["line"], "expect": row["key"], "column": "value", "value": value}
    return ws.edit(MODE, None, "set_cells", {"cells": [cell]})


def listed(ws: Workspace) -> dict[str, list[str]]:
    return {g["step"]: [c["name"] for c in g["items"]] for g in ws.changes()["groups"]}


def test_one_model_is_reverted_and_the_others_keep_their_changes_and_a_revert_can_be_taken_back(ws):
    set_number(ws, "b_cost", "-9")
    set_number(ws, "b_pass", "3")
    ws.edit(ACCESS, None, "set_setting", {"key": "purposes", "value": "[work]"})
    assert listed(ws) == {MODE: ["b_cost", "b_pass"], ACCESS: ["purposes"]}
    assert ws.changes()["counts"] == {MODE: 2, ACCESS: 1} and ws.changes()["total"] == 3

    ws.undo({"step": MODE})
    assert listed(ws) == {ACCESS: ["purposes"]} and not (ws.root / CSV).exists()  # the starter's file again
    assert ws.changes()["can_bring_back"]
    ws.undo({"bring_back": True})
    assert listed(ws) == {MODE: ["b_cost", "b_pass"], ACCESS: ["purposes"]}

    ws.undo({"all": True})
    assert listed(ws) == {} and (ws.root / "project.yaml").read_text() == "name: child\nextends: ../city\n"
    ws.undo({"bring_back": True})
    assert ws.changes()["total"] == 3


def test_a_copy_that_an_edit_puts_back_as_the_starter_has_it_goes(ws):
    set_number(ws, "b_cost", "-9")
    ws.edit(MODE, None, "add_term", {"text": "p.b_new * od.dist"})
    assert len(list((ws.root / "packages").rglob("*.*"))) == 2
    got = ws.edit(MODE, None, "delete_term", {"index": 6})
    assert not got["step"]["model"]["owned"] and got["step"]["model"]["coefficients_owned"]
    set_number(ws, "b_cost", "-0.35")
    assert ws.changes()["total"] == 0 and not (ws.root / "packages").exists()


def test_changes_made_before_the_app_started_are_listed_and_a_revert_can_leave_them(ws):
    set_number(ws, "b_cost", "-9")
    again = Workspace(ws.root)
    set_number(again, "b_pass", "3")
    items = {c["name"]: c["here"] for g in again.changes()["groups"] for c in g["items"]}
    assert items == {"b_cost": False, "b_pass": True}
    again.undo({"step": MODE, "made_here": True})
    assert listed(again) == {MODE: ["b_cost"]}
    again.undo({"step": MODE})
    assert listed(again) == {} and not (again.root / CSV).exists()


def test_a_moved_step_in_the_projects_own_package_is_a_change_of_the_run_order(tmp_path):
    ws = Workspace(copy_city(tmp_path / "city"))
    ws.edit(ACCESS, None, "take_out_step", {})
    (group,) = ws.changes()["groups"]
    assert (group["name"], group["files"]) == ("Run order", ["packages/travel/package.yaml"])
    ws.undo({"step": group["step"]})
    assert [s["label"] for s in ws.steps()["steps"]] == ["make_tours", "tour_mode", "accessibility"]


def test_an_edit_answers_before_lint_checks_the_project_again_and_the_next_question_has_its_answer(ws):
    got = ws.edit(MODE, None, "add_term", {"text": "p.b_new * od.dist"})
    assert len(got["step"]["model"]["terms"]) == 7 and not got["step"]["checked"]
    step = ws.step(MODE)
    assert step["checked"] and any("b_new" in p for p in step["problems"])


def test_an_undo_that_names_nothing_is_refused(ws):
    with pytest.raises(EditError, match="which changes"):
        ws.undo({})
