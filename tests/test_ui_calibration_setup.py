"""`choicegraph ui`: setting a calibration up, from what it can be calibrated to until its numbers are the project's own."""

import json
import shutil

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import calibration_city
from choicegraph._yaml import load_yaml
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    return calibration_city.reported(tmp_path_factory.mktemp("setup") / "city", run=("modes",))


@pytest.fixture
def city(made, tmp_path):
    return shutil.copytree(made, tmp_path / "city")


def read_tree(root, but=("runs",)):
    """Every file of a project, by its path."""
    files = [p for p in root.rglob("*") if p.is_file() and p.relative_to(root).parts[0] not in (*but, ".choicegraph")]
    return {p.relative_to(root).as_posix(): p.read_text() for p in files if p.suffix in (".yaml", ".csv")}


class App:
    """The app's answers, as the page gets them."""

    def __init__(self, root):
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route, **query):
        said = {k: v if isinstance(v, str) else json.dumps(v) for k, v in query.items()}
        return self._read(self.answers.to_question(f"calibration/{route}", said))

    def do(self, op, name, **body):
        return self._read(self.answers.to_order("calibration", {"op": op, "name": name, **body}))

    def undo(self, **body):
        return self._read(self.answers.to_order("undo", body))

    @staticmethod
    def _read(answer):
        status, text = answer
        json.loads(text, parse_constant=pytest.fail)  # no NaN, which a browser can't read
        said = json.loads(text)
        return said if status == 200 else said["error"]


@pytest.fixture
def app(city):
    return App(city)


SHARES = {"from": "tours", "share_of": "tour_mode"}
CONSTANTS = {"rows": {"tour_mode": "asc"}, "group": "alt", "name": "tour_mode constant"}


def new(app, name="shares", **more):
    rows = [{"key": ["train"], "cells": {"target": "0.35"}}, {"key": ["walk"], "cells": {"target": ""}}]
    goal = {"name": "tours_by_mode", "summary": SHARES, "columns": ["tour_mode"], "rows": rows, "tolerance": 0.01}
    return app.do("new", name, **{"targets": [goal], "parameters": [CONSTANTS], **more})


# ---------------------------------------------------------------------------- what it can meet, and what may move
def test_a_new_one_starts_from_the_decisions_and_summaries_of_a_run(app):
    start = app.ask("start")
    offers = {o["name"]: o for o in start["offers"]}
    assert offers["tour_mode"]["step"] == "tour_mode" and offers["tour_mode"]["moved_by"] == ["tour_mode"]
    assert offers["modes_by_income"]["groups"] == ["Income group"] and offers["modes_by_income"]["step"] is None
    assert offers["household_income"]["moved_by"] == []  # it comes with the people, and no model moves it
    assert start["taken"] == ["modes", "tight"]


def test_a_target_has_a_row_for_each_value_with_the_models_own_and_what_moves_it(app, city):
    t = app.ask("target", summary=SHARES, run="modes")
    tours = pl.read_parquet(city / "runs/modes/state/extra/tours.parquet")
    share = tours["tour_mode"].value_counts(normalize=True)
    # one that nobody chose has a row too: a target may ask for some
    assert {r["key"][0]: r["model"] for r in t["rows"]} == pytest.approx({"ferry": 0, **dict(share.iter_rows())})
    assert t["columns"] == ["tour_mode"] and t["share"] and t["suggest"] == [CONSTANTS]
    by = app.ask("target", summary={**SHARES, "within": ["income_group"]}, run="modes")
    assert by["suggest"][0]["group"] == ["index", "alt"]  # the constants stand by income: one for each
    where = app.ask("target", summary={**SHARES, "where": "income_group == 'low'"}, run="modes")
    assert where["suggest"][0]["rows"] == {"tour_mode": "asc[low/*]"}


def test_a_count_of_a_run_of_some_households_is_told_for_all_of_them(app, city):
    file = city / "runs" / "modes" / "run.json"
    meta = json.loads(file.read_text())
    whole = app.ask("target", summary={"from": "tours", "stat": "count", "by": ["tour_mode"]}, run="modes")
    file.write_text(json.dumps({**meta, "sample_rates": {"tours": 0.25}}))
    some = App(city).ask("target", summary={"from": "tours", "stat": "count", "by": ["tour_mode"]}, run="modes")
    assert [r["model"] for r in some["rows"]] == [4 * r["model"] for r in whole["rows"]]


def test_the_numbers_that_entries_pick_and_why_one_picks_none(app):
    names = app.ask("numbers", model="tour_mode")["names"]
    assert names[0]["name"] == "asc" and names[0]["constant"] and not names[1]["constant"]
    assert [k["value"] for k in names[0]["keys"][0]] == ["low", "high"]
    good, none = app.ask("picked", parameters=[CONSTANTS, {"rows": {"tour_mode": "nothing"}}])["picked"]
    assert good["cells"] == names[0]["cells"] and len(good["groups"]) == len(names[0]["alts"])
    assert none["error"].startswith("'nothing'") or "nothing" in none["error"]


# ---------------------------------------------------------------------------- a new one, and its edits
def test_a_new_calibration_is_written_and_reads_as_it_was_set_up(app, city):
    new(app, description="Mode shares of the survey", passes=4, method="spsa")
    folder = city / "calibrations" / "shares"
    assert (folder / "tours_by_mode.csv").read_text() == "tour_mode,target\ntrain,0.35\n"
    assert (folder / "calibration.yaml").read_text() == (
        "description: Mode shares of the survey\n"
        "targets:\n  tours_by_mode:\n    summary: {from: tours, share_of: tour_mode}\n"
        "    file: tours_by_mode.csv\n    tolerance: 0.01\n"
        "parameters:\n  - rows: {tour_mode: asc}\n    group: alt\n    name: tour_mode constant\n"
        "passes: 4\nmethod: spsa\n"
    )
    it = app.ask("setup", name="shares", run="modes")
    rows = {r["key"][0]: r for r in it["targets"][0]["rows"]}
    assert rows["train"]["target"] == "0.35" and rows["walk"]["target"] == "" and rows["walk"]["model"] > 0
    assert (it["passes"], it["method"]["use"], it["parameters"][0]["entry"]) == (4, "spsa", CONSTANTS)
    plan = app.answers.to_question("calibration", {"name": "shares"})
    assert json.loads(plan[1])["problems"] == []


@pytest.mark.parametrize(
    "more, why",
    [
        ({"name": "modes"}, "already"),
        ({"name": "a b"}, "letters, digits"),
        ({"parameters": [{"rows": {"tour_mode": "nothing"}}]}, "nothing"),
        ({"parameters": [CONSTANTS, {"rows": {"tour_mode": "asc[*/bike]"}}]}, "is in two groups"),
        ({"targets": []}, "needs targets:"),
        ({"passes": 0}, "passes: is a whole number"),
    ],
)
def test_one_that_would_not_load_is_refused_with_the_loaders_reason_and_nothing_is_written(app, city, more, why):
    before = read_tree(city)
    assert why in new(app, **more)
    assert read_tree(city) == before


def test_rows_of_a_target_change_in_its_csv_and_the_rest_stays_as_written(app, city):
    new(app)
    csv = city / "calibrations" / "shares" / "tours_by_mode.csv"
    csv.write_text("# the survey of 2023\ntour_mode,target,note\ntrain,0.350,by hand\nbike,0.1,\n")
    said = {"target": "tours_by_mode", "columns": ["tour_mode"]}
    app.do("rows", "shares", **said, rows=[{"key": ["train"], "cells": {"target": "0.4", "tolerance": "5%"}}])
    app.do("rows", "shares", **said, rows=[{"key": ["walk"], "cells": {"target": "0.05"}}])
    assert csv.read_text() == (
        "# the survey of 2023\ntour_mode,target,tolerance,note\ntrain,0.4,5%,by hand\nbike,0.1,,\nwalk,0.05,,\n"
    )
    app.do("rows", "shares", **said, rows=[{"key": ["bike"], "cells": {"target": ""}}])
    assert "bike" not in csv.read_text()
    kept = csv.read_text()
    why = app.do("rows", "shares", **said, rows=[{"key": ["walk"], "cells": {"target": "many"}}])
    assert isinstance(why, str) and csv.read_text() == kept


def test_targets_entries_and_other_keys_go_in_and_out_and_comments_stay(app, city):
    file = city / "calibrations" / "tight" / "calibration.yaml"
    file.write_text(file.read_text().replace("parameters:\n", "# what may move\nparameters:\n"))
    goal = {"summary": {**SHARES, "where": "income_group == 'low'"}, "columns": ["tour_mode"], "tolerance": "5%"}
    app.do("target", "tight", target="low", **goal, rows=[{"key": ["bus"], "cells": {"target": "0.1"}}])
    app.do("key", "tight", path=["targets", "mode_shares", "weight"], value=2)
    app.do("no_target", "tight", target="by_income")
    app.do("parameter", "tight", entry={"rows": {"tour_mode": "asc[*/bus]"}, "move": [-1, 1]})
    app.do("parameter", "tight", index=0, entry={"rows": {"tour_mode": "asc[*/train]"}})
    app.do("key", "tight", path=["method"], value={"use": "spsa", "spsa": {"iterations": 50}})
    raw = load_yaml(file.read_text())
    assert raw["targets"] == {
        "mode_shares": {"weight": 2},
        "low": {"summary": goal["summary"], "file": "low.csv", "tolerance": "5%"},
    }
    assert [e["rows"]["tour_mode"] for e in raw["parameters"]] == ["asc[*/train]", "asc[*/bus]"]
    assert "# what may move\n" in file.read_text() and raw["method"]["spsa"] == {"iterations": 50}
    assert not (file.parent / "by_income.csv").exists()
    app.do("no_parameter", "tight", index=1)
    app.do("key", "tight", path=["method"], value=None)
    assert len(load_yaml(file.read_text())["parameters"]) == 1 and "method" not in load_yaml(file.read_text())
    assert "needs a target" in app.do("no_target", new(app)["name"], target="tours_by_mode")


def test_a_list_of_names_becomes_a_mapping_once_one_of_them_says_more(app, city):
    file = city / "calibrations" / "modes" / "calibration.yaml"
    app.do("key", "modes", path=["targets", "mode_shares", "weight"], value=3)
    assert load_yaml(file.read_text())["targets"] == {"mode_shares": {"weight": 3}}


def test_the_targets_that_were_changed_are_listed_and_can_be_taken_back(app, city):
    before, said = read_tree(city), {"target": "by_income", "columns": ["income_group", "tour_mode"]}
    row = {"key": ["low", "train"], "cells": {"target": "0.4"}}
    [group] = app.do("rows", "tight", **said, rows=[row])["changes"]["groups"]
    assert group["name"] == "Calibration tight" and [i["now"] for i in group["items"]] == ["changed"]
    app.undo(all=True)
    assert read_tree(city) == before
    assert new(app)["changes"]["total"] == 1  # with its CSV
    app.undo(all=True)
    assert read_tree(city) == before


def test_a_calibration_written_as_text_is_read_as_a_run_would_read_it(app, city):
    file = "calibrations/tight/calibration.yaml"
    before = (city / file).read_text()
    for old, by in (("by_income.csv", "gone.csv"), ('"asc[', '"asd[')):
        text = before.replace(old, by, 1)
        assert text != before
        refused = app._read(app.answers.to_order("edit", {"op": "set_text", "file": file, "text": text}))
        assert isinstance(refused, str) and by.strip('"[') in refused, refused
        assert (city / file).read_text() == before


def test_a_calibration_can_be_taken_away(app, city):
    app.do("delete", "tight")
    assert not (city / "calibrations" / "tight").exists() and app.ask("start")["taken"] == ["modes"]


def test_a_calibration_of_a_starter_is_copied_before_it_is_changed(made, tmp_path):
    ours = tmp_path / "ours"
    ours.mkdir()
    (ours / "project.yaml").write_text(f"extends: {json.dumps(str(made))}\n")
    before, app = read_tree(made / "calibrations"), App(ours)
    app.do("key", "tight", path=["passes"], value=2)
    assert load_yaml((ours / "calibrations" / "tight" / "calibration.yaml").read_text())["passes"] == 2
    assert (ours / "calibrations" / "tight" / "by_income.csv").exists() and read_tree(made / "calibrations") == before
    # a target in the starter's models/summaries.yaml is the starter's to change
    assert [t["locked"] for t in app.ask("setup", name="tight")["targets"]] == [True, False]
    row = {"key": ["train"], "cells": {"target": "0.3"}}
    assert "extends" in app.do("rows", "tight", target="mode_shares", columns=["tour_mode"], rows=[row])


# ---------------------------------------------------------------------------- accepted
def test_accepted_numbers_are_the_projects_own_and_can_be_taken_back(app, city):
    before = read_tree(city)
    done = app.do("accept", "modes")
    assert not (city / "scenarios" / "modes.yaml").exists() and "taken away" in done["done"][-1]
    view = app.answers.workspace.run("modes")["calibration"]
    assert view["standing"]["is"] == "accepted"
    # a line of the list for each number that moved, and one for the scenario that held them
    assert done["changes"]["total"] == 6
    assert "accepted already" in app.do("accept", "modes")
    app.undo(all=True)
    assert read_tree(city, but=("runs",)) == before  # the scenario too, so they can be accepted again


def test_a_summary_worked_out_by_itself_is_the_table_that_the_run_shows_of_it(made):
    board = Board(made)
    for panel, table in board.everyone("modes"):
        assert_frame_equal(board.worked_out("modes", panel.summary), table.frame)
