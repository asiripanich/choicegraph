"""The last edit of a model's page, of one number or of many, is taken back as a whole and made again."""

from pathlib import Path

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

MODE = "travel.tour_mode"
CHILD = "name: child\nextends: ../city   # the starter\n"


@pytest.fixture(params=["its own files", "a starter's"])
def root(tmp_path, request):
    """A project that has the files of its models, and one that extends such a project."""
    city = copy_city(tmp_path / "city")
    if request.param == "its own files":
        return city
    (tmp_path / "child").mkdir()
    (tmp_path / "child" / "project.yaml").write_text(CHILD, encoding="utf-8")
    return tmp_path / "child"


def files_in(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.suffix in (".yaml", ".csv")}


def page(ws: Workspace) -> tuple[str, str]:
    """The step and the spec that its page shows, as the page sends them with every edit."""
    return MODE, next(f["file"] for f in ws.step(MODE)["files"] if f["open"])


def edit(ws: Workspace, op: str, **args) -> dict:
    return ws.edit(*page(ws), op, args)["step"]


def turn(ws: Workspace, again: bool = False) -> dict:
    step, file = page(ws)
    return ws.undo({"last": True, "again": again, "open": {"step": step, "file": file}})["step"]


def times(ws: Workspace, by: float) -> dict:
    """Every number of the model multiplied, as one edit."""
    cells = [
        {"line": r["line"], "expect": r["key"], "column": c, "was": v, "value": f"{float(v) * by:.12g}"}
        for r in ws.step(MODE)["model"]["rows"]
        for c, v in r["values"].items()
        if v
    ]
    assert len(cells) > 8
    return edit(ws, "set_cells", cells=cells)


@pytest.mark.slow  # 1.6 s here, and up to 6 s on a slow Windows machine
def test_edits_are_taken_back_one_at_a_time_and_made_again_with_every_file_as_it_was(root):
    ws = Workspace(root)
    seen, can = [files_in(root)], []
    new = [{"name": "b_new", "train": "0", "bus": "0"}]
    for make in (
        lambda: times(ws, 0.9),
        lambda: edit(ws, "add_term", text="p.b_new[alt] * hh.cars", name="Has cars", rows=new),
        lambda: edit(ws, "set_value", path=["prepare", "derived", "old"], value="age > 80", text=True),
    ):
        step = make()
        assert (step["undo"], step["redo"]) == (True, False)
        seen.append(files_in(root))
    assert len({str(s) for s in seen}) == len(seen)  # each edit wrote something
    for was in reversed(seen[:-1]):
        step = turn(ws)
        assert files_in(root) == was
        can.append((step["undo"], step["redo"]))
    assert can == [(True, True), (True, True), (False, True)]
    for now in seen[1:]:
        step = turn(ws, again=True)
        assert files_in(root) == now
    assert (step["undo"], step["redo"]) == (True, False)


def test_after_another_edit_the_one_that_was_taken_back_does_not_come_again(root):
    ws = Workspace(root)
    before = files_in(root)
    times(ws, 0.9)
    turn(ws)
    assert ws.changes()["total"] == 0 and turn(ws)["redo"]  # nothing left to take back: nothing happens
    step = times(ws, 0.5)
    now = files_in(root)
    assert (step["undo"], step["redo"]) == (True, False)
    assert not turn(ws, again=True)["redo"] and files_in(root) == now
    ws.undo({"all": True})
    assert files_in(root) == before


def test_an_edit_is_not_taken_back_once_its_file_was_changed_by_hand(root):
    ws = Workspace(root)
    times(ws, 0.9)
    csv = next(p for p in root.rglob("tour_mode.csv"))
    csv.write_text(csv.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    now = files_in(root)
    assert not ws.step(MODE)["undo"]
    assert not turn(ws)["undo"] and files_in(root) == now


def test_a_page_that_names_no_spec_is_that_of_the_one_it_opens_with(root):
    ws = Workspace(root)
    before = files_in(root)
    step = ws.edit(MODE, None, "delete_term", {"index": 0})["step"]
    assert step["undo"] and ws.step(*page(ws))["undo"]
    ws.undo({"last": True, "open": {"step": MODE, "file": None}})
    assert files_in(root) == before


def test_an_edit_that_is_refused_is_none_and_leaves_the_one_before_as_the_last(root):
    ws = Workspace(root)
    before = files_in(root)
    times(ws, 0.9)
    with pytest.raises(EditError, match="one term"):
        edit(ws, "add_term", text="p.b_cost + p.b_time * 2")
    turn(ws)
    assert files_in(root) == before
