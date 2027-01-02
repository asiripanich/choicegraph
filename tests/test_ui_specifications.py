"""`choicegraph ui`: the specifications of an estimation, from a new one to the project's own model."""

import time

import pytest

from choicegraph.core.estimation import estimation_file, save_to_project
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.ui.commands import plan
from estimation_app import App, Tab
from specifications_city import FILES, HOME, coefficients, copy, make

STEP = "travel.tour_mode"


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    return make(tmp_path_factory.mktemp("specifications"))


@pytest.fixture
def city(fitted, tmp_path):
    return copy(fitted, tmp_path / "all")


@pytest.fixture
def app(city):
    return App(city)


def names(app, **query):
    return {x["name"]: x for x in app.ask("specifications", name="modes", **query)["specifications"]}


def terms(app, one="rich", **query):
    return app.ask("terms", name="modes", specification=one, id=STEP, **query)


def write(app, op, one="rich", **args):
    return app.send("terms", estimation="modes", specification=one, step=STEP, file="tour_mode.yaml", op=op, **args)


def test_the_list_says_how_each_stands_beside_the_projects_model(app):
    got = app.ask("specifications", name="modes")
    assert got["with"] == "project" and got["models"] == [{"name": "tour_mode", "said": "Tour mode"}]
    by = {x["name"]: x for x in got["specifications"]}
    assert [*by] == ["project", "no_nest", "other", "rich"] and by["project"]["test"] is None
    assert (by["no_nest"]["test"]["word"], by["no_nest"]["test"]["tone"]) == ("Worse", "worse")
    assert by["rich"]["test"]["word"] == "Adds nothing" and by["other"]["test"]["word"] == "Can't tell"
    assert by["rich"]["steps"] == [{"id": STEP, "said": "Tour mode"}]
    assert names(app, **{"with": "no_nest"})["project"]["test"]["word"] == "Better"


def test_two_of_them_differ_by_their_terms_and_their_numbers(app):
    got = app.ask("pair", name="modes", first="project", second="rich")
    assert [(d["kind"], d["was"], d["now"]) for d in got["differs"]] == [
        ("term", None, "p.b_rich[alt] * (hh.income_k > 100)")
    ]
    (c,) = got["compared"]
    assert c["test"] == "ratio" and c["word"] == "Adds nothing" and "the project's model is enough" in c["said"]
    rows = {r["name"]: r for r in got["rows"]}
    cost = rows["b_cost"]
    assert cost["first"]["fitted"] and not cost["first"]["turned"]
    assert cost["first"]["value"] == pytest.approx(cost["second"]["value"], rel=0.1)
    assert any(r["first"] is None and r["second"]["fitted"] for n, r in rows.items() if n.startswith("b_rich"))
    (shares,) = got["shares"]
    for side in ("observed", "first", "second"):
        assert sum(r[side] for r in shares["rows"]) == pytest.approx(1)


def test_a_new_one_is_made_changed_and_taken_away(app, city):
    out = app.do("specify", specification="mine", like="rich", description="as rich, and more")
    assert out["name"] == "modes" and names(app)["mine"]["description"] == "as rich, and more"
    assert "has a specification mine already" in app.do("specify", specification="mine")
    app.do("describe", specification="mine", description="")
    assert not (city / HOME / "mine/specification.yaml").exists()
    app.do("unspecify", specification="mine")
    assert "mine" not in names(app) and not (city / HOME / "mine").exists()


def test_the_terms_of_one_are_changed_as_on_the_page_of_the_step(app, city):
    project = (city / f"packages/{FILES}.yaml").read_text()
    step = terms(app)
    assert step["error"] is None and step["model"]["owned"] and not step["undo"]
    rows = [t["text"] for t in step["model"]["terms"]]
    at = next(i for i, t in enumerate(rows) if "b_rich" in t)
    out = write(app, "delete_term", index=at, expect=rows[at])
    assert not any("b_rich" in t["text"] for t in out["step"]["model"]["terms"]) and out["step"]["undo"]
    assert "b_rich" not in (city / HOME / f"rich/{FILES}.yaml").read_text()
    assert (city / f"packages/{FILES}.yaml").read_text() == project
    assert names(app)["rich"]["state"] == save_to_project.CHANGED
    out = write(app, "", last=True)
    assert any("b_rich" in t["text"] for t in out["step"]["model"]["terms"])
    assert names(app)["rich"]["state"] == save_to_project.FITTED
    # a number goes into its own CSV, also where `coefficients:` gives the project's
    file = city / "project.yaml"
    file.write_text(file.read_text() + "coefficients: {tour_mode: {b_pass: 0.55}}\n")
    row = next(r for r in terms(app)["model"]["rows"] if r["name"] == "b_pass")
    assert float(row["values"]["value"]) == 0.8
    cell = {"line": row["line"], "expect": row["key"], "column": "value", "value": "0.9", "was": row["values"]["value"]}
    out = write(app, "set_cells", cells=[cell])
    assert "b_pass,,0.9" in (city / HOME / f"rich/{FILES}.csv").read_text()
    assert "0.55" in file.read_text() and coefficients(ProjectDecl.load(city))["b_pass", "", ""] == 0.55
    assert "steps and their settings" in write(app, "set_setting", path=["writes"], value="x")


def test_a_nest_is_made_in_one(app, city):
    options = [o["code"] for o in terms(app, "no_nest")["model"]["options"]]
    out = write(app, "add_nest", "no_nest", name="by_car", members=options[:2])
    assert "by_car" in str(out["step"]["model"]["tree"])
    assert "by_car:" in (city / HOME / f"no_nest/{FILES}.yaml").read_text()
    assert "mu,by_car" in (city / HOME / f"no_nest/{FILES}.csv").read_text()


def test_one_takes_the_place_of_the_projects_model_and_one_undo_takes_it_back(app, city):
    before = {p: p.read_bytes() for p in city.rglob("*") if p.is_file() and not {"runs", "history"} & {*p.parts}}
    ahead = app.ask("ahead", name="modes", specification="other")
    assert ahead["replace"]["error"] is None and ahead["replace"]["kept"] == "before_other"
    assert ahead["keep"]["name"] == "other" and "scenarios/other.yaml" in ahead["keep"]["files"]
    assert "same model" in ahead["same_model"]
    assert {p: p.read_bytes() for p in before} == before
    done = app.do("replace", specification="other")
    assert done["done"] == ahead["replace"]["lines"] and done["changes"]["total"]
    now = names(app)
    assert (
        now["other"]["in_project"] and now["before_other"]["state"] == save_to_project.FITTED and "project" not in now
    )
    app.do("undo")
    assert {
        p: p.read_bytes() for p in city.rglob("*") if p.is_file() and not {"runs", "history"} & {*p.parts}
    } == before
    assert "taken back" in app.do("undo")


def test_one_is_kept_as_a_scenario(app, city):
    done = app.do("keep", specification="other", scenario="walkers")
    assert (city / "scenarios/walkers.yaml").is_file() and "same model" in done["after"][0]
    assert ProjectDecl.load(city, scenario="walkers").scenario.specs is not None
    assert "has a scenario walkers already" in app.do("keep", specification="other", scenario="walkers")
    app.do("undo")
    assert not (city / "scenarios/walkers.yaml").exists() and not (city / "scenarios/walkers").exists()


def test_a_try_runs_the_project_first_when_it_has_no_run(app, city):
    got = plan(city, {"tries": {"estimation": "modes", "specification": "other"}, "sample": "50"})
    assert got["saves"] == {"base": "base", "scenario/modes_other": "modes_other"}
    assert got["commands"] == [
        "choicegraph run . --sample 50",
        "choicegraph run . --scenario runs/modes/specifications/other/modes_other.yaml --sample 50",
    ]


def test_one_is_fitted_from_the_app(app, city):
    app.do("specify", specification="mine")
    assert app.send("estimate", name="modes", specification="mine")["specification"] == "mine"
    for _ in range(300):
        now = app.ask("going")
        if now["status"] != "running":
            break
        time.sleep(0.1)
    assert now["status"] == "finished", now["lines"]
    assert (estimation_file.results(city, "modes", "mine") / "fit.json").is_file()
    assert names(app)["mine"]["test"]["word"] == "The same"


@pytest.mark.slow
def test_in_a_browser_tab_one_is_fitted_and_tried(city, tmp_path, monkeypatch):
    there = Tab(city, tmp_path / "worker", monkeypatch)
    there.do("specify", specification="mine")
    assert there.send("estimate", name="modes", specification="mine")["specification"] == "mine"
    there.work()
    assert there.ask("going")["status"] == "finished", there.ask("going")["lines"]
    assert names(there)["mine"]["test"]["word"] == "The same"

    there.send("run", tries={"estimation": "modes", "specification": "mine"}, sample="50")
    for saved in ("base", "modes_mine"):
        there.work()
        said = (city / f"runs/{saved}/run.json").read_text(encoding="utf-8")
        assert '"status": "finished"' in said, said
