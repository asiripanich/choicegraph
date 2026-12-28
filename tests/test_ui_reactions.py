"""Does it react like real life, in the app (ui/reactions.py): the answer that the Results screen gets, the settings of the tests, and
the edits of reactions.yaml."""

import json
import shutil
from pathlib import Path

import pytest

from choicegraph.cli import main
from choicegraph.core import side_by_side
from choicegraph.core.settings.reactions import FILE
from choicegraph.errors import SpecError
from choicegraph.ui import reactions
from choicegraph.ui.edits import EditError
from choicegraph.ui.workspace import Workspace
from dashboard_city import make

TESTS = """\
# what the board asked for
shorter_walks:
  description: People walk a fifth as far
  by: 0.2
  constants: [walk_limit]   # in miles
  reacts:
    walk_tours: {summary: tour_mode, rows: [walk], range: [0.1, 5], source: a book}
    all_tours: {summary: tour_count}
"""


@pytest.fixture(scope="module")
def city(tmp_path_factory) -> Path:
    city = make(tmp_path_factory.mktemp("reactions") / "city")
    (city / FILE).write_text(TESTS)
    return city


@pytest.fixture
def ws(city, tmp_path):
    """The city without its saved runs, which no edit reads."""
    return Workspace(shutil.copytree(city, tmp_path / "city", ignore=shutil.ignore_patterns("runs")))


def edit(ws, asked: dict) -> dict:
    return ws.edit("", asked.get("file"), asked["op"], asked)


def text(ws) -> str:
    return (ws.root / FILE).read_text()


def row(page: dict, *path: str) -> dict:
    return next(
        r
        for t in page["tests"]
        for rows in (t["rows"], *(one["rows"] for one in t["reacts"]))
        for r in rows
        if tuple(r["path"]) == path
    )


def test_the_answer_is_what_the_runs_of_the_command_say(city, monkeypatch):
    def run_all(todo, machine, *, began, ended, **_):
        for run in todo:
            began(run)
            run.code = main(run.argv)
            ended(run)

    monkeypatch.setattr(side_by_side, "run_all", run_all)
    asked = reactions.Reactions(Workspace(city))
    before = asked.ask("", {"base": "base"})
    assert before["of"] == "base" and before["several"] and [t["made"] for t in before["tests"]] == [False]
    assert main(["react", str(city)]) == 0
    after = asked.ask("", {"base": "base", "page": "a", "asked": "2"})
    walk = after["tests"][0]["reacts"][0]
    assert after["tests"][0]["made"] and walk["verdict"] == "inside" and walk["after"] < walk["before"]
    assert asked.ask("", {"base": "base", "page": "a", "asked": "1"}) == {"superseded": True}
    # of the people of a saved segment the runs have kept what they did; of any others they say why not, and show everyone
    of_some = asked.ask("", {"base": "base", "filters": json.dumps({"persons": "age > 50"})})
    assert "Save these filters as a segment" in of_some["unsaid"]
    assert of_some["tests"][0]["reacts"][0] == walk and not after["unsaid"]
    assert asked.ask("elsewhere", {}) is None


def test_the_settings_are_the_keys_of_the_file_with_what_can_be_picked(ws):
    page = reactions.settings(ws)
    assert page["file"] == FILE and [t["name"] for t in page["tests"]] == ["shorter_walks"] and page["out"] == []
    limit = row(page, "shorter_walks", "constants")
    assert limit["value"] == ["walk_limit"] and "walk_limit" in limit["control"]["choices"]
    assert limit["note"] == "in miles"
    between = row(page, "shorter_walks", "reacts", "walk_tours", "range")
    assert between["control"] == {"kind": "between"} and between["value"] == [0.1, 5]
    assert "tour_mode" in row(page, "shorter_walks", "reacts", "walk_tours", "summary")["control"]["choices"]
    assert ["walk_limit", 9] in page["constants"]


def test_a_test_and_a_result_are_put_in_and_taken_out_and_the_rest_of_the_file_stays(ws):
    says = {
        "description": "Longer drives",
        "by": 1.1,
        "constants": ["walk_limit"],
        "reacts": {"tours": {"summary": "tour_count"}},
    }
    edit(ws, {"op": "new_reaction", "name": "longer", "says": says})
    edit(
        ws, {"op": "new_result", "test": "longer", "name": "walks", "says": {"summary": "tour_mode", "rows": ["walk"]}}
    )
    assert text(ws).startswith(TESTS)
    assert [one["name"] for one in reactions.settings(ws)["tests"][1]["reacts"]] == ["tours", "walks"]
    edit(ws, {"op": "drop_reaction", "path": ["longer", "reacts", "tours"]})
    with pytest.raises(EditError, match="it is all that longer looks at"):
        edit(ws, {"op": "drop_reaction", "path": ["longer", "reacts", "walks"]})
    edit(ws, {"op": "drop_reaction", "path": ["longer"]})
    assert text(ws).strip() == TESTS.strip()


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        ({"op": "new_reaction", "name": "shorter_walks", "says": {}}, "there is a test shorter_walks already"),
        ({"op": "new_result", "test": "gone", "name": "x", "says": {}}, "there is no test gone"),
        ({"op": "new_result", "test": "shorter_walks", "name": "all_tours", "says": {}}, "looks at all_tours already"),
        ({"op": "new_result", "test": "shorter_walks", "name": "a b", "says": {}}, "is no name"),
        ({"op": "drop_reaction", "path": ["gone"]}, "gone is not there any more"),
        (
            {"op": "new_result", "test": "shorter_walks", "name": "x", "says": {"summary": "no_such"}},
            "no_such",
        ),
    ],
)
def test_an_edit_that_can_not_be_is_refused_and_the_file_stays(ws, asked, why):
    with pytest.raises((EditError, SpecError), match=why):
        edit(ws, asked)
    assert text(ws) == TESTS


def test_a_test_of_the_project_below_is_left_out_and_brought_back(ws, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    mine = Workspace(child)
    assert row(reactions.settings(mine), "shorter_walks", "by")["value"] == 0.2
    edit(mine, {"op": "drop_reaction", "path": ["shorter_walks", "reacts", "all_tours"]})
    page = reactions.settings(mine)
    assert page["out"] == [["shorter_walks", "reacts", "all_tours"]]
    assert [one["name"] for one in page["tests"][0]["reacts"]] == ["walk_tours"]
    edit(mine, {"op": "set_key", "file": FILE, "path": page["out"][0], "value": None})
    assert reactions.settings(mine)["out"] == []
    edit(mine, {"op": "drop_reaction", "path": ["shorter_walks"]})
    page = reactions.settings(mine)
    assert page["tests"] == [] and page["out"] == [["shorter_walks"]] and page["taken"] == ["shorter_walks"]


def test_a_new_test_is_one_change_and_a_key_of_one_that_was_there_is_another(ws, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    mine = Workspace(child)
    says = {"description": "Longer drives", "constants": ["walk_limit"], "reacts": {"tours": {"summary": "tour_count"}}}
    edit(mine, {"op": "new_reaction", "name": "longer", "says": says})
    edit(mine, {"op": "set_key", "file": FILE, "path": ["shorter_walks", "by"], "value": 0.5})
    edit(mine, {"op": "drop_reaction", "path": ["shorter_walks", "reacts", "all_tours"]})
    (group,) = mine.changes()["groups"]
    assert group["name"] == "Tests of reactions"
    assert [(".".join(c["key"]), c["was"], c["now"]) for c in group["items"]] == [
        ("longer", None, "Longer drives"),
        ("shorter_walks.by", "0.2", "0.5"),
        ("shorter_walks.reacts.all_tours", "as the starter has it", "left out"),
    ]
    mine.undo({"items": [group["items"][0]["id"]]})
    assert "longer" not in text(mine) and mine.changes()["total"] == 2
    mine.undo({"all": True})
    assert mine.changes()["total"] == 0 and not (child / FILE).exists()
