"""`choicegraph ui`: an estimation, from what it can be fitted to until its values are the project's own."""

import json
import shutil
import sys
import time
from pathlib import Path

import polars as pl
import pytest

import choicegraph as cg
from choicegraph._yaml import load_yaml
from choicegraph.cli import main
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace
from surveydata import make_city, make_survey

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ui_tab"))
import tab  # found on the path set above

HOUSEHOLDS = 400
OBSERVED = {"tour_mode": {"observed": "tours.said"}}
CONSTANTS = {"rows": {"tour_mode": "asc"}, "group": "each", "name": "asc"}


@pytest.fixture(scope="module")
def tours(tmp_path_factory):
    project = cg.Project(ProjectDecl.load(make_city(tmp_path_factory.mktemp("estimate") / "city", HOUSEHOLDS)))
    project.run_package("travel")
    return project, project.view("tours").select(
        "tour_id", "person", "purpose", "period", said="tour_mode", size=1.0 + pl.col("tour_id") % 3
    )


@pytest.fixture
def city(tours, tmp_path):
    make_survey(tmp_path / "survey", *tours, ", said, size")
    return make_city(tmp_path / "city", HOUSEHOLDS)


class App:
    """The app's answers, as the page gets them."""

    def __init__(self, root):
        self.root, self.answers = root, Answers(Workspace(root))

    def ask(self, route, **query):
        said = {k: v if isinstance(v, str) else json.dumps(v) for k, v in query.items()}
        return self._read(self.answers.to_question(f"estimation/{route}", said))

    def do(self, op, name="modes", **body):
        return self._read(self.answers.to_order("estimation", {"op": op, "name": name, **body}))

    def send(self, route, **body):
        return self._read(self.answers.to_order(route, body))

    @staticmethod
    def _read(answer):
        status, text = answer
        json.loads(text, parse_constant=pytest.fail)  # no NaN, which a browser can't read
        said = json.loads(text)
        return said if status == 200 else said["error"]


@pytest.fixture
def app(city):
    return App(city)


def new(app, **more):
    return app.do("new", **{"survey": "../survey", "models": OBSERVED, **more})


def written(city):
    return load_yaml((city / "estimations/modes/estimation.yaml").read_text())


def test_a_new_one_starts_from_the_surveys_nearby_and_the_models_with_coefficients(app):
    start = app.ask("start")
    assert start["surveys"] == [{"path": "../survey", "name": "survey", "used": False}]
    mode = next(m for m in start["models"] if m["name"] == "tour_mode")
    assert (mode["observed"], mode["choosers"], mode["zones"], mode["beside"]) == (
        "tours.tour_mode",
        "tours",
        False,
        None,
    )
    found = app.ask("survey", path="../survey")
    assert found["error"] is None and found["holds"] == ["tours"] and {"said", "size"} <= set(found["tables"]["tours"])
    assert "project folder" in app.ask("survey", path="../nothing")["error"]


def test_a_new_estimation_fits_all_it_can_until_more_is_said(app, city):
    new(app, description="Modes of the survey")
    assert (city / "estimations/modes/estimation.yaml").read_text() == (
        "description: Modes of the survey\nsurvey: ../../../survey\n"
        "models:\n  tour_mode: {observed: tours.said}\n"
        "parameters:\n  - rows: {tour_mode: '*'}\n    group: each\n"
    )
    it = app.ask("setup", name="modes")
    assert it["survey"] == "../survey" and it["parameters"][0]["cells"] > 16
    assert it["parameters"][0]["groups"][0]["highest"] == ".inf"  # a limit nobody wrote stops nothing
    plan = app.ask("plan", name="modes")
    assert plan["problems"] == [] and plan["fits"][0]["models"] == ["tour_mode"]


def test_each_edit_is_written_with_its_comments_kept_and_undone(app, city):
    new(app, parameters=[CONSTANTS])
    file = city / "estimations/modes/estimation.yaml"
    file.write_text(file.read_text().replace("models:\n", "models:  # one for now\n"))
    app.do("model", model="tour_mode", written={"observed": "tours.said", "weight": "tours.size"})
    app.do("parameter", entry={"rows": {"tour_mode": "b_cost"}, "keep_sign": True})
    app.do("key", path=["fixed", "tour_mode"], value="asc[*/ferry]")
    app.do("key", path=["min_choosers"], value=5)
    now = written(city)
    assert now["models"] == {"tour_mode": {"observed": "tours.said", "weight": "tours.size"}}
    assert (now["fixed"], now["min_choosers"], len(now["parameters"])) == ({"tour_mode": "asc[*/ferry]"}, 5, 2)
    assert "# one for now" in file.read_text()
    before = file.read_text()
    assert "nothing" in app.do("parameter", entry={"rows": {"tour_mode": "nothing"}})
    assert "needs a model" in app.do("no_model", model="tour_mode") and file.read_text() == before


def test_a_model_goes_out_with_what_is_said_of_it_alone(city):
    package, other = city / "packages/travel/package.yaml", "again"
    for end in (".yaml", ".csv"):
        text = (package.parent / f"models/tour_mode{end}").read_text()
        (package.parent / f"models/again{end}").write_text(text.replace("model: tour_mode", "model: again"))
    package.write_text(
        package.read_text().replace(
            "    as: tour_mode\n", "    as: tour_mode\n  - model: models/again.yaml\n    as: again\n"
        )
    )
    app = App(city)
    new(app)
    app.do("model", model=other, written={"observed": "tours.said"})
    assert written(city)["parameters"][-1] == {"rows": {other: "*"}, "group": "each"}
    app.do("order", models=[other, "tour_mode"])
    assert [*written(city)["models"]] == [other, "tour_mode"]
    app.do("key", path=["fixed", "tour_mode"], value="asc")
    app.do("no_model", model="tour_mode")
    now = written(city)
    assert [*now["models"]] == [other] and "fixed" not in now
    assert now["parameters"] == [{"rows": {other: "*"}, "group": "each"}]


BESIDE = """# as an import from ActivitySim writes it
parameters:
- {name: coef_time, rows: {tour_mode: [wtp_wait]}, group: one}
fixed:
  tour_mode: [b_cost, 'asc[*/ferry]', 'asc[*/bus]']  # constrain T
"""


@pytest.fixture
def held(city):
    """The city with numbers of its mode model that ActivitySim holds, and an estimation of it."""
    file = city / "packages/travel/models/tour_mode.parameters.yaml"
    file.write_text(BESIDE)
    app = App(city)
    new(app)
    return app, file


def test_the_numbers_that_the_file_beside_a_model_holds_are_shown_and_let_go(held, city):
    app, file = held
    assert "parameters" not in written(city)
    (its,) = app.ask("setup", name="modes")["beside"]
    assert (its["file"], its["entries"], its["error"]) == (file.relative_to(city).as_posix(), 1, None)
    assert [(s["pattern"], s["cells"], s["values"]) for s in its["stay"]][0] == ("b_cost", 1, [-0.35])
    assert "nothing" in app.do("free", model="tour_mode", pattern="nothing") and file.read_text() == BESIDE
    app.do("free", model="tour_mode", pattern="b_cost")
    now = load_yaml(file.read_text())
    assert now["fixed"] == {"tour_mode": ["asc[*/ferry]", "asc[*/bus]"]}
    assert now["parameters"][1] == {"rows": {"tour_mode": "b_cost"}, "group": "one"}
    assert "# as an import" in file.read_text() and "parameters" not in written(city)
    app.do("free", model="tour_mode", pattern="asc[*/bus]")
    app.do("free", model="tour_mode", pattern="asc[*/ferry]")
    assert "fixed" not in load_yaml(file.read_text())
    assert app.ask("plan", name="modes")["problems"] == []


@pytest.mark.parametrize("op", [{"op": "here", "model": "tour_mode"}, {"op": "parameter", "entry": CONSTANTS}])
def test_what_is_held_beside_a_model_still_is_once_the_estimation_says_more_of_it(held, city, op):
    app, file = held
    app.do("key", path=["fixed", "tour_mode"], value="wtp_xfer")
    app.do(**op)
    now = written(city)
    assert now["fixed"] == {"tour_mode": ["wtp_xfer", "b_cost", "asc[*/ferry]", "asc[*/bus]"]}
    assert now["parameters"][0] == {"name": "coef_time", "rows": {"tour_mode": "wtp_wait"}, "group": "one"}
    assert now["parameters"][1:] == ([CONSTANTS] if "entry" in op else [])
    assert file.read_text() == BESIDE and app.ask("setup", name="modes")["beside"] == []


def test_what_stops_it_is_told_before_it_starts(app, city):
    new(app, models={"tour_mode": {}})  # the survey's tours have no tour_mode, but said
    assert any("tour_mode" in p for p in app.ask("plan", name="modes")["problems"])
    assert app.ask("report", name="modes") == {"fit": None} and app.ask("going") == {"status": "none"}


def test_a_fit_is_read_and_accepted_and_taken_back(app, city):
    csv = city / "packages/travel/models/tour_mode.csv"
    csv.write_text(csv.read_text().replace("b_cost,,-0.35", "b_cost,,-0.15"))
    app = App(city)
    new(app, parameters=[CONSTANTS, {"rows": {"tour_mode": "b_cost"}}, {"rows": {"tour_mode": "lambda_walk"}}])
    assert main(["estimate", "modes", str(city)]) == 0
    got = app.ask("report", name="modes")
    rows = {r["name"]: r for r in got["rows"]}
    assert got["standing"] == "kept" and not got["changed"]
    assert (
        rows["b_cost"]["before"] == [-0.15, -0.15] and abs(rows["b_cost"]["value"] + 0.35) < 4 * rows["b_cost"]["error"]
    )
    assert not rows["lambda_walk"]["fitted"] and rows["lambda_walk"]["why"]
    assert sum(r["observed"] for r in got["shares"][0]["rows"]) == pytest.approx(1)
    assert app.ask("listed")["estimations"][0]["fit"]["settled"]

    before = csv.read_text()
    done = app.do("accept")
    assert any("taken away" in line for line in done["done"]) and not (city / "scenarios/modes_estimated.yaml").exists()
    assert (city / "estimations/modes/covariance.csv").is_file()
    assert csv.read_text() != before and app.ask("report", name="modes")["standing"] == "accepted"
    app.send("undo", all=True)
    assert csv.read_text() == before and app.ask("report", name="modes")["standing"] == "kept"  # to be accepted again


def test_it_runs_in_a_process_of_its_own_and_can_be_stopped(app):
    new(app, parameters=[CONSTANTS])
    assert app.send("estimate", name="modes")["status"] == "running"
    assert "still going" in app.send("estimate", name="modes") and "still going" in app.send("run")
    assert app.send("estimate", stop=True)["name"] == "modes"
    for _ in range(100):
        now = app.ask("going")
        if now["status"] != "running":
            break
        time.sleep(0.1)
    assert now["status"] == "stopped"
    assert not (app.root / "runs/modes/estimation/fit.json").exists()


def test_in_a_browser_tab_the_worker_of_a_run_does_the_fit(app, city, tmp_path, monkeypatch):
    """scripts/ui_tab/tab.py: no process is started there. The page takes the order to a worker, and what it says back."""
    new(app)
    worker = shutil.copytree(city, tmp_path / "worker" / "city")
    shutil.copytree(tmp_path / "survey", tmp_path / "worker" / "survey")
    for name in ("stdout", "stderr"):
        monkeypatch.setattr(sys, name, getattr(sys, name))  # which the command changes, as it does the folder
    monkeypatch.chdir(tmp_path)
    asked = []
    there = tab.App(str(city), lambda **more: asked.append(more))

    def ask(route, body=None):
        status, text = there.answer(route, {}, None if body is None else json.dumps(body))
        return json.loads(text) if status == 200 else json.loads(text)["error"]

    assert ask("estimate", {"name": "modes"})["status"] == "running"
    assert "still going" in ask("run", {"name": "beside"}) and len(asked) == 1
    assert ask("estimate", {"stop": True})["status"] == "stopped" and asked[1] == {"stop": 1}
    there.runner.heard(1, {"text": "late", "code": 0})
    assert "late" not in ask("estimation/going")["lines"]

    assert ask("estimate", {"name": "modes"})["status"] == "running"
    order = asked[-1]
    argv = [str(worker) if a == str(there.runner.root) else a for a in order["argv"]]
    tab.run(str(worker), argv, order["files"], order["gone"], lambda **said: there.runner.heard(order["run"], said))
    now = ask("estimation/going")
    assert now["status"] == "finished", now["lines"]
    assert "coefficients fitted" in "\n".join(now["lines"])
    assert (city / "runs/modes/estimation/report.md").is_file()
    assert (city / "scenarios/modes_estimated.yaml").is_file()
