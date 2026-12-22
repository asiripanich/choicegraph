"""`choicegraph ui` and files that others write too: line ends and marks are kept, and an undo keeps their changes."""

import threading
import time

import pytest

from choicegraph.ui import files
from choicegraph.ui.edits import EditError, edit_rows, edit_terms
from choicegraph.ui.model import read_rows
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

STEP = "travel:tour_mode"
CSV = "packages/travel/models/tour_mode.csv"
SPEC = "packages/travel/models/tour_mode.yaml"


@pytest.fixture
def ws(tmp_path):
    return Workspace(copy_city(tmp_path / "city"))


def set_cost(ws: Workspace, value: str) -> dict:
    row = next(r for r in ws.step(STEP)["model"]["rows"] if r["name"] == "b_cost")
    return ws.edit(STEP, None, "set_cell", {"line": row["line"], "expect": "b_cost", "values": {"value": value}})


@pytest.mark.parametrize("mark", ["", files.MARK])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_an_edit_changes_one_line_of_the_file_whatever_its_line_ends_and_mark(ws, end, mark):
    path = ws.root / CSV
    was = (mark + path.read_text().replace("\n", end)).encode()
    path.write_bytes(was)
    got = set_cost(ws, "-9")
    now = path.read_bytes()
    assert [a != b for a, b in zip(was.split(b"\n"), now.split(b"\n"), strict=True)].count(True) == 1
    assert now.count(b"\r\n") == was.count(b"\r\n") and now.startswith(mark.encode())
    assert [d["sign"] for d in got["changes"][0]["lines"]] == ["-", "+"]
    assert all(r["name"] for r in got["step"]["model"]["rows"])  # the mark is not part of the first column's name
    assert not any(t["missing"] for t in got["step"]["model"]["terms"])
    ws.undo()
    assert path.read_bytes() == was


def test_lines_that_end_two_ways_stay_as_they_are_and_new_ones_end_as_most_do():
    was = "a\r\nb\nc\r\nd\r\n"
    assert files.as_was(was, "a\nb\nC\nnew\nd\n") == "a\r\nb\nC\r\nnew\r\nd\r\n"


def test_a_comment_after_a_term_stays_when_the_term_changes():
    spec = "utilities:\n  - p.a * chooser.x   # per x\n  - >-  # why\n    p.b *\n    chooser.y\n  - p.c * where(z == '#1', 1, 0)\n"
    out = edit_terms(spec, "set_term", 0, "p.a * chooser.x2", expect=None)
    assert "  - p.a * chooser.x2   # per x\n" in out
    out = edit_terms(out, "set_term", 1, "p.b * chooser.y2", expect=None)
    assert "  - p.b * chooser.y2  # why\n" in out
    out = edit_terms(out, "set_term", 2, "p.c", expect=None)
    assert out.endswith("  - p.c\n")  # a # inside quoted text is no comment


def test_a_bracket_inside_quoted_text_is_text():
    out = edit_terms("utilities:\n  - p.a\n", "set_term", 0, "p.a * (chooser.x == 'b)')", expect=None)
    assert "(chooser.x == 'b)')" in out


def test_a_rows_other_cells_stay_as_they_were_written():
    text = 'name,index,value,a,note\nx,"",1,"","a, b"\n'
    assert edit_rows(text, "set_cell", 2, "x", {"value": "2"}) == 'name,index,value,a,note\nx,"",2,"","a, b"\n'
    assert edit_rows(text, "set_cell", 2, "x", {"b": "3"}) == 'name,index,value,a,b,note\nx,"",1,"",3,"a, b"\n'


def test_undo_takes_back_the_apps_lines_and_keeps_a_row_added_by_hand(ws):
    path = ws.root / CSV
    was = path.read_text()
    set_cost(ws, "-9")
    path.write_text(path.read_text() + "b_hand,,1,,,\n")
    assert ws.undo()["changes"] == []  # what is left is the person's, not the app's
    assert path.read_text() == was + "b_hand,,1,,,\n"

    set_cost(ws, "-9")
    set_cost(ws, "-8")
    path.write_text(path.read_text() + "b_hand2,,1,,,\n")
    got = ws.undo(everything=True)
    assert path.read_text() == was + "b_hand,,1,,,\nb_hand2,,1,,,\n" and got["kept"] == []


def test_undo_is_refused_when_the_same_line_was_changed_by_hand(ws):
    path = ws.root / CSV
    set_cost(ws, "-9")
    text = path.read_text().replace("-9", "-7")
    path.write_text(text)
    with pytest.raises(EditError, match="changed outside the app since this edit"):
        ws.undo()
    got = ws.undo(everything=True)
    assert path.read_text() == text and len(got["kept"]) == 1 and got["undone"] == []
    path.unlink()
    with pytest.raises(EditError, match="deleted outside the app"):
        ws.undo()


def test_an_undo_that_would_leave_a_yaml_line_without_its_parent_is_refused():
    before = "name: x\nconstants:\n  a: 1\n"
    after = before + "steps:\n  p.a: null\n"
    assert files.put_back(before, after, after + "  p.b: null\n", apart=True) is None  # p.b would hang under constants
    assert files.put_back(before, after, "# mine\n" + after, apart=True) == "# mine\n" + before


def test_a_copy_edited_by_hand_stays_when_the_edit_that_made_it_is_undone(tmp_path):
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    ws = Workspace(child)
    set_cost(ws, "-9")
    copy = child / CSV
    copy.write_text(copy.read_text() + "b_hand,,1,,,\n")
    ws.undo()
    assert copy.read_text() == (tmp_path / "city" / CSV).read_text() + "b_hand,,1,,,\n"


def test_edits_sent_at_once_are_all_kept(ws):
    rows = [r for r in ws.step(STEP)["model"]["rows"] if r["values"]["value"]][:4]
    assert len(rows) > 1

    def one(k: int) -> None:
        ws.edit(
            STEP, None, "set_cell", {"line": rows[k]["line"], "expect": rows[k]["key"], "values": {"value": f"{k}.5"}}
        )

    threads = [threading.Thread(target=one, args=(k,)) for k in range(len(rows))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = {r.key: r.values["value"] for r in read_rows(ws.root / CSV)[1]}
    assert [got[r["key"]] for r in rows] == [f"{k}.5" for k in range(len(rows))]


def test_a_file_that_is_not_yaml_is_named_with_its_line_and_the_project_reads_again_once_it_is(ws):
    path = ws.root / SPEC
    text = path.read_text()
    path.write_text(text + "oops: [1,\n")
    time.sleep(0.01)
    said = ws.project()["error"]
    assert said.startswith(SPEC + ":")
    got = ws.step(STEP)
    assert got["error"] == said and got["unread"]
    path.write_text(text)
    assert ws.project()["error"] is None and ws.step(STEP)["error"] is None


def test_rows_that_project_yaml_changes_are_shown_as_the_run_reads_them_and_not_edited(ws):
    (ws.root / "rows.csv").write_text("name,value\nb_cost,-0.7\n")
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + "coefficients: {tour_mode: rows.csv}\n")
    model = ws.step(STEP)["model"]
    assert [r["values"]["value"] for r in model["rows"] if r["name"] == "b_cost"] == ["-0.7"]
    assert model["coefficients_changed"] and model["coefficients_shown"] == CSV and model["coefficients_owned"]
    with pytest.raises(EditError, match="coefficients: in project.yaml"):
        set_cost(ws, "-9")
