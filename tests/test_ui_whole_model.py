"""The other half of the Explain screen of `choicegraph ui`: every choice of one model of a run, under the filters of the Results
screen. What it works out with the model is tested in test_whole_model.py."""

import json
import shutil

import polars as pl
import pytest

import choicegraph
import dashboard_city
from choicegraph.cli import main
from choicegraph.core.explain import why_group_differs
from choicegraph.errors import SpecError
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    return dashboard_city.make(tmp_path_factory.mktemp("whole") / "city")


@pytest.fixture(scope="module")
def answers(city):
    return Answers(Workspace(city))


def ask(answers: Answers, route: str, status: int = 200, filters: dict | None = None, **query: object) -> dict:
    given = {"run": "base", "model": "tour_mode", "filters": json.dumps(filters or {}), **query}
    said, text = answers.to_question(route, {k: str(v) for k, v in given.items()})
    assert said == status, text
    return json.loads(text)


def test_the_screen_opens_on_every_alternative_and_who_chose_the_one_that_differs_most(answers, city):
    top = ask(answers, "model")
    tours = dashboard_city.tours(city / "runs" / "base")
    took = dict(tours.group_by("mode").len().iter_rows())
    labels = choicegraph.load(city / "runs" / "base").log.models["tour_mode"].labels
    assert {labels[int(line["key"])]: line["chosen"] for line in top["lines"] if line["chosen"]} == took
    assert (top["of"], top["tables"][-1], top["model"]) == (tours.height, "households", "tour_mode")

    train = tours.filter(pl.col("mode") == "train").height
    assert top["lines"][top["line"]]["chosen"] == train
    cars = next(g for g in top["groups"] if g["by"] == "households.cars")
    assert [g["says"] for g in cars["groups"]] == ["No car", "One car", "Two cars", "Three cars"]
    for n, group in enumerate(cars["groups"]):
        its = tours.filter(pl.col("cars") == n)
        assert group["of"] == its.height
        assert group["share"] == pytest.approx((its["mode"] == "train").mean())
    assert len({g["says"] for g in top["groups"]}) == len(top["groups"])

    walk = str(labels.index("walk"))
    other = ask(answers, "model", option=walk)
    assert other["lines"][other["line"]]["key"] == walk and other["lines"] == top["lines"]
    assert other["groups"] != top["groups"]


def test_the_filters_of_the_results_screen_say_who_is_asked_about(answers, city):
    rich = {"households": "income >= 60000"}
    tours = dashboard_city.tours(city / "runs" / "base").filter(pl.col("income") >= 60_000)
    top = ask(answers, "model", filters=rich)
    assert top["of"] == tours.height
    assert {line["chosen"] for line in top["lines"]} - {0} == set(tours.group_by("mode").len()["len"])
    by = next(g["by"] for g in top["groups"] if g["moves"])
    assert ask(answers, "model/curve", by=by, filters=rich)["shares"] != ask(answers, "model/curve", by=by)["shares"]
    nobody = ask(answers, "model", filters={"households": "income < 0"})
    assert (nobody["of"], nobody["groups"]) == (0, [])
    wrong = ask(answers, "model", filters={"households": "incme > 1"})
    assert "incme" in wrong["wrong"] and wrong["groups"] == []


def test_what_can_not_be_answered_says_why(answers, city, tmp_path):
    assert "no choices of a model 'tour_mod'" in ask(answers, "model", 409, model="tour_mod")["error"]
    other = shutil.copytree(city, tmp_path / "city")
    shutil.rmtree(other / "runs")
    none = ask(Answers(Workspace(other)), "model", run="", model="")
    assert (none["run"], none["runs"]) == (None, [])


def test_a_run_of_shares_is_explained_as_well(city, tmp_path):
    """No random draw is asked for again, so each method will do."""
    other = shutil.copytree(city, tmp_path / "city")
    project = other / "project.yaml"
    project.write_text(project.read_text() + "\nmethod: monte_carlo\n")
    assert main(["run", str(other), "--name", "drawn", *dashboard_city.OPT]) == 0
    drawn = Answers(Workspace(other))
    top = ask(drawn, "model", run="drawn")
    option, by = top["lines"][top["line"]]["key"], next(g["by"] for g in top["groups"] if g["moves"])
    why = ask(drawn, "model/why", run="drawn", option=option, by=by, group=0)
    assert sum(p["adds"] for p in why["parts"]) + why["rest"] == pytest.approx(why["share"] - why["all"])
    assert ask(drawn, "model/curve", run="drawn", by=by)["shares"]


def test_a_model_that_can_not_be_called_again_says_why(answers, monkeypatch):
    def gone(*_: object, **__: object) -> None:
        raise SpecError("its spec has changed since")

    top = ask(answers, "model")
    monkeypatch.setattr(why_group_differs.Everyone, "_ask", gone)
    fresh = Answers(answers.workspace)
    by = next(g["by"] for g in top["groups"] if g["moves"])
    why = ask(fresh, "model/why", option=top["lines"][0]["key"], by=by, group=0)
    assert why["why"] == "Its spec has changed since" and why["parts"] == [] and why["share"] is not None
    assert ask(fresh, "model/curve", by=by)["why"] == "Its spec has changed since"
