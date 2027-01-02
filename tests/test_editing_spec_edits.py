"""`choicegraph ui` edits: each changes a few lines and leaves the rest byte for byte; a starter's file is copied first."""

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

import choicegraph
from choicegraph.core.editing.file_changes import changes_between, without
from choicegraph.core.editing.spec_edits import EditError, edit_cells, edit_lines, edit_rows, edit_terms
from choicegraph.core.editing.spec_reader import read_model, read_rows
from choicegraph.core.editing.step_edits import entry_value
from choicegraph.engine import load_coefficients
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from citydata import copy_city, copy_with_destination

SPEC = """\
model: m
coefficients: m.csv
utilities:
  # the constants
  - p.asc[alt]

  - >-
    p.b_cost *
    (cost + p.wtp_time * time)
  - p.b_x * chooser.x  # per x
sample: none
"""

CSV = "name,index,value,a,b,note\n# a comment\nasc,,,,1.0,\nb_cost,,-0.5,,,per dollar\n"


def unchanged_except(before: str, after: str, gone: set[int], new: list[str]) -> None:
    """after is before with lines `gone` (from 1) taken out and `new` put where they were."""
    lines = before.splitlines()
    at = min(gone) - 1
    assert after.splitlines() == lines[:at] + new + [x for n, x in enumerate(lines[at:], at + 1) if n not in gone]


def test_set_term_replaces_only_that_terms_lines_and_keeps_comments():
    out = edit_terms(SPEC, "set_term", 1, "p.b_cost * cost", expect="p.b_cost * (cost + p.wtp_time * time)")
    unchanged_except(SPEC, out, {7, 8, 9}, ["  - p.b_cost * cost"])
    assert "# the constants" in out and "# per x" in out


def test_a_term_that_would_not_read_back_plainly_is_written_as_a_block():
    out = edit_terms(SPEC, "set_term", 0, "p.asc[alt] * where(x, 'a: b', 1)", expect=None)
    assert "  - >-\n    p.asc[alt] * where(x, 'a: b', 1)\n" in out


def test_a_term_keeps_the_spaces_of_a_text_in_quotes():
    out = edit_terms(SPEC, "set_term", 2, "p.b_x  * (chooser.band == '20  to 30')", expect=None)
    assert "  - p.b_x * (chooser.band == '20  to 30')  # per x\n" in out
    again = edit_terms(out, "set_term", 2, "p.b_x", expect="p.b_x * (chooser.band == '20  to 30')")
    assert "  - p.b_x  # per x\n" in again
    assert entry_value("chooser.band  == '20  to 30'", words=True) == "chooser.band == '20  to 30'"


def test_add_and_delete_term():
    added = edit_terms(SPEC, "add_term", 0, "p.b_y * chooser.y", expect=None)
    unchanged_except(SPEC, added, {6}, ["  - p.b_y * chooser.y", ""])  # after term 1, before the blank line
    gone = edit_terms(SPEC, "delete_term", 2, None, expect="p.b_x * chooser.x")
    assert gone == SPEC.replace("  - p.b_x * chooser.x  # per x\n", "")


def test_a_comment_typed_after_a_term_is_written_as_the_comment_of_its_line():
    for typed, written in (
        ("p.b_y * chooser.y  # Has a y", ["  - p.b_y * chooser.y  # Has a y"]),
        ("p.b_y *\n  chooser.y\n# Has a (y", ["  - p.b_y * chooser.y  # Has a (y"]),
        ("p.b_y * where(z == 'a: # b', 1) # It's a y", ["  - >-  # It's a y", "    p.b_y * where(z == 'a: # b', 1)"]),
        ("p.b_y * chooser.y  #", ["  - p.b_y * chooser.y"]),
    ):
        unchanged_except(SPEC, edit_terms(SPEC, "add_term", 0, typed, expect=None), {6}, [*written, ""])
        changed = edit_terms(SPEC, "set_term", 2, typed, expect="p.b_x * chooser.x")
        kept = [w + "  # per x" if typed.endswith("#") else w for w in written]  # no new comment: the old one stays
        unchanged_except(SPEC, changed, {10}, kept)


def test_a_term_gets_another_name_and_its_formula_stays_as_it_is_written():
    block = {"index": 1, "new": "p.b_cost * (cost + p.wtp_time * time)", "expect": None}
    named = edit_terms(SPEC, "set_term", **block, name="What it costs")
    unchanged_except(SPEC, named, {7}, ["  - >-  # What it costs"])
    again = edit_terms(named, "set_term", **block, name="Cost # and time")
    unchanged_except(SPEC, again, {7}, ["  - >-  # Cost # and time"])
    assert edit_terms(again, "set_term", **block, name="") == SPEC
    line = {"index": 2, "new": "p.b_x * chooser.x", "expect": "p.b_x * chooser.x"}
    assert edit_terms(SPEC, "set_term", **line, name="") == SPEC.replace("  # per x", "")
    both = edit_terms(SPEC, "set_term", 2, "p.b_x * chooser.x * 2", expect=None, name="Twice")
    unchanged_except(SPEC, both, {10}, ["  - p.b_x * chooser.x * 2  # Twice"])
    added = edit_terms(SPEC, "add_term", 2, "p.b_y * chooser.y", expect=None, name="Has a y")
    assert "  - p.b_x * chooser.x  # per x\n  - p.b_y * chooser.y  # Has a y\n" in added


def test_a_term_with_a_name_of_its_own_has_its_own_row(child):
    ws = Workspace(child / "city")
    term = "p.b_pass * transit_pass * 2"
    sheet = ws.edit("travel.tour_mode", None, "add_term", {"text": term})["step"]["model"]["sheet"]
    assert [3, 6] in sheet["rows"]  # with the fourth term, which reads the same coefficient
    named = {"index": 6, "text": f"{term} # Twice"}
    sheet = ws.edit("travel.tour_mode", None, "set_term", named)["step"]["model"]["sheet"]
    assert sheet["labels"][6] == "Twice" and [6] in sheet["rows"]


def test_a_term_that_is_not_one_term_is_refused():
    for text, why in (("p.a * (x + 1", "bracket"), ("p.a * x + p.b * y", "one term"), ("# Has a y", "empty")):
        with pytest.raises(EditError, match=why):
            edit_terms(SPEC, "set_term", 0, text, expect=None)


@pytest.mark.parametrize("terms", ["[p.asc, p.b_x * x]", "[\n  p.asc,\n  p.b_x * x\n]"])
@pytest.mark.parametrize("op", ["set_term", "add_term", "delete_term"])
def test_terms_between_brackets_are_refused_with_the_way_out(op, terms):
    with pytest.raises(EditError, match="give each term a line of its own"):
        edit_terms(f"model: m\nutilities: {terms}\nsample: none\n", op, 1, "p.b_y * y", expect=None)


def test_an_edit_to_a_term_that_changed_since_the_page_read_it_is_refused():
    with pytest.raises(EditError, match="changed since"):
        edit_terms(SPEC, "set_term", 0, "p.asc[alt]", expect="something else")
    with pytest.raises(EditError, match="at least one term"):
        edit_terms("utilities:\n  - p.a\n", "delete_term", 0, None, expect=None)


LINES = """\
model: m
utilities:
  - p.a * (chooser.x == 1)   # first
  # - p.b[alt] * (chooser.y == 2)   # Two of them
  # What it costs
  - >-
    p.f * (od.TOLL

      + od.FARE)
  - p.h * near
attributes:
  near: od.DIST < 1
"""


def at(*places: int) -> list[dict]:
    return [{"index": i} for i in places]


def off_in(folder: Path, text: str) -> list[tuple]:
    """The terms of a spec that are switched off, as the page has them, each with the term that it stands under."""
    (folder / "m.yaml").write_text(text)
    view = read_model(folder / "m.yaml", lambda name: None, "m.yaml")
    return [(t.text, t.comment, t.after) for t in view.off]


def test_a_term_that_is_switched_off_is_a_comment_in_its_place_and_comes_back_as_it_was(tmp_path):
    held = ("p.b[alt] * (chooser.y == 2)", "Two of them", 0)
    off = edit_lines(LINES, "switch_off", at(1))
    unchanged_except(LINES, off, {6, 7, 8, 9}, ["  # - >-", "  #   p.f * (od.TOLL", "  #", "  #     + od.FARE)"])
    assert off_in(tmp_path, LINES) == [held]
    assert off_in(tmp_path, off) == [held, ("p.f * (od.TOLL + od.FARE)", "", 0)]
    assert edit_lines(off, "switch_on", at(1)) == LINES
    both = edit_lines(LINES, "switch_off", at(0, 2))
    unchanged_except(LINES, both.replace("  # - p.h", "  - p.h"), {3}, ["  # - p.a * (chooser.x == 1)   # first"])
    assert off_in(tmp_path, both) == [("p.a * (chooser.x == 1)", "first", -1), (*held[:2], -1), ("p.h * near", "", 0)]
    assert edit_lines(both, "switch_on", at(0, 2)) == LINES
    assert edit_lines(LINES, "delete_off", at(0)) == LINES.replace(
        "  # - p.b[alt] * (chooser.y == 2)   # Two of them\n", ""
    )
    bare = "utilities:\n- p.a\n- p.b"  # its last line has no end
    for n, written in enumerate(("utilities:\n# - p.a\n- p.b", "utilities:\n- p.a\n# - p.b")):
        assert edit_lines(bare, "switch_off", at(n)) == written
        assert edit_lines(written, "switch_on", at(0)) == bare


def test_a_comment_is_a_term_that_is_switched_off_when_it_can_be_nothing_else(tmp_path):
    for comment, reads in (
        ("# - p.c * od.TIME  # why", "p.c * od.TIME"), ("#- od.TIME > 30", "od.TIME > 30"), ("#   - near", "near"),
        ("# - cost", None), ("# - see p.c", None), ("# p.c * od.TIME", None), ("# - the terms: p.c, p.d", None),
        ("# - [p.c, p.d]", None), ("# -", None), ("# - p.c * (od.TIME", None),
    ):  # fmt: skip
        text = LINES.replace("  # What it costs", f"  {comment}")
        assert [t for t, _, _ in off_in(tmp_path, text)][1:] == ([reads] if reads else []), comment
    below = LINES.replace("  # What it costs", "  # - p.c * od.TIME\n  #   it was not significant")
    assert ("p.c * od.TIME", "", 0) in off_in(tmp_path, below)  # with a sentence under it, which is none of its lines


def test_terms_move_with_all_of_their_lines_and_the_others_stay_as_they_are():
    first, off, why, *cost, last = LINES.splitlines(keepends=True)[2:10]
    top, end = LINES[: LINES.index(first)], LINES[LINES.index("attributes") :]

    def moved(*terms: int, **to) -> str:
        return edit_lines(LINES, "move_terms", at(*terms), **to)

    assert moved(2, beside=0) == "".join([top, last, first, off, why, *cost, end])
    assert moved(0, beside=1, after=True) == "".join([top, off, why, *cost, first, last, end])
    assert moved(0, 2, beside=1) == "".join([top, off, why, first, last, *cost, end])
    assert moved(1, beside=0, after=True) == "".join([top, first, *cost, off, why, last, end])
    assert edit_lines("utilities:\n- p.a\n- p.b", "move_terms", at(1), beside=0) == "utilities:\n- p.b\n- p.a"


def test_lines_that_cannot_be_changed_as_asked_are_refused():
    alone = "utilities:\n  - p.a\n  - fixed\n"
    for text, op, terms, more, why in (
        (LINES, "switch_off", at(0, 1, 2), {}, "at least one term"),
        (alone, "switch_off", at(1), {}, "would read as a remark"),
        (LINES, "switch_off", at(3), {}, "no term 4"),
        (LINES, "switch_on", at(1), {}, "no term 2"),
        (LINES, "switch_off", [{"index": 0, "expect": "p.a"}], {}, "changed since"),
        (LINES, "switch_off", [], {}, "no term was named"),
        (LINES, "move_terms", at(1), {"beside": 1}, "not there any more"),
        (LINES, "move_terms", at(1), {}, "not there any more"),
        ("utilities: [p.a, p.b]\n", "switch_off", at(0), {}, "a line of its own"),
    ):
        with pytest.raises(EditError, match=why):
            edit_lines(text, op, terms, **more)


def test_row_edits_change_one_line():
    out = edit_rows(CSV, "set_cells", 4, "b_cost", {"value": "-0.75"})
    assert out == CSV.replace("b_cost,,-0.5,", "b_cost,,-0.75,")
    out = edit_rows(CSV, "add_rows", None, None, {"name": "b_time", "value": "-0.02"})
    assert out == CSV + "b_time,,-0.02,,,\n"
    out = edit_rows(CSV, "delete_row", 3, "asc", {})
    assert out == CSV.replace("asc,,,,1.0,\n", "")


def test_a_value_for_a_column_the_csv_lacks_adds_it_before_note_and_keeps_comment_rows():
    out = edit_rows(CSV, "set_cells", 3, "asc", {"c": "2"})
    assert out.splitlines() == [
        "name,index,value,a,b,c,note", "# a comment", "asc,,,,1.0,2,", "b_cost,,-0.5,,,,per dollar",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "note", ['"per dollar\nof 2015"', '"per dollar\n# of 2015"', '"per dollar\u2028of 2015"', 'per dollar\n# say,"so']
)
def test_a_row_below_a_note_with_a_line_break_is_edited_as_any_other(tmp_path, note):
    """Alt+Enter in a cell of Excel: a run reads the two lines of the note as one row. A quote in a comment opens none."""
    file = tmp_path / "m.csv"
    text = CSV.replace("per dollar", note) + "b_time,,,-0.02,,\n"
    file.write_text(text, encoding="utf-8")
    was, (*_, row) = load_coefficients(file), read_rows(file)[1]
    assert row.key == "b_time"

    out = edit_rows(text, "set_cells", row.line, row.key, {"c": "2"})  # a column that the CSV lacks
    file.write_text(out, encoding="utf-8")
    new = load_coefficients(file).join(was, on=["name", "index", "value", "alt"], how="anti")
    assert new.rows() == [("b_time", "", 2.0, "c")]
    (change,) = changes_between(text, out, ".csv")
    assert (change.name, change.now) == ("b_time", "2")
    assert edit_rows(text, "delete_row", row.line, row.key, {}) == text.removesuffix("b_time,,,-0.02,,\n")
    out = edit_rows(text, "set_cells", row.line, row.key, {"a": "-0.03"})
    assert out == text.replace("-0.02", "-0.03")
    assert without(text, out, ".csv", [c.id for c in changes_between(text, out, ".csv")]) == text


def test_many_cells_are_set_at_once_or_none_of_them():
    row = {"line": 3, "expect": "asc"}
    cells = [{**row, "column": c, "value": v} for c, v in (("a", ""), ("b", "1.5"), ("c", "2"))]
    cells.append({"line": 4, "expect": "b_cost", "column": "value", "was": "-0.5", "value": "-0.75"})
    out = edit_cells(CSV, cells)
    one_by_one = CSV
    for cell in cells:
        one_by_one = edit_cells(one_by_one, [cell])
    assert out == one_by_one
    assert out.splitlines() == [
        "name,index,value,a,b,c,note", "# a comment", "asc,,,,1.5,2,", "b_cost,,-0.75,,,,per dollar",
    ]  # fmt: skip
    with pytest.raises(EditError, match="it is -0.5 now, not -0.4"):
        edit_cells(CSV, [*cells[:3], {**cells[3], "was": "-0.4"}])


def test_row_edits_that_cannot_be_made_are_refused():
    for op, line, expect, values, why in (
        ("set_cells", 4, "b_cost", {"value": "cheap"}, "not a number"),
        ("set_cells", 4, "b_cost", {"value": "inf"}, "finite"),
        ("set_cells", 4, "asc", {"value": "1"}, "changed since"),
        ("set_cells", 4, "b_cost", {"name": "b_price"}, "rename"),
        ("add_rows", None, None, {"name": "asc"}, "already has a row asc"),
        ("add_rows", None, None, {"name": "2x"}, "not a coefficient name"),
        ("delete_row", 9, None, {}, "no row on line 9"),
        # which Python would read, and a run would not
        *(("set_cells", 4, "b_cost", {"value": v}, "not a number") for v in ("1_000", "\u0663", "1e", "0x1")),
    ):
        with pytest.raises(EditError, match=why):
            edit_rows(CSV, op, line, expect, values)


@pytest.fixture
def child(tmp_path):
    """A project that extends a copy of the city and owns none of its files."""
    copy_city(tmp_path / "city")
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text("name: child\nextends: ../city\n")
    return tmp_path


def test_a_number_that_changed_since_the_page_read_it_is_not_replaced(child):
    out = edit_rows(CSV, "set_cells", 4, "b_cost", {"value": "-0.75"}, was="-0.5")
    assert out == CSV.replace("b_cost,,-0.5,", "b_cost,,-0.75,")
    with pytest.raises(EditError, match="it is -0.5 now, not -0.4. -0.75 was not written"):
        edit_rows(CSV, "set_cells", 4, "b_cost", {"value": "-0.75"}, was="-0.4")
    with pytest.raises(EditError, match="it is -0.5 now, not blank"):
        edit_rows(CSV, "set_cells", 4, "b_cost", {"value": "-0.75"}, was="")

    ws = Workspace(child / "city")
    row = next(r for r in ws.step("travel.tour_mode")["model"]["rows"] if r["name"] == "b_cost")
    cell = {"line": row["line"], "expect": "b_cost", "column": "value", "was": row["values"]["value"]}
    ws.edit("travel.tour_mode", None, "set_cells", {"cells": [{**cell, "value": "-7"}]})
    csv = child / "city" / "packages" / "travel" / "models" / "tour_mode.csv"
    before = csv.read_text()
    with pytest.raises(EditError, match="it is -7 now"):  # what a page that has not read the -7 yet sends
        ws.edit("travel.tour_mode", None, "set_cells", {"cells": [{**cell, "value": "-8"}]})
    assert csv.read_text() == before


def test_a_term_and_the_rows_of_its_new_coefficient_are_one_edit(child):
    ws = Workspace(child / "child")
    own = child / "child" / "packages"
    rows = [{"name": "b_new", "train": "0", "bus": "0"}]
    with pytest.raises(EditError, match="one term"):  # a term that is refused leaves no row behind
        ws.edit("travel.tour_mode", None, "add_term", {"text": "p.b_new[alt] * a + p.b * c", "rows": rows})
    with pytest.raises(EditError):  # and rows that are refused leave no term
        ws.edit("travel.tour_mode", None, "add_term", {"text": "p.b_new[alt]", "rows": [{"name": "b_new", "bus": "x"}]})
    assert not own.exists()

    got = ws.edit("travel.tour_mode", None, "add_term", {"text": "p.b_new[alt] * hh.cars", "rows": rows})
    model = got["step"]["model"]
    row = next(r for r in model["rows"] if r["name"] == "b_new")
    assert model["terms"][-1]["missing"] == [] and (row["values"]["train"], row["values"]["bus"]) == ("0", "0")
    assert ws.step("travel.tour_mode")["problems"] == []

    ws.undo({"all": True})
    assert not own.exists()


def test_an_edit_does_not_parse_the_models_that_it_leaves_as_they_are(tmp_path, monkeypatch):
    """A project has some fifty of them, and the answer to every typed number would wait for it."""
    ws = Workspace(copy_with_destination(tmp_path / "city"))
    ws.state()
    parsed, load = [], yaml.load
    monkeypatch.setattr(yaml, "load", lambda text, *a, **k: parsed.append(text) or load(text, *a, **k))
    cell = {"line": 5, "expect": "b_cost", "column": "value", "value": "-0.9"}
    assert ws.edit("travel.tour_mode", None, "set_cells", {"cells": [cell]})["changes"]["total"] == 1
    assert any("model: tour_mode" in text for text in parsed)
    assert not any("model: tour_destination" in text for text in parsed)


def test_a_starters_files_are_never_written_and_undo_all_takes_away_what_the_edits_added(child):
    """A number goes in a CSV of the changed rows, which project.yaml names; a term in a copy of the spec."""
    root, starter = child / "child", child / "city" / "packages" / "travel" / "models"
    ws = Workspace(root)
    before, project = {p.name: p.read_text() for p in starter.iterdir()}, (root / "project.yaml").read_text()
    model = ws.step("travel.tour_mode")["model"]
    assert not (model["owned"] or model["coefficients_owned"])
    assert model["numbers_go_to"] == "coefficients/tour_mode.csv"
    row = next(r for r in model["rows"] if r["name"] == "b_cost")

    cell = {"line": row["line"], "expect": "b_cost", "column": "value", "value": "-9"}
    got = ws.edit("travel.tour_mode", None, "set_cells", {"cells": [cell]})
    assert (root / "coefficients" / "tour_mode.csv").read_text() == "name,index,value\nb_cost,,-9\n"
    assert (root / "project.yaml").read_text() == project + (
        "\ncoefficients:\n  tour_mode: coefficients/tour_mode.csv\n"
    )
    assert not (root / "packages").exists() and not got["step"]["model"]["coefficients_owned"]
    (group,) = got["changes"]["groups"]
    assert group["files"] == ["coefficients/tour_mode.csv"]
    assert [(c["kind"], c["name"], c["was"], c["now"]) for c in group["items"]] == [("number", "b_cost", "-0.35", "-9")]

    term = got["step"]["model"]["terms"][0]["text"]
    got = ws.edit("travel.tour_mode", None, "set_term", {"index": 0, "expect": term, "text": term + " * 2"})
    assert [p.name for p in (root / "packages" / "travel" / "models").iterdir()] == ["tour_mode.yaml"]  # only the spec
    assert got["step"]["model"]["owned"] and ws.step("travel.tour_mode")["problems"] == []
    assert {p.name: p.read_text() for p in starter.iterdir()} == before

    (term,) = [c["id"] for g in ws.changes()["groups"] for c in g["items"] if c["kind"] == "term"]
    ws.undo({"items": [term]})  # the copy goes, the number stays
    assert not (root / "packages").exists() and ws.changes()["total"] == 1
    ws.undo({"all": True})
    assert [p.name for p in root.iterdir()] == ["project.yaml"] and (root / "project.yaml").read_text() == project


def test_an_edit_in_a_project_that_owns_the_file_writes_it_in_place(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    before = spec.read_text()
    ws.edit("travel.tour_mode", None, "delete_term", {"index": 5})
    assert spec.read_text() != before and len(ws.step("travel.tour_mode")["model"]["terms"]) == 5
    ws.undo({"all": True})
    assert spec.read_text() == before


def test_a_term_whose_name_stands_under_labels_can_be_switched_off(tmp_path):
    """Else the model would not load: `labels:` stays as it is, for when the term is switched on again."""
    root = copy_city(tmp_path / "city")
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text() + "labels: {passes: [transit_pass]}\n")
    ws = Workspace(root)
    ws.edit("travel.tour_mode", None, "switch_off", {"terms": [{"index": 3}]})
    assert "  # - p.b_pass * transit_pass\n" in spec.read_text() and "passes: [transit_pass]" in spec.read_text()
    assert ws.step("travel.tour_mode")["problems"] == []


def test_a_spec_that_names_neither_itself_nor_its_csv_is_shown_and_edited_as_one_that_does(tmp_path):
    """model: and coefficients: are the file's own name, as the starters leave them."""
    root = copy_city(tmp_path / "city")
    models = root / "packages" / "travel" / "models"
    spec, csv = models / "tour_mode.yaml", models / "tour_mode.csv"
    lines = spec.read_text().splitlines(keepends=True)
    bare = "".join(x for x in lines if not x.startswith(("model:", "coefficients:")))
    assert len(lines) - len(bare.splitlines()) == 2
    spec.write_text(bare)
    ws = Workspace(root)
    model = ws.step("travel.tour_mode")["model"]
    assert model["coefficients_shown"] == "packages/travel/models/tour_mode.csv" and model["coefficients_owned"]
    row = next(r for r in model["rows"] if r["name"] == "b_cost")
    cell = {"line": row["line"], "expect": "b_cost", "column": "value", "value": "-9"}
    got = ws.edit("travel.tour_mode", None, "set_cells", {"cells": [cell]})
    assert "\nb_cost,,-9," in csv.read_text() and spec.read_text() == bare
    assert [c["name"] for g in got["changes"]["groups"] for c in g["items"]] == ["b_cost"]


@pytest.fixture
def app(tmp_path):
    server = App(Workspace(copy_city(tmp_path / "city")), 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def post(app, path, body, token="t0ken", kind="application/json"):
    data = json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}{path}", data=data, method="POST")
    req.add_header("Content-Type", kind)
    req.add_header("X-Token", token)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def test_edits_over_http_need_the_token_and_json_and_a_bad_edit_is_a_conflict(app):
    edit = {"step": "travel.tour_mode", "op": "delete_term", "index": 5}
    assert post(app, "/api/edit", edit, token="nope")[0] == 403
    assert post(app, "/api/edit", edit, kind="text/plain")[0] == 415  # a form from another page cannot send this
    status, body = post(app, "/api/edit", {**edit, "index": 99})
    assert status == 409 and "no term 100" in body
    status, body = post(app, "/api/edit", edit)
    assert status == 200 and len(body["step"]["model"]["terms"]) == 5 and body["changes"]
    assert post(app, "/api/undo", {})[0] == 409  # it says which
    status, body = post(app, "/api/undo", {"all": True})
    assert status == 200 and body["changes"]["total"] == 0


@pytest.mark.slow  # reads the whole MTC starter
def test_a_term_added_to_a_starters_spec_leaves_the_specs_it_names_where_they_are(tmp_path):
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n")
    ws = Workspace(tmp_path)
    step, sample = "activitysim.trip_destination", "trip_destination_sample.yaml"
    names = [f["file"] for f in ws.step(step)["files"]]
    got = ws.edit(step, None, "add_term", {"text": "p.b_new * od.DIST"})["step"]
    assert got["error"] is None and got["model"]["owned"] and [f["file"] for f in got["files"]] == names
    assert not any("cannot load" in p or "No such file" in p for p in got["problems"])
    models = tmp_path / "packages" / "activitysim" / "models"
    assert [p.name for p in models.glob("*.yaml")] == ["trip_destination.yaml"]
    shown = ws.step(step, sample)
    assert shown["error"] is None and shown["model"]["terms"] and not shown["model"]["owned"]
    ws.edit(step, sample, "add_term", {"text": "p.b_new * od.DIST"})  # its own copy is the one the run reads
    assert ws.step(step, sample)["model"]["owned"] and (models / sample).exists()


def test_a_number_and_a_row_of_every_starters_coefficients_can_be_edited():
    """Each as the run reads it: some have comments above the header."""
    starters = Path(choicegraph.__file__).parent / "extensions"
    found = 0
    for path in sorted(starters.glob("*/projects/*/packages/*/models/*.csv")):
        text = path.read_text()
        columns, rows = read_rows(path)
        named = [r for r in rows if r.name]
        if "value" not in columns or not named:
            continue
        found += 1
        row = named[0]
        column = next(c for c, v in row.values.items() if v)
        out = edit_rows(text, "set_cells", row.line, row.key, {column: "0.123"})
        assert [(c.kind, c.name, c.now) for c in changes_between(text, out, ".csv")] == [("number", row.name, "0.123")]
        assert edit_rows(text, "add_rows", None, None, {"name": "b_new", "value": "0"}).startswith(text.rstrip("\n"))
        assert len(edit_rows(text, "delete_row", row.line, row.key, {}).splitlines()) == len(text.splitlines()) - 1
    assert found > 40


def test_comments_and_blank_lines_above_the_header_stay():
    text = "# made by hand\n\n" + CSV
    out = edit_rows(text, "set_cells", 5, "asc", {"c": "2"})
    assert out.splitlines()[:4] == ["# made by hand", "", "name,index,value,a,b,c,note", "# a comment"]
    with pytest.raises(EditError, match="no row on line 3"):
        edit_rows(text, "delete_row", 3, None, {})


def test_an_edit_the_project_does_not_load_with_is_taken_back_at_once_and_says_why(child):
    ws = Workspace(child / "child")
    project = child / "child" / "project.yaml"
    ws.edit("travel.tour_mode", None, "delete_term", {"index": 5})
    was = project.read_text()
    with pytest.raises(EditError, match="would not load, so nothing was written: .*no shadow_pricing: block"):
        ws.edit("travel.tour_mode", None, "set_setting", {"key": "shadow_pricing", "value": "{method: expected}"})
    assert project.read_text() == was and ws.project()["error"] is None
    assert ws.changes()["total"] == 1  # the edit before it is still there to undo
    ws.undo({"all": True})
    assert ws.changes()["total"] == 0


def test_a_revert_the_project_does_not_load_with_is_refused_and_changes_nothing(tmp_path):
    root = copy_city(tmp_path / "city")
    package = root / "packages" / "travel" / "package.yaml"
    ws = Workspace(root)
    ws.edit("travel.accessibility", None, "take_out_step", {})
    said = {"python": "steps.accessibility", "after": "make_tours", "reads": ["zones"], "writes": ["travel.logsum"]}
    project = root / "project.yaml"  # where a person puts the step in again
    project.write_text(project.read_text() + f"steps:\n  travel.accessibility: {said}\n")
    held = package.read_text()
    (item,) = ws.changes()["groups"][0]["items"]
    with pytest.raises(EditError, match="would not load, so nothing was taken back: .*accessibility"):
        ws.undo({"items": [item["id"]]})
    assert package.read_text() == held and ws.project()["error"] is None and ws.changes()["total"] == 1
