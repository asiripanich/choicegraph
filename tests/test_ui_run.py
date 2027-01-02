"""`choicegraph ui` runs: the command it starts, progress.jsonl read back as one row per step, start and stop."""

import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import calibration_city
from choicegraph.core.saved import extra_run_files, runs, seeds, study_runs
from choicegraph.core.saved.runs import process
from choicegraph.errors import SpecError
from choicegraph.machine import interrupt
from choicegraph.ui.commands import Command
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.run_queue import Job, Runner, _reason, summarise
from citydata import copy_city, copy_loop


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
    assert first["peak_gb"] == 1.0 and second["peak_gb"] == 0.5
    assert got["memory_gb"] == 0.7 and got["processes"] == 1  # block 2's latest line; shared and block 1 are done
    ended = summarise(tmp_path / "progress.jsonl", going=False)  # killed: block 2 wrote no end line
    assert [s["status"] for s in ended["steps"]] == ["done", "stopped"]
    assert ended["steps"][1]["where"] == [] and ended["processes"] == 0 and ended["memory_gb"] is None
    assert summarise(tmp_path / "nothing.jsonl")["steps"] == []


def test_the_blocks_of_a_step_and_the_passes_of_a_loop_are_read_from_the_progress_lines(tmp_path):
    def line(event, where, **more):
        return json.dumps({"event": event, "where": where, "package": "p", "step": 1, "name": "s1", "loop": "supply",
                           "iteration": 2, "blocks": 3, **more})  # fmt: skip

    began = (datetime.now() - timedelta(seconds=40)).isoformat()
    lines = [
        json.dumps({"event": "pass", "loop": "supply", "iteration": 1, "seconds": 9.5, "demand_change": None, "converged": False}),
        line("start", "pass 2, block 2", at=began), line("start", "pass 2, block 1", at=began),
        line("end", "pass 2, block 2", seconds=3.0, memory_gb=0.4),
    ]  # fmt: skip
    (tmp_path / "progress.jsonl").write_text("\n".join(lines))
    got = summarise(tmp_path / "progress.jsonl")
    assert got["passes"] == [
        {"part": None, "loop": "supply", "iteration": 1, "seconds": 9.5, "demand_change": None, "converged": False}
    ]
    (step,) = got["steps"]
    assert step["blocks"] == 3 and step["held_gb"] == 0.4 and 40 <= step["seconds"] < 70
    assert step["parts"] == [
        {"block": 1, "status": "running", "seconds": None},
        {"block": 2, "status": "done", "seconds": 3.0},
    ]
    (ended,) = summarise(tmp_path / "progress.jsonl", going=False)["steps"]
    assert ended["parts"][0]["status"] == "stopped" and ended["seconds"] == 3.0


def test_the_peaks_of_the_blocks_are_added_up_as_steps_csv_has_them(tmp_path):
    lines = [
        json.dumps(
            {"event": "end", "where": where, "package": "p", "step": 1, "name": "s1", "seconds": 1, "peak_gb": gb}
        )
        for where, gb in (("b1", 0.2), ("b2", 0.3), (None, 0.4))  # None: the run's own process, after the blocks
    ]
    (tmp_path / "progress.jsonl").write_text("\n".join(lines))
    assert summarise(tmp_path / "progress.jsonl")["steps"][0]["peak_gb"] == 0.5


def wait(runner, until=lambda st: not st["running"]):
    """The runner's status once it is so: by default, once no run is going."""
    end = time.monotonic() + 60
    while not until(st := runner.status()):
        assert time.monotonic() < end, st
        time.sleep(0.05)
    return st


def saved(folder, **meta):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(
        json.dumps({"status": "running", "started": runs.now(), "host": process()["host"], **meta})
    )


def test_two_runs_that_go_are_each_read_and_stopped_by_name(tmp_path):
    code = "import time\nfrom choicegraph.machine import interrupt\nwith interrupt.noted():\n    print(flush=True)\n    while True: time.sleep(0.01)\n"
    pipes = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL}
    going = {n: subprocess.Popen([sys.executable, "-c", code], **pipes) for n in ("one", "two")}
    try:
        for name, proc in going.items():
            proc.stdout.readline()  # it listens now
            saved(tmp_path / "runs" / name, pid=proc.pid)
        saved(tmp_path / "runs" / "old", status="finished", seconds=3.0, peak_gb=0.2)
        runner = Runner(tmp_path)
        assert all(runner.of(name)["running"] for name in going)
        old = runner.of("old")
        assert not old["running"] and old["status"] == "finished" and (old["seconds"], old["peak_gb"]) == (3.0, 0.2)
        with pytest.raises(SpecError, match="there is no saved run 'new'"):
            runner.of("new")
        with pytest.raises(SpecError, match="run old is not going"):
            runner.stop("old")
        runner.stop("one")
        going["one"].wait(timeout=30)
        assert going["two"].poll() is None and not runner.of("one")["running"] and runner.of("two")["running"]
    finally:
        for proc in going.values():
            proc.kill()
            proc.communicate()


def test_a_process_with_a_dead_runs_number_is_not_taken_for_the_run(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "input()", "choicegraph", "run"], stdin=subprocess.PIPE)
    try:
        saved(tmp_path / "runs" / "old", pid=other.pid, started="2026-01-01T00:00:00+00:00")
        runner = Runner(tmp_path)
        assert runner.status() == {"started": False}
        with pytest.raises(SpecError, match="no run is going"):
            runner.stop()
        assert runs.list_runs(tmp_path)[0]["meta"]["status"] == "stopped"
        assert runs.prepare(tmp_path / "runs" / "old") is not None  # a new run may have its name
        saved(tmp_path / "runs" / "new", pid=other.pid)
        now = runner.status()
        assert now["running"] and now["name"] == "new" and now["seconds"] < 60
        other.kill()  # a zombie until its parent looks
        until = time.monotonic() + 10
        while runner.status()["running"]:
            assert time.monotonic() < until
            time.sleep(0.02)
        assert runner.status()["status"] == "stopped"
    finally:
        other.kill()
        other.wait()


def test_a_batch_of_test_runs_says_how_many_are_done_and_shows_the_one_that_started_last(tmp_path):
    (tmp_path / "project.yaml").write_text("name: x\n")
    folder = tmp_path / "runs" / "base-trials"
    saved(tmp_path / "runs" / "base", status="finished")
    here = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    runner = Runner(tmp_path)
    job = Job(Command(("trial",), {"base-trials": "trial/base"}, "choicegraph trial"), here, tmp_path / "printed")
    (tmp_path / "printed").write_text("fares: 10% higher\n")
    runner.jobs = [job]
    try:
        asked = {"kind": "trial", "base": {"folder": "../base", "name": "base"}, "wanted": ["fares", "fuel", "time"]}
        record = study_runs.Record(folder, tmp_path, asked, None, extra_run_files.FILE)
        record.set("base_again", "", "finished", seconds=2.0, peak_gb=0.1)
        record.set("fares", "a", "finished", taken="../fares", whole=True)
        record.set("fuel", "b", "running")
        saved(folder / "runs" / "base_again", status="finished", started="2026-01-01T10:00:00")
        saved(folder / "runs" / "fuel", pid=here.pid)
        (folder / "runs" / "fuel" / "progress.jsonl").write_text(
            json.dumps({"event": "start", "where": None, "package": "p", "step": 1, "name": "s1"})
        )
        st = runner.status()
        (row,) = st["asked"]
        assert (row["of"], row["state"], row["done"], row["whole"]) == ("trial/base", "running", 1, 3)
        assert st["shown"] == "base-trials/fuel" and st["batch"] == {"kind": "trial", "base": "base", "about": {}}
        assert [s["status"] for s in st["progress"]["steps"]] == ["running"]
        assert here.pid in runner._parts(["base-trials"], 0)
        record.set("fuel", "b", "failed", seconds=1.0, peak_gb=0.1, message="no skim SOV")
        record.end("finished")
        here.communicate(b"\n")
        (row,) = runner.status()["asked"]
        assert (row["state"], row["done"], row["whole"]) == ("finished", 1, 3)
        assert runner.of("base-trials")["message"] == "no skim SOV"
        (listed,) = [r for r in Workspace(tmp_path).runs()["runs"] if r["name"] == "base-trials"]
        assert (listed["batch"], listed["opens"], listed["status"]) == ("trial", False, "trial, 1 of 3 runs")
    finally:
        here.kill()


def test_a_run_of_several_seeds_is_followed_and_stopped(tmp_path):
    folder = tmp_path / "runs" / "often"
    (tmp_path / "project.yaml").write_text("name: x\n")
    code = (
        "import time\n"
        "from choicegraph.machine import interrupt\n"
        "try:\n"
        "    with interrupt.noted():\n"
        "        print('ready', flush=True)\n"
        "        while True: time.sleep(0.01)\n"  # one long sleep misses a signal that comes just before it
        "except KeyboardInterrupt: print('stopped')\n"
    )
    whole, one = (subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(2))
    try:
        record = seeds.Record(folder, tmp_path, "often", None, [1, 2])
        record.meta["pid"] = whole.pid
        record._write()
        saved(folder / "seed_1", status="finished", seconds=1.0)
        saved(folder / "seed_2", pid=one.pid)
        progress = {"event": "start", "where": None, "package": "p", "step": 1, "name": "s1"}
        (folder / "seed_2" / "progress.jsonl").write_text(json.dumps(progress))
        assert [p.stdout.readline() for p in (whole, one)] == ["ready\n"] * 2  # both can be interrupted
        runner = Runner(tmp_path)
        st = runner.status()
        assert st["running"] and (st["name"], st["shown"]) == ("often", "often/seed_2") and st["status"] == "running"
        assert [s["status"] for s in st["progress"]["steps"]] == ["running"]
        runner.stop()  # neither leads a group of processes: each is told
        assert [p.communicate(timeout=10)[0] for p in (whole, one)] == ["stopped\n"] * 2
        assert not runner.status()["running"] and runner.status()["status"] == "stopped"
    finally:
        for p in (whole, one):
            p.kill()


@pytest.mark.slow
def test_a_run_in_blocks_goes_until_its_combine_phase_has_ended(tmp_path):
    root = copy_loop(tmp_path / "city", passes=2)
    argv = ["run", str(root), "--name", "b", "--workers", "2", "--no-compile", "-q"]
    proc = subprocess.Popen([sys.executable, "-P", "-m", "choicegraph", *argv], **interrupt.apart())
    seen, began, folder, whole = set(), set(), root / "runs" / "b", []
    try:
        while proc.poll() is None:
            row = next((r["meta"] for r in runs.list_runs(root)), {"status": None})
            if proc.poll() is None:
                seen.add(row["status"])
            began.add(row.get("started"))
            if row["status"] in ("checkpoint", "finished"):  # nothing is left to write but how it ended
                whole.append(
                    (folder / "outputs" / "travel" / "summaries").is_dir() and not (folder / "blocks").exists()
                )
            time.sleep(0.01)
    finally:
        proc.kill()
    # the run ends a moment after it wrote every file (checkpoint) and that it finished
    assert proc.returncode == 0 and seen <= {None, "running", "checkpoint", "finished"} and all(whole)
    assert len(began - {None}) == 1  # the start of the run, not of a block
    meta = json.loads((root / "runs" / "b" / "run.json").read_text())
    assert meta["status"] == "finished" and "pid" not in meta and meta["seconds"] > 0


@pytest.mark.slow
def test_a_run_from_the_app_says_why_it_failed_and_ignores_the_projects_queue_py(tmp_path):
    root = copy_city(tmp_path / "city")
    (root / "queue.py").write_text("# hides the queue of Python's own from `python -m`\n")
    ws = Workspace(root)
    ws.runner.start({"name": "one"})
    st = wait(ws.runner)
    meta = json.loads((root / "runs" / "one" / "run.json").read_text())
    assert (st["status"], st["message"], st["seconds"]) == ("finished", None, meta["seconds"])

    # before its first step, and the run that it was to replace is left
    data, made = root / "data.py", "    n_p = len(member)\n"
    assert made in (was := data.read_text())
    data.write_text(was.replace(made, f"{made}    member[0] = 999999\n"))
    ws.runner.start({"name": "one", "replace": "one"})
    st = wait(ws.runner)
    assert st["status"] == "failed" and st["shown"] is None and any("no step ran" in line for line in st["console"])
    assert "999999" in st["message"] and "no step ran" not in st["message"] and st["progress"]["steps"] == []
    assert json.loads((root / "runs" / "one" / "run.json").read_text()) == meta
    data.write_text(was)

    walk = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    was = walk.read_text()
    walk.write_text(was.replace("transit_pass", "transit_past"))
    ws.runner.start({"name": "two"})  # refused before it had a folder
    st = wait(ws.runner)
    assert st["status"] == "failed" and "transit_past" in st["message"] and st["shown"] is None
    walk.write_text(was)

    steps = root / "packages" / "travel" / "steps.py"
    steps.write_text(
        steps.read_text().replace('    """Labour market access', '    raise ValueError("no zone")\n    """L', 1)
    )
    ws.runner.start({"name": "two"})
    st = wait(ws.runner)
    assert st["status"] == "failed" and "accessibility" in st["message"] and "no zone" in st["message"]
    assert [s["status"] for s in st["progress"]["steps"]][-1] == "failed"
    row = {r["name"]: r for r in ws.runs()["runs"]}["two"]
    assert row["outcome"] == "failed" and row["opens"]
    v = ws.run("two")
    assert v["meta"]["message"] == st["message"] and v["meta"]["flow"] and v["summaries"] == []
    assert v["steps"][-1]["name"] == "accessibility" and v["steps"][-1]["status"] == "stopped"


def test_the_reason_a_run_failed_is_its_report_and_not_what_is_printed_after_it():
    left = "no step ran, so /p/runs/base is left as it was"
    trace = ["Traceback (most recent call last):", "  File a"]
    for console, why in (
        (["memory: 8 GB", "stopped: 2 problems:", "  one", "", left], "2 problems:\n  one"),
        (
            [
                *("stopped: old", "FAILED in the inputs", "  ValueError: no"),
                *trace,
                "ValueError: no",
                left,
                "kernels: 5",
            ],
            "FAILED in the inputs\n  ValueError: no",
        ),
        (["choicegraph run: --memory 'lots'", "  is no amount"], "--memory 'lots'\n  is no amount"),
        ([*trace, "ImportError: no"], "ImportError: no"),
        ([], None),
    ):
        assert _reason(console) == why


def test_the_run_screen_reads_the_run_order_of_another_flow(tmp_path):
    root = copy_city(tmp_path / "city", "travel", "landuse")
    project = root / "project.yaml"
    flows = "run:\n  all: [travel, landuse]\n  short: [travel]\n"
    project.write_text(project.read_text().replace("run: [travel, landuse]", flows))
    ws = Workspace(root, flow="short")
    assert ws.project()["flow"] == "short" and {s["package"] for s in ws.steps()["steps"]} == {"travel"}
    own, other = ws.of_flow("short"), ws.of_flow("all")
    assert own["order"] == ws.steps() and own["problems"] == ws.project()["problems"]
    assert {s["package"] for s in other["order"]["steps"]} == {"travel", "landuse"} and other["error"] is None
    assert "nothing" in ws.of_flow("nothing")["error"]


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


@pytest.mark.parametrize("followed", [False, True], ids=["its own", "one it follows"])
def test_a_run_that_loses_the_first_interrupt_is_asked_again(tmp_path, monkeypatch, followed):
    # as when an interrupt lands inside a Polars query that drops it: the run goes on
    monkeypatch.setattr("choicegraph.ui.run_queue.ASK_AGAIN", 0.1)
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    code = (
        "import json, pathlib, signal, sys, time\n"
        "from choicegraph.core.saved.runs import process\n"
        "from choicegraph.machine import interrupt\n"
        "run, asked = pathlib.Path(sys.argv[1]), []\n"
        "signal.signal(signal.SIGINT, lambda *_: asked.append(1))\n"
        "now = time.strftime('%Y-%m-%dT%H:%M:%S')\n"
        "say = lambda s: run.write_text(json.dumps({'status': s, **process(), 'started': now}))\n"
        "with interrupt.noted():\n"
        "    say('running')\n"
        "    while len(asked) < 2: time.sleep(0.01)\n"
        "time.sleep(0.6)\n"  # it is asked again meanwhile, and on Windows it listens no more
        "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"  # one that is on its way would end Python as it closes, with -2
        "say('stopped')\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", code, str(folder / "run.json")], **interrupt.apart())
    try:
        runner = Runner(tmp_path)
        if not followed:
            runner.jobs = [Job(Command(("run",), {"one": "base"}, "choicegraph run ."), proc=proc)]
        until = time.monotonic() + 20
        while not (folder / "run.json").exists() or (followed and not runner.status().get("running")):
            assert time.monotonic() < until, "the app does not see the run"
            time.sleep(0.02)
        runner.stop()
        assert proc.wait(20) == 0 and json.loads((folder / "run.json").read_text())["status"] == "stopped"
    finally:
        proc.kill()


@pytest.mark.parametrize("polls", range(8))
def test_a_run_that_ends_while_the_app_reads_it_is_told_as_ended(tmp_path, polls):
    """polls: how often the process still goes when it is asked. It was stopped, and the run it was to replace is back."""
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    before = {"status": "finished", "started": "2026-01-01T00:00:00"}
    (folder / "run.json").write_text(json.dumps(before))
    answers = iter([None] * polls)
    proc = SimpleNamespace(pid=1, poll=lambda: next(answers, 1))
    runner = Runner(tmp_path)
    command = Command(("run",), {"one": "base"}, "choicegraph run .")
    runner.jobs = [Job(command, proc=proc, told_to_stop=True, before={"one": before})]
    st = runner.status()
    assert st["running"] or (st["status"], st["put_back"], st["returncode"]) == ("stopped", True, 1)


def test_a_run_that_heard_the_stop_and_listens_no_more_is_left_to_end(tmp_path, monkeypatch):
    # as on Windows, where a run that is ending can't be told anything: the app must not end it before it says `stopped`
    monkeypatch.setattr("choicegraph.ui.run_queue.ASK_AGAIN", 0.1)
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    told = []

    def stop(pid, others=(), at_once=False):
        told.append(at_once)
        if len(told) > 1:
            raise OSError("it does not listen")

    monkeypatch.setattr("choicegraph.ui.run_queue.interrupt.stop", stop)
    (folder / "run.json").write_text(json.dumps({"status": "running", **process(), "started": runs.now()}))
    code = 'import pathlib, sys, time; time.sleep(1); pathlib.Path(sys.argv[1]).write_text(\'{"status": "stopped"}\')'
    proc = subprocess.Popen([sys.executable, "-c", code, str(folder / "run.json")], **interrupt.apart())
    try:
        runner = Runner(tmp_path)
        runner.jobs = [Job(Command(("run",), {"one": "base"}, "choicegraph run ."), proc=proc)]
        runner.stop()
        assert proc.wait(20) == 0 and json.loads((folder / "run.json").read_text())["status"] == "stopped"
        assert len(told) > 1 and not any(told)
    finally:
        proc.kill()


def test_a_run_of_another_machine_is_not_followed(tmp_path):
    # runs/ on a shared drive: a process of this machine may have the number that the other's run was given
    folder = tmp_path / "runs" / "one"
    folder.mkdir(parents=True)
    said = {"status": "running", "started": runs.now(), **process()}
    (folder / "run.json").write_text(json.dumps(said))
    assert Runner(tmp_path).status()["name"] == "one"
    (folder / "run.json").write_text(json.dumps({**said, "host": "another"}))
    assert not Runner(tmp_path).status().get("running")


@pytest.mark.slow
def test_a_run_started_from_the_app_is_saved_and_a_stopped_one_says_so(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)

    def asleep(st):  # in the step that sleeps, not in a quick one before it that ends by the next look
        return any(x["name"] == "accessibility" and x["status"] == "running" for x in st["progress"]["steps"])

    ws.runner.start({"name": "one"})
    st = wait(ws.runner)
    assert st["status"] == "finished" and [s["status"] for s in st["progress"]["steps"]] == ["done"] * 3
    assert [r["name"] for r in ws.runs()["runs"]] == ["one"]

    steps = root / "packages" / "travel" / "steps.py"
    steps.write_text(
        steps.read_text().replace(
            '    """Labour market access', '    import time\n    time.sleep(30)\n    """Labour', 1
        )
    )
    ws.runner.start({"name": "two"})
    wait(ws.runner, asleep)
    again = Workspace(root).runner  # the app started again: it follows the run, and can stop it
    st = again.status()
    assert (
        st["followed"] and st["running"] and st["name"] == "two" and st["progress"]["steps"][-1]["status"] == "running"
    )
    again.stop()
    st = wait(ws.runner)
    assert st["status"] == "stopped" and st["progress"]["steps"][-1]["status"] == "stopped"
    st = again.status()
    assert st["followed"] and not st["running"] and st["status"] == "stopped"
    with pytest.raises(SpecError, match="no run is going"):
        again.stop()

    ws.runner.start({"name": "three"})  # killed: it writes no end, and the app says it stopped all the same
    wait(ws.runner, asleep)
    ws.runner.job.proc.kill()
    st = wait(ws.runner)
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
    assert [r["name"] for r in seen["runs"]] == ["base"] and ws.runner.plan({})["saves"] == {"base": "run-2"}

    (city / "local.yaml").write_text("runs_dir: [\n")
    assert "local.yaml" in ws.project()["error"]


@pytest.mark.slow
def test_a_calibration_from_the_app_shows_its_passes_and_a_stopped_one_puts_the_last_result_back(tmp_path):
    root = calibration_city.make(tmp_path / "city")
    (root / "local.yaml").write_text("options: {households: 600}\n")
    runner = Workspace(root).runner
    with pytest.raises(SpecError, match="no calibrations/nodes/calibration.yaml; closest: modes"):
        runner.start({"calibration": "nodes"})

    runner.start({"calibration": "modes"})
    wait(runner, lambda s: s["running"] and s["calibration"]["passes"])  # the first pass shows while the next one goes
    st = wait(runner)
    done = st["calibration"]
    assert (st["status"], st["name"], done["name"], done["limit"]) == ("finished", "modes", "modes", 6)
    assert [p["number"] for p in done["passes"]] == list(range(1, len(done["passes"]) + 1))
    assert done["passes"][0]["met"] < done["passes"][-1]["met"] == done["passes"][-1]["rows"] == 7

    was = {f: f.read_bytes() for f in (root / "scenarios").iterdir()}
    with pytest.raises(SpecError, match="runs/modes holds a saved run"):
        runner.start({"calibration": "modes"})
    runner.start({"calibration": "modes", "replace": "modes"})
    wait(runner, lambda s: s["calibration"]["passes"])
    runner.stop()
    st = wait(runner)
    assert (st["status"], st["put_back"]) == ("stopped", True) and st["calibration"]["passes"]
    assert {f: f.read_bytes() for f in (root / "scenarios").iterdir()} == was


@pytest.mark.slow
def test_a_stopped_calibration_is_carried_on_from_the_app(tmp_path):
    root = calibration_city.make(tmp_path / "city")
    (root / "local.yaml").write_text("options: {households: 600}\n")
    ws = Workspace(root)
    runner = ws.runner

    def stopped():
        return ws.calibrations()["calibrations"][0]["stopped"]

    assert stopped() is None
    runner.start({"calibration": "modes", "passes": "1"})  # it uses up the passes it may make
    wait(runner)
    at = stopped()
    assert (at["passes"], at["used_up"], at["refused"], at["changed"]) == (1, True, None, [])
    assert at["best"]["number"] == 1 and at["best"]["met"] < at["best"]["rows"] == 7

    asked = {"calibration": "modes", "resume": True, "sample": "9", "passes": "6", "replace": "modes"}
    runner.start(asked)
    st = wait(runner)
    assert st["command"] == "choicegraph calibrate modes --resume --passes 6"
    done = st["calibration"]
    assert (st["status"], done["from"], done["limit"]) == ("finished", 1, 6)
    assert [p["number"] for p in done["passes"]] == list(range(1, len(done["passes"]) + 1))
    assert done["passes"][-1]["met"] == 7 and stopped() is None
