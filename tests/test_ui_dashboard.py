"""The Compare screen of `choicegraph ui`: its routes, the words they add to the board's answer, and the files they write."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode

import pytest

from choicegraph.cli import main
from choicegraph.core.dashboard.board import Board
from choicegraph.ui.dashboard import SUPERSEDED, Dashboard, _row
from choicegraph.ui.server import App
from choicegraph.ui.words import Words
from choicegraph.ui.workspace import Workspace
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


def test_a_question_that_can_not_be_answered_says_why(app):
    for query, why in [
        ({"base": "nothing"}, "no saved run"),
        ({"base": "base", "filters": {"households": "incme < 5"}}, "incme"),
        ({"base": "base", "filters": "[1]"}, "an expression for each table"),
    ]:
        status, said = ask(app, "", **query)
        assert status == 409 and why in said["error"]
    status, said = ask(app, "/columns", run="base", table="zones")
    assert status == 409 and "belongs to no household" in said["error"]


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

        def view(self, base, runs, filters, anyway):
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
    words = Words(names={"SHARED2FREE": "Share, 2"}, codes={"ptype": {"1": "full-time worker"}})
    assert _row(words, {"key": ["SHARED2FREE"], "label": "SHARED2FREE"}, ["mode"], "") == "Share, 2"
    assert _row(words, {"key": [True], "label": "True"}, ["has_car"], "") == "Yes"
    assert _row(words, {"key": [1], "label": "1"}, ["ptype"], "") == "full-time worker"
    assert _row(words, {"key": [1], "label": "In the city"}, ["ptype"], "") == "In the city"  # the project's own word
    assert _row(words, {"key": [0.0, 5.0], "label": "0 to 5"}, [], "") == "0 to 5"
    assert _row(words, {"key": [1, "SHARED2FREE"], "label": "1, SHARED2FREE"}, ["ptype", "mode"], "") == (
        "full-time worker, Share, 2"
    )


def test_what_no_filter_reaches_is_there_for_everyone(app):
    got = ask(app, "/beside", base="base", run="dearer")[1]
    assert got["told"] and "runs" in got["tables"]  # the coefficient that was edited between them; time and memory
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
    assert got == {"saved": [str(tmp_path / "kept" / "dearer" / "compare")]}
