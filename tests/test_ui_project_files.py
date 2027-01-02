"""The Files page of the Project tab (ui/files_page.py): the project's files, the lines that differ in them, and a file
written as text (settings.set_text)."""

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.errors import SpecError
from choicegraph.ui import files_page
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

PROJECT = "extends: ../city\n# the paper's\nseed: 3\n"
SPEC = "packages/travel/models/tour_mode.yaml"


@pytest.fixture
def child(tmp_path):
    """A project that extends a copy of the city, with a copy of its mode choice and of its coefficients."""
    city = copy_city(tmp_path / "city")
    root = tmp_path / "child"
    (root / SPEC).parent.mkdir(parents=True)
    (root / SPEC).write_bytes((city / SPEC).read_bytes())
    (root / "project.yaml").write_text(PROJECT, encoding="utf-8")
    (root / "steps.py").write_text("def one():\n    pass\n", encoding="utf-8")
    for away in ("inputs/people.csv", "runs/base/project.yaml"):
        (root / away).parent.mkdir(parents=True)
        (root / away).write_text("a\n1\n", encoding="utf-8")
    return root


def write(ws: Workspace, file: str, text: str | None, **more) -> dict:
    return ws.edit("", file, "set_text", {"text": text, **more})


def seen(ws: Workspace) -> dict[str, dict]:
    return {f["file"]: f for f in files_page.listing(ws)["files"]}


def marked(ws: Workspace, file: str) -> list[tuple]:
    return [(n, text, mark) for n, text, mark in files_page.text_of(ws, file)["rows"] if mark]


def test_the_page_lists_the_files_that_make_the_project_and_the_lines_that_differ(child):
    ws = Workspace(child)
    page = files_page.listing(ws)
    assert (page["name"], page["extends"], page["error"]) == ("child", ["../city"], None)
    assert [(f["file"], f["says"], f["lines"], f["changed"]) for f in page["files"] if f["file"] != SPEC] == [
        ("project.yaml", "the project's settings", 3, 0), ("steps.py", "Python", 2, 0),
    ]  # fmt: skip
    assert seen(ws)[SPEC]["against"] == "../city" and seen(ws)[SPEC]["changed"] == 0
    assert "editor" in seen(ws)["steps.py"]["why"] and not seen(ws)["project.yaml"]["why"]

    ws.edit("", "project.yaml", "set_key", {"path": ["seed"], "value": "5"})
    ws.edit("", "project.yaml", "set_key", {"path": ["method"], "value": "monte_carlo"})
    ws.edit("", "constants.yaml", "set_key", {"path": ["fuel"], "value": "20"})
    assert {name: f["changed"] for name, f in seen(ws).items() if f["changed"]} == {
        "project.yaml": 2,
        "constants.yaml": 1,
    }
    assert seen(ws)["constants.yaml"]["new"] and not seen(ws)["project.yaml"]["new"]
    assert files_page.text_of(ws, "project.yaml")["rows"] == [
        [1, "extends: ../city", ""], [2, "# the paper's", ""],
        [None, "seed: 3", "old"], [3, "seed: 5", "new"], [4, "method: monte_carlo", "new"],
    ]  # fmt: skip
    ws.undo({"all": True})
    assert not any(f["changed"] for f in seen(ws).values()) and "constants.yaml" not in seen(ws)


def test_a_copy_of_a_starters_file_is_compared_with_the_starters_whoever_changed_it(child):
    text = (child / SPEC).read_text(encoding="utf-8")
    first, rest = text.split("\n", 1)
    (child / SPEC).write_text(rest + "# mine\n", encoding="utf-8")  # by hand, before the app
    ws = Workspace(child)
    assert marked(ws, SPEC) == [(None, first, "old"), (len(rest.splitlines()) + 1, "# mine", "new")]
    assert seen(ws)[SPEC]["changed"] == 2


def test_a_file_that_the_app_took_away_stays_listed_with_what_it_held(child):
    (child / "scenarios").mkdir()
    (child / "scenarios/free.yaml").write_text("constants: {fuel: 0}\n", encoding="utf-8")
    ws = Workspace(child)
    write(ws, "scenarios/free.yaml", None)
    free = seen(ws)["scenarios/free.yaml"]
    assert (free["lines"], free["changed"]) == (None, 1) and "Undo" in free["why"]
    assert marked(ws, "scenarios/free.yaml") == [(None, "constants: {fuel: 0}", "old")]


REFUSED = {  # the file, what is put at its end -> what is said, with the line of the new text
    "no YAML": ("project.yaml", "save: {margin\n", r"project.yaml would not read as YAML: line \d"),
    "not of its kind": ("project.yaml", "save:\n  margin: perhaps\n", "^line 5: save.margin: expected a boolean"),
    "a key that is none": ("project.yaml", "sed: 4\n", "^line 4: .*sed"),
    "what the project does not load with": (
        "project.yaml", "steps:\n  tour_mode: {after: nowhere}\n", r"would not load.*project.yaml:5: .*no step 'nowhere'",
    ),
    "what only a run reads": ("project.yaml", "sample: 0.5x\n", "^line 4: sample: takes a number"),
    "in a model": (SPEC, "filter: [1]\n", r"^line \d+: filter: "),
}  # fmt: skip


@pytest.mark.parametrize("case", REFUSED)
def test_a_text_that_does_not_load_is_refused_with_its_line_and_nothing_is_written(child, case):
    file, more, says = REFUSED[case]
    ws, before = Workspace(child), (child / file).read_bytes()
    with pytest.raises(EditError, match=says):
        write(ws, file, before.decode() + more, was=before.decode())
    assert (child / file).read_bytes() == before and not seen(ws)[file]["changed"]


def test_a_table_with_a_cell_too_many_is_refused_with_its_line(child):
    csv = "packages/travel/models/tour_mode.csv"
    text = (child.parent / "city" / csv).read_text(encoding="utf-8")
    (child / csv).write_text(text, encoding="utf-8")
    ws, header = Workspace(child), text.splitlines()[0].count(",") + 1
    bad = text + "extra" + ",1" * header + "\n"
    with pytest.raises(
        EditError, match=f"line {len(bad.splitlines())} of {csv} has {header + 1} cells, and its header has {header}"
    ):
        write(ws, csv, bad)
    write(ws, csv, text + "extra" + "," * (header - 1) + "\n")
    assert seen(ws)[csv]["changed"] == 1


def test_a_text_is_not_written_over_a_file_that_changed_since_it_was_opened(child):
    ws, path = Workspace(child), child / "project.yaml"
    opened = files_page.text_of(ws, "project.yaml")["text"]
    path.write_text(PROJECT + "method: eet\n", encoding="utf-8")
    with pytest.raises(EditError, match="project.yaml was changed while you wrote; nothing was written"):
        write(ws, "project.yaml", opened.replace("3", "4"), was=opened)
    assert path.read_text(encoding="utf-8") == PROJECT + "method: eet\n"


def test_a_text_keeps_the_files_own_line_ends_and_goes_back_with_undo(child):
    marked_ = b"\xef\xbb\xbf" + PROJECT.replace("\n", "\r\n").encode()  # as Windows writes it
    (child / "project.yaml").write_bytes(marked_)
    ws = Workspace(child)
    opened = files_page.text_of(ws, "project.yaml")["text"]
    assert opened == PROJECT
    out = write(ws, "project.yaml", opened.replace("seed: 3", "seed: 9"), was=opened)
    assert (child / "project.yaml").read_bytes() == marked_.replace(b"seed: 3", b"seed: 9")
    assert [g["name"] for g in out["changes"]["groups"]] == ["Choice simulation"]
    ws.undo({"all": True})
    assert (child / "project.yaml").read_bytes() == marked_


def test_a_project_that_does_not_load_is_mended_on_the_page(child):
    (child / "project.yaml").write_text(PROJECT + "save: {margin\n", encoding="utf-8")
    ws = Workspace(child)
    page = files_page.listing(ws)
    assert "project.yaml:" in page["error"] and page["name"] == "child"
    bad = files_page.text_of(ws, "project.yaml")["text"]
    write(ws, "project.yaml", PROJECT, was=bad)
    assert files_page.listing(ws)["error"] is None and (child / "project.yaml").read_text(encoding="utf-8") == PROJECT


def test_what_no_page_can_show_says_why(child, monkeypatch):
    (child / "names.csv").write_bytes(b"name\n\xff\xfe\n")
    monkeypatch.setattr(files_page, "LARGEST", (child / SPEC).stat().st_size - 1)
    ws = Workspace(child)
    assert "UTF-8" in seen(ws)["names.csv"]["why"] and "large" in seen(ws)[SPEC]["why"]
    assert files_page.text_of(ws, SPEC)["rows"] == []


def test_only_a_file_of_the_list_is_read(child):
    answers = Answers(Workspace(child))
    assert answers.to_question("file", {"name": "project.yaml"})[0] == 200
    for name in (
        "../city/project.yaml",
        "inputs/people.csv",
        "runs/base/project.yaml",
        str(child / "project.yaml"),
        "",
    ):
        with pytest.raises(SpecError, match="has no file"):
            files_page.text_of(answers.workspace, name)
