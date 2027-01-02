"""What one press of Start asks for (ui.run_queue): the commands go one after the other, each of their runs has a line, and Stop ends one of
them or all."""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from choicegraph.core.saved import runs
from choicegraph.errors import SpecError
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.run_queue import Runner
from citydata import copy_city


class Process:
    """A command that goes until the test ends it."""

    pid = os.getpid()

    def __init__(self):
        self.code, self.over = None, threading.Event()

    def poll(self):
        return self.code

    def wait(self):
        self.over.wait()
        return self.code

    def end(self, code=0):
        self.code = code
        self.over.set()


class Queue:
    """The runner of a project whose commands do nothing by themselves."""

    def __init__(self, root):
        self.runner, self.root, self.told = Runner(root), root, []

    def says(self, name, status="running", pid=None, **more):
        """A run writes its run.json, as it does when it begins and when it ends."""
        folder = runs.run_folder(self.root, name)
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"status": status, "started": runs.now(), **runs.process(), "pid": pid or os.getpid(), **more}
        (folder / "run.json").write_text(json.dumps(meta))

    def end(self, k, code=0):
        """The k-th command ends; back once the app has seen it."""
        job = self.runner.jobs[k]
        job.proc.end(code)
        self.until(
            lambda: job.ended is not None and not (k + 1 < len(self.runner.jobs) and self.runner.jobs[k + 1].waits())
        )

    @staticmethod
    def until(so):
        end = time.monotonic() + 10
        while not so():
            assert time.monotonic() < end
            time.sleep(0.002)

    def states(self):
        return {row["name"]: row["state"] for row in self.runner.status()["asked"]}


@pytest.fixture
def queue(tmp_path, monkeypatch):
    before = set(threading.enumerate())
    root = copy_city(tmp_path / "city")
    (root / "scenarios").mkdir()
    for name in ("a", "b"):
        (root / "scenarios" / f"{name}.yaml").write_text("options: {households: 80}\n")
    (root / "studies").mkdir()
    (root / "studies" / "sure.yaml").write_text("runs: 1\nvary: {coefficients: {tour_mode: {b_cost: {sd: 20%}}}}\n")
    out = Queue(root)
    monkeypatch.setattr(Runner, "_begin", lambda self, job, file: Process())

    def stop(pid, others=(), at_once=False):  # the command says of its runs that they stopped, and ends
        out.told.append((pid, others))
        if pid == os.getpid():
            job = out.runner.job
            for name in job.command.makes:
                if runs.run_folder(root, name).exists():
                    out.says(name, "stopped")
            job.proc.end(130)

    monkeypatch.setattr("choicegraph.ui.run_queue.interrupt.stop", stop)
    yield out
    # Nothing goes on after the test. A command that waited would begin for real, as the patches are undone by then, and the
    # CPU time of its process would be charged to the test that runs as it ends (tests/conftest.py).
    with out.runner._lock:
        out.runner._leave()
    for job in out.runner.jobs:
        if job.going():
            job.proc.end()
    out.until(lambda: not any(t.name.startswith("choicegraph-ui-") for t in set(threading.enumerate()) - before))


ALL = {"things": ["base", "scenario/a", "scenario/b", "study/sure"]}


def test_each_command_begins_once_the_one_before_it_has_ended(queue):
    seen = queue.runner.start(ALL)
    assert seen["running"] and seen["going"] and seen["command"] == "choicegraph run ." and seen["name"] == "base"
    waiting = {"a": "waiting", "b": "waiting", "sure": "waiting"}
    assert queue.states() == {"base": "running"} | waiting
    with pytest.raises(SpecError, match="run base is still going; stop it first"):
        queue.runner.start({})
    queue.says("base")
    queue.says("base", "finished", seconds=2.5)
    queue.end(0)  # nobody asks for it: the next begins by itself
    # until one of them has a folder, the first says that the command is starting, and is not stopped alone
    assert queue.states() == {"base": "finished"} | waiting | {"a": "running"}
    now = queue.runner.status()
    assert now["command"] == "choicegraph run . --scenario a,b"
    assert [(r["seconds"], r["stops"]) for r in now["asked"] if r["name"] == "a"] == [(None, False)]
    queue.says("a", pid=1 + os.getpid())
    queue.says("a", "finished", seconds=1.0)
    queue.says("b")
    assert queue.states() == {"base": "finished", "a": "finished", "b": "running", "sure": "waiting"}
    assert queue.runner.status()["name"] == "b" and queue.runner.of("a")["seconds"] == 1.0
    queue.says("b", "failed", message="no luck")
    queue.end(1, 1)
    now = queue.runner.status()  # a scenario that fails is said, and the rest goes on
    assert (now["name"], now["going"]) == ("sure", True) and queue.runner.of("b")["message"] == "no luck"
    queue.end(2)
    assert queue.states() == {"base": "finished", "a": "finished", "b": "failed", "sure": "finished"}
    assert not queue.runner.status()["going"]


def test_the_others_do_not_start_when_the_project_as_it_is_fails(queue):
    queue.runner.start(ALL)
    queue.says("base", "failed", message="no zone")
    queue.end(0, 1)
    now = queue.runner.status()
    assert (now["name"], now["status"], now["message"], now["going"]) == ("base", "failed", "no zone", False)
    assert queue.states() == {"base": "failed", "a": "left", "b": "left", "sure": "left"}
    queue.runner.start({"things": ["scenario/a"]})  # and something else may be asked for
    assert queue.states() == {"a": "running"}


def test_a_command_of_an_earlier_start_has_no_say_in_the_next(queue):
    queue.runner.start({})
    old = queue.runner.jobs[0]
    queue.end(0, code=1)
    queue.runner.start(ALL)
    queue.runner._over(old)  # as if the app saw only now that it failed
    assert queue.states() == {"base": "running", "a": "waiting", "b": "waiting", "sure": "waiting"}


def test_stop_ends_what_goes_and_what_waits(queue):
    queue.runner.start(ALL)
    queue.says("base")
    queue.runner.stop()
    queue.until(lambda: queue.runner.jobs[0].ended is not None)
    assert queue.told[0] == (os.getpid(), [])
    assert queue.states() == {"base": "stopped", "a": "left", "b": "left", "sure": "left"}
    with pytest.raises(SpecError, match="no run is going"):
        queue.runner.stop()


def test_one_of_them_is_stopped_and_the_others_go_on(queue):
    queue.runner.start(ALL)
    queue.says("base")
    queue.runner.stop("base")
    queue.until(lambda: queue.runner.jobs[1].proc is not None)
    # each scenario has a process of its own: only that is told
    other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        queue.says("a", pid=other.pid)
        queue.says("b")
        stops = {row["name"]: row["stops"] for row in queue.runner.status()["asked"]}
        assert stops == {"base": False, "a": True, "b": False, "sure": False}  # b here is the command itself
        queue.told.clear()
        queue.runner.stop("a")
        assert queue.told == [(other.pid, [])] and queue.runner.jobs[1].going()
        with pytest.raises(SpecError, match="the seeds of a and b are made together: stop them all"):
            queue.runner.stop("b")
        with pytest.raises(SpecError, match="run sure is not going"):
            queue.runner.stop("sure")
    finally:
        other.kill()
        other.communicate()


def test_a_saved_run_is_replaced_only_when_the_request_names_it(queue):
    for name in ("base", "a"):
        queue.says(name, "finished", mark="old")
    asks = {"things": ["base", "scenario/a"]}
    for more in ({}, {"replace": "base"}, {"replace": ["base"]}, {"replace": True}):
        with pytest.raises(SpecError, match="holds a saved run"):
            queue.runner.start({**asks, **more})
    assert queue.runner.jobs == []
    queue.runner.start({**asks, "replace": ["base", "a"]})
    row = queue.runner.status()["asked"][0]
    assert (row["state"], row["seconds"]) == ("running", None)  # its folder still holds the old one
    queue.end(0, 2)
    now = queue.runner.status()
    assert now["status"] == "failed" and now["put_back"] and queue.states() == {"base": "failed", "a": "left"}


@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["", "windows"])
def test_a_scenario_that_never_began_says_why_from_what_was_printed(queue, end):
    queue.runner.start({"things": ["scenario/a", "scenario/b"]})
    said = [
        "== run 1 of 2: scenario a",
        "== run 2 of 2: scenario b",
        "   scenario b: failed (exit code 2) after 2 s; the end of its console:",
        "     choicegraph run: check found problems, so nothing was run:",
        "       - scenarios/b.yaml:1: no such option",
        "   scenario a: finished in 2 s, 0.1 GB",
    ]
    queue.runner.job.output.write_bytes("".join(line + end for line in said).encode())
    queue.says("a", "finished")
    queue.end(0, 1)
    assert queue.runner.of("b")["message"].split("\n") == [
        "check found problems, so nothing was run:",
        "  - scenarios/b.yaml:1: no such option",
    ]
    assert queue.runner.status()["console"] == said


@pytest.mark.slow
def test_the_project_as_it_is_and_its_scenarios_are_made_in_one_go(tmp_path):
    root = copy_city(tmp_path / "city")
    (root / "local.yaml").write_text("options: {households: 80}\n")
    (root / "scenarios").mkdir()
    for name, change in {"near": "b_cost: -0.9", "far": "b_cost: -0.1", "wrong": "nothing: 3"}.items():
        (root / "scenarios" / f"{name}.yaml").write_text(f"coefficients: {{tour_mode: {{{change}}}}}\n")
    runner = Workspace(root).runner
    asks = {"things": ["base", "scenario/near", "scenario/wrong", "scenario/far"], "at_once": "2"}
    runner.start(asks)
    end = time.monotonic() + 90
    while (now := runner.status())["going"]:
        assert time.monotonic() < end, now
        time.sleep(0.05)
    assert {r["name"]: r["state"] for r in now["asked"]} == {
        "base": "finished",
        "near": "finished",
        "wrong": "failed",
        "far": "finished",
    }
    assert all(r["bases"] == (["base"] if r["of"] != "base" else []) for r in now["asked"])
    assert "has no coefficient nothing" in runner.of("wrong")["message"]
    assert len(runner.of("near")["progress"]["steps"]) == 3 and runner.of("near")["console"]
    metas = {name: json.loads((root / "runs" / name / "run.json").read_text()) for name in ("base", "near", "far")}
    assert metas["base"]["ended"] <= min(metas["near"]["started"], metas["far"]["started"])
