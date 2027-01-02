"""The numbers of the Results screen of `choicegraph ui`: its routes, the words they add to the board's answer, and the files they write."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from urllib.parse import urlencode

import numpy as np
import pytest

from choicegraph.cli import main
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.omx import write_omx
from choicegraph.ui.compare_results import SUPERSEDED, Dashboard, _bins, _group, _name_rows, _place, area_said
from choicegraph.ui.plain_names import Words
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from citydata import copy_loop

OPT = ["--option", "households=300", "-q", "--no-compile"]
POOR = {"households": "income < 60000"}


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    """A project with three runs: base, dearer with another cost coefficient, and other, which says that
    it ran with another seed."""
    root = copy_loop(tmp_path_factory.mktemp("compare") / "city")
    assert main(["run", str(root), "--name", "base", *OPT]) == 0
    csv = root / "packages" / "travel" / "models" / "tour_mode.csv"
    csv.write_text(csv.read_text().replace("b_cost,,-0.35,", "b_cost,,-0.7,"))
    assert main(["run", str(root), "--name", "dearer", *OPT]) == 0
    other = shutil.copytree(root / "runs" / "base", root / "runs" / "other")
    meta = json.loads((other / "run.json").read_text())
    (other / "run.json").write_text(json.dumps({**meta, "name": "other", "seed": 8}))
    return root


@pytest.fixture(scope="module")
def app(city):
    server = App(Workspace(city), 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def segments_file(city):
    """The project's segments.yaml, which is not there before a test and gone after it."""
    path = city / "segments.yaml"
    yield path
    path.unlink(missing_ok=True)


def ask(app, route, body=None, token=True, **query):
    """The status and the JSON of a route of the screen; `body` posts."""
    said = {k: json.dumps(v) if isinstance(v, dict) else v for k, v in query.items()}
    url = f"http://127.0.0.1:{app.port}/api/dashboard{route}{f'?{urlencode(said)}' if said else ''}"
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Token", app.token)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def panel(view, name):
    return next(p for p in view["panels"] if p["name"] == name)


# --------------------------------------------------------------------------- the questions
def test_the_screens_routes_need_the_token_and_the_old_ones_are_gone(app):
    assert ask(app, "/runs", token=False)[0] == 403
    assert ask(app, "/segment", {"name": "x", "filters": {}}, token=False)[0] == 403
    assert ask(app, "/nothing")[0] == 404 and ask(app, "/nothing", {})[0] == 404
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}/api/compare?base=base&scenario=dearer")
    req.add_header("X-Token", app.token)
    with pytest.raises(urllib.error.HTTPError, match="404"):
        urllib.request.urlopen(req)


def test_the_view_has_the_boards_numbers_and_plain_words(app, city):
    assert [r["name"] for r in ask(app, "/runs")[1]["runs"]] == ["base", "dearer", "other"]
    status, view = ask(app, "", base="base", runs="dearer", filters=POOR)
    assert status == 200
    own = Board(city).view("base", ["dearer"], POOR)
    assert view["levels"] == own["levels"] and view["command"] is None and own["command"] is None
    for mine, its in zip(view["panels"], own["panels"], strict=True):
        assert [r["values"] for r in mine["alternatives"]] == [r["values"] for r in its["alternatives"]]
        assert all(r["said"] for r in mine["alternatives"])
    assert view["heads"][0]["said"] == "Tour count"  # nothing says more of it, so its name in plain words
    assert ask(app, "/reading")[1] == {"reading": None}  # nothing is being read any more


def test_a_row_is_asked_for_in_every_run_behind_it(app):
    view = ask(app, "", base="base", runs="dearer", filters=POOR)[1]
    row = panel(view, "tour_mode")["alternatives"][0]
    what = {"base": "base", "runs": "dearer", "filters": POOR, "panel": "tour_mode"}
    status, got = ask(app, "/spread", **what, key=json.dumps(row["key"]))
    [point] = got["columns"]["dearer"]["points"]
    assert status == 200 and point["change"] == row["changes"]["dearer"]["change"]
    assert (point["run"], point["value"]) == ("dearer", row["values"]["dearer"]) and len(got["base"]) == 1
    for key in ("", "walk", "{}", '["fly"]'):
        assert ask(app, "/spread", **what, key=key)[0] == 409


def test_what_they_could_choose_has_plain_words_for_its_options_and_groups(app, city):
    status, got = ask(app, "/could", run="base", by="households.cars")
    own = Board(city).could("base", by=("households", "cars"))
    assert status == 200 and got["panel"] == own["panel"] == "tour_mode" and got["why"] == ""
    assert [o["available"] for o in got["options"]] == [o["available"] for o in own["options"]]
    assert [o["said"] for o in got["options"]][:2] == ["Drive alone", "Shared ride"]
    assert got["by"]["said"] == "Cars" and all(g["said"] for g in got["groups"][1:])
    assert got["nests"] and all(n["said"] for n in got["nests"])
    poor = ask(app, "/could", run="base", panel="tour_mode", filters=POOR, by="households.cars", likely=5)[1]
    assert poor["groups"][0]["rows"] < got["groups"][0]["rows"]
    assert ask(app, "/could", run="base", panel="fly")[0] == 409
    assert ask(app, "/could", run="base", filters={"households": "cost < 3"})[0] == 409


def test_a_change_on_a_map_has_plain_words_for_its_places(app, city):
    asks = {"base": "base", "runs": "dearer", "run": "dearer", "filters": POOR}
    status, got = ask(app, "/map", **asks, zones=1)
    own = Board(city).where("base", ["dearer"], POOR, run="dearer", by="")
    assert status == 200 and got["why"] == ""
    assert {k: v for k, v in got.items() if k != "places"} == {k: v for k, v in own.items() if k != "places"}
    assert [p["name"] for p in got["places"]] == [p["name"] for p in own["places"]]
    assert {p["said"] for p in got["places"]} >= {"Home zone", "Work zone"} and got["areas"] == []
    assert ask(app, "/map", **asks, panel="fly")[1]["why"] and ask(app, "/map", **asks, at="fly")[0] == 409


def test_places_and_areas_in_words():
    words = Words(names={"pnr_zone": "Park-and-ride lot"}, codes={"ring": {"1": "Inner"}})
    says = {
        ("households", "home_zone_id"): "Home",
        ("persons", "workplace_zone_id"): "Workplace",
        ("tours", "destination"): "Tour destination",
        ("trips", "origin"): "Trip origin",
        ("tours", "pnr_zone"): "Tour park-and-ride lot",
    }
    assert {at: _place(words, *at) for at in says} == says
    assert [
        area_said(words, 1, "1", "ring"),
        area_said(words, 2, "2", "ring"),
        area_said(words, "McDowall", "McDowall", "x"),
    ] == [
        "Inner",
        "2",
        "McDowall",
    ]
    assert area_said(words, 1, "North", "county") == "North"  # as the project says of its code


def test_groups_in_words():
    band = {"low": None, "high": None, "whole": True}
    says = [
        ({**band, "high": 20.0}, "Under 20"),
        ({**band, "low": 20.0, "high": 25.0}, "20 to 24"),
        ({**band, "low": 1.0, "high": 2.0}, "1"),
        ({**band, "low": 1500.0, "high": 2500.0, "whole": False}, "1,500 to 2,500"),
        ({**band, "low": 100000.0}, "100,000 and over"),
        ({**band, "high": 1500000.0}, "Under 1,500,000"),
        ({"value": 3, "label": "full-time worker"}, "Full-time worker"),
        ({"others": 3}, "3 others"),
        ({"empty": True}, "None"),
        ({"value": True, "label": "True"}, "Yes"),
    ]
    assert [_group(Words(), group, "size") for group, _ in says] == [text for _, text in says]


def test_an_older_question_about_what_they_could_choose_is_dropped(city):
    screen = Dashboard(Workspace(city))
    assert "options" in screen.could("base", "tour_mode", {}, None, 0, page="a", asked=4)
    assert screen.could("base", "tour_mode", {}, None, 5, page="a", asked=3) == SUPERSEDED
    assert "levels" in screen.view("base", [], {}, page="a", asked=1)  # another kind of question of the same page


def test_a_run_of_other_people_is_refused_until_it_is_asked_for_anyway(app):
    view = ask(app, "", base="base", runs="other,dearer")[1]
    assert "other" in view["refused"] and [c["name"] for c in view["columns"]] == ["dearer"]
    view = ask(app, "", base="base", runs="other,dearer", anyway="other")[1]
    assert (
        not view["refused"]
        and "other" in view["warned"]
        and [c["name"] for c in view["columns"]] == ["other", "dearer"]
    )


def test_what_a_filter_can_be_on_and_how_many_rows_it_keeps(app):
    columns = ask(app, "/columns", run="base", table="households")[1]["columns"]
    assert {"income", "home_zone.is_cbd"} <= {c["name"] for c in columns}
    got = ask(app, "/values", run="base", table="households", column="income_group")[1]["values"]
    assert sum(v["rows"] for v in got) == 300 and all(v["said"] for v in got)
    under = ask(app, "/values", run="base", table="households", column="income_group", filters=POOR)[1]["values"]
    kept = ask(app, "/rows", run="base", table="households", filters=POOR)[1]
    assert kept["rows"] == 300 and 0 < kept["kept"] < 300 and sum(v["rows"] for v in under) == kept["kept"]
    status, wrong = ask(app, "/rows", run="base", table="households", filters={"households": "incme < 5"})
    assert status == 200 and "incme" in wrong["error"]  # a person is still typing it
    assert "error" in ask(app, "/rows", run="base", table="households", filters={"households": "income <"})[1]
    both = {"households": "income < 5 & income > 1"}
    assert ask(app, "/rows", run="base", table="households", filters=both)[1]["error"] == "households: write and, not &"


def test_a_question_that_can_not_be_answered_says_why(app):
    for query, why in [
        ({"base": "nothing"}, "no saved run"),
        ({"base": "base", "filters": "[1]"}, "an expression for each table"),
        ({"base": "base", "asked": "x"}, "asked is the number of a page's question, a whole number, and not 'x'"),
        ({"base": "base", "asked": "-1"}, "and not '-1'"),
        ({"base": "base", "asked": "9" * 5000}, "a whole number"),
    ]:
        status, said = ask(app, "", **query)
        assert status == 409 and why in said["error"]
    status, said = ask(app, "/columns", run="base", table="zones")
    assert status == 409 and "belongs to no household" in said["error"]


def test_one_filter_with_a_mistake_leaves_the_others_as_they_are(app):
    """The page shows them all, with what is wrong beside the one it is about; nothing stands beside the base meanwhile."""
    filters = {**POOR, "tours": "dest_zne > 3", "nothing": "x > 1", "persons": "worker & worker"}
    status, view = ask(app, "", base="base", runs="dearer", filters=filters)
    assert status == 200 and set(view["wrong"]) == {"tours", "nothing", "persons"} and view["columns"] == []
    assert "dest_zne" in view["wrong"]["tours"] and "nothing" in view["wrong"]["nothing"]
    good = ask(app, "", base="base", filters=POOR)[1]
    assert view["levels"] == good["levels"] and view["segments"] == good["segments"] and good["wrong"] == {}


def test_two_questions_at_once_each_get_their_own_answer(app):
    each = [{}, POOR, {"tours": "dest_zone > 3"}, {"persons": "worker"}]
    got: dict[int, dict] = {}

    def one(k):
        got[k] = ask(app, "", base="base", runs="dearer", filters=each[k], page=f"page {k}", asked=1)[1]

    threads = [threading.Thread(target=one, args=(k,)) for k in range(len(each))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [got[k]["filters"] for k in range(len(each))] == each


def test_of_one_pages_waiting_questions_only_the_newest_is_worked_out():
    class Slow:
        """A board that says what it was asked, once it may."""

        def __init__(self):
            self.asked, self.started, self.may = [], threading.Event(), threading.Event()

        def view(self, base, runs, filters, anyway, bases, bands):
            self.asked.append(runs)
            self.started.set()
            self.may.wait(5)
            return {"heads": [], "panels": [], "runs": runs}

    dashboard, board, got = Dashboard(None), Slow(), {}
    dashboard._board, dashboard._words = board, Words

    def one(page, asked):
        got[page, asked] = dashboard.view("base", [f"{page}{asked}"], {}, page=page, asked=asked)

    threads = [threading.Thread(target=one, args=("a", 1))]
    threads[0].start()
    assert board.started.wait(5)
    for page, asked in [("a", 2), ("a", 3), ("b", 1)]:
        threads.append(threading.Thread(target=one, args=(page, asked)))
        threads[-1].start()
        while dashboard._newest.get(page) != asked:  # it has said which question it is, and waits
            pass
    board.may.set()
    for t in threads:
        t.join()
    assert got["a", 2] == SUPERSEDED and got["a", 1]["runs"] == ["a1"]  # that one was being worked out already
    assert sorted(map(str, board.asked)) == ["['a1']", "['a3']", "['b1']"]


def test_a_row_is_said_in_words():
    names = {"SHARED2FREE": "Share, 2", "othdiscr": "Leisure", "shopping": "Shopping"}
    words = Words(names=names, codes={"ptype": {"1": "full-time worker"}})

    def said(by, *rows, kind="share_of", clock=None):
        made = [{"key": key, "parts": parts} for key, *parts in rows]
        panel = {"alternatives": made, "groups": [], "by": by, "step": None, "kind": kind, "clock": clock or {}}
        _name_rows(words, panel)
        return [row["said"] for row in made]

    assert said(["mode"], (["SHARED2FREE"], "SHARED2FREE"), ([None], "none")) == ["Share, 2", "none"]
    assert said(["has_car"], ([True], "yes")) == ["Yes"]
    assert said(["ptype"], ([1], "1"), ([2], "In the city")) == ["full-time worker", "In the city"]  # the project's own
    assert said([], ([0.0, 5.0], "0 to 5"), kind="bins") == ["0 to 5"]
    # a name with a comma in it would read as two
    two = said(["ptype", "mode"], ([1, "SHARED2FREE"], "1", "SHARED2FREE"), ([2, "SHARED2FREE"], "2", "SHARED2FREE"))
    assert two == ["full-time worker / Share, 2", "2 / Share, 2"]
    assert said(["zone", "purpose"], ([-1, "othdiscr"], "no workplace", "othdiscr")) == ["no workplace, Leisure"]
    # hours, where the server says that they are
    hours = [([h, "shopping"], str(h), "shopping") for h in (0, 7, 12, 23)]
    assert said(["start", "purpose"], *hours, clock={0: {h: h for h in (0, 7, 12, 23)}}) == [
        "midnight, Shopping",
        "7 am, Shopping",
        "noon, Shopping",
        "11 pm, Shopping",
    ]
    assert said(["start", "purpose"], hours[1]) == ["7, Shopping"]
    halves = {9: 7.0, 10: 7.5, 20: 12.5, 44: 24.5}
    assert said(["depart"], *(([h], str(h)) for h in halves), clock={0: halves}) == [
        "7 am",
        "7:30 am",
        "12:30 pm",
        "12:30 am",
    ]
    # how many of each thing
    assert said(["tours"], ([17], "shopping 1, othdiscr 2"), ([3], "zone 1")) == ["1 shopping, 2 leisure", "zone 1"]


def test_the_values_of_a_column_have_its_unit():
    dashboard = Dashboard(None)
    dashboard._words = Words
    dashboard._board = SimpleNamespace(
        values=lambda *asked: {"rows": 2, "low": 1, "high": 9},
        columns=lambda run, table: [{"name": "age", "unit": ""}, {"name": "income", "unit": "$"}],
    )
    assert dashboard.values("base", "households", "income", {}) == {"rows": 2, "low": 1, "high": 9, "unit": "$"}
    assert [dashboard.values("base", "households", c, {})["unit"] for c in ("age", "gone")] == ["", ""]


def test_bins_have_a_unit_only_where_something_says_it():
    words = Words(data={"od.DIST": "Miles to the zone"}, columns={"trips.far": "how far it goes"})
    assert _bins(words, "od.DIST", "") == {"of": "DIST", "unit": "miles"}
    assert _bins(words, "od.DIST", "km") == {"of": "DIST", "unit": "km"}  # the project's own word comes first
    assert _bins(Words(data={"od.DIST": "Kilometres to the zone"}), "od.DIST", "")["unit"] == "kilometres"
    assert _bins(words, "trips.far", "") == {"of": "far", "unit": ""} == _bins(Words(), "trips.far", "")


def test_what_no_filter_reaches_is_there_for_everyone(app, city):
    got = ask(app, "/beside", base="base", run="dearer")[1]
    assert (
        "tour_mode.csv" in got["edited"] and got["told"] == []
    )  # an edit is mostly what a person wants to see: it stands apart
    assert "runs" in got["tables"]  # time and memory
    assert "trips" not in got["tables"]
    small = [("base", {"car": 1.2}), ("dearer", {"car": 1.0, "bus": 2.0})]
    for name, matrices in small:
        named = [(m, np.full((2, 2), trips)) for m, trips in matrices.items()]
        out = city / "runs" / name / "outputs" / "roads"
        out.mkdir()
        write_omx(out / "trips_am.omx", np.array([1, 2]), named)
    trips = ask(app, "/beside", base="base", run="dearer")[1]["tables"]["trips"]
    assert trips["total"] == {"base": 5, "scenario": 12, "change": 7} and len(trips["rows"]) == 2
    for name, _ in small:
        shutil.rmtree(city / "runs" / name / "outputs" / "roads")
    study = city / "runs" / "how_sure"  # the study's own run of the project as it is, by the name it has on the page
    shutil.copytree(city / "runs" / "base", study / "runs" / "base_000")
    (study / "study.json").write_text(json.dumps({"status": "finished", "runs": {"base_000": {"status": "finished"}}}))
    assert ask(app, "/beside", base="how_sure/base_000", run="dearer")[1]["tables"].keys() == got["tables"].keys()
    shutil.rmtree(study)
    assert "seed 8" in ask(app, "/beside", base="base", run="other")[1]["refused"]
    assert ask(app, "/beside", base="base", run="other", anyway="1")[1]["tables"]


# --------------------------------------------------------------------------- the files
def test_a_segment_is_shown_before_it_is_written(app, segments_file):
    what = {"name": "poor", "filters": POOR, "description": "poorer households"}
    status, plan = ask(app, "/segment", {**what, "dry": True})
    assert status == 200 and not segments_file.exists() and not plan["taken"]
    assert plan["lines"] == ["+ poor:", "+   description: poorer households", "+   households: income < 60000"]
    assert ask(app, "/segment", what)[0] == 409  # nobody was shown the lines
    assert ask(app, "/segment", {**what, "seen": plan["seen"]})[0] == 200
    assert segments_file.read_text() == "poor:\n  description: poorer households\n  households: income < 60000\n"
    view = ask(app, "", base="base", runs="dearer", filters=POOR)[1]
    assert view["segment"] == "poor" and view["command"] == "choicegraph compare dearer --base base --segment poor"


def test_a_segment_gets_another_name_and_is_taken_out_with_no_file_opened(app, segments_file):
    segments_file.write_text(
        "# who we look at\npoor:  # all of them\n  households: income < 60000\nold:\n  persons: age > 64\n"
    )

    def do(**what):
        plan = ask(app, "/segment", {**what, "dry": True})[1]
        return ask(app, "/segment", {**what, "seen": plan.get("seen")})

    status, said = do(name="low", was="poor", filters={"households": "income < 60000"}, description="under 60,000")
    assert status == 200 and "- poor:  # all of them" in said["lines"]
    text = "# who we look at\nlow:  # all of them\n  households: income < 60000\n  description: under 60,000\nold:\n  persons: age > 64\n"
    assert segments_file.read_text() == text
    view = ask(app, "?base=base&runs=dearer&filters={}")[1]
    assert {s["name"]: s["own"] for s in view["segments"]} == {"low": True, "old": True}
    assert "already" in do(name="old", was="low", filters={"households": "income < 60000"})[1]["error"]
    assert "no segment 'rich'" in do(was="rich")[1]["error"] and segments_file.read_text() == text
    assert do(was="low")[0] == 200 and segments_file.read_text() == "# who we look at\nold:\n  persons: age > 64\n"
    segments_file.write_text("old:\n  persons: age > 64\n")
    assert do(was="old")[0] == 200 and not segments_file.exists()


def test_a_segment_is_not_written_into_a_file_that_changed_under_it(app, segments_file):
    segments_file.write_bytes(b"# who we look at\r\npoor:\r\n  households: income < 20000  # a year\r\n")
    what = {"name": "poor", "filters": POOR}
    plan = ask(app, "/segment", {**what, "dry": True})[1]
    assert plan["taken"] and [line[0] for line in plan["lines"]] == ["-", "+"]
    segments_file.write_bytes(segments_file.read_bytes() + b"old:\r\n  persons: age > 64\r\n")
    was = segments_file.read_bytes()
    status, said = ask(app, "/segment", {**what, "seen": plan["seen"], "replace": True})
    assert status == 409 and "changed since" in said["error"] and segments_file.read_bytes() == was
    plan = ask(app, "/segment", {**what, "dry": True})[1]
    assert "already" in ask(app, "/segment", {**what, "seen": plan["seen"]})[1]["error"]  # and not said to replace it
    assert ask(app, "/segment", {**what, "seen": plan["seen"], "replace": True})[0] == 200
    assert segments_file.read_bytes() == was.replace(b"income < 20000  # a year", b"income < 60000")


def test_a_segment_that_would_not_read_is_not_written(app, segments_file):
    for what, why in [
        ({"name": "poor", "filters": {"households": "incme < 5"}}, "incme"),
        ({"name": "a b", "filters": POOR}, "letters, digits"),
        ({"name": "all", "filters": {}}, "a filter for each table"),
    ]:
        status, said = ask(app, "/segment", what)
        assert status == 409 and why in said["error"] and not segments_file.exists()


def test_the_tables_go_where_compare_writes_them(app, city, segments_file):
    got = ask(app, "/save", {"base": "base", "runs": ["dearer"], "segment": None})[1]
    assert got == {"saved": ["runs/dearer/compare"]}
    whole = (city / "runs/dearer/compare/summaries/mode_share.csv").read_text()
    segments_file.write_text("poor:\n  households: income < 60000\n")
    got = ask(app, "/save", {"base": "base", "runs": ["dearer"], "segment": "poor"})[1]
    assert got == {"saved": ["runs/dearer/compare/poor"]}
    poor = city / "runs/dearer/compare/poor"
    assert (poor / "summaries/mode_share.csv").read_text() != whole and (poor / "models/tour_mode.csv").is_file()
    assert "other" in ask(app, "/save", {"base": "base", "runs": ["other"], "segment": None})[1]["error"]


def test_the_tables_of_runs_kept_outside_the_project_go_there(city, tmp_path):
    root = tmp_path / "city"
    shutil.copytree(city, root)
    (root / "runs").rename(tmp_path / "kept")
    (root / "local.yaml").write_text(f"runs_dir: {tmp_path / 'kept'}\n")
    got = Dashboard(Workspace(root)).save("base", ["dearer"], None)
    assert got == {"saved": [(tmp_path / "kept" / "dearer" / "compare").as_posix()]}
