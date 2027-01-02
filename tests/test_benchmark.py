"""`choicegraph benchmark`: the figures it takes from outside a run, and the command on the city."""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from choicegraph.cli import main
from choicegraph.core import benchmark
from choicegraph.machine import watch_process
from citydata import copy_city


def test_the_answer_is_the_middle_run_of_each_figure():
    runs = [
        {"seconds": s, "own_gb": g, "skims_gb": None, "total_gb": None} for s, g in ((30, 1.2), (10, 1.0), (20, 1.4))
    ]
    assert benchmark.middle(runs) == {"seconds": 20, "own_gb": 1.2, "skims_gb": None, "total_gb": None}


def test_phases_and_memory_over_time():
    lines = [(1.0, "reading\n"), (2.0, "-> shared\n"), (5.0, "-> 4 blocks, 2 at once\n")]
    assert benchmark.phases(lines, 9.0) == [("shared", 2.0, 5.0), ("4 blocks, 2 at once", 5.0, 9.0)]
    assert benchmark.trace([(0.1, 1.0), (1.9, 3.0), (2.5, 2.0), (6.1, 1.0)]) == [3.0, 2.0, 0.0, 1.0]


def test_a_shell_that_only_names_a_run_is_not_one():
    for command in (
        "python -m choicegraph run city",
        "/usr/bin/python3.13 -u -m choicegraph tune city",
        "/v/bin/activitysim run",
        "choicegraph study city",
    ):
        assert watch_process.RUNNING.search(command), command
    for command in ("bash -c choicegraph run city", "vim choicegraph/core/run.py", "python -m pytest tests"):
        assert not watch_process.RUNNING.search(command), command


def test_a_computer_that_is_busy_or_on_battery_is_not_timed(monkeypatch):
    monkeypatch.setattr(watch_process, "on_battery", lambda: True)
    monkeypatch.setattr(benchmark, "unfit", lambda others: ["it is on battery"])
    with pytest.raises(benchmark.NotRun, match="not fit to time on"):
        benchmark._ready(False, print)
    assert benchmark._ready(True, print) == ["it is on battery"]


def test_the_processes_that_a_process_started_are_seen():
    child = subprocess.Popen([sys.executable, "-I", "-S", "-c", "input()"], stdin=subprocess.PIPE)
    try:
        assert {os.getpid(), child.pid} <= set(watch_process.family(os.getpid()))
    finally:
        child.communicate(b"\n")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not say what is in the file cache")
def test_how_much_of_a_file_is_in_memory(tmp_path):
    (tmp_path / "store").mkdir()
    (tmp_path / "store" / "a.bin").write_bytes(b"1" * 100_000)
    (tmp_path / "store" / "empty").write_bytes(b"")
    (only,) = watch_process.cached_files([tmp_path / "store"])
    only.path.read_bytes()
    assert only.resident() == only.size == 100_000
    only.drop()  # whether the pages leave is the system's to say


def test_a_long_look_at_the_skims_does_not_stop_the_looks_at_memory():
    counting, release, done = threading.Event(), threading.Event(), threading.Event()

    class Skims:
        def resident(self):
            counting.set()
            release.wait(10)  # seconds, as for skims larger than memory
            return 7

    seen = benchmark._Seen()
    watch = threading.Thread(
        target=benchmark._watch, args=(os.getpid(), time.perf_counter(), [Skims()], done, seen, True)
    )
    watch.start()
    try:
        assert counting.wait(5)
        before, until = len(seen.series), time.monotonic() + 5
        while len(seen.series) < before + 3 and time.monotonic() < until:
            time.sleep(0.01)
        assert len(seen.series) >= before + 3
    finally:
        done.set()
        release.set()
        watch.join(5)
    assert seen.skims == 7 and seen.own > 0


def test_a_refused_benchmark_leaves_nothing_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "unfit", lambda others: ["it is on battery"])
    city = copy_city(tmp_path / "city")
    assert main(["benchmark", str(city), "--out", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out").exists() and not (city / "benchmarks").exists()


def test_the_command_times_a_run_and_keeps_it(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(benchmark, "unfit", lambda others: [])
    city = copy_city(tmp_path / "city")
    command = ["benchmark", str(city), "--runs", "1", "--out", str(tmp_path / "out"), "--anyway"]
    command += ["--no-compile", "--option", "households=100"]
    assert main(command) == 0
    out = json.loads((tmp_path / "out" / "benchmark.json").read_text(encoding="utf-8"))
    assert out["households"] == 100 and len(out["runs"]) == 1
    assert out["middle"]["seconds"] > 0 and out["middle"]["own_gb"] > 0
    assert out["flags"] == "--no-compile --option households=100" and str(tmp_path) not in json.dumps(out)
    assert "time, seconds" in capsys.readouterr().out
    assert main(command) == 0  # the run that is done is kept
    assert json.loads((tmp_path / "out" / "benchmark.json").read_text(encoding="utf-8"))["runs"] == out["runs"]
    assert main([*command[:-1], "households=200"]) == 2  # and is not taken for another benchmark's
