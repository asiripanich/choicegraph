"""`choicegraph ui`: an estimation, from what it can be fitted to until its values are the project's own."""

import time

import polars as pl
import pytest

import choicegraph as cg
from choicegraph._yaml import load_yaml
from choicegraph.cli import main
from choicegraph.core.settings.project_settings import ProjectDecl
from estimation_app import App, Tab
from surveydata import make_city, make_survey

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


def table(app):
    (one,) = app.ask("setup", name="modes")["tables"]
    return one


def fitted(app):
    """The numbers of the mode model that have a tick, as the files write them."""
    its = table(app)
    return {c["id"] for r in its["rows"] for c in r["cells"] if its["fit"][c["i"]]}


def test_the_numbers_of_a_model_are_a_table_with_names(app, city):
    words = city / "packages/travel/words.yaml"
    words.write_text("terms: {b_cost: Each dollar}\ncodes:\n  income_group: {low: Lower income}\n")
    new(App(city))
    its = table(App(city))
    assert its["by"] == "alternative" and its["columns"][:2] == ["Drive alone", "Shared ride"]  # as the spec lists them
    rows = {r["name"]: r for r in its["rows"]}
    assert (rows["b_cost"]["said"], rows["b_cost"]["cells"][0]["at"]) == ("Each dollar", None)
    assert rows["b_pass"]["said"] is None and rows["asc[low]"]["of"] == ["Lower income"]
    assert [c["at"] for c in rows["asc[low]"]["cells"]] == [[1], [2], [3]]
    assert rows["asc"]["of"] == ["Every other"] and all(its["fit"])  # the file's own `*` row


def test_a_tick_writes_what_stays_and_what_is_fitted(app, city):
    new(app)
    every = fitted(app)

    def tick(on, *cells):
        assert app.do("fit", model="tour_mode", cells=cells, fit=on)["name"] == "modes"
        return written(city).get("fixed"), written(city)["parameters"]

    buses = ["asc[low/bus]", "asc[*/bus]"]
    assert tick(False, *buses)[0] == {"tour_mode": "asc[*/bus]"}
    assert tick(False, "b_cost")[0] == {"tour_mode": ["asc[*/bus]", "b_cost"]}
    assert fitted(app) == every - {*buses, "b_cost"}
    alone = {"re": r"^asc\[\*/bus\]$"}  # the `*` row by itself, which as a pattern is every row
    assert tick(True, "asc[low/bus]")[0] == {"tour_mode": ["b_cost", alone]}
    assert fitted(app) == every - {"asc[*/bus]", "b_cost"}
    assert tick(True, *every)[0] is None and fitted(app) == every
    assert tick(False, *every)[0] == {"tour_mode": "*"} and not fitted(app)
    app.do("key", path=["fixed"], value=None)
    app.do("parameter", index=0, entry={"rows": {"tour_mode": "asc"}, "group": "each"})
    assert "b_cost" not in fitted(app)  # nothing names it
    fixed, entries = tick(True, "b_cost")
    assert fixed is None and entries == [{"rows": {"tour_mode": ["asc", "b_cost"]}, "group": "each"}]
    assert "has none of these" in app.do("fit", model="tour_mode", cells=["nothing"], fit=False)


def test_numbers_fitted_as_one_say_so(app):
    new(app, parameters=[{"rows": {"tour_mode": ["wtp_ivt", "wtp_wait"]}}, {"rows": {"tour_mode": "b_cost"}}])
    groups = {c["id"]: c["group"] for r in table(app)["rows"] for c in r["cells"]}
    assert groups["wtp_ivt[bus]"] == groups["wtp_wait"] is not None and groups["b_cost"] is None


def test_the_numbers_that_the_file_beside_a_model_holds_are_shown_and_let_go(held, city):
    app, file = held
    assert "parameters" not in written(city)
    assert (table(app)["file"], fitted(app)) == (file.relative_to(city).as_posix(), {"wtp_wait"})
    app.do("fit", model="tour_mode", cells=["b_cost"], fit=True)
    now = load_yaml(file.read_text())
    assert now["fixed"] == {"tour_mode": ["asc[*/ferry]", "asc[*/bus]"]}
    assert now["parameters"][1] == {"rows": {"tour_mode": "b_cost"}, "group": "each"}
    assert "# as an import" in file.read_text() and "parameters" not in written(city)
    app.do("fit", model="tour_mode", cells=["b_cost"], fit=False)  # in this estimation alone
    assert written(city)["fixed"] == {"tour_mode": "b_cost"} and load_yaml(file.read_text()) == now
    app.do("fit", model="tour_mode", cells=["asc[low/bus]", "asc[*/ferry]"], fit=True)
    assert "fixed" not in load_yaml(file.read_text())
    assert app.ask("plan", name="modes")["problems"] == []


def test_a_number_that_the_file_beside_a_model_does_not_name_is_fitted_in_this_estimation(held, city):
    app, file = held
    app.do("fit", model="tour_mode", cells=["b_pass"], fit=True)
    assert file.read_text() == BESIDE and fitted(app) == {"wtp_wait", "b_pass"}
    assert written(city)["fixed"] == {"tour_mode": ["b_cost", "asc[*/ferry]", "asc[*/bus]"]}


@pytest.mark.parametrize("op", [{"op": "here", "model": "tour_mode"}, {"op": "parameter", "entry": CONSTANTS}])
def test_what_is_held_beside_a_model_still_is_once_the_estimation_says_more_of_it(held, city, op):
    app, file = held
    app.do("key", path=["fixed", "tour_mode"], value="wtp_xfer")
    app.do(**op)
    now = written(city)
    assert now["fixed"] == {"tour_mode": ["wtp_xfer", "b_cost", "asc[*/ferry]", "asc[*/bus]"]}
    assert now["parameters"][0] == {"name": "coef_time", "rows": {"tour_mode": "wtp_wait"}, "group": "one"}
    assert now["parameters"][1:] == ([CONSTANTS] if "entry" in op else [])
    assert file.read_text() == BESIDE and table(app)["file"] is None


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
    """scripts/ui_tab/app_in_tab.py: no process is started there. The page takes the order to a worker, and what it says back."""
    new(app)
    there = Tab(city, tmp_path / "worker", monkeypatch)
    assert there.send("estimate", name="modes")["status"] == "running"
    assert "still going" in there.send("run", name="beside") and len(there.asked) == 1
    assert there.send("estimate", stop=True)["status"] == "stopped" and there.asked[1] == {"stop": 1}
    there.app.runner.heard(1, {"text": "late", "code": 0})
    assert "late" not in there.ask("going")["lines"]

    assert there.send("estimate", name="modes")["status"] == "running"
    there.work()
    now = there.ask("going")
    assert now["status"] == "finished", now["lines"]
    assert "coefficients fitted" in "\n".join(now["lines"])
    assert (city / "runs/modes/estimation/report.md").is_file()
    assert (city / "scenarios/modes_estimated.yaml").is_file()


def test_an_edit_of_an_estimation_reads_the_project_no_second_time(app, city):
    new(app, parameters=[CONSTANTS])
    ws = app.answers.workspace
    read = ws.state().loaded
    out = app.do("key", path=["min_choosers"], value=5)
    assert ws.state().loaded is read and out["signature"] == ws.project()["signature"] == ws.signature()
    assert app.ask("setup", name="modes")["min_choosers"] == 5
    assert [i["name"] for g in out["changes"]["groups"] for i in g["items"]] != []

    csv = city / "packages/travel/models/tour_mode.csv"
    csv.write_text(csv.read_text().replace("b_cost,,-0.35", "b_cost,,-0.45"))  # by hand, and then an edit
    app.do("key", path=["min_choosers"], value=6)
    assert ws.state().loaded is not read
    now = app.ask("picked", parameters=[{"rows": {"tour_mode": "b_cost"}}])["picked"][0]["groups"][0]["cells"]
    assert [c["value"] for c in now] == [-0.45]
