"""The project against an ActivitySim run, from the app (ui/compare_activitysim.py): what it starts, what it shows and what it refuses."""

import json
import os
import time

import pytest

from choicegraph.cli import main
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from compared_project import COEFFICIENTS, N, make, write_run


@pytest.fixture
def app(tmp_path):
    """A project with a coefficient that is not ActivitySim's, beside the run."""
    write_run(tmp_path / "run")
    return Answers(Workspace(make(tmp_path / "p", COEFFICIENTS.replace("0.3,0.5", "0.3,0.7"))))


def ask(app, route="against", **query):
    return json.loads(app.to_question(route, query)[1])


def send(app, **body):
    return json.loads(app.to_order("against", body)[1])


def ended(app):
    for _ in range(300):
        now = ask(app)
        if now["going"]["status"] != "running":
            return now
        time.sleep(0.1)
    raise AssertionError(now["going"])


def test_it_compares_and_shows_what_the_command_left(app, tmp_path):
    assert ask(app)["report"] is None and ask(app)["going"] == {"status": "none"}
    begun = send(app, output="../run", base_seed="0")
    assert begun["status"] == "running" and begun["command"] == "choicegraph compare activitysim ../run"
    assert "still going" in send(app, output="../run")["error"]
    assert "still going" in json.loads(app.to_order("run", {})[1])["error"]
    now = ended(app)
    assert now["going"]["status"] == "finished" and not now["changed"]  # it ends with 1, as something differs
    report = now["report"]
    assert (report["same"], report["of"], report["households"], report["verdict"]) == (1, 2, N, "look")
    assert report["output"] == str((tmp_path / "run").resolve()) and report["explained"] == []
    cars, parking = report["models"]
    assert cars["says"] == "look" and 0 < cars["differ"] < cars["choices"] == N
    assert cars["steps"] == ["auto_ownership"] and cars["first"][0].keys() >= {"who", "activitysim", "choicegraph"}
    assert (parking["says"], parking["differ"], parking["choices"]) == ("same", 0, 2 * N)

    model = tmp_path / "p/project.yaml"
    os.utime(model, (time.time() + 5, time.time() + 5))
    assert ask(app)["changed"]  # its files are not those that were compared


def test_one_model_says_why_its_first_choices_differ(app, tmp_path, monkeypatch):
    project = str(tmp_path / "p")
    monkeypatch.chdir(project)
    assert main(["compare", "activitysim", "../run"]) == 1  # from a terminal: the app shows that one too
    assert ask(app)["report"]["same"] == 1
    name = "auto_ownership_simulate"
    assert ask(app, "against/model", name=name)["report"] is None
    assert send(app, output="../run", model=name)["command"].endswith(f"--model {name} -o compare-activitysim/{name}")
    assert ended(app)["going"]["name"] == name
    first, *_ = ask(app, "against/model", name=name)["report"]["explained"]
    assert first["who"] == ask(app)["report"]["models"][0]["first"][0]["who"]
    terms = {o["option"]: {t["term"]: t for t in o["terms"]} for o in first["options"]}
    size = terms[first["choicegraph"]]["b_size[alt] * chooser.size"]
    assert size["utility"] == pytest.approx(size["coefficient"] * size["value"])
    assert ask(app)["report"]["of"] == 2  # the report of every model stays
    main(["compare", "activitysim", "../run"])
    assert ask(app, "against/model", name=name)["report"] is None  # older than what the page shows


def test_what_it_refuses_before_it_starts(app, tmp_path):
    for given, why in (
        ({}, "give the folder"),
        ({"output": "../run", "base_seed": "x"}, "x is no seed"),
        ({"output": "."}, "has no pipeline.parquetpipeline/checkpoints.parquet"),
        ({"output": "../run", "model": "../other"}, "is no model's name"),
    ):
        assert why in send(app, **given)["error"]
    assert "no comparison with ActivitySim is going" in send(app, stop=True)["error"]
    assert not (tmp_path / "p/compare-activitysim").exists()


def test_one_that_breaks_says_what_it_said(app, tmp_path):
    (tmp_path / "p/data.py").write_text("def build(world, **_):\n    raise ValueError('no such table')\n")
    send(app, output="../run")
    going = ended(app)["going"]
    assert going["status"] == "failed" and any("no such table" in line for line in going["lines"])
