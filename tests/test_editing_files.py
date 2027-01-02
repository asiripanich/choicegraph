"""`choicegraph ui` and files that others write too: line ends and marks are kept, and an undo keeps their changes."""

import threading
import time

import pytest

from choicegraph.core.editing import files
from choicegraph.core.editing.spec_edits import EditError, edit_rows, edit_terms
from choicegraph.core.editing.spec_reader import read_rows
from choicegraph.errors import SpecError
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

STEP = "travel.tour_mode"
CSV = "packages/travel/models/tour_mode.csv"
SPEC = "packages/travel/models/tour_mode.yaml"


@pytest.fixture
def ws(tmp_path):
    return Workspace(copy_city(tmp_path / "city"))


def set_cost(ws: Workspace, value: str) -> dict:
    row = next(r for r in ws.step(STEP)["model"]["rows"] if r["name"] == "b_cost")
    return ws.edit(
        STEP,
        None,
        "set_cells",
        {"cells": [{"line": row["line"], "expect": "b_cost", "column": "value", "value": value}]},
    )


@pytest.mark.parametrize("end, mark", [("\n", ""), ("\r\n", files.MARK)], ids=["as on Linux", "as on Windows"])
def test_an_edit_changes_one_line_of_the_file_whatever_its_line_ends_and_mark(ws, end, mark):
    path = ws.root / CSV
    was = (mark + path.read_text().replace("\n", end)).encode()
    path.write_bytes(was)
    got = set_cost(ws, "-9")
    now = path.read_bytes()
    assert [a != b for a, b in zip(was.split(b"\n"), now.split(b"\n"), strict=True)].count(True) == 1
    assert now.count(b"\r\n") == was.count(b"\r\n") and now.startswith(mark.encode())
    assert got["changes"]["total"] == 1
    assert all(r["name"] for r in got["step"]["model"]["rows"])  # the mark is not part of the first column's name
    assert not any(t["missing"] for t in got["step"]["model"]["terms"])
    ws.undo({"all": True})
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
    out = edit_terms("utilities:\n  - p.a *\t\n    chooser.x  # per x\n", "set_term", 0, "p.a", expect=None)
    assert out == "utilities:\n  - p.a  # per x\n"  # a tab at the end of a line, as a run reads it


def test_a_bracket_inside_quoted_text_is_text():
    out = edit_terms("utilities:\n  - p.a\n", "set_term", 0, "p.a * (chooser.x == 'b)')", expect=None)
    assert "(chooser.x == 'b)')" in out


def test_a_rows_other_cells_stay_as_they_were_written():
    text = 'name,index,value,a,note\nx,"",1,"","a, b"\n'
    assert edit_rows(text, "set_cells", 2, "x", {"value": "2"}) == 'name,index,value,a,note\nx,"",2,"","a, b"\n'
    assert edit_rows(text, "set_cells", 2, "x", {"b": "3"}) == 'name,index,value,a,b,note\nx,"",1,"",3,"a, b"\n'


def test_undo_takes_back_the_apps_lines_and_keeps_a_row_added_by_hand(ws):
    path = ws.root / CSV
    was = path.read_text()
    set_cost(ws, "-9")
    path.write_text(path.read_text() + "b_hand,,1,,,\n")
    assert ws.undo({"all": True})["changes"]["total"] == 0  # what is left is the person's, not the app's
    assert path.read_text() == was + "b_hand,,1,,,\n"

    set_cost(ws, "-9")
    set_cost(ws, "-8")
    path.write_text(path.read_text() + "b_hand2,,1,,,\n")
    ws.undo({"all": True})
    assert path.read_text() == was + "b_hand,,1,,,\nb_hand2,,1,,,\n"


@pytest.mark.parametrize("was, now", [(b"\n", b"\r\n"), (b"\r\n", b"\n")], ids=["to Windows' ends", "from them"])
def test_undo_keeps_a_row_added_by_a_program_that_ends_every_line_anew(ws, was, now):
    path = ws.root / CSV
    path.write_bytes(before := path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", was))
    set_cost(ws, "-9")
    path.write_bytes(path.read_bytes().replace(was, now) + b"b_hand,,1,,," + now)
    assert ws.changes()["total"] == 1
    ws.undo({"all": True})
    assert path.read_bytes() == before.replace(was, now) + b"b_hand,,1,,," + now


def test_a_change_undone_from_an_old_list_is_refused_and_a_number_changed_again_by_hand_goes_back_too(ws):
    path = ws.root / CSV
    was = path.read_text()
    (item,) = set_cost(ws, "-9")["changes"]["groups"][0]["items"]
    path.write_text(was)
    with pytest.raises(EditError, match="not there any more"):
        ws.undo({"items": [item["id"]]})
    set_cost(ws, "-9")
    path.write_text(path.read_text().replace("-9", "-7"))
    (item,) = ws.changes()["groups"][0]["items"]
    assert (item["was"], item["now"]) == ("-0.35", "-7")  # what the file held before the app wrote it
    ws.undo({"items": [item["id"]]})
    assert path.read_text() == was


def test_an_undo_that_would_leave_a_yaml_line_without_its_parent_is_refused():
    before = "name: x\nconstants:\n  a: 1\n"
    after = before + "steps:\n  p.a: null\n"
    assert files.put_back(before, after, after + "  p.b: null\n", apart=True) is None  # p.b would hang under constants
    assert files.put_back(before, after, "# mine\n" + after, apart=True) == "# mine\n" + before


def test_a_line_that_moved_is_carried_whole_or_not_at_all():
    was, after = "a\nb\nc\nd\ne\nf\n", "b\nc\nd\na\ne\nf\n"  # the app moved a
    beside = "b\nd\na\nc\ne\nf\n"  # by hand: c to right after a
    assert files.carried(was, after, beside, apart=True) == (was, after)
    apart = "b\nc\nd\na\nf\ne\n"
    assert files.carried(was, after, apart, apart=False) == ("a\nb\nc\nd\nf\ne\n", apart)


def test_a_copy_edited_by_hand_stays_when_the_edit_that_made_it_is_undone(tmp_path):
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    ws = Workspace(child)
    ws.edit(STEP, None, "add_rows", {"rows": [{"name": "b_new", "value": "1"}]})
    copy = child / CSV
    copy.write_text(copy.read_text() + "b_hand,,1,,,\n")
    ws.undo({"all": True, "made_here": True})
    assert copy.read_text() == (tmp_path / "city" / CSV).read_text() + "b_hand,,1,,,\n"


def test_edits_sent_at_once_are_all_kept(ws):
    rows = [r for r in ws.step(STEP)["model"]["rows"] if r["values"]["value"]][:4]
    assert len(rows) > 1

    def one(k: int) -> None:
        cell = {"line": rows[k]["line"], "expect": rows[k]["key"], "column": "value", "value": f"{k}.5"}
        ws.edit(STEP, None, "set_cells", {"cells": [cell]})

    threads = [threading.Thread(target=one, args=(k,)) for k in range(len(rows))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = {r.key: r.values["value"] for r in read_rows(ws.root / CSV)[1]}
    assert [got[r["key"]] for r in rows] == [f"{k}.5" for k in range(len(rows))]


@pytest.mark.parametrize("wrong, why", [("oops: [1,\n", ""), ("model: tour_mode\n", "'model' is written twice")])
def test_a_file_that_is_not_yaml_is_named_with_its_line_and_the_project_reads_again_once_it_is(ws, wrong, why):
    path = ws.root / SPEC
    text = path.read_text()
    path.write_text(text + wrong)
    time.sleep(0.01)
    said = ws.project()["error"]
    assert said.startswith(SPEC + ":") and why in said
    got = ws.step(STEP)
    assert got["error"] == said and got["unread"]
    path.write_text(text)
    assert ws.project()["error"] is None and ws.step(STEP)["error"] is None


@pytest.mark.parametrize("given, file", [("rows.csv", "rows.csv"), ("{b_cost: -0.7}", "project.yaml")])
def test_numbers_that_project_yaml_changes_are_shown_as_the_run_reads_them_and_edited_there(ws, given, file):
    (ws.root / "rows.csv").write_text("name,value\nb_cost,-0.7\n")
    project = ws.root / "project.yaml"
    project.write_text(project.read_text() + f"coefficients: {{tour_mode: {given}}}\n")
    before = {name: (ws.root / name).read_text() for name in ("rows.csv", "project.yaml", CSV)}
    model = ws.step(STEP)["model"]
    assert [r["values"]["value"] for r in model["rows"] if r["name"] == "b_cost"] == ["-0.7"]
    assert model["coefficients_changed"] == [{"file": file, "rows": 1}]
    assert model["coefficients_shown"] == CSV and model["coefficients_owned"]
    set_cost(ws, "-9")
    before[file] = before[file].replace("-0.7", "-9")
    assert {name: (ws.root / name).read_text() for name in before} == before


def test_a_write_that_fails_leaves_the_files_as_they_were_and_no_other_file(ws, monkeypatch):
    before = {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()}

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(files.os, "fsync", full)
        with pytest.raises(OSError, match="No space"):
            set_cost(ws, "-9")
    assert {p: p.read_bytes() for p in ws.root.rglob("*") if p.is_file()} == before
    assert ws.changes()["total"] == 0
    assert set_cost(ws, "-9")["changes"]["total"] == 1


def test_a_revert_of_two_files_that_fails_at_the_second_puts_the_first_back(ws, monkeypatch):
    set_cost(ws, "-9")
    ws.edit(STEP, None, "delete_term", {"index": 0})
    held, write, wrote = {n: (ws.root / n).read_bytes() for n in (CSV, SPEC)}, files.write, []

    def second_fails(path, text: str) -> None:
        wrote.append(path)
        if len(wrote) == 2:
            raise OSError(28, "No space left on device")
        write(path, text)

    with monkeypatch.context() as m:
        m.setattr(files, "write", second_fails)
        with pytest.raises(OSError, match="No space"):
            ws.undo({"all": True})
    assert {n: (ws.root / n).read_bytes() for n in (CSV, SPEC)} == held
    assert ws.changes()["total"] == 2 and not ws.changes()["can_bring_back"]


def test_a_written_file_keeps_its_mode_and_a_link_leads_to_the_same_file(tmp_path):
    real, link = tmp_path / "real.csv", tmp_path / "link.csv"
    real.write_text("a\n")
    real.chmod(0o640)
    mode = real.stat().st_mode  # Windows has no 640
    link.symlink_to(real)
    files.write(link, "b\n")
    assert link.is_symlink() and real.read_text() == "b\n" and real.stat().st_mode == mode
    assert sorted(p.name for p in tmp_path.iterdir()) == ["link.csv", "real.csv"]


def test_a_file_that_is_read_only_is_refused_by_name_and_stays(ws, monkeypatch):
    path = ws.root / CSV
    path.chmod(0o444)
    was, access = path.read_bytes(), files.os.access
    # as for a person: the superuser, whom tests may run as, may write any file
    monkeypatch.setattr(files.os, "access", lambda p, how: access(p, how) and (how != files.os.W_OK or path != p))
    with pytest.raises(SpecError, match="^tour_mode.csv is read only; make it writable to change it here$"):
        set_cost(ws, "-9")
    assert path.read_bytes() == was and ws.changes()["total"] == 0
    assert not list(path.parent.glob("*.tmp"))
    ws.edit(STEP, None, "delete_term", {"index": 0})  # the spec is not locked
    assert ws.changes()["total"] == 1
