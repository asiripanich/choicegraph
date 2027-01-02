"""`choicegraph ui`: the validation of the base run, from the first measure to what Results shows of it."""

import json
import shutil
import time
from types import SimpleNamespace

import pytest

from choicegraph.cli import main
from choicegraph.ui import validation_setup
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

CARS = {"from": "households", "share_of": "cars"}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    city = copy_city(tmp_path_factory.mktemp("validation") / "city")
    main(["run", str(city)])
    return city


@pytest.fixture
def city(made, tmp_path):
    return shutil.copytree(made, tmp_path / "city")


class App:
    """The app's answers, as the page gets them."""

    def __init__(self, root):
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route, **query):
        said = {k: v if isinstance(v, str) else json.dumps(v) for k, v in query.items()}
        return self._read(self.answers.to_question(f"validation/{route}", said))

    def do(self, op, **body):
        return self._read(self.answers.to_order("validation", {"op": op, **body}))

    def compare(self):
        self._read(self.answers.to_order("validate", {}))
        while (job := self.ask("going"))["status"] == "running":
            time.sleep(0.05)
        return job

    def add(self, name="cars", share="0.25", summary=CARS, **more):
        new = self.ask("target", summary=summary)
        rows = [{"key": r["key"], "cells": {"target": share}} for r in new["rows"]]
        body = {"measure": name, "summary": new["summary"], "columns": new["columns"], "rows": rows}
        return self.do("add", **{**body, "tolerance": 0.02, "source": "census", **more})

    @staticmethod
    def _read(answer):
        status, text = answer
        json.loads(text, parse_constant=pytest.fail)  # no NaN, which a browser can't read
        said = json.loads(text)
        return said if status == 200 else said["error"]


@pytest.fixture
def app(city):
    return App(city)


def test_the_first_measure_makes_the_file_and_the_page_is_sent_no_number_of_the_model(app, city):
    empty = app.ask("setup")
    assert (empty["file"], empty["has_run"], empty["measures"], empty["cards"]) == (None, True, [], [])
    new = app.ask("target", summary=CARS)
    assert [r["said"] for r in new["rows"]] and {k for r in new["rows"] for k in r} == {"key", "said"}
    app.add()
    assert (city / "validation" / "cars.csv").read_text().startswith("cars,target\n0,0.25\n")
    card = app.ask("setup")["cards"][0]
    assert card["limit"] == "each share within 2 points" and card["chip"] == ""
    assert {k for r in card["rows"] for k in r} == {"key", "said", "observed", "use"}
    assert {r["observed"] for r in card["rows"]} == {"0.25"}


def test_shares_told_apart_by_area_have_every_value_for_every_area(app):
    offered = app.ask("areas", table="households", of="cars")["areas"]
    assert offered[0]["zone"] and offered[0]["column"].startswith("home_zone.")
    one = app.ask("target", summary={**CARS, "within": ["home_zone.is_cbd"]})
    assert one["area"]["zone"] and one["columns"] == ["home_zone.is_cbd", "cars"]
    keys = [tuple(r["key"]) for r in one["rows"]]
    assert len(keys) == len({k[0] for k in keys}) * len({k[1] for k in keys})
    assert {r["said"][0] for r in one["rows"]} == {"yes", "no"}  # a column is_cbd with nothing that names its 0 and 1


def test_an_edit_keeps_the_comments_and_a_refused_one_writes_nothing(app, city):
    app.add()
    file = city / "validation" / "validation.yaml"
    file.write_text(file.read_text().replace("measures:\n", "measures:\n  # from the last census\n"))
    app.do("set", measure="cars", values={"tolerance": 0.05})
    assert "# from the last census" in file.read_text() and "tolerance: 0.05" in file.read_text()
    before = file.read_text()
    assert "source" in app.do("set", measure="cars", values={"source": ""})
    assert file.read_text() == before
    app.do("take_out", measure="cars")
    assert not file.exists() and not (city / "validation" / "cars.csv").exists()


def test_one_that_is_in_the_file_can_be_added_again_under_another_name(app):
    app.add()
    one = app.ask("target", summary={**CARS, "within": ["home_zone.is_cbd"]})
    rows = [{"key": r["key"], "cells": {"target": "0.25"}} for r in one["rows"]]
    app.do("add", measure="cars_by_is_cbd", summary=one["summary"], columns=one["columns"], rows=rows,
           tolerance=0.05, source="census")  # fmt: skip
    assert [m["name"] for m in app.ask("state")["measures"]] == ["cars", "cars_by_is_cbd"]


def test_data_that_a_calibration_used_are_marked(app):
    app.add(used=True)
    assert app.ask("state")["measures"][0]["chip"] == "marked as used"


def test_the_state_follows_the_run_the_comparison_and_the_data(app, city):
    app.add()
    assert app.ask("state")["compared"] is None
    assert app.compare()["status"] == "finished"
    done = app.ask("state")["compared"]
    assert (done["total"], done["used"], done["cannot"], done["stale"]) == (1, 0, 0, False)
    found = app.ask("results", run="base")["measures"][0]
    assert found["heads"] == ["Cars"] and found["kind"] == "shares" and found["rows"][0]["model"] is not None
    app.do("set", measure="cars", values={"tolerance": 0.5})
    assert app.ask("state")["compared"]["stale"] and app.ask("results", run="base")["stale"]
    main(["run", str(city)])  # a new base run has no comparison
    again = app.ask("state")
    assert again["has_run"] and again["compared"] is None
    shutil.rmtree(city / "runs")
    assert app.ask("state")["has_run"] is False


def test_a_run_that_was_not_compared_has_nothing_to_show(app):
    app.add()
    assert "has not been compared" in app.ask("results", run="base")


def test_shares_by_area_of_a_zone_say_the_area_of_each_zone_where_the_zones_have_places(app, city):
    app.add(name="cars_by_cbd", summary={**CARS, "within": ["home_zone.is_cbd"]})
    app.compare()
    assert "map" not in app.ask("results", run="base")["measures"][0]  # no zone has a place, so there is no map
    data, entities = city / "data.py", city / "packages" / "travel" / "entities.yaml"
    was = '"is_cbd": (ZONES == CBD).astype(np.int64),'
    data.write_text(data.read_text().replace(was, f'{was} "x": ZONES % 5 * 100.0, "y": ZONES // 5 * 100.0,'))
    entities.write_text(entities.read_text().replace("[parking_cost, is_cbd]", "[parking_cost, is_cbd, x, y]"))
    main(["run", str(city)])
    app = App(city)
    app.compare()
    found = app.ask("results", run="base")
    its = found["measures"][0]["map"]
    assert (its["keys"], its["names"]) == (["0", "1"], ["no", "yes"])
    assert len(its["zones"]) == 25 and its["area"].count(1) == 1 and found["roads"] is False


def test_a_row_of_counts_says_which_links_it_is_of(tmp_path):
    (tmp_path / "counts.csv").write_text(
        "link_id,period,count,screenline\n1,AM,10,river\n2,AM,20,river\n3,AM,5,rail\n3,PM,6,rail\n"
    )
    goal = SimpleNamespace(counts="counts.csv", where="counts")
    val = SimpleNamespace(measures=(SimpleNamespace(name="lines", goal=goal),), file=tmp_path / "validation.yaml")
    rows = [{"key": ["river", "AM"]}, {"key": ["rail", "PM"]}]
    validation_setup._links_of_rows(val, "lines", ["screenline", "period"], rows)
    assert [r["links"] for r in rows] == [[1, 2], [3]]
    one = [{"key": ["7", "AM"]}]
    validation_setup._links_of_rows(val, "one_by_one", ["link_id", "period"], one)
    assert one[0]["links"] == [7]


def test_homes_of_a_survey_are_kept_aside_from_the_page_that_sets_it_up(app, city):
    survey = city.parent / "survey"
    survey.mkdir()
    (survey / "project.yaml").write_text("name: survey\nextends: ../city\n")
    (city / "validation").mkdir()
    (city / "validation" / "validation.yaml").write_text(
        "measures:\n  modes: {summary: {from: tours, share_of: period}, survey: ../../survey, tolerance: 0.1}\n"
    )
    assert app.ask("setup")["aside"] == [{"path": "../../survey", "said": "survey", "value": None}]
    app.do("aside", survey="../../survey", value="1/3")
    assert "keep_aside: 1/3" in (survey / "project.yaml").read_text()
    assert app.ask("setup")["aside"][0]["value"] == "1/3"
    assert "no survey of a measure" in app.do("aside", survey="../../elsewhere", value="1/3")
    app.do("aside", survey="../../survey", value="")
    assert "keep_aside" not in (survey / "project.yaml").read_text()
