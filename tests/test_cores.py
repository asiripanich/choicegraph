"""--cores / cores: how many cores a run may use (choicegraph/machine/cores.py): threads, processes, --workers and
blocks."""

import json
import os
import subprocess
import sys
import time

import pytest

from blockdata import city_project, fake_blocks, plan_of, shadow_with_tours
from choicegraph.core.parallel import budget
from choicegraph.core.parallel.processes import threads_for
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.machine import cores, interrupt
from choicegraph.machine.spawn import python
from citydata import copy_city


@pytest.fixture
def capped(monkeypatch):
    """The environment of a run started with --cores N, as the restarted command and every process it starts see it."""

    def cap(n: int) -> None:
        for name, value in cores.pools(n).items():
            monkeypatch.setenv(name, value)

    return cap


@pytest.fixture
def uncapped(monkeypatch):
    for name in (*cores.POOLS, cores.ENV):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("value, want", [(None, None), (1, 1), ("4", 4), (" 2 ", 2)])
def test_cores_is_a_whole_number_from_one(value, want):
    assert cores.parse(value, "--cores") == want


@pytest.mark.parametrize("value", [0, -1, "0", "many", "1.5", 2.0, True, ""])
def test_cores_that_are_not_a_whole_number_from_one_are_refused(value):
    with pytest.raises(SpecError, match="cores is the number of cores"):
        cores.parse(value, "project.yaml")


def test_a_cap_sizes_every_thread_pool_and_is_never_above_the_machine(capped, uncapped):
    assert not cores.capped() and cores.available() == cores.machine()
    env = cores.pools(3)
    assert {"NUMBA_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"} <= set(env)
    assert {"VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS", "POLARS_MAX_THREADS", "RAYON_NUM_THREADS"} <= set(env)
    assert set(env.values()) == {"3"}
    capped(1)
    assert cores.capped() and cores.available() == 1
    capped(cores.machine() + 5)
    assert cores.available() == cores.machine()


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux holds a process to some of the cores")
def test_a_process_held_to_some_of_the_cores_counts_those(uncapped):
    """As taskset, a container's set of cores and a batch scheduler do."""
    code = (
        "import os; os.sched_setaffinity(0, list(os.sched_getaffinity(0))[:1]); "
        "from choicegraph.machine import cores; print(cores.machine(), cores.available(), cores.capped()); "
        "cores.apply(1, None); print(cores.capped())"  # --cores 1, which --workers must keep to
    )
    held = subprocess.run(python("-c", code), capture_output=True, encoding="utf-8", check=True)
    assert held.stdout.split() == ["1", "1", "False", str((os.cpu_count() or 1) > 1)]


def test_the_command_starts_itself_again_with_the_pools_sized_to_the_cap(monkeypatch, uncapped):
    if cores.machine() < 2:
        pytest.skip("one core: there is nothing to cap")
    calls = []
    monkeypatch.setattr(os, "environ", os.environ.copy())  # apply sets the variables; leave the test run's alone
    monkeypatch.setattr(cores, "_start_over", lambda argv: calls.append(argv) or 3)
    code, note = cores.apply(1, ["run", "p", "--cores", "1"])
    assert code == 3 and note is None and len(calls) == 1
    assert calls[0] == python("-m", "choicegraph", "run", "p", "--cores", "1")
    assert os.environ["NUMBA_NUM_THREADS"] == os.environ["POLARS_MAX_THREADS"] == os.environ[cores.ENV] == "1"
    calls.clear()
    assert cores.apply(1, ["run", "p"]) == (None, None) and calls == []  # the pools are sized already: no second start


def test_nothing_starts_again_for_every_core_or_for_no_cap(monkeypatch, uncapped):
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(cores, "_start_over", lambda argv: pytest.fail("restarted"))
    monkeypatch.setattr(cores, "machine", os.cpu_count)  # also where the tests are held to some of them
    assert cores.apply(None, ["run", "p"]) == (None, None)
    assert cores.apply(cores.machine(), ["run", "p"]) == (None, None)
    assert cores.ENV not in os.environ


def test_more_cores_than_the_machine_has_use_the_machines_and_say_so(monkeypatch, uncapped):
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(cores, "_start_over", lambda argv: pytest.fail("restarted"))
    monkeypatch.setattr(cores, "machine", os.cpu_count)
    code, note = cores.apply(cores.machine() + 7, ["run", "p"])
    assert code is None and f"this machine has {cores.machine()}" in note


def test_the_blocks_share_the_cap_not_the_machine(capped, uncapped, monkeypatch):
    monkeypatch.setattr(cores, "machine", lambda: 8)  # GitHub's Macs have 3
    capped(4)
    assert budget.cores_at_once() == min(4, budget.MAX_AT_ONCE)
    assert threads_for(2) == dict.fromkeys(("POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), "2")
    assert threads_for(8)["POLARS_MAX_THREADS"] == "1"  # never below one
    assert cores.share_numba_threads()  # the cap sets NUMBA_NUM_THREADS; blocks cut it further
    capped(1)
    assert budget.cores_at_once() == 1


def test_a_process_uses_the_threads_a_block_cut_numba_to(uncapped):
    import numba

    before = numba.get_num_threads()
    try:
        numba.set_num_threads(1)
        assert cores.threads() == 1
    finally:
        numba.set_num_threads(before)
    assert cores.threads() == before


def test_threads_the_user_set_themselves_are_left_alone_without_a_cap(uncapped, monkeypatch):
    monkeypatch.setenv("NUMBA_NUM_THREADS", "2")
    monkeypatch.setenv("MKL_NUM_THREADS", "3")
    assert not cores.share_numba_threads()
    assert threads_for(2, cores=8) == {"POLARS_MAX_THREADS": "4", "OPENBLAS_NUM_THREADS": "4"}


def test_one_core_picks_one_block_at_a_time_whatever_the_memory(tmp_path, capped, uncapped):
    capped(1)
    plan = plan_of(city_project(tmp_path))
    for blocks in (None, 8):
        pick = budget.pick(2_875_192, budget.Budget(10.0, "asked for", asked=True), plan=plan, blocks=blocks)
        assert pick.blocks is not None and pick.blocks > 1 and pick.at_once == 1


def test_cores_in_local_yaml(tmp_path):
    project = city_project(tmp_path)
    assert ProjectDecl.load(project).cores is None
    (project / "local.yaml").write_text("cores: 2\n")
    assert ProjectDecl.load(project).cores == 2
    (project / "local.yaml").write_text("cores: 0\n")
    with pytest.raises(SpecError, match="cores is the number of cores"):
        ProjectDecl.load(project)


def test_heartbeat_in_local_yaml_and_the_command_line_wins(tmp_path):
    import argparse

    from choicegraph.core.launch import heartbeat

    project = city_project(tmp_path)
    decl = ProjectDecl.load(project)
    assert decl.heartbeat is None and heartbeat(argparse.Namespace(heartbeat=None), decl) is None
    (project / "local.yaml").write_text("heartbeat: 30\n")
    decl = ProjectDecl.load(project)
    assert decl.heartbeat == 30.0
    assert heartbeat(argparse.Namespace(heartbeat=None), decl) == 30.0
    assert heartbeat(argparse.Namespace(heartbeat="0"), decl) == 0.0
    with pytest.raises(SpecError, match="--heartbeat"):
        heartbeat(argparse.Namespace(heartbeat="-5"), decl)
    (project / "local.yaml").write_text("heartbeat: -1\n")
    with pytest.raises(SpecError, match="heartbeat"):
        ProjectDecl.load(project)


def test_the_command_line_wins_over_local_yaml(tmp_path):
    from choicegraph.cli import _wanted_cores, build_parser

    project = city_project(tmp_path)
    (project / "local.yaml").write_text("cores: 2\n")
    parse = build_parser().parse_args
    assert _wanted_cores(parse(["run", str(project)])) == 2
    (project / "runs" / "base").mkdir(parents=True)
    (project / "runs" / "base" / "run.json").write_text('{"project": "../.."}')
    assert _wanted_cores(parse(["run", "--from", str(project / "runs" / "base")])) == 2  # the project of that run
    assert _wanted_cores(parse(["run", str(project), "--cores", "1"])) == 1
    assert _wanted_cores(parse(["compile", str(project), "--cores", "3"])) == 3


def test_workers_above_the_cores_are_cut_to_them_and_said(tmp_path, monkeypatch, capsys, capped, uncapped):
    from choicegraph.cli import main

    monkeypatch.setattr(cores, "machine", lambda: 8)
    capped(2)
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    assert main(["run", str(project), "--cores", "2", "--workers", "8", "--memory", "16", "--no-compile", "-q"]) == 0
    said = capsys.readouterr().out
    assert asked == [(2, 2)] and "--workers 8: the run has 2 cores (--cores), so 2 at once" in said
    assert main(["run", str(project), "--cores", "2", "--workers", "auto", "--memory", "16", "--no-compile", "-q"]) == 0
    assert asked[1][1] == 2  # auto picks as many as the cores
    assert main(["run", str(project), "--cores", "2", "--workers", "2", "--memory", "16", "--no-compile", "-q"]) == 0
    assert asked[2] == (2, 2) and "so 2 at once" not in capsys.readouterr().out


def test_one_core_is_one_process_whatever_workers_asks(tmp_path, monkeypatch, capsys, capped, uncapped):
    from choicegraph.cli import main

    capped(1)
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    asked = fake_blocks(monkeypatch)
    monkeypatch.setattr(budget, "count_households", lambda decl, options: 3_000)
    assert main(["run", str(project), "--cores", "1", "--workers", "4", "--no-compile", "-q", "--no-save"]) == 0
    said = capsys.readouterr().out
    assert asked == [] and "--workers 4: the run has 1 core (--cores), so 1 at once" in said


@pytest.mark.slow
@pytest.mark.parametrize("asked", [[], ["--cores", "1"]], ids=["itself", "that started itself again"])
def test_another_process_stops_a_command(tmp_path, asked):
    root = copy_city(tmp_path / "city")
    steps, run = root / "packages" / "travel" / "steps.py", root / "runs" / "base"
    steps.write_text(
        steps.read_text().replace('    """Labour market', '    import time\n    time.sleep(60)\n    """L', 1)
    )
    argv = python("-m", "choicegraph", "run", str(root), "--no-compile", *asked)
    with (tmp_path / "console").open("wb") as out:
        command = subprocess.Popen(argv, stdout=out, stderr=out, **interrupt.apart())
    try:
        until = time.monotonic() + 60
        while not (run / "progress.jsonl").exists() or '"accessibility"' not in (run / "progress.jsonl").read_text():
            assert command.poll() is None and time.monotonic() < until, (tmp_path / "console").read_text()
            time.sleep(0.05)
        interrupt.stop(command.pid)
        assert command.wait(timeout=20) == 130
    finally:
        command.kill()
    assert json.loads((run / "run.json").read_text())["status"] == "stopped"
    with pytest.raises(OSError):
        interrupt.stop(command.pid)
