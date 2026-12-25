"""What a project changes, one change at a time, and taking changes back: one, a model's, all, and back again."""

import random
from pathlib import Path

import pytest

from choicegraph.ui.changes import changes_between, same, without
from choicegraph.ui.edits import EditError, edit_terms
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

MODE, ACCESS = "travel.tour_mode", "travel.accessibility"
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


def terms(*names: str) -> str:
    return "model: m\nutilities:\n" + "".join(f"  - p.{n} * x\n" for n in names)


def test_terms_gone_from_beside_each_other_go_back_together_or_one_at_a_time_where_they_stood():
    base = terms("a", "b", "c", "d", "e").replace("  - p.c", "  # section two\n  - p.c")
    now = terms("a", "new", "e").replace("  - p.e", "  # section two\n  - p.e")  # b became new; c and d are gone
    assert said(base, now, ".yaml") == [
        ("term", "term 2", "p.b * x", "p.new * x"), ("term", "term 3", "p.c * x", None), ("term", "term 4", "p.d * x", None),
    ]  # fmt: skip
    b, c, d = (x.id for x in changes_between(base, now, ".yaml"))
    assert without(base, now, ".yaml", [b, c, d]) == base
    assert without(base, now, ".yaml", [c, d]) == base.replace("p.b * x", "p.new * x")
    assert without(base, now, ".yaml", [d]) == base.replace("p.b * x", "p.new * x").replace("  - p.c * x\n", "")


def test_a_copied_term_goes_and_the_one_it_was_made_from_stays_as_it_is_written():
    base = "utilities:\n  - p.a * x\n  - >-  # money\n    p.b *\n    cost\n  - p.c * y   # per y\n  - p.d\n"
    now = edit_terms(edit_terms(base, "add_term", 1, "p.b * cost", None), "add_term", 3, "p.c * y", None)
    now = edit_terms(now, "set_term", 5, "p.d * 2", None)
    (b, c, d) = changes_between(base, now, ".yaml")
    assert without(base, now, ".yaml", [b.id, c.id, d.id]) == base
    assert without(base, now, ".yaml", [b.id, c.id]) == base.replace("p.d", "p.d * 2")


def test_a_row_that_was_gone_goes_back_under_the_comment_it_stood_under():
    now = ROWS.replace("asc,low,,1.0,\n", "").replace("asc,high,,2.0,\n", "")
    low, high = (c.id for c in changes_between(ROWS, now, ".csv"))
    assert without(ROWS, now, ".csv", [low, high]) == ROWS
    assert without(ROWS, now, ".csv", [high]) == ROWS.replace("asc,low,,1.0,\n", "")


def test_a_csv_with_comments_above_its_header_is_compared_number_by_number():
    base = "# from the survey\n\n" + ROWS
    now = base.replace("low,,1.0", "low,,9")
    assert said(base, now, ".csv") == [("number", "asc", "1.0", "9")]
    assert without(base, now, ".csv", [changes_between(base, now, ".csv")[0].id]) == base


def test_a_mapping_written_on_one_line_by_one_text_is_one_change_and_goes_back_whole():
    base = "with:\n  # the skims\n  columns:\n    a: X   # a shared taxi\n    b: Y\n  n: 1\nmodel: m\n"
    now = "with:\n  columns: {a: X, b: Z}\n  n: 1\nmodel: m\n"
    (c,) = changes_between(base, now, ".yaml")
    assert (c.name, c.was, c.now) == ("with.columns", "{a: X, b: Y}", "{a: X, b: Z}")
    assert without(base, now, ".yaml", [c.id]) == base.replace("  # the skims\n", "")
    assert changes_between(base, now.replace("Z", "Y"), ".yaml") == []  # written another way, and the same


def test_an_entry_goes_back_with_the_mappings_above_it_that_went_with_it():
    now = SPEC.replace("prepare:\n  derived:\n    old: age > 65   # retired\n", "")
    (c,) = changes_between(SPEC, now, ".yaml")
    assert c.name == "prepare.derived.old" and without(SPEC, now, ".yaml", [c.id]) == SPEC


def test_a_change_that_is_not_there_is_refused_and_not_passed_over():
    with pytest.raises(EditError, match="not there any more"):
        without(ROWS, ROWS.replace("-0.50", "-1"), ".csv", ["nothing"])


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


def files_in(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.suffix in (".yaml", ".csv", ".tmp")}


def random_edit(ws: Workspace, r: random.Random) -> None:
    model = ws.step(MODE)["model"]
    n, row, other = r.randrange(len(model["terms"])), r.choice(model["rows"]), r.choice([ACCESS, "travel.make_tours"])
    here = {"line": row["line"], "expect": row["key"]}
    step, op, args = r.choice(
        [
            (MODE, "delete_term", {"index": n}),
            (MODE, "add_term", {"index": n, "text": model["terms"][n]["text"]}),  # Copy
            (MODE, "set_term", {"index": n, "text": f"p.b_new * hh.x{r.randrange(3)}"}),
            (MODE, "set_cells", {"cells": [{**here, "column": "value", "value": str(r.randrange(9))}]}),
            (MODE, "delete_row", here),
            (MODE, "add_rows", {"rows": [{"name": f"b_{r.randrange(9)}", "value": "0"}]}),
            (MODE, "set_value", {"path": ["availability", "bike"], "value": r.choice(["", "od.dist <= 9"]), "text": True}),
            (other, "set_setting", {"key": r.choice("ab"), "value": r.choice(["1", "[x, y]", "{c: 1}"])}),
            (other, "unset_setting", {"key": r.choice("ab")}),
            (other, "move_step", {"to": r.randrange(3)}),
        ]
    )  # fmt: skip
    try:
        ws.edit(step, None, op, args)
    except EditError:  # the last term, or a row that is there
        pass


@pytest.mark.parametrize("seed", range(3))
def test_after_any_edits_revert_all_gives_the_files_back_byte_for_byte(tmp_path, ws, seed):
    child = ws.root / "project.yaml"
    child.write_text(child.read_text() + "steps:  # ours\n  make_tours:\n    # a memo\n    with: {z: 1}   # tuned\n")
    for one in (ws, Workspace(copy_city(tmp_path / "own"))):
        was, r = files_in(one.root), random.Random(seed)
        for _ in range(5):
            random_edit(one, r)
        edited = files_in(one.root)
        assert edited != was and one.changes()["total"]
        one.undo({"all": True, "made_here": True})
        assert files_in(one.root) == was
        one.undo({"bring_back": True})
        assert files_in(one.root) == edited


def test_a_number_changed_before_the_app_started_and_again_since_can_go_back_to_what_it_was_then(ws):
    set_number(ws, "b_cost", "-0.5")
    (ws.root / CSV).write_text((ws.root / CSV).read_text() + "# calibrated\n")
    was = (ws.root / CSV).read_text()
    again = Workspace(ws.root)
    set_number(again, "b_cost", "-0.6")
    (item,) = again.changes()["groups"][0]["items"]
    assert (item["was"], item["held"], item["now"]) == ("-0.35", "-0.5", "-0.6") and item["here"] and item["older"]
    again.undo({"items": [item["id"]], "made_here": True})
    assert (ws.root / CSV).read_text() == was
    again.undo({"bring_back": True})
    set_number(again, "b_pass", "3")
    again.undo({"items": [item["id"]], "made_here": True})  # with another change of the file that stays
    assert (ws.root / CSV).read_text() == was.replace("b_pass,,0.8", "b_pass,,3")
    again.undo({"all": True})
    assert again.changes()["total"] == 0 and (ws.root / CSV).read_text().endswith("# calibrated\n")


def test_a_setting_changed_before_the_app_started_and_again_since_is_asked_about_too(ws):
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n  accessibility:\n    with: {n: 5}\n")
    was = project.read_text()
    ws.edit(ACCESS, None, "set_setting", {"key": "n", "value": "6"})
    (item,) = ws.changes()["groups"][0]["items"]
    assert (item["was"], item["held"], item["now"], item["older"]) == (None, "5", "6", True)
    ws.undo({"all": True, "made_here": True})
    assert project.read_text() == was
    ws.edit(ACCESS, None, "take_out_step", {})
    (item,) = ws.changes()["groups"][0]["items"]
    assert item["now"] == "taken out" and item["older"]  # with it goes the setting
    ws.undo({"items": [item["id"]], "made_here": True})
    assert project.read_text() == was


def test_a_hand_edit_beside_the_apps_is_asked_about_and_one_further_off_is_the_persons(tmp_path):
    ws = Workspace(copy_city(tmp_path / "city"))
    spec = ws.root / "packages/travel/models/tour_mode.yaml"
    ws.edit(MODE, None, "set_term", {"index": 4, "text": "p.b_walk_dist[alt] * od.dist"})
    app = spec.read_text()
    by_hand = app.replace("p.b_bike_dist[alt] * od.dist", "p.b_bike_dist[alt] * log(od.dist)")
    spec.write_text(by_hand.replace("bike: od.dist <= 12", "bike: od.dist <= 20"))
    items = {c["name"]: (c["here"], c["older"]) for g in ws.changes()["groups"] for c in g["items"]}
    assert items == {"term 5": (True, False), "term 6": (False, True)}
    ws.undo({"all": True, "made_here": True})
    assert "log(od.dist)" in spec.read_text() and "od.dist <= 20" in spec.read_text()
    assert "boxcox(od.dist, p.lambda_walk)" in spec.read_text()


def test_the_run_order_of_an_owned_package_says_which_step_was_taken_out(tmp_path):
    ws = Workspace(copy_city(tmp_path / "city"))
    ws.edit(ACCESS, None, "take_out_step", {})
    (item,) = ws.changes()["groups"][0]["items"]
    assert (item["name"], item["was"], item["now"]) == ("accessibility", "runs", "taken out")
    ws.edit(ACCESS, None, "put_back_step", {})
    ws.edit(ACCESS, None, "move_step", {"to": 0})
    (item,) = ws.changes()["groups"][0]["items"]
    assert item["name"] == "order of the steps" and item["now"] == "accessibility, make_tours, tour_mode"
