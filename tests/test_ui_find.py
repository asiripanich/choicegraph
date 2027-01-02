"""Finding a value in the app (ui.find): what its form offers, the command that it starts, a search as the page shows it, and its
answer kept as a scenario."""

import json
from types import SimpleNamespace

import pytest
import yaml

import dashboard_city
from choicegraph.core import find
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.saved import extra_run_files
from choicegraph.errors import ChoicegraphError, SpecError
from choicegraph.ui import commands, find as page, scenario_sheet
from choicegraph.ui.project_view import Workspace

ASKED = {"what": "walk_limit", "low": "1", "high": "9", "until": "tour_mode[walk]", "is": "-30%"}
POINT = {"x": 3.5, "y": 71.0, "low": 66.0, "high": 76.0, "own": False}
FOUND = {
    "knob": "constants/walk_limit", "own": 9.0, "between": [1.0, 9.0], "until": "tour_mode[walk]", "value": "count", "is": "-30%",
    "within": None, "most": 10, "base": 100.0, "goal": 70.0, "tolerance": 1.0, "loop": 0.0, "points": [POINT], "made": 1, "seconds": 9,
    "end": {"how": "met", "best": POINT, "low": 3.1, "high": 4.0, "crossings": []},
}  # fmt: skip


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    return dashboard_city.make(tmp_path_factory.mktemp("find") / "city")


@pytest.fixture
def ws(ran):
    """The app on the city, with one search that has ended."""
    folder = ran / "runs" / "find-walk_limit"
    folder.mkdir(exist_ok=True)
    said = {"kind": "find", "started": "2026-12-28T10:00:00+00:00", "status": "finished", "about": {find.FIND: FOUND}}
    (folder / extra_run_files.FILE).write_text(json.dumps({"name": folder.name, **said}), encoding="utf-8")
    yield Workspace(ran)
    for left in ("fewer_walks", "mine"):
        (ran / "scenarios" / f"{left}.yaml").unlink(missing_ok=True)


def test_the_form_offers_the_numbers_and_every_table_with_its_rows(ws):
    said = page.start(ws, Board(ws.root))
    assert not said["why"] and said["base"] == "base"
    assert {n["name"]: n["base"] for n in said["numbers"]}["walk_limit"] == "9"
    tables = {t["name"]: t for t in said["tables"]}
    mode = tables["tour_mode"]
    assert mode["model"] and mode["values"][0] == "count"
    walk = next(i for i, c in enumerate(mode["parts"][0]["choices"]) if c["key"] == "walk")
    row = next(r for r in mode["rows"] if r["at"] == [walk])
    assert row["of"]["count"] == dashboard_city.tours(ws.root / "runs" / "base")["mode"].eq("walk").sum()
    assert not tables["people"]["model"] and tables["people"]["parts"] == []
    assert [s["name"] for s in said["searches"]] == ["find-walk_limit"]


def test_with_no_run_the_form_says_so(tmp_path):
    from citydata import copy_city

    ws = Workspace(copy_city(tmp_path / "city"))
    said = page.start(ws, Board(ws.root))
    assert said["why"] and said["tables"] == [] and said["searches"] == []


def test_the_form_starts_the_command_that_a_person_would_type(ran):
    (command,) = commands.asked(ran, {"find": {**ASKED, "within": "1%", "runs": "6"}})
    assert command.typed == (
        "choicegraph find constants/walk_limit --between 1 9 --until 'tour_mode[walk]' --is -30% --within 1% --runs 6"
    )
    assert command.makes == {"find-walk_limit": "find/constants/walk_limit"} and command.count == 6
    assert commands.asked(ran, {"find": ASKED})[0].count == 10


@pytest.mark.parametrize(
    ("more", "says"),
    [({"what": "walk_limits"}, "walk_limit"), ({"low": "9"}, "9"), ({"is": "less"}, "less"), ({"until": ""}, "")],
)
def test_what_can_not_be_searched_is_refused_before_the_start(ran, more, says):
    with pytest.raises(SpecError, match=says):
        commands.asked(ran, {"find": {**ASKED, **more}})


def test_a_browser_tab_makes_no_search(ran):
    with pytest.raises(SpecError, match="one process"):
        commands.asked(ran, {"find": ASKED}, several=False)


def test_the_answer_is_kept_as_an_ordinary_scenario(ws):
    it = page.search(ws, "find-walk_limit")
    assert it["end"]["best"]["x"] == 3.5 and not it["going"] and it["kept"] == []
    ws.edit("", "", "keep_found", {"name": "find-walk_limit", "scenario": "fewer_walks"})
    path = ws.root / "scenarios" / "fewer_walks.yaml"
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["constants"] == {"walk_limit": 3.5}
    assert page.search(ws, "find-walk_limit")["kept"] == ["fewer_walks"]
    columns = {c["name"]: c for c in scenario_sheet.sheet(ws)["columns"]}
    assert columns["fewer_walks"]["from"] == {"kind": "search", "name": "find-walk_limit", "run": None}
    with pytest.raises(ChoicegraphError):  # the name is taken
        ws.edit("", "", "keep_found", {"name": "find-walk_limit", "scenario": "fewer_walks"})
    ws.edit("", "", "new_scenario", {"name": "mine", "like": "scenario/fewer_walks"})
    assert page.search(ws, "find-walk_limit")["kept"] == ["fewer_walks"]  # a copy is the user's own


def test_a_search_with_no_answer_keeps_nothing(ws):
    file = ws.root / "runs" / "find-walk_limit" / extra_run_files.FILE
    said = json.loads(file.read_text(encoding="utf-8"))
    said["about"][find.FIND]["end"] = None
    file.write_text(json.dumps(said), encoding="utf-8")
    with pytest.raises(ChoicegraphError, match="no answer"):
        ws.edit("", "", "keep_found", {"name": "find-walk_limit", "scenario": "mine"})
    with pytest.raises(SpecError, match="no search nothing"):
        page.search(ws, "nothing")


def test_a_search_that_just_started_has_no_points_and_one_that_failed_says_why(ran):
    job = SimpleNamespace(command=SimpleNamespace(makes={"find-new": ""}))
    told = {"status": "running", "running": True}
    ws = SimpleNamespace(root=ran, runner=SimpleNamespace(jobs=[job], of=lambda _: told))
    it = page.search(ws, "find-new")
    assert it["going"] and it["points"] == [] and it["end"] is None and it["why"] is None
    told.update(status="failed", running=False, message="no room on the disk")
    it = page.search(ws, "find-new")
    assert not it["going"] and it["why"] == "no room on the disk"


def test_the_button_shows_only_where_a_search_can_start(ws, tmp_path):
    from citydata import copy_city

    assert scenario_sheet.sheet(ws)["finds"]
    ws.runner.several = False  # inside a browser tab
    assert not scenario_sheet.sheet(ws)["finds"]
    assert not scenario_sheet.sheet(Workspace(copy_city(tmp_path / "city")))["finds"]  # no run yet


@pytest.mark.parametrize(
    ("meta", "finds"),
    [
        ({"status": "finished"}, True),
        ({"status": "finished", "saved_run": False}, False),
        ({"status": "failed"}, False),
        ({"status": "finished", "outcome": "failed"}, False),
    ],
)
def test_a_search_starts_from_the_projects_own_finished_run(ws, meta, finds):
    decl = ws._loaded().decl
    assert scenario_sheet._has_own_run(decl, [{"name": "base", "meta": meta}]) is finds
    assert not scenario_sheet._has_own_run(decl, [{"name": "free_transit", "meta": meta}])
