"""A run in blocks (core.parallel.blocks): the shared phase on every household together, blocks that load their share of
the save and leave, the combine phase over the blocks' saves. The run is the run of one process, whatever the number of blocks."""

import json
import os
import re
import subprocess
import sys
from dataclasses import replace

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from blockdata import (
    CITY_STEPS,
    NOTE,
    again_model,
    city_project,
    empty_job,
    plan_of,
    shadow_with_tours,
    two_loops,
    whole_run,
    workplaces,
)
from choicegraph.core.choices.rounds import Chain
from choicegraph.core.launch import RunRequest
from choicegraph.core.packages.decl import Declarations, EntityDecl
from choicegraph.core.packages.phases import BLOCKS, COMBINE, ONCE, SHARED
from choicegraph.core.parallel import blocks, combine
from choicegraph.core.parallel.merge import _each_key_once, _world
from choicegraph.core.parallel.phase_work import Block
from choicegraph.core.project import load
from choicegraph.core.saved import state
from choicegraph.core.saved.state import Held
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import DataError
from choicegraph.machine.files import insist
from choicegraph.timetable import Timetable
from citydata import copy_city, copy_loop
from shadow_project import solved


# ------------------------------------------------------------------ the plan, from declarations alone
def test_a_project_with_no_meeting_step_loads_only_its_inputs_in_stage_1(tmp_path):
    plan = plan_of(city_project(tmp_path))
    assert not plan.problems and plan.split is not None
    assert plan.in_phase(SHARED) == []
    assert [str(s) for s in plan.in_phase(COMBINE)] == ["travel.note"]
    said = "\n".join(plan.lines())
    assert "only the inputs are loaded and saved" in said and "combine: travel.note" in said


def test_shadow_pricing_runs_in_stage_1_and_what_follows_in_blocks(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "ctramp")
    plan = plan_of(project)
    assert not plan.problems
    assert [s.phase for s in plan.steps] == [SHARED, BLOCKS, BLOCKS]
    assert plan.steps[0].why == "shadow pricing" and str(plan.split) == "work.make_tours"
    assert plan.notes == []  # the shared phase makes no tours


def test_part_1_runs_on_several_processes_only_where_they_can_add_households_up(tmp_path, capsys):
    plan = plan_of(shadow_with_tours(tmp_path / "project", "ctramp"))
    assert plan.shared_alone == ""
    assert [plan.shared_processes(k) for k in (1, 2, 4)] == [1, 2, 4]
    # a block reads one process's save, so the processes divide the blocks: the most that do, up to those at once
    assert [plan.shared_processes(4, b) for b in (4, 8, 6, 7, 10)] == [4, 4, 3, 1, 2]
    assert not any("shared runs in one process" in line for line in plan.lines())
    none = plan_of(city_project(tmp_path / "city"))  # no step has households meet: nothing to split
    assert "no step in it has households meet" in none.shared_alone and none.shared_processes(4) == 1
    assert "shared runs in one process: no step" in "\n".join(none.lines())
    looped = plan_of(copy_loop(tmp_path / "loop"))  # a loop with no step in it where households meet
    assert "no step in it has households meet" in looped.shared_alone and looped.shared_processes(4, 8) == 1
    assert (
        plan_of(loop_with_shared_phase(tmp_path / "meet", "ctramp")).shared_processes(4, 8) == 4
    )  # shadow prices in a loop


def test_every_step_meeting_means_one_piece(tmp_path):
    plan = plan_of(workplaces(tmp_path / "project", "ctramp"))
    assert plan.split is None and "one piece" in plan.lines()[0]


def test_a_loop_runs_in_passes(tmp_path):
    plan = plan_of(copy_loop(tmp_path / "city"))
    assert not plan.problems, plan.problems
    assert plan.loop is not None and plan.loop.name == "demand_supply"
    phases = {str(s): s.phase for s in plan.steps}
    assert phases == {
        "travel.make_tours": SHARED,  # before the loop: once, in one process
        "travel.tour_mode": BLOCKS,
        "travel.od_matrices.demand": BLOCKS,
        "travel.assign": ONCE,  # writes skims: needs every block's trips
    }
    said = "\n".join(plan.lines())
    assert "before the loop: 1 steps together, once" in said
    assert "shared: 0 steps" in said and "blocks: from travel.tour_mode to" in said
    assert "once a pass, after the blocks: travel.assign" in said


def test_a_block_step_after_a_step_that_runs_once_is_refused(tmp_path):
    project = copy_loop(tmp_path / "city")
    package = project / "packages" / "travel" / "package.yaml"
    text = package.read_text()
    # a model after the road assignment would run in blocks, before the assignment it reads
    again_model(project)
    package.write_text(text + "  - model: models/mode_again.yaml\n")
    plan = plan_of(project)
    assert any("runs in blocks but comes after travel.assign" in p for p in plan.problems), plan.problems


def test_two_loops_after_part_1_are_refused_naming_both(tmp_path):
    plan = plan_of(two_loops(copy_loop(tmp_path / "city")))
    assert any("'demand_supply' and 'second'" in p and "one loop" in p for p in plan.problems), plan.problems


def test_stage_1_making_tours_is_said_plainly(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "ctramp", late=True)
    plan = plan_of(project)
    assert not plan.problems
    assert any("tours rows" in n and "will not bound the peak" in n and "shadow pricing" in n for n in plan.notes)


@pytest.mark.slow
def test_the_mtc_starter_runs_to_its_workplace_location_together_and_puts_off_its_trip_matrices(tmp_path):
    from choicegraph.extensions.activitysim import projects

    mtc = projects.__path__[0] + "/mtc"
    plan = plan_of(mtc)
    assert not plan.problems, plan.problems
    together = [str(s) for s in plan.in_phase(SHARED)]
    assert together == [
        f"activitysim.{n}"
        for n in ("accessibility_peak", "accessibility_offpeak", "school_location", "workplace_location")
    ]
    assert str(plan.split) == "activitysim.auto_ownership"
    assert [str(s) for s in plan.in_phase(COMBINE)] == ["activitysim.write_trip_matrices"]
    assert plan.notes == []
    # without shadow pricing only the two accessibility steps, which read and write zones, are run once
    text = tmp_path / "mtc"
    import shutil

    shutil.copytree(mtc, text, ignore=shutil.ignore_patterns("__pycache__", "skims", "prototype_mtc"))
    without = "\nsteps:\n" + "".join(
        f"  activitysim.{n}: {{shadow_pricing: null}}\n" for n in ("school_location", "workplace_location")
    )
    (text / "project.yaml").write_text((text / "project.yaml").read_text() + without)
    plan = plan_of(text)
    assert [str(s) for s in plan.in_phase(SHARED)] == [
        "activitysim.accessibility_peak",
        "activitysim.accessibility_offpeak",
    ]


# ------------------------------------------------------------------ a project with a meeting step first


def check_same_run(one, many, tables):
    for table, key in tables:
        assert_frame_equal(one.view(table).sort(key), many.view(table).sort(key))


@pytest.mark.slow
# only the cases that take a different path: several shared processes with each method (how many processes the shared
# phase uses for other counts is a unit test in test_budget.py)
@pytest.mark.parametrize("method, blocks_at_once", [("ctramp", (6, 3)), ("simulation", (8, 4)), ("expected", (6, 3))])
def test_blocks_with_shadow_prices_are_the_run_of_one_process(tmp_path, method, blocks_at_once):
    n, k = blocks_at_once
    project = shadow_with_tours(tmp_path / "project", method)
    if method == "expected":  # with a zone that few can take, which has jobs for more
        spec = project / "packages" / "work" / "models" / "workplace_location.yaml"
        few = "utilities:\n  - -999 * (dest.zone_id == 4) * (chooser.person_id > 10)\n"
        spec.write_text(spec.read_text().replace("utilities:\n", few))
    one = whole_run(project, tmp_path / "one")
    plan = plan_of(project)
    outcome = blocks.run(RunRequest(project, quiet=True), plan, n, k, out=tmp_path / "many")
    # the shared phase runs on as many processes as divide the blocks, up to those at once: each holds a share of the households,
    # adds up the zone counts of every shadow price round with the others, and a block reads one process's save
    assert outcome.shared_procs == {(6, 3): 3, (8, 4): 4}[blocks_at_once]
    many = load(tmp_path / "many")
    check_same_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert outcome.rows == one.log.count() > 1000
    # the choices of each model, once: the shared phase's from the shared phase, the others' from the blocks
    for model in ("workplace_location", "commute_mode"):
        a, b = one.log.choices(model).sort("key", "option"), many.log.choices(model).sort("key", "option")
        assert a.height == b.height and a.height > 0, model
        assert_frame_equal(a, b)
    prices = pl.read_parquet(tmp_path / "one" / "state" / "shadow_prices" / "workplace_location.parquet")
    got = pl.read_parquet(tmp_path / "many" / "state" / "shadow_prices" / "workplace_location.parquet")
    assert_frame_equal(prices, got)
    for f in sorted((tmp_path / "one" / "outputs" / "travel" / "summaries").glob("*.csv")):
        assert f.read_text() == (tmp_path / "many" / "outputs" / "travel" / "summaries" / f.name).read_text(), f.name
    assert not (tmp_path / "many" / "blocks").exists() and not (tmp_path / "many" / "shared").exists()


WORKERS = '''

def households_by_workers(households):
    """How many households have each number of workers: reads the whole households table."""
    return households.group_by("n_workers").agg(households=pl.len()).sort("n_workers")
'''


@pytest.mark.slow
def test_a_python_summary_that_names_a_whole_table_works_in_blocks_as_in_one_piece(tmp_path):
    """`reads: [households]` takes every derived column of households, among them one that counts persons, so the
    combine phase loads the persons columns that column reads (the issue: cdap_activity was not found)."""
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    entities = travel / "entities.yaml"
    text = entities.read_text()
    text = text.replace("household: {to: households}", "household: {to: households, back: members}")
    text = text.replace("      income_k: clip", "      n_workers: count(members, worker)\n      income_k: clip")
    entities.write_text(text)
    with (travel / "steps.py").open("a") as f:
        f.write(WORKERS)
    with (travel / "models" / "summaries.yaml").open("a") as f:
        f.write("  workers_per_household: {python: steps.households_by_workers, reads: [households]}\n")
    want = combine.needed(ProjectDecl.load(project).declarations(None), ["travel"])
    assert want["households"] is None and "worker" in want["persons"]
    one = whole_run(project, tmp_path / "one")
    blocks.run(RunRequest(project, quiet=True), plan_of(project), 3, 2, out=tmp_path / "many")
    name = "workers_per_household.csv"
    first = (tmp_path / "one" / "outputs" / "travel" / "summaries" / name).read_text()
    assert (
        first.count("\n") > 2 and first == (tmp_path / "many" / "outputs" / "travel" / "summaries" / name).read_text()
    )
    assert one.view("households")["n_workers"].sum() > 0


# ------------------------------------------------------------------ the test city: sums and a step run once
@pytest.mark.slow
@pytest.mark.parametrize("blocks_at_once", [(3, 2)])
def test_the_city_in_blocks_is_the_city_in_one_piece(tmp_path, blocks_at_once):
    n, k = blocks_at_once
    project = city_project(tmp_path)
    given = {"save.reasons": "10%"}  # over project.yaml's save: {reasons: all}
    one = whole_run(project, tmp_path / "one", **given)
    request = RunRequest(project, options=given, quiet=True)
    outcome = blocks.run(request, plan_of(project), n, k, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert outcome.blocks == n and outcome.rows == one.log.count() > 1000
    assert many.log.reasons.height > 0
    assert_frame_equal(*(cg.log.reasons.sort("model", "key", "option", "term") for cg in (one, many)))
    for table, key in (("households", "hh_id"), ("persons", "person_id"), ("tours", "tour_id")):
        assert_frame_equal(one.world.snapshot().raw(table).sort(key), many.world.snapshot().raw(table).sort(key))
    assert_frame_equal(
        one.log.choices("tour_mode").sort("key", "option"), many.log.choices("tour_mode").sort("key", "option")
    )
    for f in sorted((tmp_path / "one" / "outputs" / "travel" / "summaries").glob("*.csv")):
        assert f.read_text() == (tmp_path / "many" / "outputs" / "travel" / "summaries" / f.name).read_text(), f.name
    # the step put off ran once, in the combine phase, and saw every household's trips
    first = (tmp_path / "one" / "note.txt").read_text().split()
    got = (tmp_path / "many" / "note.txt").read_text().split()
    assert len(got) == 1 and float(got[0]) == pytest.approx(float(first[0]))
    assert (tmp_path / "many" / "steps.csv").exists()


@pytest.mark.slow
def test_a_run_in_blocks_saves_to_the_run_folder_and_does_the_sums_and_the_step_put_off(tmp_path, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    assert main(["run", str(project), "--workers", "2", "-q", "--no-compile"]) == 0
    said = capsys.readouterr().out
    assert "combine: travel.note" not in said and "in 2 blocks, 2 at once" in said
    assert "combine: travel.note" in (project / "runs" / "base" / "run.log").read_text()  # the plan is a detail
    note = project / "runs" / "base" / "note.txt"
    assert note.exists() and len(note.read_text().split()) == 1
    record, steps = json.loads((note.parent / "run.json").read_text()), pl.read_csv(note.parent / "steps.csv")
    assert "git" in record and "not_run" not in record  # null outside a checkout
    assert steps["name"].to_list() == ["make_tours", "tour_mode", "od_matrices.demand", "note"]  # each step once
    assert main(["run", str(project), "--blocks", "2", "--no-save", "-q", "--no-compile"]) == 0
    assert len(note.read_text().split()) == 1  # what is not saved is not written into the run that is there


@pytest.mark.slow
def test_a_run_that_stops_after_its_blocks_stays_failed_and_says_what_it_left(tmp_path, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    steps = project / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text().replace('demand = step.matrices("demand")', 'raise ValueError("no disk")'))
    assert main(["run", str(project), "--blocks", "2", "--no-compile"]) == 1
    run = project / "runs" / "base"
    assert f"stays in {run} until a run of that name finishes" in capsys.readouterr().out
    load(run).save(tmp_path / "again")  # its tables and choices are whole, and the file of the last step is missing
    record = json.loads((tmp_path / "again" / "run.json").read_text())
    assert record["status"] == "failed" and record["not_run"] == ["travel.note"]


LATE_STEP = """  - python: steps.late
    description: whether the tour is late
    reads: [tours]
    writes: [tours.late]
"""
LATE = """

def late(step):
    tours = step.table("tours")
    if tours.height:
        step.attach("tours", tours.select("tour_id", late=pl.col("period") == "IP"))
"""


@pytest.mark.slow
@pytest.mark.parametrize("households", [4, 6])  # of 4 blocks: the first has no tours, and a later one has none
def test_a_column_that_a_step_attaches_in_some_blocks_only_is_in_the_run(tmp_path, households):
    project = copy_city(tmp_path / "city")
    travel = project / "packages" / "travel"
    (travel / "package.yaml").write_text(CITY_STEPS.split("  - model:")[0] + LATE_STEP)
    with (travel / "steps.py").open("a") as f:
        f.write(LATE)
    one = whole_run(project, tmp_path / "one", households=households)
    request = RunRequest(project, options={"households": households}, quiet=True)
    blocks.run(request, plan_of(project), 4, 2, out=tmp_path / "many")
    tours = one.view("tours").sort("tour_id")
    assert tours.height > 0 and "late" in tours.columns
    assert_frame_equal(tours, load(tmp_path / "many").view("tours").sort("tour_id"))


# ------------------------------------------------------------------ the command
def test_blocks_and_workers_do_not_go_with_checkpoints(tmp_path, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    assert main(["run", str(project), "--blocks", "2", "--until", "tour_mode", "--out", str(tmp_path / "o")]) == 2
    assert "--until cannot go with --blocks" in capsys.readouterr().err
    assert main(["run", str(project), "--workers", "2", "--until", "tour_mode", "--out", str(tmp_path / "o")]) == 2
    assert "--until cannot go with --workers" in capsys.readouterr().err
    assert main(["run", str(project), "--workers", "2", "--checkpoint", "all"]) == 2
    assert "--checkpoint cannot go with --workers" in capsys.readouterr().err
    assert main(["run", str(project), "--blocks", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err
    assert main(["run", str(project), "--workers", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err


@pytest.mark.slow
@pytest.mark.parametrize("workers", [1, 4])
def test_workers_are_blocks_at_once_and_the_run_is_the_run_of_one_process(tmp_path, capsys, workers):
    from choicegraph.cli import main

    project = shadow_with_tours(tmp_path / "project", "ctramp")
    one = whole_run(project, tmp_path / "one")
    assert main(["run", str(project), "--workers", str(workers), "--out", str(tmp_path / "many"), "-q"]) == 0
    said = capsys.readouterr().out
    if workers > 1:
        assert f"in {workers} blocks, {workers} at once" in said
    many = load(tmp_path / "many")
    check_same_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    for model in ("workplace_location", "commute_mode"):
        assert_frame_equal(one.log.choices(model).sort("key", "option"), many.log.choices(model).sort("key", "option"))


@pytest.mark.slow
def test_workers_on_a_project_blocks_cannot_split_run_in_one_piece_and_say_so(tmp_path, capsys):
    from choicegraph.cli import main

    project = workplaces(tmp_path / "project", "ctramp")  # every step has households meet
    assert main(["run", str(project), "--workers", "3", "-q", "--no-compile", "--out", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert "--workers 3: every step of this project has households meet" in said and "in one piece" in said
    assert load(tmp_path / "out").log.count() == 1000


@pytest.mark.parametrize("writes", ["[]", "[zones]"])
def test_a_python_step_that_reads_divided_tables_and_writes_nothing_or_a_whole_table_points_to_summaries(
    tmp_path, writes
):
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    with (travel / "steps.py").open("a") as f:
        f.write("\n\ndef count_tours(step):\n    pass\n")
    (travel / "package.yaml").write_text(
        (travel / "package.yaml").read_text()
        + f"  - python: steps.count_tours\n    description: counts the tours\n    reads: [tours]\n    writes: {writes}\n"
    )
    problems = plan_of(project).problems
    assert any("models/summaries.yaml" in p and "`python:`" in p and "every household" in p for p in problems), problems


def test_a_column_of_a_whole_table_that_adds_up_households_is_refused_in_blocks(tmp_path):
    project = city_project(tmp_path)
    entities = project / "packages" / "travel" / "entities.yaml"
    text = entities.read_text()
    assert "home_zone: {to: zones}" in text and "zones:      {key: zone_id, attrs: [parking_cost, is_cbd]}" in text
    assert not plan_of(project).problems
    entities.write_text(
        text.replace("home_zone: {to: zones}", "home_zone: {to: zones, back: residents}").replace(
            "zones:      {key: zone_id, attrs: [parking_cost, is_cbd]}",
            "zones:      {key: zone_id, attrs: [parking_cost, is_cbd], derived: {n_households: count(residents)}}",
        )
    )
    problems = plan_of(project).problems
    assert any("zones.n_households works out from households" in p and "each block would add up" in p for p in problems)


def test_a_phase_that_holds_every_household_runs_in_one_process_and_gives_back_its_answer_or_its_error(tmp_path):
    from choicegraph.core.parallel.processes import run_alone
    from choicegraph.core.steps.team import ALONE
    from choicegraph.errors import DataError

    job = empty_job(tmp_path)
    assert run_alone(job, _answer) == (0, 1, True)
    with pytest.raises(DataError, match="no work"):
        run_alone(job, _fails)
    assert ALONE.sum("x", 4) == 4 and ALONE.once("x", lambda: 5) == 5


def test_a_misspelt_part_of_a_job_is_an_error_where_it_is_made_and_not_in_a_process(tmp_path):
    with pytest.raises(TypeError, match="skiped"):
        replace(empty_job(tmp_path), skiped=3)
    with pytest.raises(TypeError, match="keeplog"):
        Block([tmp_path], keeplog=True)


@pytest.mark.slow
def test_a_team_of_processes_adds_up_gathers_and_runs_once_and_stops_on_different_calls(tmp_path):
    from choicegraph.core.parallel.processes import run_team
    from choicegraph.errors import TeamError

    job = empty_job(tmp_path)
    got = run_team(3, job, _meet)
    assert [g["sum"] for g in got] == [[3.0, 6.0]] * 3 and [g["gather"] for g in got] == [[0, 10, 20]] * 3
    assert [g["once"] for g in got] == ["from 0"] * 3
    assert max(g["skipped"] for g in got) == (6, 1.5)  # one counter (1 + 2 + 3): the last add sees the total
    with pytest.raises(TeamError, match="different calls"):
        run_team(2, job, _disagree)
    with pytest.raises(TeamError, match=r"process 0 finished while processes \[1\] waited at 'late'"):
        run_team(2, job, _leaves)


def _meet(rank, size, job, team):
    return {
        "sum": team.sum("x", np.array([1.0, 2.0]) * (rank + 1) / 2).tolist(),
        "gather": team.gather("g", rank * 10),
        "once": team.once("o", lambda: f"from {rank}"),
        "skipped": team.add_skipped(rank + 1, 0.5),
    }


def _disagree(rank, size, job, team):
    return team.sum("a" if rank == 0 else "b", 1)


def _leaves(rank, size, job, team):
    return None if rank == 0 else team.gather("late", 1)


def _answer(rank, size, job, team):
    return rank, size, team.alone


def _fails(rank, size, job, team):
    from choicegraph.errors import DataError

    raise DataError("no work for this block")


@pytest.mark.slow
def test_a_run_with_a_loop_in_blocks_says_its_passes(tmp_path, capsys):
    from choicegraph.cli import main

    project = copy_loop(tmp_path / "city")
    assert main(["run", str(project), "--blocks", "2", "--no-compile"]) == 0
    said = capsys.readouterr().out
    assert "-> pass 1, blocks" in said and "pass 1 done in" in said and "the demand has settled" in said
    assert "pass 1, block 2 of 2 done" in said and "in 2 blocks, 2 at once" not in said


@pytest.mark.slow
def test_every_process_of_a_run_prints_utf_8_whatever_the_machine_writes(tmp_path):
    project = city_project(tmp_path)
    with (project / "packages" / "travel" / "steps.py").open("a", encoding="utf-8") as f:
        f.write(
            "\n\n_make = make_tours\n\n\ndef make_tours(step):\n    _make(step)\n    print('home \N{RIGHTWARDS ARROW} work')\n"
        )
    done = subprocess.run(
        [sys.executable, "-m", "choicegraph", "run", str(project), "--blocks", "2", "--no-compile"],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},  # as Windows does when the output goes to a file
    )
    said = (done.stdout + done.stderr).decode("utf-8")
    assert done.returncode == 0, said
    assert said.count("home \N{RIGHTWARDS ARROW} work") == 2  # one a block


def test_lint_shows_the_stage_of_every_step(tmp_path, capsys):
    from choicegraph.cli import main

    project = city_project(tmp_path)
    assert main(["lint", str(project), "--blocks"]) == 0
    said = capsys.readouterr().out
    assert "a run in blocks:" in said and "blocks: from travel.make_tours on" in said
    lines = said.splitlines()
    assert any(l.strip().startswith("combine") and "travel.note" in l for l in lines)
    assert any(l.strip().startswith("blocks") and "travel.tour_mode" in l for l in lines)
    assert main(["lint", str(copy_loop(tmp_path / "loop")), "--blocks"]) == 0
    said = capsys.readouterr().out
    assert "loop 'demand_supply'" in said and "once a pass" in said


# ------------------------------------------------------------------ the phases
def test_files_stack_with_one_type_per_column_and_a_weight_in_all_or_none(tmp_path):
    from choicegraph.core.tables.stack import stack_files

    a = pl.DataFrame(
        {"id": [1, 2], "n": pl.Series([1, 2], dtype=pl.Int8), "k": pl.Series(["x", "y"], dtype=pl.Enum(["x", "y"]))}
    )
    b = pl.DataFrame(
        {"id": [3], "n": pl.Series([300], dtype=pl.Int16), "k": pl.Series(["z"], dtype=pl.Enum(["z"])), "weight": [2.0]}
    )
    a.write_parquet(tmp_path / "a.parquet")
    b.write_parquet(tmp_path / "b.parquet")
    stack_files([tmp_path / "a.parquet", tmp_path / "b.parquet"], tmp_path / "out" / "ab.parquet")
    got = pl.read_parquet(tmp_path / "out" / "ab.parquet")
    assert got["id"].to_list() == [1, 2, 3] and got["n"].to_list() == [1, 2, 300] and got["n"].dtype == pl.Int16
    assert got["k"].dtype == pl.Enum(["x", "y", "z"]) and got["weight"].to_list() == [1.0, 1.0, 2.0]
    b.drop("n").write_parquet(tmp_path / "c.parquet")
    with pytest.raises(Exception, match="columns differ"):
        stack_files([tmp_path / "a.parquet", tmp_path / "c.parquet"], tmp_path / "out" / "ac.parquet")


@pytest.mark.parametrize(
    "first, second, said",
    [
        (["late"], [True], "tours.late holds text and true/false: text in some blocks"),
        ([1, 2], ["two"], "tours.late holds numbers and text: numbers in some blocks"),
        ([True], [3], [1, 3]),  # numbers and true/false make numbers
        ([None], [3], [None, 3]),  # a block with no value of the column says nothing of its sort
        (pl.Series([None], dtype=pl.String), [3], [None, 3]),
    ],
)
def test_a_column_has_one_sort_of_values_in_every_block(tmp_path, first, second, said):
    from choicegraph.core.tables.stack import stack_files

    files = [tmp_path / "0.parquet", tmp_path / "1.parquet"]
    for file, values in zip(files, (first, second)):
        pl.DataFrame({"late": values}).write_parquet(file)
    if isinstance(said, list):
        stack_files(files, tmp_path / "tours.parquet", fill=True)
        assert pl.read_parquet(tmp_path / "tours.parquet")["late"].to_list() == said
        return
    with pytest.raises(DataError, match=said):
        stack_files(files, tmp_path / "tours.parquet", fill=True)


def test_a_table_that_only_some_blocks_made_is_stacked_from_those(tmp_path):
    saves = [tmp_path / "0", tmp_path / "1"]
    for k, save in enumerate(saves):
        (save / "entity").mkdir(parents=True)
        (save / "keys.json").write_text("{}")
        pl.DataFrame({"household_id": [k]}).write_parquet(save / "entity" / "households.parquet")
    pl.DataFrame({"tour_id": [7]}).write_parquet(saves[1] / "entity" / "tours.parquet")  # block 0 has none
    _world(saves, tmp_path / "out", DECL, frozenset({"households", "tours"}))
    assert pl.read_parquet(tmp_path / "out/entity/tours.parquet")["tour_id"].to_list() == [7]
    assert pl.read_parquet(tmp_path / "out/entity/households.parquet")["household_id"].to_list() == [0, 1]


def test_a_key_that_two_blocks_gave_stops_the_run(tmp_path):
    """A step that numbers its new rows by hand gives the first ones of every block the same keys."""
    saves = [tmp_path / "0", tmp_path / "1"]
    for k, save in enumerate(saves):
        (save / "entity").mkdir(parents=True)
        (save / "keys.json").write_text("{}")
        for table, ids in {"zones": [1, 2], "tours": [10 + k, 31, 30]}.items():
            pl.DataFrame({KEYS[table]: ids}).write_parquet(save / "entity" / f"{table}.parquet")
    with pytest.raises(DataError, match=r"^tours: two blocks gave 2 rows the same tour_id, e\.g\. 30, 31\."):
        _world(saves, tmp_path / "out", DECL, frozenset({"tours"}))
    pl.DataFrame({"tour_id": [12]}).write_parquet(saves[0] / "entity" / "tours.parquet")
    _world(saves, tmp_path / "out", DECL, frozenset({"tours"}))
    assert pl.read_parquet(tmp_path / "out/entity/tours.parquet")["tour_id"].to_list() == [12, 11, 31, 30]


@pytest.mark.parametrize(
    "table, data, says",
    [
        ("tours", "data.py:build", "that add rows of tours: work.make_tours. "),
        ("persons", "data.py:build", "so data: data.py:build gave them"),
        ("persons", None, "so its input is not the same each time it is read"),
    ],
)
def test_the_run_that_stops_at_a_key_of_two_blocks_says_who_gave_it(tmp_path, table, data, says):
    decl = ProjectDecl.load(shadow_with_tours(tmp_path / "project", "ctramp")).declarations()
    files = [tmp_path / "0.parquet", tmp_path / "1.parquet"]
    for file in files:
        pl.DataFrame({decl.entities[table].key: [7]}).write_parquet(file)
    with pytest.raises(DataError, match=says):
        _each_key_once(table, files, decl, data)


KEYS = {"zones": "zone_id", "households": "household_id", "persons": "person_id", "tours": "tour_id"}
DECL = Declarations(entities={table: EntityDecl(table, key) for table, key in KEYS.items()})
ZONES = pl.DataFrame({"zone_id": [1], "x": [0.5]})  # every block holds the same zones


def a_block_left(save, extra, timetables=None, chains=None):
    """Save what one block held (attached tables; {key: owners}; {key: (keys, positions)}); what its run.json says."""
    held = Held(DECL)
    for table, df in extra.items():
        held.attach(table, df, lambda _: None)
    alts = [np.array(x) for x in ([1, 2], [5, 6], [7, 8], [5, 6, 7, 8])]  # ids, starts, ends, periods
    for key, owners in (timetables or {}).items():
        held.timetables[key] = Timetable(np.array(owners), *alts, windows=np.array([[o] * 4 for o in owners], np.int8))
    held.chains.update({key: Chain(*last) for key, last in (chains or {}).items()})
    return {**held.write(save / "state"), "skim_versions": []}


def test_the_state_that_only_some_blocks_have_is_put_together_from_those(tmp_path):
    """A step that returns early in a block where it has nothing to do attaches no column and fills no windows there."""
    persons, households, chain = ("persons", "tdd"), ("households", "tdd"), ("tours", "person", "tdd")
    saves = [tmp_path / str(r) for r in range(3)]
    stops = pl.DataFrame({"tour_id": [8], "late": [False], "stops": [2]})
    states = [
        a_block_left(saves[0], {"zones": ZONES}, {persons: [10, 11]}),
        a_block_left(
            saves[1],
            {"tours": pl.DataFrame({"tour_id": [7], "late": [True]}), "zones": ZONES},
            {households: [3], persons: [12]},
            {chain: ([12], [1], [7])},
        ),
        a_block_left(saves[2], {"tours": stops}, {households: [4]}, {chain: ([9], [3], [8])}),
    ]
    out = tmp_path / "out"
    saved = state.merge(saves, states, out, frozenset({"tours", "persons", "households"}))
    whole = Held(DECL)
    whole.read(out / "state", saved, {})
    # a column that a block did not make is null in its rows, as in one process for a row that no step gave a value
    tours = whole.onto("tours", pl.DataFrame({"tour_id": [7, 8]}))
    assert tours.rows() == [(7, True, None), (8, False, 2)]
    assert whole.part(lambda _: None).onto("zones", ZONES.select("zone_id")).equals(ZONES)
    assert whole.chains == {chain: Chain([9, 12], [3, 1], [8, 7])}  # by key, as in one process
    assert {key: tt.owners.tolist() for key, tt in whole.timetables.items()} == {
        persons: [10, 11, 12],
        households: [3, 4],
    }
    for tt in whole.timetables.values():
        assert tt.windows[:, 0].tolist() == tt.owners.tolist() and tt.alt_ids.tolist() == [1, 2]


def test_matrices_save_and_load(tmp_path):
    from choicegraph.core.tables.matrices import Cells, OdMatrices

    m = OdMatrices(
        "demand",
        np.array([401, 402, 403]),
        {
            ("car", "AM"): Cells(np.array([0, 4], dtype=np.int32), np.array([1.5, 2.0])),
            ("bus", "IP"): Cells(np.array([8], dtype=np.int32), np.array([3.0])),
        },
    )
    m.save(tmp_path / "m.npz")
    got = OdMatrices.load(tmp_path / "m.npz")
    assert got.name == "demand" and got.zone_ids.tolist() == [401, 402, 403] and got.keys() == m.keys()
    assert got.sparse[("car", "AM")].trips.tolist() == [1.5, 2.0] and got.total() == m.total()


def test_a_block_adds_nothing_up_with_the_others_and_runs_nothing_once(tmp_path):
    import multiprocessing as mp

    from choicegraph.core.steps.team import BlockTeam
    from choicegraph.core.tables.matrices import Cells, OdMatrices
    from choicegraph.errors import TeamError

    team = BlockTeam(1, 3, tmp_path / "block", mp.get_context("spawn").Array("d", (5, 9.5)))
    assert not team.alone and team.rank == 1 and team.size == 3
    m = OdMatrices("demand", np.array([1, 2]), {("car", "AM"): Cells(np.array([0], dtype=np.int32), np.array([1.0]))})
    assert team.sum("od_matrices demand", m) is m  # its own share, and the share is on disk for the combine phase
    assert OdMatrices.load(tmp_path / "block" / "sums" / "demand.npz").total() == 1.0
    with pytest.raises(TeamError, match="'write it': a block cannot run what runs once for every household"):
        team.once("write it", lambda: pytest.fail("a block runs nothing once"))
    assert team.add_skipped(2, 0.5) == (7, 10.0) and team.add_skipped(1, 2.0) == (8, 12.0)
    with pytest.raises(TeamError, match="households meet in this step"):
        team.sum("shadow: modelled", 1)


@pytest.mark.slow
def test_a_block_loads_its_share_of_a_saved_world_and_the_shares_are_the_world(tmp_path):
    from choicegraph.core.world.store import World

    project = city_project(tmp_path)
    whole_run(project, tmp_path / "one")
    decl = ProjectDecl.load(project).declarations(None)
    saved = load(tmp_path / "one")
    shares = [
        World.load(tmp_path / "one" / "state" / "world", decl, slice=(r, 3), streams=saved.streams) for r in range(3)
    ]
    for table, key in (("households", "hh_id"), ("persons", "person_id"), ("tours", "tour_id")):
        whole = saved.world.snapshot().raw(table).sort(key)
        parts = pl.concat([w.snapshot().raw(table) for w in shares]).sort(key)
        assert_frame_equal(whole, parts)
        assert all(w.snapshot().raw(table).height < whole.height for w in shares)
    # a share holds the tours of its own households only
    for w in shares:
        homes = set(w.snapshot().raw("households")["hh_id"].to_list())
        persons = w.snapshot().columns("persons", {"household"})
        assert set(persons["household"].to_list()) <= homes
        tour_persons = w.snapshot().columns("tours", {"person"})
        assert set(tour_persons["person"].to_list()) <= set(persons["person_id"].to_list())
    # the zones, which are not households' own, are whole in every share
    assert all(w.snapshot().raw("zones").height == shares[0].snapshot().raw("zones").height for w in shares)


# ------------------------------------------------------------------ a loop in blocks: passes
WORK_LOCATION = """model: work_location
unit: persons
alternatives_from: zones
coefficients: work_location.csv
sample: {size: 4, spec: work_location_sample.yaml}
shadow_pricing:
  segment: chooser.has_licence
  supply: WORK_TARGET
alternatives: [zone]
utilities:
  - log(1 + WORK_TARGET)
  - p.cbd * dest.is_cbd
availability:
  zone: WORK_TARGET > 0
""".replace("WORK_TARGET", "(20 + 100 * dest.is_cbd)")
WORK_LOCATION_SAMPLE = (
    (WORK_LOCATION.split("sample:")[0] + "alternatives: [zone]" + WORK_LOCATION.split("alternatives: [zone]")[1])
    .replace("model: work_location\n", "model: work_location_sample\n")
    .replace("shadow_pricing:\n  segment: chooser.has_licence\n  supply: (20 + 100 * dest.is_cbd)\n", "")
)
LOOP_WITH_PART_1 = """package: travel
description: a work location with shadow prices, then the tours' modes, in a demand and supply loop
steps:
  - stage: demand_supply
    use: activitysim.workplace_location
    spec: models/work_location.yaml
  - python: steps.make_tours
    description: one work tour per worker
    reads: [persons]
    writes: [tours]
  - model: models/tour_mode.yaml
    as: tour_mode
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.assign
    description: car time to a zone rises with the cars arriving there
    reads: [od_matrices.demand]
    writes: [skims.car_time]
  - stage: outputs
    od_matrices:
      name: all_trips
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.note
    description: writes the trips of all the households to a file
    reads: [od_matrices.all_trips]
    writes: []
"""

LOOP_RUN = """run:
  - loop:
      name: demand_supply
      max_iterations: 12
      until: {demand_change: 0.05}
      steps: [travel.demand_supply]
  - travel.outputs
"""


LOGSUM_TABLES = """persons:
  columns: [person_id, work_logsum: logsum(work_location)]
  only: true
tours:
  columns: [tour_id, mode_logsum: logsum(tour_mode)]
  only: true
"""


def loop_with_shared_phase(tmp_path, method="ctramp"):
    """The test city's loop with a shadow priced work location first in it, and trip matrices and a note after it."""
    project = copy_loop(tmp_path / "city")
    travel = project / "packages" / "travel"
    for f in [
        project / "data.py",
        *travel.glob("*.py"),
        *travel.glob("*.yaml"),
    ]:  # the extension's link is persons.workplace_zone_id
        f.write_text(re.sub(r"\bwork_zone\b", "workplace_zone_id", f.read_text()))
    (travel / "package.yaml").write_text(LOOP_WITH_PART_1)
    run = project / "project.yaml"
    head = run.read_text().split("run:")[0]
    run.write_text(head + LOOP_RUN)
    (travel / "models" / "work_location.yaml").write_text(
        solved(WORK_LOCATION, f"method: {method}, max_iterations: 8, target_threshold: 0")
    )
    (travel / "models" / "work_location_sample.yaml").write_text(WORK_LOCATION_SAMPLE)
    (travel / "models" / "work_location.csv").write_text("name,index,value\ncbd,,0.4\n")
    with (travel / "steps.py").open("a") as f:
        f.write(NOTE.replace('step.matrices("demand")', 'step.matrices("all_trips")'))
    return project


def check_loop_run(one, many, tables):
    """A run of a loop in blocks is the run of one process: the loop's rows, the choices and the tables."""
    assert_frame_equal(one.log.loops, many.log.loops)
    assert_frame_equal(one.log.demand.sort(one.log.demand.columns), many.log.demand.sort(many.log.demand.columns))
    for table, key in tables:
        assert_frame_equal(one.world.snapshot().raw(table).sort(key), many.world.snapshot().raw(table).sort(key))
    assert [v["iteration"] for v in many.world.skim_catalog.version_records()] == [
        v["iteration"] for v in one.world.skim_catalog.version_records()
    ]


KEEPS = """

once = assign


def assign(step):
    passes = step.kept() or 0
    step.report(before=passes, goes_on=step.goes_on)
    step.keep(passes + 1)
    once(step)
"""


@pytest.mark.slow
@pytest.mark.parametrize("blocks_at_once", [(3, 2)])
def test_a_loop_in_blocks_is_the_loop_of_one_process(tmp_path, blocks_at_once):
    n, k = blocks_at_once
    project = copy_loop(tmp_path / "city")
    with (project / "packages" / "travel" / "steps.py").open("a") as f:
        f.write(KEEPS)
    one = whole_run(project, tmp_path / "one")
    outcome = blocks.run(RunRequest(project, quiet=True), plan_of(project), n, k, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert outcome.loop_passes == len(one.log.loops) > 2 and outcome.rows == one.log.count() > 1000
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert many.log.loops["before"].to_list() == list(range(outcome.loop_passes))  # each pass has a process of its own
    assert many.log.loops["goes_on"].to_list() == [1.0] + [0.0] * (outcome.loop_passes - 1)
    assert_frame_equal(
        one.log.choices("tour_mode").sort("key", "option"), many.log.choices("tour_mode").sort("key", "option")
    )
    for f in sorted((tmp_path / "one" / "outputs" / "travel" / "summaries").glob("*.csv")):
        assert f.read_text() == (tmp_path / "many" / "outputs" / "travel" / "summaries" / f.name).read_text(), f.name
    for gone in ("shared", "passes", "tail", "blocks"):
        assert not (tmp_path / "many" / gone).exists()
    # one saved skim version per pass the catalog keeps, inside the run's own folder
    assert all((tmp_path / "many" / v["folder"]).is_dir() for v in many.world.skim_catalog.version_records())


ROADS = """package: roads
steps:
  - python: steps.assign
    description: car time to a zone rises with the cars arriving there
    reads: [od_matrices.demand]
    writes: [skims.car_time]
"""
NOTE_AFTER = """  - stage: outputs
    python: steps.note
    description: writes the trips of all the households to a file
    reads: [od_matrices.demand]
    writes: []
"""


@pytest.mark.slow
def test_a_loop_in_blocks_records_the_steps_that_no_block_ran(tmp_path):
    """The road assignment, a package of its own, runs once a pass; the note after the loop runs in the combine phase."""
    from choicegraph.core.status import status

    project = copy_loop(tmp_path / "city")
    run = project / "project.yaml"
    text = run.read_text().replace("max_iterations: 12", "max_iterations: 2")
    run.write_text(text.replace("[travel.demand_supply]", "[travel.demand_supply, roads]") + "  - travel.outputs\n")
    travel, roads = project / "packages" / "travel", project / "packages" / "roads"
    package = travel / "package.yaml"
    package.write_text(package.read_text().split("  - python: steps.assign")[0] + NOTE_AFTER)
    (roads / "models").mkdir(parents=True)
    (roads / "package.yaml").write_text(ROADS)
    (roads / "steps.py").write_text((travel / "steps.py").read_text())
    (roads / "models" / "summaries.yaml").write_text("summaries:\n  zones: {from: zones, stat: count}\n")
    with (travel / "steps.py").open("a") as f:
        f.write(NOTE)
    plan = plan_of(project)
    assert not plan.problems and plan.steps_in(BLOCKS, "after") == []
    whole_run(project, tmp_path / "one")
    blocks.run(RunRequest(project, quiet=True), plan, 2, 2, out=tmp_path / "many")
    one, many = (json.loads((tmp_path / k / "run.json").read_text())["state"] for k in ("one", "many"))
    assert list(one["reads"]) == [
        "travel.make_tours",
        "travel.tour_mode",
        "travel.od_matrices.demand",
        "roads.assign",
        "travel.note",
    ]
    for told in ("reads", "settings", "constants", "tables", "writes", "ran", "plan"):
        assert many[told] == one[told], told
    ran = [pl.read_csv(tmp_path / k / "steps.csv").select("name", "loop", "iteration") for k in ("one", "many")]
    assert_frame_equal(*ran)  # every step once in each pass, and the note after the loop once
    assert status(tmp_path / "many", project).stale == []
    for package in ("travel", "roads"):
        summaries = [
            {f.name: f.read_text() for f in (tmp_path / k / "outputs" / package).rglob("*.csv")}
            for k in ("one", "many")
        ]
        assert summaries[0] == summaries[1] != {}


TOLL = '''

def toll(step):
    """Writes longer car times to every zone, and a file in the run folder."""
    n = step.table("zones").height
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            w.add("car_time", period, np.full((n, n), 9.0))
    (step.project.run_dir / "toll.txt").write_text("9.0", encoding="utf-8")
'''
TOLL_STEP = """python: steps.toll
    description: writes longer car times
    reads: [zones]
    writes: [skims.car_time]
"""


@pytest.mark.slow
def test_what_a_step_of_the_shared_phase_writes_is_in_the_run(tmp_path):
    project = city_project(tmp_path)
    travel = project / "packages" / "travel"
    (travel / "package.yaml").write_text(CITY_STEPS.replace("steps:\n", f"steps:\n  - {TOLL_STEP}", 1))
    with (travel / "steps.py").open("a") as f:
        f.write(TOLL)
    plan = plan_of(project)
    assert not plan.problems and [str(s) for s in plan.in_phase(SHARED)] == ["travel.toll"]
    one = whole_run(project, tmp_path / "one")
    blocks.run(RunRequest(project, quiet=True), plan, 2, 2, out=tmp_path / "many")
    # the skims are named from the run's folder
    insist(lambda: (tmp_path / "many").rename(tmp_path / "moved"), tmp_path / "many")
    many = load(tmp_path / "moved")
    check_loop_run(one, many, [("tours", "tour_id")])
    assert (tmp_path / "moved" / "toll.txt").read_text() == "9.0"


@pytest.mark.slow
@pytest.mark.parametrize("made", ["skims", "matrices"])
def test_what_the_shared_phase_of_a_pass_makes_is_the_loops(tmp_path, made):
    project = loop_with_shared_phase(tmp_path)
    travel, run = project / "packages" / "travel", project / "project.yaml"
    head, place, tours, mode, matrices, assign, *_ = LOOP_WITH_PART_1.split("  - ")
    stage = "stage: demand_supply\n    "
    place = place.removeprefix(stage)  # the last step where households meet
    steps = {
        "skims": [TOLL_STEP, place, tours, mode, matrices, assign],
        "matrices": [tours, mode, matrices, place, TOLL_STEP],
    }[made]
    (travel / "package.yaml").write_text("  - ".join([head, stage + steps[0], *steps[1:]]))
    with (travel / "steps.py").open("a") as f:
        f.write(TOLL)
    run.write_text(run.read_text().replace("  - travel.outputs\n", ""))
    one = whole_run(project, tmp_path / "one")
    outcome = blocks.run(RunRequest(project, quiet=True), plan_of(project), 2, 2, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert outcome.loop_passes == len(one.log.loops) >= 2 and outcome.rows == one.log.count() > 1000
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert (tmp_path / "many" / "toll.txt").exists()


def with_a_loop_before(project):
    """The project of `loop_with_shared_phase` with its first step in a loop of its own, before the other."""
    package, run = project / "packages" / "travel" / "package.yaml", project / "project.yaml"
    text = package.read_text().replace("stage: demand_supply", "stage: places")
    package.write_text(
        text.replace("  - python: steps.make_tours", "  - stage: demand_supply\n    python: steps.make_tours")
    )
    first = "run:\n  - loop: {name: places, max_iterations: 3, steps: [travel.places]}\n"
    run.write_text(run.read_text().replace("run:\n", first).replace("max_iterations: 12", "max_iterations: 2"))
    return project


@pytest.mark.slow
def test_a_loop_before_the_loop_in_blocks_runs_whole(tmp_path):
    project = with_a_loop_before(loop_with_shared_phase(tmp_path))
    plan = plan_of(project)
    assert not plan.problems and plan.loop.name == "demand_supply"
    one = whole_run(project, tmp_path / "one")
    outcome = blocks.run(RunRequest(project, quiet=True), plan, 2, 2, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert one.log.loops.filter(loop="places").height == 3 and outcome.rows == one.log.count() > 1000
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])


LOOK_STEP = """python: steps.look
    description: the mean car time that the loop starts with
    reads: [zones]
    writes: []
    skims: [car_time]
"""
LOOK = """

def look(step):
    step.report(car_time=float(step.skims.matrix("car_time", "AM").mean()))
"""


@pytest.mark.slow
def test_a_scenario_in_blocks_starts_its_first_loop_and_its_prices_from_the_base_run(tmp_path):
    """The loop that runs whole in the shared phase starts from the base's final road times, as on one process, and the
    loop in blocks from where that one ended; run.json says where the prices start too."""
    from choicegraph.cli import main

    project = with_a_loop_before(loop_with_shared_phase(tmp_path))
    travel = project / "packages" / "travel"
    package = travel / "package.yaml"
    package.write_text(package.read_text().replace("stage: places\n    ", f"stage: places\n    {LOOK_STEP}  - ", 1))
    with (travel / "steps.py").open("a") as f:
        f.write(LOOK)
    (project / "scenarios").mkdir()
    (project / "scenarios" / "dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (project / "scenarios" / "dear.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    quiet = ["-q", "--no-compile"]
    assert main(["run", str(project), *quiet]) == 0
    assert main(["run", str(project), "--scenario", "dear", "--name", "one", *quiet]) == 0
    assert main(["run", str(project), "--scenario", "dear", "--name", "many", "--blocks", "2", *quiet]) == 0
    runs = project / "runs"
    base, one, many = (load(runs / name).log.loops.drop("run") for name in ("base", "one", "many"))
    assert one["car_time"][0] != base["car_time"][0]
    assert_frame_equal(one, many)
    one, many = (json.loads((runs / name / "run.json").read_text()) for name in ("one", "many"))
    for start in ("warm_start", "warm_prices"):
        assert many[start] == one[start] is not None, start
    insist(lambda: (runs / "base").rename(runs / "first"), runs / "base")  # the runs above may have its skims open
    lean = ["--base", "first", "--name", "lean", "--option", "save.state=false"]  # keeps its results only
    assert main(["run", str(project), "--scenario", "dear", *lean, "--blocks", "2", *quiet]) == 0
    whole, results = (
        {p.relative_to(runs / name): p.read_bytes() for p in runs.glob(f"{name}/outputs/*/**/*") if p.is_file()}
        for name in ("many", "lean")
    )
    assert whole and whole == results  # but for loop.parquet, which has the run's name
    assert [p.name for p in (runs / "lean" / "state").iterdir()] == ["shadow_prices"]
    assert json.loads((runs / "lean" / "run.json").read_text())["state"]["skim_versions"] == []
    assert json.loads((runs / "lean" / "run.json").read_text())["base_run"] == "runs/first"
    assert load(runs / "first").world.skim_catalog.versions()  # which lent its files, and has them still


@pytest.mark.slow
# only the cases that take a different path: three shared processes, and a block count they do not divide
@pytest.mark.parametrize("method, blocks_at_once", [("simulation", (6, 3)), ("ctramp", (5, 2))])
def test_a_loop_with_shadow_prices_and_steps_after_it_is_the_loop_of_one_process(tmp_path, method, blocks_at_once):
    n, k = blocks_at_once
    project = loop_with_shared_phase(tmp_path, method)
    with (project / "packages" / "travel" / "steps.py").open("a") as f:
        f.write(KEEPS)
    with (project / "packages" / "travel" / "package.yaml").open("a") as f:
        f.write("  - use: activitysim.write_tables\n    with: {tables: tables.yaml}\n")
    (project / "packages" / "travel" / "tables.yaml").write_text(LOGSUM_TABLES)
    plan = plan_of(project)
    assert not plan.problems, plan.problems
    assert [str(s) for s in plan.steps_in(SHARED, "in")] == ["travel.work_location"]
    assert [str(s) for s in plan.steps_in(BLOCKS, "after")] == ["travel.od_matrices.all_trips", "travel.write_tables"]
    one = whole_run(project, tmp_path / "one")
    outcome = blocks.run(RunRequest(project, quiet=True), plan, n, k, out=tmp_path / "many")
    many = load(tmp_path / "many")
    # the shared phase of every pass runs on the processes that divide the blocks (up to those at once), each with its share
    assert outcome.shared_procs == {(6, 3): 3, (5, 2): 1}[blocks_at_once]
    assert outcome.loop_passes == len(one.log.loops) >= 2 and outcome.rows == one.log.count() > 1000
    check_loop_run(one, many, [("persons", "person_id"), ("tours", "tour_id")])
    assert many.log.loops["before"].to_list() == list(range(outcome.loop_passes))
    assert many.log.shadow_rounds["iteration"].unique().to_list() == list(range(1, outcome.loop_passes + 1))
    assert_frame_equal(one.log.shadow_rounds, many.log.shadow_rounds)  # the rounds of every pass
    for model in ("work_location", "tour_mode"):
        a, b = one.log.choices(model).sort("key", "option"), many.log.choices(model).sort("key", "option")
        assert a.height == b.height > 0, model
        assert_frame_equal(a, b)
    prices = pl.read_parquet(tmp_path / "one" / "state" / "shadow_prices" / "work_location.parquet")
    assert_frame_equal(prices, pl.read_parquet(tmp_path / "many" / "state" / "shadow_prices" / "work_location.parquet"))
    # the steps after the loop saw every household's trips, on the last pass's skims
    assert (tmp_path / "many" / "note.txt").read_text().split() == (tmp_path / "one" / "note.txt").read_text().split()
    # and the logsums of a step of the shared phase, whose choices are in no block's log
    tables = [
        pl.read_parquet(sorted((tmp_path / r / "outputs").rglob("persons.parquet"))).sort("person_id")
        for r in ("one", "many")
    ]
    assert tables[0]["work_logsum"].null_count() < tables[0].height
    assert_frame_equal(*tables)
