"""`choicegraph ui` runs: the command it starts, progress.jsonl read back as one row per step, start and stop."""

import json
import sys
import time

import pytest

from choicegraph.spec import SpecError
from choicegraph.ui.runner import command, summarise
from choicegraph.ui.workspace import Workspace
from citydata import copy_city


def test_the_command_is_the_one_a_person_would_type(tmp_path):
    cmd = command(tmp_path, {"name": "", "memory": "16", "workers": "auto", "scenario": "dearer"})
    assert cmd == [sys.executable, "-m", "choicegraph", "run", str(tmp_path), "--name", "base", "--scenario", "dearer",
                   "--memory", "16", "--workers", "auto"]  # fmt: skip
    for bad in ({"name": "../x"}, {"name": "-x"}, {"memory": "--out /etc"}, {"workers": "2 --no-save"}):
        with pytest.raises(SpecError):
            command(tmp_path, bad)


def test_progress_lines_from_several_processes_become_one_row_per_step(tmp_path):
    def line(event, where, step, **more):
        return json.dumps({"event": event, "where": where, "package": "p", "step": step, "name": f"s{step}",
                           "loop": None, "iteration": None, **more})  # fmt: skip

    lines = [
        line("start", "shared", 1), line("end", "shared", 1, seconds=2.0, rows=10, peak_gb=1.0),
        line("start", "b1", 2), line("start", "b2", 2), line("end", "b1", 2, seconds=3.0, rows=5, peak_gb=0.5),
        line("beat", "b2", 2, memory_gb=0.7), '{"event": "sta',  # a line being written
    ]  # fmt: skip
    (tmp_path / "progress.jsonl").write_text("\n".join(lines))
    got = summarise(tmp_path / "progress.jsonl")
    first, second = got["steps"]
    assert first["status"] == "done" and first["seconds"] == 2.0 and first["rows"] == 10
    assert second["status"] == "running" and second["where"] == ["b2"] and second["ended"] == 1
    assert got["memory_gb"] == 0.7 and got["processes"] == 1  # b2's latest line; shared and b1 are done
    ended = summarise(tmp_path / "progress.jsonl", going=False)  # killed: b2 wrote no end line
    assert [s["status"] for s in ended["steps"]] == ["done", "stopped"]
    assert ended["steps"][1]["where"] == [] and ended["processes"] == 0 and ended["memory_gb"] is None
    assert summarise(tmp_path / "nothing.jsonl")["steps"] == []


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
    wait(lambda s: any(x["status"] == "running" for x in s["progress"]["steps"]))
    ws.runner.stop()
    st = wait(lambda s: not s["running"])
    assert st["status"] == "stopped" and st["progress"]["steps"][-1]["status"] == "stopped"

    ws.runner.start({"name": "three"})  # killed: it writes no end, and the app says it stopped all the same
    wait(lambda s: any(x["status"] == "running" for x in s["progress"]["steps"]))
    ws.runner.proc.kill()
    st = wait(lambda s: not s["running"])
    assert st["status"] == "stopped" and st["progress"]["steps"][-1]["status"] == "stopped"
