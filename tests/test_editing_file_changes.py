"""What a project changes, one change at a time, and taking changes back: one, a model's, all, and back again."""

import csv
import random
import re
from collections import Counter
from pathlib import Path

import pytest

from choicegraph._yaml import load_yaml
from choicegraph.core.editing.file_changes import (
    changes_between,
    in_their_places,
    moved,
    moved_since,
    same,
    steps_carried,
    where_it_stood,
    without,
)
from choicegraph.core.editing.spec_edits import EditError, edit_lines, edit_terms
from choicegraph.core.editing.step_edits import add_to_stage, apart, reorder, reorder_stage, set_step_with, together
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

MODE, ACCESS = "travel.tour_mode", "travel.accessibility"
CSV = "packages/travel/models/tour_mode.csv"
SPEC_FILE = "packages/travel/models/tour_mode.yaml"
CHANGED = "coefficients/tour_mode.csv"  # the changed rows of a starter's CSV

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


def test_a_term_that_is_switched_off_or_on_is_said_to_be_and_goes_back_as_it_was():
    base = SPEC.replace("- p.b * y", "- >-  # per y\n    p.b\n    * y")
    off = edit_lines(base, "switch_off", [{"index": 1}])
    (c,) = changes_between(base, off, ".yaml")
    assert (c.name, c.was, c.now, c.nothing) == ("term 2", "p.b * y", None, "switched off")
    assert without(base, off, ".yaml", [c.id]) == base
    (c,) = changes_between(off, base, ".yaml")  # and one that the starter has switched off
    assert (c.name, c.was, c.now, c.nothing) == ("term 2", None, "p.b * y", "switched off")
    assert without(off, base, ".yaml", [c.id]) == off

    more = edit_terms(edit_lines(off, "switch_off", [{"index": 0}]), "add_term", 0, "p.d * w", None)
    a, b, d = changes_between(base, more, ".yaml")
    assert [(c.was, c.now, c.nothing) for c in (a, b, d)] == [
        ("p.a * x", None, "switched off"), ("p.b * y", None, "switched off"), (None, "p.d * w", ""),
    ]  # fmt: skip
    assert without(base, more, ".yaml", [a.id, b.id, d.id]) == base
    changed = edit_terms(base, "set_term", 1, "p.b * z", None)
    (c,) = changes_between(base, edit_lines(changed, "switch_off", [{"index": 1}]), ".yaml")
    assert (c.was, c.now, c.nothing) == ("p.b * y", None, "switched off")  # its text was changed first
    (c,) = changes_between(base, edit_terms(base, "delete_term", 1, None, None), ".yaml")
    assert (c.was, c.now, c.nothing) == ("p.b * y", None, "")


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
    ws.edit(MODE, None, "add_term", {"text": "p.b_new * od.dist", "rows": [{"name": "b_new", "value": "1"}]})
    assert len(list((ws.root / "packages").rglob("*.*"))) == 2
    got = ws.edit(MODE, None, "delete_term", {"index": 6})
    assert not got["step"]["model"]["owned"] and got["step"]["model"]["coefficients_owned"]
    ws.edit(MODE, None, "delete_row", {"expect": "b_new"})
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


def test_a_tab_before_a_comment_which_a_run_reads_is_no_trouble_to_the_app(ws):
    """Check and a run read YAML with libyaml, which takes a tab after a value; so does everything the app does."""
    ws.edit(MODE, None, "set_term", {"index": 3, "text": "p.b_pass * transit_pass * 2"})
    spec, project = ws.root / SPEC_FILE, ws.root / "project.yaml"
    spec.write_text(spec.read_text().replace("  walk: od.dist <= 3\n", "  walk: od.dist <= 3\t# km\n"))
    project.write_text("name: child\t\nextends: ../city\t# the starter\n")
    again = Workspace(ws.root)
    assert again.project()["problems"] == [] and "\t# km" in spec.read_text()

    assert listed(again) == {MODE: ["term 4"]}
    set_number(again, "b_cost", "-9")
    again.edit(ACCESS, None, "set_setting", {"key": "purposes", "value": "[work]"})
    again.edit(ACCESS, None, "take_out_step", {})
    assert listed(again) == {MODE: ["term 4", "b_cost"], ACCESS: ["in the run"]}
    again.undo({"all": True})
    assert listed(again) == {} and project.read_text() == "name: child\t\nextends: ../city\t# the starter\n"


def test_an_edit_answers_before_check_checks_the_project_again_and_the_next_question_has_its_answer(ws):
    got = ws.edit(MODE, None, "add_term", {"text": "p.b_new * od.dist"})
    assert len(got["step"]["model"]["terms"]) == 7 and not got["step"]["checked"]
    step = ws.step(MODE)
    assert step["checked"] and any("b_new" in p for p in step["problems"])


def test_an_undo_that_names_nothing_is_refused(ws):
    with pytest.raises(EditError, match="which changes"):
        ws.undo({})


def files_in(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.suffix in (".yaml", ".csv", ".tmp")
    }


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


@pytest.mark.parametrize("own", [False, True], ids=["extends", "own files"])
@pytest.mark.parametrize("seed", range(3))
def test_after_any_edits_revert_all_gives_the_files_back_byte_for_byte(tmp_path, ws, seed, own):
    if own:
        ws = Workspace(copy_city(tmp_path / "own"))
    else:
        child = ws.root / "project.yaml"
        child.write_text(
            child.read_text() + "steps:  # ours\n  make_tours:\n    # a memo\n    with: {z: 1}   # tuned\n"
        )
    was, r = files_in(ws.root), random.Random(seed)
    for _ in range(5):
        random_edit(ws, r)
    edited = files_in(ws.root)
    assert edited != was and ws.changes()["total"]
    ws.undo({"all": True, "made_here": True})
    assert files_in(ws.root) == was
    ws.undo({"bring_back": True})
    assert files_in(ws.root) == edited


def test_a_number_changed_before_the_app_started_and_again_since_can_go_back_to_what_it_was_then(ws):
    set_number(ws, "b_cost", "-0.5")
    (ws.root / CHANGED).write_text((ws.root / CHANGED).read_text() + "# calibrated\n")
    was = (ws.root / CHANGED).read_text()
    again = Workspace(ws.root)
    set_number(again, "b_cost", "-0.6")
    (item,) = again.changes()["groups"][0]["items"]
    assert (item["was"], item["held"], item["now"]) == ("-0.35", "-0.5", "-0.6") and item["here"] and item["older"]
    again.undo({"items": [item["id"]], "made_here": True})
    assert (ws.root / CHANGED).read_text() == was
    again.undo({"bring_back": True})
    set_number(again, "b_pass", "3")
    again.undo({"items": [item["id"]], "made_here": True})  # with another change of the file that stays
    assert (ws.root / CHANGED).read_text() == was + "b_pass,,3\n"
    again.undo({"all": True})
    assert again.changes()["total"] == 0 and not (ws.root / CHANGED).exists()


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
    (group,) = ws.changes()["groups"]
    assert (group["name"], group["files"]) == ("Run order", ["packages/travel/package.yaml"])
    (item,) = group["items"]
    assert (item["name"], item["was"], item["now"]) == ("accessibility", "runs", "taken out")
    ws.undo({"step": group["step"]})
    assert labels_of(ws) == ["make_tours", "tour_mode", "accessibility"]
    ws.edit(ACCESS, None, "move_step", {"to": 0})
    (item,) = ws.changes()["groups"][0]["items"]
    assert item["name"] == "order of the steps" and item["now"] == "accessibility, make_tours, tour_mode"


def terms_of(ws: Workspace) -> list[str]:
    return [t["text"] for t in ws.step(MODE)["model"]["terms"]]


def items_of(ws: Workspace) -> list[dict]:
    return [c for g in ws.changes()["groups"] for c in g["items"]]


def test_a_term_taken_out_before_the_app_started_and_put_back_is_no_change_and_is_there_once(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "delete_term", {"index": 5})
    ws.edit(MODE, None, "delete_term", {"index": 1})
    again = Workspace(ws.root)
    (item,) = [c for c in items_of(again) if c["was"] == starter[1]]
    again.undo({"items": [item["id"]]})
    assert terms_of(again) == starter[:5]
    assert [(c["was"], c["now"]) for c in items_of(again)] == [(starter[5], None)]

    spec = again.root / SPEC_FILE  # and one put back by hand
    spec.write_text(spec.read_text().replace("  - p.b_bike_dist", "  - p.b_bike") + "")
    spec.write_text(spec.read_text().replace("\navailability:", f"  - {starter[5]}\n\navailability:"))
    assert terms_of(again) == starter and items_of(again) == []


def test_a_term_that_is_put_back_while_another_reads_like_a_changed_one_leaves_the_list(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "set_term", {"index": 1, "text": starter[5]})
    again = Workspace(ws.root)
    again.edit(MODE, None, "add_term", {"index": 1, "text": starter[5]})
    (item,) = [c for c in items_of(again) if c["was"] == starter[1]]
    again.undo({"items": [item["id"]]})
    assert [(c["was"], c["now"]) for c in items_of(again)] == [(None, starter[5])]


def test_a_term_that_nobody_changed_is_in_no_list_when_ones_beside_it_read_like_others(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "add_term", {"index": 3, "text": starter[5]})  # before the fifth, which stays
    ws.edit(MODE, None, "set_term", {"index": 6, "text": starter[2]})
    said_of = {v for c in items_of(ws) for v in (c["was"], c["now"])}
    assert starter[4] not in said_of and all(c["here"] for c in items_of(ws))


def test_a_term_that_is_deleted_and_typed_again_elsewhere_is_no_change(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "delete_term", {"index": 1})
    ws.edit(MODE, None, "add_term", {"text": "p.b_pass * x"})
    ws.edit(MODE, None, "add_term", {"text": starter[1]})
    assert terms_of(ws) == [starter[0], *starter[2:], "p.b_pass * x", starter[1]]
    (item,) = items_of(ws)
    assert (item["was"], item["now"]) == (None, "p.b_pass * x")
    ws.undo({"items": [item["id"]]})
    assert terms_of(ws) == [starter[0], *starter[2:], starter[1]] and items_of(ws) == []  # where it was typed


def test_a_term_that_is_moved_is_no_change_and_stays_where_it_is_when_another_change_goes_back(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "move_terms", {"terms": [{"index": 5}], "beside": 0})
    moved_ = [starter[5], *starter[:5]]
    assert terms_of(ws) == moved_ and items_of(ws) == [] and terms_of(Workspace(ws.root)) == moved_
    ws.edit(MODE, None, "set_term", {"index": 4, "text": "p.b_pass * transit_pass * 2"})
    ws.edit(MODE, None, "switch_off", {"terms": [{"index": 1}]})
    changed, off = sorted(items_of(ws), key=lambda c: c["nothing"])
    assert (off["was"], off["now"], off["nothing"]) == (starter[0], None, "switched off")
    ws.undo({"items": [changed["id"]]})
    ws.undo({"items": [off["id"]]})
    assert terms_of(ws) == moved_ and items_of(ws) == []
    ws.edit(MODE, None, "move_terms", {"terms": [{"index": 0}], "beside": 5, "after": True})
    assert terms_of(ws) == starter and not (ws.root / SPEC_FILE).exists()  # it says what the starter's does


def test_a_change_beside_a_term_that_moved_is_said_and_taken_back_alone(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "delete_term", {"index": 1})
    ws.edit(MODE, None, "set_term", {"index": 4, "text": starter[1]})  # the last, which is gone now
    (item,) = items_of(ws)
    assert (item["was"], item["now"], item["here"], item["older"]) == (starter[5], None, True, False)
    ws.undo({"items": [item["id"]]})
    assert sorted(terms_of(ws)) == sorted(starter) and items_of(ws) == []


def test_a_term_moved_before_the_app_started_and_taken_out_since_is_the_apps_change(ws):
    starter = terms_of(ws)
    ws.edit(MODE, None, "add_term", {"text": "p.b_pass * x"})
    ws.edit(MODE, None, "delete_term", {"index": 0})
    ws.edit(MODE, None, "add_term", {"text": starter[0]})
    again = Workspace(ws.root)
    again.edit(MODE, None, "set_term", {"index": 6, "text": "p.b_pass * y"})
    said_of = {(c["was"], c["now"]): (c["here"], c["older"]) for c in items_of(again)}
    assert said_of == {
        (starter[0], None): (True, False), (None, "p.b_pass * y"): (True, False), (None, "p.b_pass * x"): (False, True),
    }  # fmt: skip


def test_whatever_the_order_of_the_terms_the_changes_are_what_the_texts_hold_otherwise():
    r = random.Random(0)
    for _ in range(120):
        base, now = ([r.choice("abcdef") for _ in range(r.randrange(1, 7))] for _ in range(2))
        a, b, changes = Counter(base), Counter(now), changes_between(terms(*base), terms(*now), ".yaml")
        assert Counter(c.was for c in changes if c.was) == Counter({f"p.{n} * x": k for n, k in (a - b).items()})
        assert Counter(c.now for c in changes if c.now) == Counter({f"p.{n} * x": k for n, k in (b - a).items()})
        back = without(terms(*base), terms(*now), ".yaml", [c.id for c in changes])
        assert Counter(back.splitlines()) == Counter(terms(*base).splitlines())


def value_of(ws: Workspace, name: str) -> str:
    return next(r["values"]["value"] for r in ws.step(MODE)["model"]["rows"] if r["name"] == name)


def test_an_undo_does_not_bring_back_an_old_number_that_had_been_put_back(ws):
    set_number(ws, "b_pass", "3")
    a = Workspace(ws.root)
    set_number(a, "b_cost", "-1")
    a.undo({"all": True})
    set_number(a, "b_cost", "-0.4")
    (item,) = items_of(a)
    a.undo({"items": [item["id"]]})
    assert (value_of(a, "b_pass"), value_of(a, "b_cost")) == ("0.8", "-0.35") and items_of(a) == []


def test_one_that_was_put_back_stays_so_when_the_rest_goes_back_to_what_it_was_when_the_app_started(ws):
    set_number(ws, "b_pass", "3")
    set_number(ws, "wtp_wait", "0.5")
    b = Workspace(ws.root)
    set_number(b, "b_pass", "0.8")
    set_number(b, "b_cost", "-1")
    (cost,) = [c for c in items_of(b) if c["here"]]
    one = {"items": [cost["id"]]}
    for what in (one, {**one, "made_here": True}, {"all": True, "made_here": True}):
        b.undo(what)
        assert (value_of(b, "b_pass"), value_of(b, "b_cost"), value_of(b, "wtp_wait")) == ("0.8", "-0.35", "0.5")
        b.undo({"bring_back": True})


def test_a_step_put_back_in_the_run_stays_when_another_change_is_undone(ws):
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n  accessibility: null\n")
    c = Workspace(ws.root)
    c.edit(ACCESS, None, "put_back_step", {})
    c.edit("travel.make_tours", None, "set_setting", {"key": "a", "value": "1"})
    (item,) = items_of(c)
    assert not item["older"]
    c.undo({"items": [item["id"]]})
    assert ACCESS in [s["id"] for s in c.steps()["steps"]] and items_of(c) == []
    c.edit(ACCESS, None, "set_setting", {"key": "a", "value": "1"})  # it was out of the run then, with no settings
    assert [(i["here"], i["older"]) for i in items_of(c)] == [(True, False)]


def test_what_a_thing_was_when_the_app_started_is_said_of_that_thing(ws):
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n  accessibility:\n    with: {a: 5, b: {c: 1}}\n")
    ws.edit(MODE, None, "delete_row", {"expect": "b_pass"})
    was = project.read_text()
    again = Workspace(ws.root)
    again.edit(MODE, None, "add_rows", {"rows": [{"name": "b_pass", "value": "2"}]})
    again.edit(ACCESS, None, "set_setting", {"key": "b", "value": "7"})
    held = {c["name"]: (c["older"], c["held"], c["held_changed"]) for c in items_of(again) if c["here"]}
    assert held == {"b_pass": (True, "not there", False), "b": (True, "{c: 1}", False)}
    again.edit(ACCESS, None, "take_out_step", {})
    (out,) = [c for c in items_of(again) if c["name"] == "in the run"]
    assert (out["older"], out["held"], out["held_changed"]) == (True, None, True)
    again.undo({"items": [out["id"]], "made_here": True})
    assert project.read_text() == was


def test_a_setting_that_becomes_a_mapping_is_one_change_and_goes_back_to_the_value_it_was(ws):
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n  accessibility:\n    with: {a: 5}\n")
    again = Workspace(ws.root)
    again.edit(ACCESS, None, "set_setting", {"key": "a", "value": "{c: 1, d: 2}"})
    again.edit(ACCESS, None, "set_setting", {"key": "b", "value": "1"})
    (a, _) = items_of(again)
    assert (a["name"], a["was"], a["held"], a["now"]) == ("a", None, "5", "{c: 1, d: 2}")
    again.undo({"items": [a["id"]], "made_here": True})
    assert load_yaml(project.read_text())["steps"] == {"accessibility": {"with": {"a": 5, "b": 1}}}


@pytest.mark.parametrize("before, op", [("{with: {a: 5}}", "restore_setting"), ("null", "put_back_step")])
def test_an_entry_of_steps_that_the_app_takes_out_of_an_owned_project_is_a_change_that_goes_back(tmp_path, before, op):
    project = copy_city(tmp_path / "own") / "project.yaml"
    was = project.read_text() + f"steps:  # ours\n  accessibility: {before}\n"
    project.write_text(was)
    ws = Workspace(project.parent)
    ws.edit(ACCESS, None, op, {"key": "a"})
    (item,) = items_of(ws)
    said_of = ("5", None) if before != "null" else ("taken out", "runs")
    assert (item["was"], item["now"], item["here"]) == (*said_of, True)
    ws.edit("travel.make_tours", None, "set_setting", {"key": "b", "value": "1"})
    ws.undo({"items": [item["id"]]})
    assert load_yaml(project.read_text())["steps"]["accessibility"] == load_yaml(before)
    ws.undo({"all": True})
    assert project.read_text() == was and items_of(ws) == []


def test_a_revert_brought_back_knows_a_hand_edit_from_the_apps_as_before_it(tmp_path):
    ws = Workspace(copy_city(tmp_path / "city"))
    spec = ws.root / SPEC_FILE
    ws.edit(MODE, None, "delete_term", {"index": 2})
    spec.write_text(spec.read_text().replace("  - p.b_pass", "  - p.h10 * od.dist\n  - p.b_pass"))
    (before,) = items_of(ws)
    assert (before["here"], before["older"]) == (False, True)
    ws.undo({"items": [before["id"]]})
    ws.undo({"bring_back": True})
    assert items_of(ws) == [before] and "p.h10" in spec.read_text()


def test_a_revert_that_is_refused_leaves_the_one_before_it_to_be_brought_back(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    project.write_text(project.read_text() + "steps:\n  accessibility: null\n")
    ws = Workspace(project.parent)
    ws.edit(ACCESS, None, "put_back_step", {})
    ws.edit(ACCESS, None, "take_out_step", {})
    before = set_number(ws, "b_cost", "-9")["changes"]["groups"]
    of = {c["name"]: c["id"] for g in before for c in g["items"]}
    ws.undo({"items": [of["b_cost"]]})
    with pytest.raises(EditError, match="nothing was taken back"):
        ws.undo({"items": [of["in the run"]]})  # its package.yaml has it no more
    ws.undo({"bring_back": True})
    assert value_of(ws, "b_cost") == "-9" and ws.changes()["groups"] == before


ADDED = """\
steps:
  # for the planners
  travel.write_tables: {use: activitysim.write_tables, after: accessibility, with: {tables: tables.yaml, format: csv}}
  travel.count:
    python: steps.count
    after: accessibility
    reads: [tours]   # a memo
    writes: [tours.n]
  make_tours: {with: {z: 0}}
"""


@pytest.fixture(params=["extends", "owned"])
def adding(request, tmp_path) -> Workspace:
    """A project whose steps: adds two steps to the run and changes one."""
    root = copy_city(tmp_path / "city")
    if request.param == "extends":
        root = tmp_path / "child"
        root.mkdir()
        (root / "project.yaml").write_text("name: child\nextends: ../city\n")
    (root / "packages/travel").mkdir(parents=True, exist_ok=True)
    (root / "packages/travel/tables.yaml").write_text("tours: all\n")
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + ADDED)
    return Workspace(root)


def made_here(ws: Workspace) -> dict[str, dict]:
    return {c["steps"][0].partition(".")[2]: c for c in items_of(ws) if c["here"]}


def test_what_the_app_changes_on_a_step_that_the_project_adds_is_a_change_of_its_own(adding):
    ws, project = adding, adding.root / "project.yaml"
    was, tables = project.read_text(), "travel.write_tables"
    assert "write_tables" not in ws.changes()["counts"] and not made_here(ws)  # that it is there is no change
    ws.edit(tables, None, "set_setting", {"key": "format", "value": "parquet"})
    ws.edit("travel.make_tours", None, "set_setting", {"key": "z", "value": "1"})
    changed = made_here(ws)
    said_of = {name: (c["name"], c["was"], c["now"], c["older"]) for name, c in changed.items()}
    assert said_of["write_tables"] == ("format", "csv", "parquet", False)
    ws.undo({"items": [changed["make_tours"]["id"]], "made_here": True})
    assert list(made_here(ws)) == ["write_tables"] and "format: parquet" in project.read_text()
    ws.undo({"items": [made_here(ws)["write_tables"]["id"]]})
    assert project.read_text() == was and not made_here(ws)
    ws.edit(tables, None, "unset_setting", {"key": "format"})
    assert (made_here(ws)["write_tables"]["was"], made_here(ws)["write_tables"]["now"]) == ("csv", None)
    ws.undo({"all": True, "made_here": True})
    assert project.read_text() == was


def test_a_step_that_the_project_adds_goes_back_in_the_run_where_it_was(adding):
    ws, project = adding, adding.root / "project.yaml"
    was, run = project.read_text(), [s["id"] for s in ws.steps()["steps"]]
    ws.edit("travel.write_tables", None, "take_out_step", {})
    ws.edit("travel.count", None, "move_step", {"to": 0})
    ws.edit("travel.make_tours", None, "set_setting", {"key": "z", "value": "1"})
    changed = made_here(ws)
    out = changed["write_tables"]
    assert (out["name"], out["was"], out["now"], out["older"]) == ("in the run", "runs", "taken out", False)
    assert (changed["count"]["was"], changed["count"]["now"]) == ("after accessibility", "first in travel")
    ws.undo({"items": [changed["make_tours"]["id"]], "made_here": True})
    assert set(made_here(ws)) == {"write_tables", "count"}
    ws.undo({"bring_back": True})
    ws.undo({"items": [changed["count"]["id"]]})
    ws.undo({"items": [out["id"]]})  # both go after accessibility, in the order steps: has them
    assert [s["id"] for s in ws.steps()["steps"]] == run and list(made_here(ws)) == ["make_tours"]
    assert project.read_text().startswith(was[: was.index("  make_tours")])
    ws.undo({"items": [made_here(ws)["make_tours"]["id"]], "made_here": True})
    assert project.read_text() == was


TUNED, PLACED = "{with: {q: 5}}   # tuned", "\n    # a memo\n    with: {q: 5}\n    after: make_tours"


@pytest.mark.parametrize("entry, own", [(TUNED, False), (TUNED, True), (PLACED, True)])
def test_a_step_that_is_taken_out_and_put_back_has_the_settings_and_the_place_it_had(tmp_path, ws, entry, own):
    if own:
        ws = Workspace(copy_city(tmp_path / "own"))
    project = ws.root / "project.yaml"
    was = project.read_text() + f"steps:  # ours\n  accessibility: {entry}\n  make_tours:\n    with: {{z: 0}}\n"
    project.write_text(was)
    run = [s["id"] for s in ws.steps()["steps"]]
    if own and "after" not in entry:  # its package.yaml is edited in place, and has no step for the entry then
        with pytest.raises(EditError, match="has no step 'accessibility'"):
            ws.edit(ACCESS, None, "take_out_step", {})
        return
    ws.edit(ACCESS, None, "take_out_step", {})
    ws.edit(ACCESS, None, "put_back_step", {})
    assert project.read_text() == was and not made_here(ws)

    ws.edit(ACCESS, None, "set_setting", {"key": "q", "value": "6"})  # one made since the app started comes back too
    now = project.read_text()
    ws.edit(ACCESS, None, "take_out_step", {})
    ws.edit("travel.make_tours", None, "set_setting", {"key": "z", "value": "1"})  # on the line under it
    ws.edit(ACCESS, None, "put_back_step", {})
    assert project.read_text() == now.replace("z: 0", "z: 1")
    assert [s["id"] for s in ws.steps()["steps"]] == run

    ws.edit(ACCESS, None, "take_out_step", {})
    again = Workspace(ws.root)  # which knows nothing of the settings any more
    again.edit(ACCESS, None, "put_back_step", {})
    assert "accessibility" not in load_yaml(project.read_text())["steps"]


def test_a_step_that_the_project_adds_by_its_place_alone_is_a_change_once_it_is_taken_out(tmp_path):
    """Its package has a file for the step and does not list it."""
    travel = copy_city(tmp_path / "city") / "packages/travel"
    (travel / "package.yaml").write_text(
        (travel / "package.yaml").read_text().replace("  - model: models/tour_mode.yaml\n", "")
    )
    (travel / "models/write_tables.yaml").write_text(
        "use: activitysim.write_tables\nwith: {format: csv}\ntours: {file: tours, columns: [tour_id]}\n"
    )
    project = tmp_path / "child" / "project.yaml"
    project.parent.mkdir()
    was = (
        "extends: ../city\nsteps:\n  tour_mode: {after: make_tours}   # why\n"
        "  travel.write_tables:\n    # last\n    after: accessibility\n    with: {chunk_mb: 32}\n"
    )
    project.write_text(was)
    ws = Workspace(project.parent)
    run = [s["id"] for s in ws.steps()["steps"]]
    assert run[1] == MODE and "travel.write_tables" in run and items_of(ws) == []  # that they are there is no change
    ws.edit("travel.write_tables", None, "set_setting", {"key": "format", "value": "parquet"})
    ws.edit(MODE, None, "take_out_step", {})
    out, setting = made_here(ws)["tour_mode"], made_here(ws)["write_tables"]
    assert (out["name"], out["was"], out["now"], out["older"]) == ("in the run", "runs", "taken out", False)
    assert (setting["was"], setting["now"], setting["older"]) == ("csv", "parquet", False)
    ws.undo({"items": [out["id"]]})
    assert [s["id"] for s in ws.steps()["steps"]] == run and list(made_here(ws)) == ["write_tables"]
    for step in (MODE, "travel.write_tables"):
        ws.edit(step, None, "take_out_step", {})
    ws.undo({"all": True})
    assert project.read_text() == was and items_of(ws) == []


@pytest.mark.parametrize(
    "own, what", [(True, {"all": True}), (False, {"step": MODE}), (False, {"all": True, "made_here": True})]
)
def test_a_revert_of_everything_puts_back_what_is_in_no_list_too(tmp_path, ws, own, what):
    named = "  - p.b_pass * transit_pass   # Has a transit pass\n"
    starter = tmp_path / "city" / SPEC_FILE
    starter.write_text(starter.read_text().replace("  - p.b_pass * transit_pass\n", named))
    assert named in starter.read_text()
    if own:
        ws = Workspace(copy_city(tmp_path / "own"))
        (ws.root / SPEC_FILE).write_text(starter.read_text())
    before = files_in(ws.root)
    k = terms_of(ws).index("p.b_pass * transit_pass")
    ws.edit(MODE, None, "delete_term", {"index": k})
    ws.edit(MODE, None, "add_term", {"text": "p.b_pass * transit_pass"})
    assert items_of(ws) == [] and named not in (ws.root / SPEC_FILE).read_text()
    set_number(ws, "b_cost", "-9")
    edited = files_in(ws.root)
    ws.undo(what)
    assert files_in(ws.root) == before  # the comment is there, and a copy that says nothing of its own is not
    ws.undo({"bring_back": True})
    assert files_in(ws.root) == edited


@pytest.mark.parametrize(
    "own, what", [(False, {"all": True}), (False, {"step": MODE}), (True, {"all": True, "made_here": True})]
)
def test_a_revert_puts_back_the_numbers_of_a_step_that_was_taken_out_too(tmp_path, ws, own, what):
    if own:
        ws = Workspace(copy_city(tmp_path / "own"))
    before = files_in(ws.root)
    set_number(ws, "b_cost", "-9")
    ws.edit(MODE, None, "take_out_step", {})
    assert [c["kind"] for c in items_of(ws)] == ["place"]  # the list is of the steps in the run
    edited = files_in(ws.root)
    ws.undo(what)
    assert items_of(ws) == [] and files_in(ws.root) == before
    ws.undo({"bring_back": True})
    assert files_in(ws.root) == edited


def test_a_revert_leaves_what_a_step_that_was_taken_out_said_before_the_app_started(ws):
    set_number(ws, "b_pass", "3")
    again = Workspace(ws.root)
    set_number(again, "b_cost", "-9")
    again.edit(MODE, None, "take_out_step", {})
    again.undo({"all": True})
    assert listed(again) == {MODE: ["b_pass"]}


def test_the_only_setting_of_an_entry_goes_back_while_another_step_keeps_its_change(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    was = project.read_text() + "steps:\n  accessibility: {with: {n: 1}}\n  make_tours: {with: {n: 1}}\n"
    project.write_text(was)
    ws = Workspace(project.parent)
    ws.edit(ACCESS, None, "restore_setting", {"key": "n"})
    ws.edit("travel.make_tours", None, "set_setting", {"key": "n", "value": "5"})
    ws.undo({"items": [made_here(ws)["accessibility"]["id"]]})
    assert load_yaml(project.read_text())["steps"] == {
        "accessibility": {"with": {"n": 1}},
        "make_tours": {"with": {"n": 5}},
    }


def test_a_setting_that_steps_takes_out_is_taken_out_again_by_an_undo(tmp_path):
    root = copy_city(tmp_path / "city")
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "steps:\n  make_tours: {with: {n: 1}}\n")
    project = tmp_path / "child" / "project.yaml"
    project.parent.mkdir()
    project.write_text("extends: ../city\nsteps:\n  make_tours: {with: {n: null, b: 2}}\n")
    ws = Workspace(project.parent)
    ws.edit("travel.make_tours", None, "set_setting", {"key": "n", "value": "5"})
    ws.edit(ACCESS, None, "set_setting", {"key": "a", "value": "1"})
    ws.undo({"items": [made_here(ws)["make_tours"]["id"]], "made_here": True})
    assert load_yaml(project.read_text())["steps"]["make_tours"] == {"with": {"n": None, "b": 2}}


def test_an_undo_answers_with_the_step_the_page_shows_as_it_now_reads(ws):
    (item,) = set_number(ws, "b_cost", "-9")["changes"]["groups"][0]["items"]
    got = ws.undo({"items": [item["id"]], "open": {"step": MODE, "file": None}})
    rows = got["step"]["model"]["rows"]
    assert [r["values"]["value"] for r in rows if r["name"] == "b_cost"] == ["-0.35"]
    assert not got["step"]["checked"]  # before check has looked


BOTH_AFTER = """\
steps:
  accessibility: {after: make_tours}   # late
  # the mode
  tour_mode: {after: make_tours}
"""


@pytest.mark.parametrize("own", [False, True])
def test_a_move_that_only_changes_the_order_of_steps_is_a_change_and_no_other_steps_revert_takes_it(tmp_path, ws, own):
    if own:
        ws = Workspace(copy_city(tmp_path / "own"))
    project = ws.root / "project.yaml"
    was = project.read_text() + BOTH_AFTER
    project.write_text(was)
    run = [s["label"] for s in ws.steps()["steps"]][:3]
    assert run == ["make_tours", "tour_mode", "accessibility"]
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    now, moved = project.read_text(), ["make_tours", "accessibility", "tour_mode"]
    assert load_yaml(now) == load_yaml(was) and [s["label"] for s in ws.steps()["steps"]][:3] == moved

    set_number(ws, "b_cost", "-9")
    ws.undo({"step": MODE, "made_here": True})  # the place of tour_mode is older than the app
    assert project.read_text() == now and value_of(ws, "b_cost") == "-0.35"

    (item,) = [c for c in items_of(ws) if c["here"]]
    assert (item["steps"], item["name"]) == ([ACCESS], "place in the run")
    assert item["now"] == "after make_tours, before tour_mode"
    assert item["held" if not own else "was"] == "after make_tours"
    for what in ({"items": [item["id"]]}, {"step": ACCESS}, {"all": True}):
        ws.undo({**what, "made_here": True})
        assert project.read_text() == was and not made_here(ws)
        ws.undo({"bring_back": True})

    # the move is undone alone, on a line changed since (an owned step's setting goes to its package.yaml)
    ws.edit(ACCESS, None, "set_setting", {"key": "q", "value": "5"})
    (item,) = [c for c in items_of(ws) if c["here"] and c["kind"] == "place"]
    ws.undo({"items": [item["id"]], "made_here": True})
    assert [s["label"] for s in ws.steps()["steps"]][:3] == run
    assert list(load_yaml(project.read_text())["steps"]) == ["accessibility", "tour_mode"]
    assert [c["name"] for c in items_of(ws) if c["here"]] == ["accessibility" if own else "q"]


def test_two_moves_among_three_steps_at_one_place_are_of_the_steps_that_moved(ws):
    project, third = ws.root / "project.yaml", "travel.write_tables"
    was = (
        project.read_text()
        + BOTH_AFTER
        + "  travel.write_tables: {use: activitysim.write_tables, after: make_tours, with: {tables: tables.yaml}}\n"
    )
    project.write_text(was)
    (ws.root / "packages/travel").mkdir(parents=True, exist_ok=True)
    (ws.root / "packages/travel/tables.yaml").write_text("tours: all\n")
    order = lambda: [s["label"] for s in ws.steps()["steps"]]
    assert order() == ["make_tours", "write_tables", "tour_mode", "accessibility"]
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    ws.edit(MODE, None, "move_step", {"to": 1})
    now = project.read_text()
    assert order() == ["make_tours", "tour_mode", "accessibility", "write_tables"]
    mine = [c for c in items_of(ws) if c["here"]]
    assert {(*c["steps"], c["name"]) for c in mine} == {(ACCESS, "place in the run"), (MODE, "place in the run")}
    with pytest.raises(EditError):
        ws.undo({"step": third, "made_here": True})  # it has not moved
    assert project.read_text() == now
    for sid, left in ((ACCESS, ["tour_mode", "write_tables", "accessibility"]),
                      (MODE, ["accessibility", "write_tables", "tour_mode"])):  # fmt: skip
        ws.undo({"step": sid, "made_here": True})
        assert order() == ["make_tours", *left]
        ws.undo({"bring_back": True})
    ws.undo({"all": True, "made_here": True})
    assert project.read_text() == was


def line_of(name: str) -> str:
    return f"  travel.{name}: {{python: steps.{name}, after: make_tours, reads: [tours], writes: [tours.{name}]}}  # {name}\n"


def order_of(ws: Workspace) -> list[str]:
    """The entries of steps:, by their last letter."""
    return [name[-1] for name in load_yaml((ws.root / "project.yaml").read_text())["steps"]]


def test_a_move_by_hand_beside_one_of_the_apps_is_of_the_step_that_the_person_moved(tmp_path):
    ws = Workspace(copy_city(tmp_path / "own"))
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n" + "".join(line_of(f"n_{c}") for c in "abcd"))
    ws.edit("travel.n_b", None, "move_step", {"to": 1})
    moved = project.read_text()
    assert order_of(ws) == list("acdb")

    def to_the_top(name: str) -> dict[str, tuple[bool, bool]]:
        project.write_text(moved.replace(line_of(name), "").replace("steps:\n", "steps:\n" + line_of(name)))
        return {c["steps"][0][-1]: (c["here"], c["older"]) for c in items_of(ws)}

    assert to_the_top("n_d") == {"b": (True, False), "d": (False, True)} and order_of(ws) == list("dacb")
    for sid in ("travel.n_a", "travel.n_c"):  # which nobody moved
        with pytest.raises(EditError, match="not there any more"):
            ws.undo({"step": sid})
    for what in ({"step": "travel.n_b"}, {"all": True}):
        ws.undo({**what, "made_here": True})
        assert order_of(ws) == list("dabc") and [c["steps"] for c in items_of(ws)] == [["travel.n_d"]]
        ws.undo({"bring_back": True})
    ws.undo({"step": "travel.n_d"})
    assert order_of(ws) == list("acdb") and [(c["steps"], c["here"]) for c in items_of(ws)] == [(["travel.n_b"], True)]


def test_a_move_by_hand_of_the_step_that_the_app_moved_is_a_persons(ws):
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "steps:\n" + "".join(line_of(f"n_{c}") for c in "abcd"))
    ws.edit("travel.n_b", None, "move_step", {"to": 1})
    text = project.read_text()
    project.write_text(text.replace(line_of("n_b"), "").replace("steps:\n", "steps:\n" + line_of("n_b")))
    (item,) = items_of(ws)
    assert (item["steps"], item["here"], item["older"]) == (["travel.n_b"], False, True)
    ws.undo({"items": [item["id"]]})
    assert order_of(ws) == list("abcd") and items_of(ws) == []


def test_who_moved_what_is_told_by_what_the_app_alone_would_have_left():
    def since(mine: str, now: str) -> tuple[str, str]:
        late, apps = moved_since(list("abcd"), list(mine), list(now))
        return "".join(sorted(late)), "".join(sorted(apps))

    assert since("acbd", "acbd") == ("bd", "bd")  # nothing by hand: b and then d
    assert since("acdb", "dacb") == ("bd", "b") and since("acdb", "bacd") == ("b", "")
    assert since("acdb", "dabc") == ("d", "")  # b is back where it was
    assert since("acdb", "adbc") == ("bc", "b")  # and never d alone
    assert since("acdb", "acd") == ("", "") and since("abcd", "dabc") == ("d", "")


def with_four(tmp_path: Path, ws: Workspace, own: bool) -> tuple[Workspace, Path, str]:
    """A project whose steps: has a, b, c and d, all after make_tours: (it, its project.yaml, the text above them)."""
    ws = Workspace(copy_city(tmp_path / "own")) if own else ws
    project = ws.root / "project.yaml"
    top = project.read_text() + "steps:\n"
    project.write_text(top + "".join(line_of(f"n_{c}") for c in "abcd"))
    return ws, project, top


@pytest.mark.parametrize("by_hand, own", [("n_a", False), ("n_b", True), ("n_c", False), ("n_d", True)])
def test_two_moves_in_the_app_are_the_apps_whatever_was_typed_between_them(tmp_path, ws, own, by_hand):
    ws, project, top = with_four(tmp_path, ws, own)
    ws.edit("travel.n_b", None, "move_step", {"to": 1})

    def typed(text: str) -> str:
        return text.replace(f"# {by_hand}\n", "# as in 2023\n")

    project.write_text(typed(project.read_text()))
    ws.edit("travel.n_c", None, "move_step", {"to": 1})
    text = project.read_text()
    assert order_of(ws) == list("adbc")
    assert {c["steps"][0][-1]: (c["here"], c["older"]) for c in items_of(ws)} == dict.fromkeys("bc", (True, False))
    for sid, order in (("travel.n_c", "acdb"), ("travel.n_b", "abdc")):
        ws.undo({"step": sid, "made_here": True})
        assert order_of(ws) == list(order)
        ws.undo({"bring_back": True})
        assert project.read_text() == text
    ws.undo({"all": True, "made_here": True})
    assert project.read_text() == typed(top + "".join(line_of(f"n_{c}") for c in "abcd")) and items_of(ws) == []


def test_a_move_by_hand_past_the_apps_leaves_out_the_steps_nobody_moved(tmp_path, ws):
    ws, project, _ = with_four(tmp_path, ws, own=False)
    ws.edit("travel.n_b", None, "move_step", {"to": 1})
    project.write_text(project.read_text().replace(line_of("n_c"), "") + line_of("n_c"))
    assert order_of(ws) == list("adbc")
    said = {c["steps"][0][-1]: (c["here"], c["older"]) for c in items_of(ws)}
    assert said == {"b": (True, False), "c": (False, True)}  # and not d
    for what, order in (({"step": "travel.n_c"}, "acdb"), ({"all": True, "made_here": True}, "abdc")):
        ws.undo(what)
        assert order_of(ws) == list(order)
        ws.undo({"bring_back": True})
    ws.undo({"all": True})
    assert order_of(ws) == list("abcd") and items_of(ws) == []


@pytest.mark.parametrize("own, last", [(False, False), (True, True)])
def test_a_step_moved_by_hand_beside_the_apps_is_there_with_its_comment_after_any_revert(tmp_path, ws, own, last):
    ws, project, top = with_four(tmp_path, ws, own)
    was = project.read_text()
    ws.edit("travel.n_a", None, "move_step", {"to": 1})
    rest = project.read_text().replace(line_of("n_c"), "")
    project.write_text(rest + line_of("n_c") if last else rest.replace(line_of("n_a"), line_of("n_c") + line_of("n_a")))
    text, items = project.read_text(), items_of(ws)
    assert order_of(ws) == list("bdac" if last else "bdca") and all(c["kind"] == "place" for c in items)
    # c moved up past d is d moved down past c
    assert len(items) == 2 and {c["steps"][0][-1] for c in items} <= ({"a", "c"} if last else {"a", "c", "d"})
    for item in items:
        assert not own or item["was"] == "after make_tours"  # there is no starter to compare with
        ws.undo({"step": item["steps"][0]})
        assert sorted(project.read_text().splitlines()) == sorted(was.splitlines())
        ws.undo({"bring_back": True})
        assert project.read_text() == text
    ws.undo({"all": True})
    assert project.read_text() == was and items_of(ws) == []


def test_a_step_moved_by_hand_in_an_owned_package_after_the_app_moved_one_is_there_after_a_revert(tmp_path):
    root = copy_city(tmp_path / "city")
    code, listed = root / "packages/travel/steps.py", root / "packages/travel/package.yaml"
    code.write_text(code.read_text() + "".join(f"\n\ndef {c}(step):\n    pass\n" for c in "abcd"))
    items = {c: f"  - python: steps.{c}\n    reads: [tours]\n    writes: [tours.n_{c}]\n" for c in "abcd"}
    listed.write_text(was := listed.read_text() + "".join(items.values()))
    ws = Workspace(root)
    ws.edit("travel.a", None, "move_step", {"to": 5})
    assert labels_of(ws)[3:] == list("bcad")
    listed.write_text(listed.read_text().replace(items["b"], "") + items["b"])
    assert labels_of(ws)[3:] == list("cadb")
    (item,) = items_of(ws)
    assert item["was"].endswith("a, b, c, d") and item["now"].endswith("c, a, d, b")
    ws.undo({"all": True})
    assert listed.read_text() == was and items_of(ws) == []


WRITTEN = {c: f"  - python: steps.{c}\n    reads: [tours]\n    writes: [tours.n_{c}]\n" for c in "abcx"}


def with_written_steps(root: Path, end: str = "\n") -> tuple[Workspace, Path]:
    """The city with steps a, b and c written out at the end of its package.yaml."""
    listed = copy_city(root) / "packages/travel/package.yaml"
    code = listed.parent / "steps.py"
    code.write_text(code.read_text() + "".join(f"\n\ndef {c}(step):\n    pass\n" for c in WRITTEN))
    listed.write_text(listed.read_text() + "".join(WRITTEN[c] for c in "abc").rstrip("\n") + end)
    return Workspace(root), listed


@pytest.mark.parametrize("first, name", [("set", "c"), ("move", "b")])  # the one that moves, and one that stays
def test_a_setting_of_a_step_is_a_change_beside_the_order_of_the_steps(tmp_path, first, name):
    ws, listed = with_written_steps(tmp_path / "city")
    was = listed.read_text()
    edits = [("move_step", "c", {"to": 4}), ("set_setting", name, {"key": "q", "value": "4"})]
    for op, step, args in edits if first == "move" else reversed(edits):
        ws.edit(f"travel.{step}", None, op, args)
    comment = "  # checked with Ana\n"
    listed.write_text(both := listed.read_text().replace(WRITTEN["b"], comment + WRITTEN["b"]))
    setting, order = (next(c for c in items_of(ws) if c["kind"] == kind) for kind in ("setting", "place"))
    assert len(items_of(ws)) == 2 and setting["here"] and order["here"]
    assert (setting["steps"], setting["name"]) == ([f"travel.{name}"], name) and "with: {q: 4}" in setting["now"]
    assert order["name"] == "order of the steps" and order["now"].endswith("a, c, b")

    ws.undo({"items": [order["id"]]})  # places alone: the setting stays, and so does what a person wrote
    with_q = {c: WRITTEN[c] + ("    with: {q: 4}\n" if c == name else "") for c in "abc"}
    top = was[: was.index(WRITTEN["a"])]
    assert listed.read_text() == top + with_q["a"] + comment + with_q["b"] + with_q["c"]
    assert [c["id"] for c in items_of(ws)] == [setting["id"]]
    ws.undo({"bring_back": True})
    assert listed.read_text() == both
    ws.undo({"step": ""})  # Revert the order
    assert [c["id"] for c in items_of(ws)] == [setting["id"]]
    ws.undo({"bring_back": True})
    ws.undo({"step": f"travel.{name}"})
    assert listed.read_text() == both.replace("    with: {q: 4}\n", "") and [c["id"] for c in items_of(ws)] == [
        order["id"]
    ]


def test_each_change_of_a_list_of_steps_is_taken_back_alone():
    base = "steps:\n  - stage: s\n    # a: Bo\n    use: x.a\n  - use: x.b\n\n  # c: Ana\n  - use: x.c\n  - x.d\n"
    now = reorder(reorder(set_step_with(base, 1, {"q": 4}), 0, 2), 3, None)  # b, c, a: d is out
    found = {c.name: c for c in changes_between(base, now, ".yaml")}
    assert [(c.kind, c.was, c.now) for n, c in found.items() if n != "b"] == [
        ("place", "runs", "taken out"),
        ("place", "a, b, c", "b, c, a"),
    ]
    for name in found:
        left = without(base, now, ".yaml", [found[name].id])
        assert {c.name for c in changes_between(base, left, ".yaml")} == found.keys() - {name}
        assert left.count("#") == 2 and ("q: 4" in left) == (name != "b")
    assert without(base, now, ".yaml", [c.id for c in found.values()]) == base


def test_the_last_step_of_a_package_yaml_that_ends_without_a_line_break_takes_a_setting(tmp_path):
    ws, listed = with_written_steps(tmp_path / "city", end="")
    was = listed.read_text()
    ws.edit("travel.c", None, "set_setting", {"key": "q", "value": "4"})
    assert listed.read_text() == was + "\n    with: {q: 4}\n"
    ws.undo({"all": True})
    assert listed.read_text() == was


@pytest.mark.parametrize("op, comment", [("move_step", "    # c: agreed with Ana\n"), ("take_out_step", "")])
def test_a_step_added_by_hand_after_the_app_moved_the_last_one_stays_when_that_is_undone(tmp_path, op, comment):
    ws, listed = with_written_steps(tmp_path / "city", end="\n" + comment)
    was, added = listed.read_text(), "  # x: mine\n" + WRITTEN["x"]
    ws.edit("travel.c", None, op, {"to": 4})
    listed.write_text(listed.read_text() + added)
    (item,) = items_of(ws)
    assert item["here"] and not item["older"]
    ws.undo({"all": True, "made_here": True})
    assert listed.read_text() == was + added and items_of(ws) == []


def on_stage(text: str, step: str) -> str:
    """The text with `- stage: late` typed on a step."""
    return text.replace(f"  - python: steps.{step}\n", f"  - stage: late\n    python: steps.{step}\n")


@pytest.mark.parametrize(
    "step, to, now, staged", [("c", 4, "acb", True), ("c", 3, "cab", False), ("b", 5, "acb", False)]
)
def test_a_step_moved_in_the_app_goes_back_above_one_added_by_hand_at_the_end(tmp_path, step, to, now, staged):
    ws, listed = with_written_steps(tmp_path / "city")
    was, added = listed.read_text(), on_stage(WRITTEN["x"], "x") if staged else WRITTEN["x"]
    ws.edit(f"travel.{step}", None, "move_step", {"to": to})
    listed.write_text(listed.read_text() + added)
    assert labels_of(ws)[3:] == [*now, "x"] and [c["here"] for c in items_of(ws)] == [True]
    ws.undo({"all": True, "made_here": True})
    assert listed.read_text() == was + added


LATE = ("  - stage: late\n    python: steps.c", "  - python: steps.c")


@pytest.mark.parametrize(
    "staged, step, to, by_hand",
    [
        (False, "c", 4, lambda t: on_stage(t, "b")),  # typed on the step that the app's passed
        (False, "c", 4, lambda t: on_stage(t, "c")),  # on the one that it moved
        (False, "a", 5, lambda t: on_stage(t, "b")),  # on what stood below the one that it moved
        (True, "a", 4, lambda t: on_stage(t.replace(*LATE), "a")),  # the line put on another step
        (True, "a", 4, lambda t: t.replace(*LATE)),
        (True, "a", 4, lambda t: t.replace("stage: late", "stage: night")),
    ],
)
def test_stages_that_a_person_changed_beside_the_apps_move_are_one_change_with_the_order(
    tmp_path, staged, step, to, by_hand
):
    ws, listed = with_written_steps(tmp_path / "city")
    was = on_stage(listed.read_text(), "c") if staged else listed.read_text()
    listed.write_text(was)
    ws = Workspace(ws.root)
    ws.edit(f"travel.{step}", None, "move_step", {"to": to})
    listed.write_text(now := by_hand(listed.read_text()))
    [row] = items_of(ws)
    assert (row["name"], row["here"], row["older"]) == ("order of the steps", False, True)  # a revert asks first
    assert row["was"] != row["now"] and "late:" in row["was"] + row["now"]
    with pytest.raises(EditError, match="not there any more"):
        ws.undo({"all": True, "made_here": True})
    assert listed.read_text() == now
    ws.undo({"step": ""})
    assert listed.read_text() == was and items_of(ws) == []


@pytest.mark.parametrize("out", ["c", "d"])
def test_a_step_goes_back_to_its_stage_by_the_name_that_a_person_gave_it_since(tmp_path, out):
    ws, listed = with_written_steps(tmp_path / "city")
    listed.write_text(was := on_stage(listed.read_text(), "c") + WRITTEN["x"].replace("x", "d"))
    code = ws.root / "packages/travel/steps.py"
    code.write_text(code.read_text() + "\n\ndef d(step):\n    pass\n")
    for back in ("put back", "undo"):
        listed.write_text(was)
        ws = Workspace(ws.root)
        ws.edit(f"travel.{out}", None, "take_out_step", {})
        listed.write_text(listed.read_text().replace("late", "night"))
        ws.edit(f"travel.{out}", None, "put_back_step", {}) if back == "put back" else ws.undo(
            {"all": True, "made_here": True}
        )
        assert listed.read_text() == was.replace("late", "night")


@pytest.mark.parametrize(
    "stage, step, to, late", [(None, "c", 4, "b"), ("c", "b", 3, "b"), ("b", "c", 4, "c"), ("c", "a", 4, "a")]
)
def test_comments_stay_on_their_steps_when_a_stage_typed_beside_the_apps_move_goes_back(
    tmp_path, stage, step, to, late
):
    ws, listed = with_written_steps(tmp_path / "city")
    was = listed.read_text()
    for x in "abc":
        was = was.replace(WRITTEN[x], f"  # {x}: agreed with Ana\n{WRITTEN[x]}")
    listed.write_text(was := on_stage(was, stage) if stage else was)
    ws = Workspace(ws.root)
    ws.edit(f"travel.{step}", None, "move_step", {"to": to})
    now = listed.read_text().replace(f"  - stage: late\n    python: steps.{stage}\n", f"  - python: steps.{stage}\n")
    listed.write_text(on_stage(now, late))
    ws.undo({"items": [c["id"] for c in items_of(ws)]})
    out = listed.read_text()
    for x in "abc":
        assert re.findall(rf"  # {x}: agreed with Ana\n(?:  - stage: late\n  )?.*steps\.{x}\n", out), out
    assert out.count("agreed with Ana") == 3


def test_what_a_person_took_out_stays_theirs_after_the_next_edit_in_the_app(tmp_path):
    ws, listed = with_written_steps(tmp_path / "city")
    ws.edit("travel.b", None, "set_setting", {"key": "q", "value": "4"})
    text = listed.read_text()
    listed.write_text(text[: text.index(WRITTEN["b"])] + text[text.index(WRITTEN["c"]) :])
    for _ in range(2):
        [gone] = [c for c in items_of(ws) if c["name"] == "b"]
        assert (gone["now"], gone["here"], gone["older"]) == ("taken out", False, True)
        ws.edit("travel.c", None, "set_setting", {"key": "q", "value": "5"})
    ws.undo({"all": True, "made_here": True})
    assert labels_of(ws)[3:] == ["a", "c"]


def test_a_step_goes_back_beside_its_neighbours_when_a_person_took_its_stage_line_out(tmp_path):
    ws, listed = with_written_steps(tmp_path / "city")
    was = listed.read_text()
    for way in ("put back", "undo"):
        listed.write_text(on_stage(was, "b"))
        ws = Workspace(ws.root)
        ws.edit("travel.b", None, "take_out_step", {})
        listed.write_text(listed.read_text().replace(*LATE))
        [out] = [c["id"] for c in items_of(ws) if c["name"] == "b"]
        ws.edit("travel.b", None, "put_back_step", {}) if way == "put back" else ws.undo({"items": [out]})
        assert listed.read_text() == was


ON_ONE_LINE = "steps:\n  day: [m, n]\n  eve: [a, b, c, d]\n"
IN_A_BLOCK = "steps:\n  day: [m, n]\n  eve:\n    - a  # a: Ana\n    - b\n    - c\n    - d\n"


@pytest.mark.parametrize("was", [ON_ONE_LINE, IN_A_BLOCK], ids=["one line", "block"])
@pytest.mark.parametrize(
    "by_hand",
    [
        {"day": ["m", "n"], "eve": ["b", "a"], "night": ["c", "d"]},
        {"day": ["m", "n"], "late": ["b", "a", "c", "d"]},
        {"day": ["m", "n", "b", "a", "c", "d"]},
        {"day": ["m", "c", "n"], "eve": ["b", "a", "d"]},
    ],
)
def test_stages_of_a_list_by_stage_that_a_person_changed_are_one_change_and_go_back(was, by_hand):
    app = reorder_stage(was, "eve", 1, 0)
    rows = [f"  {stage}: [{', '.join(steps)}]\n" for stage, steps in by_hand.items()]
    now = "steps:\n" + "".join(rows)
    [c] = changes_between(was, now, ".yaml")
    assert (c.kind, c.name) == ("place", "order of the steps") and c.now == "; ".join(
        f"{stage}: {', '.join(steps)}" for stage, steps in by_hand.items()
    )
    assert without(was, now, ".yaml", [c.id]) == was
    for text in steps_carried(was, app, now):  # each step once, whatever was carried
        assert sorted(x for steps in load_yaml(text)["steps"].values() for x in steps) == list("abcdmn")
    out, _ = steps_carried(was, app, now, in_their_places)  # and the app's own edits go on
    assert load_yaml(out)["steps"]


def test_the_only_step_of_a_stage_goes_back_in_the_place_of_another():
    was = "steps:\n  day: [m, n]\n  eve: [a]\n"
    now = was.replace("[a]", "[c]")
    assert without(was, now, ".yaml", [c.id for c in changes_between(was, now, ".yaml")]) == was


def test_a_stage_that_a_person_added_or_took_out_is_said_in_words():
    was = ON_ONE_LINE
    new, gone = was + "  late: [x]\n", was.replace("  day: [m, n]\n", "")
    [came], [went] = changes_between(was, new, ".yaml"), changes_between(was, gone, ".yaml")
    assert (came.name, came.was, came.now) == ("stage late", "not there", "runs x")
    assert (went.name, went.was, went.now) == ("stage day", "runs m, n", "taken out")
    assert without(was, new, ".yaml", [came.id]) == without(was, gone, ".yaml", [went.id]) == was


@pytest.mark.parametrize(
    "end", ["    - python: steps.d\n      writes: [tours.nd]\n", "    - d\npublishes:\n  logsum: {key: zones}\n"]
)
def test_a_step_is_added_as_the_others_are_indented_whatever_the_file_ends_with(end):
    text = "steps:\n  eve:\n    - a\n" + end
    assert load_yaml(add_to_stage(text, "eve", "c", ["a", "d"]))["steps"]["eve"][-1] == "c"


def test_a_stage_that_would_be_left_without_a_step_is_not_carried_so_a_revert_loads(tmp_path):
    ws, listed = with_written_steps(tmp_path / "city")
    was = listed.read_text()
    # a step moved by hand under a new stage: that stage is the person's alone
    ws.edit("travel.b", None, "move_step", {"to": 3})
    listed.write_text(listed.read_text().replace(WRITTEN["a"], "") + on_stage(WRITTEN["a"], "a"))
    assert labels_of(ws)[3:] == list("bca")
    ws.undo({"all": True})
    assert listed.read_text() == was
    # the only step of a stage deleted by hand, and the stage's line typed on the one above
    listed.write_text(was := on_stage(was, "c"))
    ws = Workspace(ws.root)
    ws.edit("travel.b", None, "move_step", {"to": 3})
    listed.write_text(on_stage(listed.read_text()[: listed.read_text().index("  - stage: late")], "a"))
    assert labels_of(ws)[3:] == list("ba") and not any(c["here"] for c in items_of(ws))
    ws.undo({"all": True})
    assert listed.read_text() == was
    with pytest.raises(EditError, match="stage late would have no step left"):
        together(apart(was).replace(WRITTEN["c"], ""))


def test_a_step_that_the_app_took_out_and_a_person_put_in_elsewhere_is_there_once_after_a_revert(tmp_path):
    ws, listed = with_written_steps(tmp_path / "city")
    ws.edit("travel.c", None, "take_out_step", {})
    listed.write_text(
        listed.read_text().replace("steps:\n", "steps:\n" + WRITTEN["c"].replace("tours]", "tours, zones]", 1))
    )
    (item,) = items_of(ws)
    assert (item["kind"], item["name"], item["here"]) == ("setting", "c", False)
    ws.undo({"items": [item["id"]]})
    assert labels_of(ws).count("c") == 1 and WRITTEN["c"] in listed.read_text()


def test_a_step_added_by_hand_to_a_stage_stays_when_the_apps_move_is_undone():
    was = "steps:\n  day:\n    - a\n    - b\n    # c: Ana\n    - c\n  night: [d, e]\n"
    app, added = reorder_stage(was, "day", 2, 1), "    - x\n  night: [d, e]\n"
    out, clear = steps_carried(was, app, now := app.replace("  night: [d, e]\n", added))
    assert (out, clear) == (was.replace("  night: [d, e]\n", added), now)
    # a step that a person moves to another stage is there once
    out, _ = steps_carried(was, app, app.replace("    - a\n", "").replace("[d, e]", "[a, d, e]"))
    assert out == was


def labels_of(ws: Workspace) -> list[str]:
    return [s["label"] for s in ws.steps()["steps"]]


LOGSUMS = """\
  # agreed
  accessibility:
    # q was 3
    after: make_tours   # first
    with:
      q: 5   # from the survey
      # and z
      z: 1
    # end of it
"""
MODES = "  # late\n  tour_mode: {after: make_tours}   # memo 12\n"


def test_a_move_takes_the_comments_of_a_steps_entry_with_it_and_back(ws):
    project, last = ws.root / "project.yaml", line_of("n_a")
    top = project.read_text() + "steps:\n"
    project.write_text(top + LOGSUMS + MODES + last)
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    assert project.read_text() == top + MODES + last + LOGSUMS
    ws.edit(MODE, None, "move_step", {"to": 1})
    assert project.read_text() == top + last + LOGSUMS + MODES

    ws = Workspace(ws.root)  # which knows of no text before
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    assert project.read_text() == top + last + MODES + LOGSUMS
    ws.edit(ACCESS, None, "set_setting", {"key": "z", "value": "2"})
    (item,) = [c for c in items_of(ws) if c["here"] and c["kind"] == "place"]
    ws.undo({"items": [item["id"]], "made_here": True})  # that alone: the setting stays
    assert project.read_text() == top + last + LOGSUMS.replace("z: 1", "z: 2") + MODES


@pytest.mark.parametrize("back, own", [("revert", False), ("revert", True), ("move", False)])
def test_all_of_steps_goes_back_with_a_blank_line_in_it_and_a_comment_typed_since(tmp_path, ws, own, back):
    ws = Workspace(copy_city(tmp_path / "own")) if own else ws
    project = ws.root / "project.yaml"
    top = project.read_text()
    last = ACCESS if back == "revert" else MODE
    place = {ACCESS: "make_tours", MODE: "accessibility"}[last]
    first = "  tour_mode: {after: make_tours}\n\n" if back == "revert" else ""
    project.write_text(top + f"steps:\n{first}  # for the 2026 survey\n  {last[7:]}: {{after: {place}}}\n")
    ws.edit(last, None, "move_step", {"to": 0})
    project.write_text(typed := project.read_text().replace("{first_in: travel}\n", "{first_in: travel}  # memo\n"))
    assert "# memo" in typed
    if back == "revert":
        ws.undo({"all": True})
        assert load_yaml(project.read_text()).get("steps", {}).keys() == (
            {"tour_mode", "accessibility"} if own else set()
        )
    else:
        ws.edit(last, None, "move_step", {"to": 1})  # where its package has it
        assert project.read_text() == top
    if not own:  # and the app still knows what it does itself
        ws.edit(ACCESS, None, "move_step", {"to": 0})
        assert [c["here"] for c in items_of(ws)] == [True]


def test_what_is_carried_of_steps_is_an_entry_with_its_comments_or_nothing():
    a, b = "  a:\n    after: x\n", "  b:\n    after: x\n    # end of b\n"
    top, q = "name: n\nsteps:\n", "    with: {q: 2}\n"
    # b is taken out by hand, which the app gave a setting: that is not left to the entry above it
    out, clear = steps_carried(f"{top}{a}{b}{q}", f"{top}{a}{b}", top + a)
    assert out == f"{top}{a}{b}{q}" and clear == f"{top}{a}{b}"
    # a comment typed beside the entry that the app changed is a person's
    typed = b.replace("end", "the end")
    out, clear = steps_carried(f"{top}{a}{b}", f"{top}{a}{q}{b}", f"{top}{a}{q}{typed}")
    assert out == f"{top}{a}{typed}" and clear == f"{top}{a}{q}{typed}"
    # the key does not go from above an entry that stays, whatever else is there
    texts = (f"{top}{a}\n\n{b}{q}", f"{top}{a}\n{b}", "name: n\n\n")
    out, clear = steps_carried(*texts)
    assert list(load_yaml(out)["steps"]) == ["a", "b"] and clear == texts[1]


C_AND_D = """\
steps:
  # late
  accessibility: {after: make_tours}
  # the mode: memo 13
  tour_mode:
    # see memo 14
    after: make_tours
    # and 15
"""


def test_the_comments_of_an_entry_that_a_revert_takes_out_go_with_it(ws):
    project = ws.root / "project.yaml"
    was = project.read_text() + C_AND_D + line_of("n_a")
    project.write_text(was)
    ws.undo({"step": MODE})
    assert project.read_text() == was.replace(C_AND_D[C_AND_D.index("  # the mode") :], "")
    ws.undo({"bring_back": True})
    assert project.read_text() == was


def test_the_comments_of_an_entry_that_a_move_takes_out_come_back_with_it(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    was = project.read_text() + C_AND_D + line_of("n_a")
    project.write_text(was)
    ws = Workspace(project.parent)
    ws.edit(ACCESS, None, "move_step", {"to": 3})  # where its package has it
    gone = was.replace("  # late\n  accessibility: {after: make_tours}\n", "")
    assert project.read_text() == gone
    project.write_text(gone.replace("memo 13", "memo 13, checked"))  # right under where it stood
    ws.undo({"step": ACCESS})
    assert project.read_text() == was.replace("memo 13", "memo 13, checked")


def test_an_entry_goes_back_under_the_comments_of_the_one_above_whatever_they_say_now(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    top, mode = project.read_text() + "steps:\n", C_AND_D[C_AND_D.index("  # the mode") :]
    project.write_text(top + mode + "  accessibility: {after: make_tours}\n")
    ws = Workspace(project.parent)
    ws.edit(ACCESS, None, "move_step", {"to": 0})
    project.write_text(project.read_text().replace("and 15", "and 15, 2026"))
    ws.undo({"step": ACCESS, "made_here": True})
    assert (
        project.read_text() == top + mode.replace("and 15", "and 15, 2026") + "  accessibility: {after: make_tours}\n"
    )


def test_a_comment_in_an_entry_is_there_once_after_a_move_and_an_undo(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    was = project.read_text() + (
        "steps:\n  accessibility: {after: make_tours,  # see memo\n    with: {q: 3}}\n"
        + line_of("n_a")
        + line_of("n_b")
    )
    project.write_text(was)
    ws = Workspace(project.parent)
    ws.edit("travel.n_b", None, "move_step", {"to": 0})
    now = project.read_text()
    for _ in range(2):
        ws.edit(ACCESS, None, "move_step", {"to": 0})
        assert project.read_text().count("# see memo") == 1
        ws.undo({"step": ACCESS, "made_here": True})
        assert project.read_text() == now


@pytest.mark.parametrize(
    "entry",
    [
        "accessibility: {after: make_tours}  # see memo 12\n",
        "travel.accessibility:  # late\n    # see memo 12\n    after: make_tours  # and 13\n    # and 14\n",
        "accessibility:\n    with: {q: 3}  # Bo\n    after: make_tours  # see memo 12\n",
    ],
)
def test_a_step_that_passes_the_starters_place_keeps_its_comments(ws, entry):
    project = ws.root / "project.yaml"
    was = project.read_text() + "steps:\n  # agreed with Ana\n  " + entry
    project.write_text(was)
    ws.edit(ACCESS, None, "move_step", {"to": 2})  # where the starter has it: the line of its place goes
    assert "make_tours" not in project.read_text()
    if "with:" in entry:  # what is done between leaves them known
        ws.edit(ACCESS, None, "set_setting", {"key": "q", "value": "4"})
        was = was.replace("q: 3", "q: 4")
    ws.edit(ACCESS, None, "move_step", {"to": 0})
    assert project.read_text() == was.replace("after: make_tours", "first_in: travel")
    ws.edit(ACCESS, None, "move_step", {"to": 2})
    ws.edit(ACCESS, None, "take_out_step", {})
    ws.edit(ACCESS, None, "put_back_step", {})
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    now, before = (Counter(s.replace("{", "").replace("}", "").split()) for s in (project.read_text(), was))
    assert now == before  # the lines are others: a step out of the run is one line


def test_the_comments_a_step_lost_do_not_take_the_place_of_what_a_person_wrote_since(ws):
    project = ws.root / "project.yaml"
    top = project.read_text()
    project.write_text(top + "steps:\n  accessibility: {after: make_tours}  # see memo 12\n")
    ws.edit(ACCESS, None, "move_step", {"to": 2})
    project.write_text(top + "steps:\n  travel.accessibility: {before: tour_mode}  # memo 15\n")
    ws.edit(ACCESS, None, "move_step", {"to": 0})
    assert project.read_text() == top + "steps:\n  travel.accessibility: {first_in: travel}  # memo 15\n"


def test_the_steps_of_a_list_go_back_each_with_its_own_comments_beside_a_hand_edit():
    item = {
        "a": "- a\n",
        "b": "# b: the survey\n- b  # b: 2023\n  # b: end\n",
        "c": "\n# apart\n\n- c\n  # c: end\n",
    }
    for top, pad in (("steps:\n  s:\n", "    "), ("steps:\n", "  ")):
        text = top + "".join(pad + s if s.strip() else s for s in "".join(item.values()).splitlines(keepends=True))
        text += "\n# the end\n"
        for k, to in ((1, 0), (2, 0), (1, None), (2, None)):  # b and c, moved up and taken out
            now = reorder_stage(text, "s", k, to) if "s:\n  s:" in top else reorder(text, k, to)
            now = now.replace("- a\n", "- a  # by hand\n")
            (change,) = changes_between(text, now, ".yaml")
            assert without(text, now, ".yaml", [change.id]) == text.replace("- a\n", "- a  # by hand\n"), (top, k, to)


def test_a_step_that_goes_back_last_has_its_comments(ws):
    """The step that it ran after is added further down now."""
    project = ws.root / "project.yaml"
    top = project.read_text() + "steps:\n"
    logsums = LOGSUMS.replace("after: make_tours", "after: n_a")
    project.write_text(top + line_of("n_a") + logsums)
    ws.edit(ACCESS, None, "take_out_step", {})
    project.write_text(project.read_text().replace(line_of("n_a"), "") + line_of("n_a"))
    ws.edit(ACCESS, None, "put_back_step", {})
    assert project.read_text() == top + line_of("n_a") + logsums


def test_entries_of_steps_go_back_beside_the_ones_that_have_not_moved():
    then = "steps:\n  a: 1\n  b: 2   # two\n  c: 3\n"
    now = "steps:\n  c: 3\n  b: 2   # mine\n  a: 1\n"
    assert moved(["a", "b", "c"], ["a", "c", "b"]) == {"b"} and moved(["a", "b"], ["b", "x"]) == set()
    assert moved(list("abcde"), list("acebd")) == {"b", "d"} and moved(list("abc"), list("cab")) == {"a", "b"}
    out = where_it_stood(then, now, ("steps", "b"))
    assert out == "steps:\n  b: 2   # mine\n  c: 3\n  a: 1\n"
    assert where_it_stood(then, out, ("steps", "a")) == then.replace("two", "mine")


@pytest.mark.parametrize("label, settings", [("tour_mode", {}), ("make_tours", {"with": {"n": 1}})])
def test_a_step_is_put_back_without_the_step_that_it_ran_after(ws, label, settings):
    project, run = ws.root / "project.yaml", [s["label"] for s in ws.steps()["steps"]]
    entry = "{after: accessibility, with: {n: 1}}" if settings else "{after: accessibility}"
    project.write_text(project.read_text() + f"steps:\n  accessibility: {{with: {{q: 5}}}}\n  {label}: {entry}\n")
    ws.edit(f"travel.{label}", None, "take_out_step", {})
    ws.edit(ACCESS, None, "take_out_step", {})
    ws.edit(f"travel.{label}", None, "put_back_step", {})  # at the starter's place
    assert [s["label"] for s in ws.steps()["steps"]] == [s for s in run if s != "accessibility"]
    steps = {"accessibility": None, **({label: settings} if settings else {})}
    assert load_yaml(project.read_text())["steps"] == steps
    ws.edit(ACCESS, None, "put_back_step", {})
    assert load_yaml(project.read_text())["steps"]["accessibility"] == {"with": {"q": 5}}
    assert [s["label"] for s in ws.steps()["steps"]] == run


def test_a_move_goes_back_in_steps_that_were_written_on_one_line(tmp_path):
    project = copy_city(tmp_path / "own") / "project.yaml"
    was = project.read_text() + "steps: {accessibility: {after: make_tours}, tour_mode: {after: make_tours}}\n"
    project.write_text(was)
    ws = Workspace(project.parent)
    run = [s["id"] for s in ws.steps()["steps"]]
    ws.edit(ACCESS, None, "move_step", {"to": 1})
    ws.edit(MODE, None, "take_out_step", {})
    (out,) = [c for c in items_of(ws) if c["name"] == "in the run"]
    ws.undo({"items": [out["id"]]})
    (place,) = items_of(ws)
    project.write_text(project.read_text() + "# by hand\n")
    ws.undo({"items": [place["id"]]})
    assert [s["id"] for s in ws.steps()["steps"]] == run and items_of(ws) == []


def test_a_step_is_put_back_after_one_that_is_added_further_down(ws):
    project = ws.root / "project.yaml"
    count = "  travel.count: {python: steps.count, after: make_tours, reads: [tours], writes: [tours.n]}\n"
    project.write_text(project.read_text() + "steps:\n" + count + "  accessibility: {after: count}\n")
    ws.edit(ACCESS, None, "take_out_step", {})
    project.write_text(project.read_text().replace(count, "") + count)  # by hand
    ws.edit(ACCESS, None, "put_back_step", {})
    assert [s["label"] for s in ws.steps()["steps"]][:3] == ["make_tours", "count", "accessibility"]
    assert list(load_yaml(project.read_text())["steps"]) == ["travel.count", "accessibility"]


# ---------------------------------------------------------------------- a random walk
def held_in(root: Path, city: Path) -> tuple[dict, Counter]:
    """What the project says, read without the app: ({place: value} of numbers, entries and steps:, the terms)."""

    def text(name: str) -> str:
        return ((root if (root / name).exists() else city) / name).read_text()

    out = {}
    for row in csv.DictReader(s for s in text(CSV).splitlines() if s.strip() and not s.startswith("#")):
        key = (row.pop("name"), row.pop("index"))
        out[key] = "a row"
        for column, v in row.items():
            if v:
                out[(*key, column)] = v if column == "note" else str(float(v))
    spec = load_yaml(text(SPEC_FILE))
    terms = Counter(" ".join(str(t).split()) for t in spec.pop("utilities"))
    steps = (load_yaml((root / "project.yaml").read_text()) or {}).get("steps") or {}
    out |= {("spec", k): repr(v) for k, v in spec.items()} | {("step", k): repr(v) for k, v in steps.items()}
    return out, terms


def by_hand(ws: Workspace, r: random.Random) -> None:
    """A line changed, taken out or put in, in an editor."""
    path = ws.root / r.choice([CSV, SPEC_FILE])
    if not path.exists():
        return
    lines = path.read_text().splitlines(keepends=True)
    start = "b_" if path.suffix == ".csv" else "  - p."
    k = r.choice([n for n, s in enumerate(lines) if s.startswith(start)])
    new = f"b_hand{r.randrange(99)},,1\n" if path.suffix == ".csv" else f"  - p.h{r.randrange(3)} * od.dist\n"
    if path.suffix == ".csv" and "-0.35" in "".join(lines):
        new = r.choice([new, lines[k].replace(",,", ",*,", 1)])
    lines[k : k + 1] = r.choice([[], [new], [lines[k], new], [new, lines[k]], ["# mine\n", lines[k]]])
    if any(s.startswith(start) for s in lines):
        path.write_text("".join(lines))


def check_one_undo(ws: Workspace, r: random.Random, city: Path) -> None:
    """An undo of one change changes what it names and nothing else, and can be taken back."""
    items = items_of(ws)
    if not items:
        return
    c, files, (now, terms) = r.choice(items), files_in(ws.root), held_in(ws.root, city)
    says = [(i["kind"], i["at"], i["was"], i["now"]) for i in items]
    ws.undo({"items": [c["id"]]})
    left = [(i["kind"], i["at"], i["was"], i["now"]) for i in items_of(ws)]
    assert left.count(says[items.index(c)]) < says.count(says[items.index(c)]), c
    then, terms_then = held_in(ws.root, city)
    differ = {k for k in now.keys() | then.keys() if now.get(k) != then.get(k)}
    if c["kind"] == "term":
        want = terms + Counter([c["was"]] if c["was"] else [])
        want.subtract([c["now"]] if c["now"] else [])
        assert (differ, terms_then) == (set(), +want), c
    else:
        assert terms_then == terms, c
        where = {k if c["kind"] in ("entry", "setting", "place") else k[0] for k in differ}  # one entry, or one row
        assert len(where) <= 1 and (c["kind"] not in ("number", "row") or where <= {c["name"]}), (c, differ)
    ws.undo({"bring_back": True})
    assert (files_in(ws.root), items_of(ws)) == (files, items)


def random_line(ws: Workspace, r: random.Random) -> None:
    """A term or two moved, switched off or on, or taken out while they are off."""
    model = ws.step(MODE)["model"]
    n, off = len(model["terms"]), len(model["off"])

    def some(count: int) -> list[dict]:
        return [{"index": i} for i in r.sample(range(count), min(count, r.choice([1, 1, 2])))]

    op, args = r.choice(
        [
            ("switch_off", {"terms": some(n)}),
            ("switch_on", {"terms": some(off)}),
            ("delete_off", {"terms": some(off)}),
            ("move_terms", {"terms": some(n), "beside": r.randrange(n), "after": r.random() < 0.5}),
        ]
    )
    try:
        ws.edit(MODE, None, op, args)
    except EditError:  # there is none that is off, or it is moved beside itself
        pass


@pytest.mark.parametrize("seed", range(4))
def test_an_undo_is_exact_among_terms_that_are_moved_and_switched_off_and_on(tmp_path, ws, seed):
    city, r = tmp_path / "city", random.Random(seed)
    for _ in range(6):
        r.choice([random_line, random_line, random_edit])(ws, r)
        check_one_undo(ws, r, city)
    if items_of(ws):
        ws.undo({"all": True})
    assert items_of(ws) == [] and held_in(ws.root, city) == held_in(city, city)


# seeds whose walks have caught a term listed twice, an old value back unasked and a hand edit taken for the app's
@pytest.mark.parametrize("seed, extending", [(6, True), (12, True), (18, True), (29, True), (35, True), (35, False)])
@pytest.mark.slow
def test_after_any_edits_by_the_app_and_by_hand_and_restarts_an_undo_is_exact(tmp_path, ws, seed, extending):
    city, r = tmp_path / "city", random.Random(seed)
    start = terms_of(ws)
    if extending:
        project = ws.root / "project.yaml"
        project.write_text(project.read_text() + "steps:\n  accessibility: null\n")
    else:
        ws = Workspace(copy_city(tmp_path / "own"))
    opened, others = files_in(ws.root), False  # others: made by hand since the app started
    for _ in range(8):
        what = r.choice(["edit", "edit", "back", "by hand", "undo", "restart"])
        if what == "edit":
            random_edit(ws, r)
        elif what == "back":  # a term of the starter's, once more or again
            ws.edit(MODE, None, "add_term", {"index": r.randrange(len(terms_of(ws))), "text": r.choice(start)})
        elif what == "by hand":
            by_hand(ws, r)
            others = True
        elif what == "undo" and items_of(ws):
            ws.undo(r.choice([{"items": [r.choice(items_of(ws))["id"]]}, {"all": True}]))
        elif what == "restart":
            ws = Workspace(ws.root)
            opened, others = files_in(ws.root), False
        check_one_undo(ws, r, city)
    if items_of(ws):
        ws.undo({"all": True})
    assert items_of(ws) == []
    if extending:
        assert held_in(ws.root, city) == held_in(city, city)
    elif not others:
        assert files_in(ws.root) == opened
