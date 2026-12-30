"""The other half of the Explain screen of `choicegraph ui`: every choice of one model of a run. Its numbers are those of `choicegraph
explain`, under the filters of the Results screen."""

import json
import shutil

import polars as pl
import pytest

import choicegraph
import dashboard_city
from choicegraph.cli import main
from choicegraph.core.diary import everyone
from choicegraph.ui import whole_model
from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace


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


def test_who_took_an_option_and_who_did_not(answers, city):
    top = ask(answers, "model")
    run = choicegraph.load(city / "runs" / "base")
    took = dict(run.log.view("tour_mode").group_by("tour_mode").len().iter_rows())
    labels = run.log.models["tour_mode"].labels
    assert {labels[o["option"]]: o["taken"] for o in top["options"]} == took and top["of"] == sum(took.values())
    assert top["options"] == sorted(top["options"], key=lambda o: -o["taken"]) and top["tables"][-1] == "households"
    assert "tour_mode" in [m["name"] for m in top["models"]] and top["draws"]

    walk = ask(answers, "model/apart", option="walk")
    told = run.explain("tour_mode", option="walk")
    assert (walk["took"], walk["others"] > 0, walk["about"], walk["why"]) == (took["walk"], True, False, "")
    apart = [round(gap, 3) for gap in told.terms["difference"] if gap >= whole_model.ENOUGH][: whole_model.APART]
    assert apart and [part["by"] for part in walk["parts"]] == apart
    assert f"The model expected {walk['expected']:,}." in told.text
    assert ask(answers, "model/apart", option=walk["option"]) == walk  # its number in the log, or its name


def test_what_if_a_part_counted_for_more(answers, city):
    said = ask(answers, "model/what-if")
    run = choicegraph.load(city / "runs" / "base")
    labels = run.log.models["tour_mode"].labels
    assert said["parts"] and said["stops"] == list(whole_model.STOPS)
    assert said["of"] == ask(answers, "model")["of"]
    for part in said["parts"][:3]:
        for times in (0.5, 2.0):
            at = said["stops"].index(times)
            told = run.explain("tour_mode", what_if={part["label"]: times}).terms
            more = {option: round(would - took) for option, took, would in told.iter_rows()}
            shown = {labels[each["option"]]: each["by"][at] for each in part["change"]}
            assert shown == {option: more[option] for option in shown}
            assert not any(n for option, n in more.items() if option not in shown)
            assert part["moved"][at] >= sum(n for n in more.values() if n > 0)


def test_the_filters_of_the_results_screen_say_who_is_asked_about(answers, city):
    rich = {"households": "income >= 60000"}
    tours = dashboard_city.tours(city / "runs" / "base").filter(pl.col("income") >= 60_000)
    top = ask(answers, "model", filters=rich)
    walk = ask(answers, "model/apart", option="walk", filters=rich)
    assert top["of"] == tours.height and walk["took"] == tours.filter(pl.col("mode") == "walk").height
    nobody = ask(answers, "model", filters={"households": "income < 0"})
    assert (nobody["of"], nobody["options"]) == (0, [])
    wrong = ask(answers, "model", filters={"households": "incme > 1"})
    assert "incme" in wrong["wrong"] and wrong["of"] == ask(answers, "model")["of"]  # everyone, until it is mended


def test_a_large_run_is_read_in_part_and_its_numbers_stand_for_all(answers, monkeypatch):
    every = ask(answers, "model/apart", option="walk")
    monkeypatch.setattr(everyone, "HOMES", 50)
    some = ask(answers, "model/apart", option="walk")
    assert some["about"] and "50 of the 80 households" in some["notes"][0] and not every["about"]
    assert some["took"] == pytest.approx(every["took"], rel=0.3)


def test_what_can_not_be_answered_says_why(answers, city, tmp_path):
    assert "no alternative 'wlak'" in ask(answers, "model/apart", 409, option="wlak")["error"]
    assert "option=" in ask(answers, "model/apart", 409)["error"]
    assert "no choices of a model 'tour_mod'" in ask(answers, "model", 409, model="tour_mod")["error"]
    other = shutil.copytree(city, tmp_path / "city")
    shutil.rmtree(other / "runs")
    none = ask(Answers(Workspace(other)), "model", run="", model="")
    assert (none["run"], none["runs"]) == (None, [])
    project = other / "project.yaml"
    project.write_text(project.read_text() + "\nmethod: monte_carlo\n")
    assert main(["run", str(other), "--name", "drawn", *dashboard_city.OPT]) == 0
    drawn = Answers(Workspace(other))
    assert (
        not ask(drawn, "model", run="drawn")["draws"] and ask(drawn, "model/apart", run="drawn", option="walk")["took"]
    )
    assert "method: eet" in ask(drawn, "model/what-if", run="drawn")["why"]
