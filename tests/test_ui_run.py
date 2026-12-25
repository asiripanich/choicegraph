"""`choicegraph ui` runs: the command it starts, progress.jsonl read back as one row per step, start and stop."""

import json
import subprocess
import sys
import time

import pytest

from choicegraph.core.saved.runs import process
from choicegraph.errors import SpecError
from choicegraph.ui.runner import Runner, command, free_name, summarise
from choicegraph.ui.workspace import Workspace
from citydata import copy_city


def test_the_command_is_the_one_a_person_would_type(tmp_path):
    cmd = command(tmp_path, {"name": "", "memory": "16", "workers": "auto", "scenario": "dearer"})
    assert cmd == [sys.executable, "-m", "choicegraph", "run", str(tmp_path), "--name", "base", "--scenario", "dearer",
                   "--memory", "16", "--workers", "auto"]  # fmt: skip
    for bad in ({"name": "../x"}, {"name": "-x"}, {"memory": "--out /etc"}, {"workers": "2 --no-save"}):
        with pytest.raises(SpecError):
            command(tmp_path, bad)


def test_a_saved_run_is_replaced_only_when_the_request_names_it(tmp_path):
    assert free_name(tmp_path) == "base"
    for name in ("base", "run-2"):
        (tmp_path / "runs" / name).mkdir(parents=True)
    assert free_name(tmp_path) == "run-3" and command(tmp_path, {})[-1] == "run-3"
    runner = Runner(tmp_path)
    for args in ({"name": "base"}, {"name": "base", "replace": "run-2"}, {"name": "base", "replace": True}):
        with pytest.raises(SpecError, match="runs/base holds a saved run"):
            runner.start(args)
    assert runner.proc is None


def test_progress_lines_from_several_processes_become_one_row_per_step(tmp_path):
    def line(event, where, step, **more):
        return json.dumps({"event": event, "where": where, "package": "p", "step": step, "name": f"s{step}",
                           "loop": None, "iteration": None, **more})  # fmt: skip

    lines = [
        line("start", "shared", 1), line("end", "shared", 1, seconds=2.0, rows=10, peak_gb=1.0),
        line("start", "block 1", 2), line("start", "block 2", 2), line("end", "block 1", 2, seconds=3.0, rows=5, peak_gb=0.5),
        line("beat", "block 2", 2, memory_gb=0.7), '{"event": "sta',  # a line being written
    ]  # fmt: skip
    (tmp_path / "progress.jsonl").write_text("\n".join(lines))
    got = summarise(tmp_path / "progress.jsonl")
    first, second = got["steps"]
    assert first["status"] == "done" and first["seconds"] == 2.0 and first["rows"] == 10
    assert second["status"] == "running" and second["where"] == ["block 2"] and second["ended"] == 1
    assert got["memory_gb"] == 0.7 and got["processes"] == 1  # block 2's latest line; shared and block 1 are done
    ended = summarise(tmp_path / "progress.jsonl", going=False)  # killed: block 2 wrote no end line
    assert [s["status"] for s in ended["steps"]] == ["done", "stopped"]
    assert ended["steps"][1]["where"] == [] and ended["processes"] == 0 and ended["memory_gb"] is None
    assert summarise(tmp_path / "nothing.jsonl")["steps"] == []


def test_the_steps_of_a_calibration_are_told_apart_by_its_passes(tmp_path):
    lines = [
        json.dumps(
            {"event": event, "where": f"calibration pass {k}", "package": "p", "step": 1, "name": "s", "rows": 5}
        )
        for k, event in ((1, "start"), (1, "end"), (2, "start"))
    ]
    (tmp_path / "progress.jsonl").write_text("\n".join(lines))
    first, second = summarise(tmp_path / "progress.jsonl")["steps"]
    assert (first["part"], first["status"], first["rows"]) == ("pass 1", "done", 5)
    assert (second["part"], second["status"], second["rows"]) == ("pass 2", "running", 0)


@pytest.mark.skipif(sys.platform == "win32", reason="signals")
@pytest.mark.parametrize("followed", [False, True], ids=["its own", "one it follows"])
def test_a_run_that_loses_the_first_interrupt_is_asked_again(tmp_path, monkeypatch, followed):
    # as when an interrupt lands inside a Polars query that drops it: the run goes on
    monkeypatch.setattr("choicegraph.ui.runner.ASK_AGAIN", 0.1)
    monkeypatch.setenv("COLUMNS", "20")  # ps cuts its lines at this width unless told not to
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    code = (
        "import json, pathlib, signal, sys, time\n"
        "from choicegraph.core.saved.runs import process\n"
        "run, asked = pathlib.Path(sys.argv[1]), []\n"
        "signal.signal(signal.SIGINT, lambda *_: asked.append(1))\n"
        "say = lambda s: run.write_text(json.dumps({'status': s, **process(), 'started': '2026-01-01T00:00:00'}))\n"
        "say('running')\n"
        "while len(asked) < 2: time.sleep(0.01)\n"
        "say('stopped')\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code, str(folder / "run.json"), "choicegraph"], start_new_session=True
    )
    try:
        runner = Runner(tmp_path)
        if not followed:
            runner.proc, runner.name = proc, "one"
        until = time.monotonic() + 20
        while not (folder / "run.json").exists() or (followed and not runner.status().get("running")):
            assert time.monotonic() < until, "the app does not see the run"
            time.sleep(0.02)
        runner.stop()
        assert proc.wait(20) == 0 and json.loads((folder / "run.json").read_text())["status"] == "stopped"
    finally:
        proc.kill()


def test_a_run_of_another_machine_is_not_followed(tmp_path, monkeypatch):
    # runs/ on a shared drive: a process of this machine may have the number that the other's run was given
    monkeypatch.setattr("choicegraph.ui.runner._is_run", lambda pid: True)
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    said = {"status": "running", "started": "2026-01-01T00:00:00", **process()}
    (folder / "run.json").write_text(json.dumps(said))
    assert Runner(tmp_path).status()["name"] == "one"
    (folder / "run.json").write_text(json.dumps({**said, "host": "another"}))
    assert not Runner(tmp_path).status().get("running")


@pytest.mark.slow
def test_a_run_started_from_the_app_is_saved_and_a_stopped_one_says_so(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)

    def wait(until):
        for _ in range(240):
            st = ws.runner.status()
            if until(st):
                return st
            time.sleep(0.25)
        raise AssertionError(st)

    def asleep(st):  # in the step that sleeps, not in a quick one before it that ends by the next look
        return any(x["name"] == "accessibility" and x["status"] == "running" for x in st["progress"]["steps"])

    ws.runner.start({"name": "one"})
    st = wait(lambda s: not s["running"])
    assert st["status"] == "finished" and [s["status"] for s in st["progress"]["steps"]] == ["done"] * 3
    assert [r["name"] for r in ws.runs()["runs"]] == ["one"]

    steps = root / "packages" / "travel" / "steps.py"
    steps.write_text(
        steps.read_text().replace(
            '    """Labour market access', '    import time\n    time.sleep(30)\n    """Labour', 1
        )
    )
    ws.runner.start({"name": "two"})
    wait(asleep)
    again = Workspace(root).runner  # the app started again: it follows the run, and can stop it
    st = again.status()
    assert (
        st["followed"] and st["running"] and st["name"] == "two" and st["progress"]["steps"][-1]["status"] == "running"
    )
    again.stop()
    st = wait(lambda s: not s["running"])
    assert st["status"] == "stopped" and st["progress"]["steps"][-1]["status"] == "stopped"
    st = again.status()
    assert st["followed"] and not st["running"] and st["status"] == "stopped"
    with pytest.raises(SpecError, match="no run is going"):
        again.stop()

    ws.runner.start({"name": "four", "memory": "lots"})  # refused by the command before it had a folder
    assert wait(lambda s: not s["running"])["status"] == "failed"

    ws.runner.start({"name": "one", "replace": "one", "memory": "lots"})  # refused: the run it was to replace stays
    st = wait(lambda s: not s["running"])
    assert (st["status"], st["progress"]["steps"]) == ("failed", [])
    assert json.loads((root / "runs" / "one" / "run.json").read_text())["status"] == "finished"

    ws.runner.start({"name": "three"})  # killed: it writes no end, and the app says it stopped all the same
    wait(asleep)
    ws.runner.proc.kill()
    st = wait(lambda s: not s["running"])
    assert st["status"] == "stopped" and st["progress"]["steps"][-1]["status"] == "stopped"


def test_runs_are_where_local_yaml_puts_them_and_are_not_watched(tmp_path):
    city = tmp_path / "city"
    copy_city(city)
    (city / "local.yaml").write_text("runs_dir: kept\n")
    ws = Workspace(city)
    (city / "kept").mkdir()
    before = ws.signature()
    config = city / "kept" / "base" / "config"
    config.mkdir(parents=True)
    (config / "project.yaml").write_text("name: city\n")
    (config.parent / "run.json").write_text('{"status": "finished"}')
    assert ws.signature() == before  # a run's copy of the config is not a change of the project
    seen = ws.runs()
    assert [r["name"] for r in seen["runs"]] == ["base"] and seen["free_name"] == "run-2"

    (city / "local.yaml").write_text("runs_dir: [\n")
    assert "local.yaml" in ws.project()["error"]
