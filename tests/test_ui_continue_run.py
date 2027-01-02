"""Running only what changed, as `choicegraph ui` says it before anything starts (ui.continue_run), and what the run then says of itself."""

import json
import shutil

import pytest

from choicegraph.cli import main
from choicegraph.core.saved import runs
from choicegraph.errors import SpecError
from choicegraph.ui import commands
from choicegraph.ui.continue_run import ahead
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

RUN = ["--option", "households=80", "-q", "--no-compile", "--checkpoint", "all"]
TOURS, MODE, ACCESS = "travel.make_tours", "travel.tour_mode", "travel.accessibility"


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    root = copy_city(tmp_path_factory.mktemp("carry") / "city")
    assert main(["run", str(root), *RUN]) == 0
    return root


@pytest.fixture
def city(ran, tmp_path):
    return shutil.copytree(ran, tmp_path / "city")


def edit(root, file, was, now):
    path = root / "packages" / "travel" / file
    text = path.read_text(encoding="utf-8")
    assert was in text
    path.write_text(text.replace(was, now, 1), encoding="utf-8")


def dearer(root):
    edit(root, "models/tour_mode.csv", "b_cost,,-0.35", "b_cost,,-0.9")


def test_an_edit_runs_again_from_its_step_on_and_the_rest_is_taken_from_the_run(city):
    dearer(city)
    ws = Workspace(city)
    got = ahead(ws, "base")
    assert got["ok"] and (got["after"], got["keeps"], got["again"]) == (TOURS, [TOURS], [MODE, ACCESS])
    assert (
        got["changed"] == [{"step": MODE, "reason": "coefficients changed: tour_mode.csv"}] and got["stopped"] is None
    )

    (command,) = commands.asked(city, {"from": "base"})
    assert command.typed == "choicegraph run --from runs/base --name run-2"
    assert main([*command.argv, "-q", "--no-compile"]) == 0
    assert runs.read(city / "runs" / "run-2")["carried_on"] == {"run": "base", "after": TOURS}
    seen = ws.runner.of("run-2")
    assert seen["carried_on"]["run"] == "base" and [s["name"] for s in seen["progress"]["steps"]] == [
        "tour_mode",
        "accessibility",
    ]
    assert {r["name"]: r["places"] for r in ws.runs()["runs"]} == {"base": True, "run-2": False}
    assert ahead(ws, "run-2")["why"] == "run-2 kept no checkpoints."


def test_it_says_why_there_is_nothing_to_carry_on(city):
    assert ahead(Workspace(city), "base")["why"].startswith("Nothing to run again")
    edit(city, "steps.py", "def make_tours(step):", "def make_tours(step):\n    step.seen = 1")
    got = ahead(Workspace(city), "base")
    assert (
        not got["ok"] and got["why"] == "make_tours changed, and it is the first step, so all of the model runs again."
    )
    edit(city, "steps.py", "\n    step.seen = 1", "")
    dearer(city)
    first = next((city / "runs/base/state/checkpoints").glob("001_*"))
    shutil.rmtree(first)
    assert (
        ahead(Workspace(city), "base")["why"] == "base kept no place before tour_mode, so all of the model runs again."
    )


def test_a_run_that_failed_is_carried_on_from_where_it_got_to(city, monkeypatch):
    lacks = "def accessibility(step):\n    import os\n    if 'NO_ROADS' in os.environ:\n        raise ValueError('no roads')"
    edit(city, "steps.py", "def accessibility(step):", lacks)
    monkeypatch.setenv("NO_ROADS", "1")  # what stops it is outside the project, which stays as it is
    assert main(["run", str(city), "--name", "stopped_short", *RUN]) == 1
    got = ahead(Workspace(city), "stopped_short")
    assert (got["status"], got["stopped"], got["again"], got["changed"]) == ("failed", ACCESS, [ACCESS], [])


def test_the_command_takes_the_rest_from_the_run_and_leaves_that_as_it_is(city):
    def typed(**args):
        return commands.plan(city, args)

    got = typed(**{"from": "base", "name": "again", "cores": "2", "checkpoint": "all", "sample": "10", "memory": "8"})
    assert got["commands"] == ["choicegraph run --from runs/base --name again --memory 8 --cores 2 --checkpoint all"]
    assert (got["saves"], got["way"], got["no_base"]) == ({"from/base": "again"}, [], False)
    shutil.copytree(city / "runs/base", city / "runs/run-2")
    assert typed(**{"from": "run-2"})["saves"] == {"from/run-2": "run-3"}  # and not run-2-2
    assert typed(**{"from": "base", "name": "run-2"})["way"] == ["run-2"]
    for args, why in (
        ({"from": "base", "name": "base"}, "stays as it is"),
        ({"from": "nothing"}, "no saved run that kept checkpoints"),
        ({"from": "--base"}, "not a value"),
    ):
        with pytest.raises(SpecError, match=why):
            typed(**args)


def test_a_run_that_goes_can_not_be_carried_on(city):
    file = city / "runs/base/run.json"
    file.write_text(json.dumps({**json.loads(file.read_text()), **runs.process(), "status": "running"}))
    ws = Workspace(city)
    assert not next(r for r in ws.runs()["runs"] if r["name"] == "base")["places"] and not ahead(ws, "base")["ok"]
