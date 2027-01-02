"""The check of the input data from the app (ui/data_check.py): what it starts, what it shows and what it refuses."""

import json
import os
import time

import pytest

from checked_project import project
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace


@pytest.fixture
def app(tmp_path):
    """A project with a negative income, and a scenario that reads another file of households, with another one."""
    root = tmp_path / "p"
    project(root, households={"income": [1.0, -1.0, 3.0]})
    (root / "inputs" / "households_2040.csv").write_text(
        "household_id,income,size,home_zone_id\n1,-1,1,1\n2,-2,1,2\n", encoding="utf-8"
    )
    (root / "scenarios").mkdir()
    (root / "scenarios" / "later.yaml").write_text("inputs:\n  households: households_2040\n", encoding="utf-8")
    (root / "scenarios" / "same_data.yaml").write_text("description: as it is\n", encoding="utf-8")
    return Answers(Workspace(root))


def ask(app):
    return json.loads(app.to_question("data/check", {})[1])


def send(app, route="data/check", **body):
    return json.loads(app.to_order(route, body)[1])


def ended(app):
    for _ in range(600):
        now = ask(app)
        if now["going"]["status"] != "running":
            return now
        time.sleep(0.1)
    raise AssertionError(now["going"])


def test_it_checks_the_data_of_the_project_or_of_a_scenario(app, tmp_path):
    before = ask(app)
    assert before["report"] is None and before["going"] == {"status": "none"} and before["scenarios"] == ["later"]
    assert "no scenario nowhere" in send(app, scenario="nowhere")["error"]
    begun = send(app)
    assert begun["status"] == "running" and begun["command"] == "choicegraph check . --data"
    assert "the data check is still going" in send(app)["error"]
    assert "the data check is still going" in send(app, "run")["error"]
    now = ended(app)
    assert now["going"]["status"] == "finished" and not now["changed"] and now["at"]  # it ends with 1: a problem
    report = now["report"]
    assert report["loaded"] == {"zones": 3, "households": 3} and report["problems"] == []
    assert len(report["errors"]) == 1 and report["errors"][0].startswith("households.income: ")
    assert report["notes"] and not any("choicegraph-data-report" in line for line in now["going"]["lines"])

    send(app, scenario="later")
    now = ended(app)
    assert now["going"]["name"] == "later" and now["going"]["command"].endswith("--data --scenario later")
    assert now["report"]["loaded"]["households"] == 2 and "2 rows" in now["report"]["errors"][0]

    settings = tmp_path / "p" / "project.yaml"
    os.utime(settings, (time.time() + 5, time.time() + 5))
    assert ask(app)["changed"]  # its files are not those that were checked


def test_with_a_problem_of_the_project_the_data_is_not_loaded(app, tmp_path):
    package = tmp_path / "p" / "packages" / "base" / "package.yaml"
    package.write_text(package.read_text(encoding="utf-8").replace("zones.area", "zones.nothing"), encoding="utf-8")
    send(app)
    report = ended(app)["report"]
    assert report["problems"] and "nothing" in " ".join(report["problems"])
    assert report["loaded"] == {} and report["errors"] == []


def test_one_that_breaks_shows_what_it_printed(app, tmp_path):
    (tmp_path / "p" / "project.yaml").write_text("run: [", encoding="utf-8")
    send(app)
    now = ended(app)
    assert now["going"]["status"] == "failed" and now["report"] is None and now["going"]["lines"]
