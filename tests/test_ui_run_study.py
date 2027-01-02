"""A study started from the app (ui/run_queue.py, ui/run_study.py): what it would run, how far it is, and stopping and carrying on."""

import json
import time

import pytest

from choicegraph.core.saved import runs
from choicegraph.errors import SpecError
from choicegraph.ui import run_study
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.run_queue import Runner
from citydata import copy_city

FARES = "description: how far?\nruns: 2\nscenarios: [cheap]\nvary:\n  constants:\n    fare: {from: -20%, to: +50%}\n"


@pytest.fixture
def city(tmp_path):
    root = copy_city(tmp_path / "city")
    (root / "constants.yaml").write_text("fare: 1.5\nwalk_limit: 3\n")
    for name, text in {"studies/fares.yaml": FARES, "scenarios/cheap.yaml": "constants: {walk_limit: 2}\n"}.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(text)
    return root


FORM = {"things": ["study/fares"]}


def wait(runner, until=lambda st: not st.get("going")):
    end = time.monotonic() + 120
    while not until(st := runner.status()):
        assert time.monotonic() < end, st
        time.sleep(0.05)
    return st


def put(folder, **meta):
    (folder / "runs").mkdir(parents=True, exist_ok=True)
    (folder / "study.json").write_text(json.dumps({**runs.process(), "started": runs.now(), **meta}))


def test_what_a_study_would_run_is_told_before_it_starts(city):
    ws = Workspace(city)
    told = run_study.ahead(ws, "fares")
    assert (told["runs"], told["draws"], told["scenarios"]) == (6, 2, ["cheap"])
    assert told["varies"] == [{"name": "fare", "own": "1.5", "range": "from -20% to +50%"}]
    assert "which input moves a result most" in told["notes"][-1]
    (city / "studies/fares.yaml").write_text(FARES.replace("fare:", "fair:"))
    assert "fair" in run_study.ahead(Workspace(city), "fares")["error"]


def test_the_run_screen_lists_a_study_as_one(city):
    put(city / "runs/fares", status="running", runs={}, wanted=["base_000"])
    (row,) = Workspace(city).runs()["runs"]
    assert (row["name"], row["study"], row["times"], row["outcome"]) == ("fares", True, False, "running")


def test_how_far_a_study_is(tmp_path):
    folder = tmp_path / "runs/fares"
    each = {
        "base_000": {"status": "finished", "seconds": 10.0, "peak_gb": 1.5},
        "base_001": {"status": "finished", "seconds": 20.0, "peak_gb": 2.5},
        "base_002": {"status": "failed", "seconds": 1.0, "message": "no zone 7"},
        "base_003": {"status": "running"},
        "base_004": {"status": "running"},
        "base_009": {"status": "finished", "seconds": 9.0},  # of a study that had more
    }
    put(folder, status="running", runs=each, wanted=[f"base_{k:03}" for k in range(9)], flow="full")
    st = Runner(tmp_path).status()
    assert (st["name"], st["shown"], st["running"], st["status"]) == ("fares", "fares/base_004", True, "running")
    assert st["study"] == {
        "done": 2, "of": 9, "now": ["base_003", "base_004"], "failed": [{"name": "base_002", "message": "no zone 7"}],
        "failures": 1, "left": 45,
    }  # fmt: skip
    assert (st["peak_gb"], st["message"], st["flow"]) == (2.5, "no zone 7", "full")
    put(folder, status="running", pid=2**22 + 1, runs=each, wanted=["base_000", "base_003"])
    st = Runner(tmp_path).of("fares")  # its process is gone
    assert (st["status"], st["study"]["now"], st["shown"]) == ("stopped", [], "fares/base_000")


@pytest.mark.slow
def test_a_study_from_the_app_runs_is_stopped_and_carries_on(city):
    ws, hold = Workspace(city), city / "hold"
    steps = city / "packages/travel/steps.py"
    slow = f'    import os, sys, time\n    while os.path.exists({str(hold)!r}) and "base_000" not in str(sys.argv):\n'
    steps.write_text(steps.read_text().replace('    """Labour', slow + '        time.sleep(0.05)\n    """Labour', 1))
    hold.touch()  # every run but the first waits while it is there

    def held(st):
        return st.get("study") and st["study"]["done"] == 1 and st["study"]["now"]

    ws.runner.start(FORM)
    st = wait(ws.runner, held)
    assert st["study"]["of"] == 6 and not st["followed"] and st["command"] == "choicegraph study fares"
    with pytest.raises(SpecError, match="still going"):
        ws.runner.start({})
    ws.runner.stop("fares")
    st = wait(ws.runner)
    assert st["status"] == "stopped" and st["study"]["done"] == 1
    assert ws.runner.plan(FORM)["studies"]["fares"]["kept"] == 1

    hold.unlink()
    ws.runner.start(FORM)
    st = wait(ws.runner)
    assert (st["status"], st["study"]["done"], st["study"]["failures"]) == ("finished", 6, 0), st["study"]["failed"]
    (city / "constants.yaml").write_text("fare: 1.6\nwalk_limit: 3\n")
    changed = ws.runner.plan(FORM)["studies"]["fares"]["changed"]
    assert "fare" in changed
    with pytest.raises(SpecError, match="fare"):
        ws.runner.start(FORM)  # refused, and what is there stays
