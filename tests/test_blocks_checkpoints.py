"""Checkpoints that a run in blocks makes, and runs that carry on from one in any number of blocks (core.parallel.places).
What such a run saves is what the whole run saves."""

import json

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import (
    NOTE,
    assert_same_choices,
    check_loop_run,
    city_project,
    edit,
    loop_with_shared_phase,
    plan_of,
    shadow_with_tours,
    whole_run,
    with_steps,
)
from choicegraph.cli import main
from choicegraph.core.launch import NotRun, RunRequest, execute
from choicegraph.core.project import load
from choicegraph.core.saved import runs
from choicegraph.core.saved.checkpoints import checkpoints_of
from choicegraph.core.status import status
from choicegraph.core.world.layout import Layout

TABLES = [("persons", "person_id"), ("tours", "tour_id"), ("zones", "zone_id")]


def run(project, out, n, **asked):
    """The project in n blocks, or what a checkpoint (resume_from=) leaves of it."""
    done = execute(RunRequest(project, out=out, blocks=n, quiet=True, compile=False, **asked))
    if done.error is not None:
        raise done.error
    return load(out)


def made(folder):
    """The step that each checkpoint of a run is after, and its folder."""
    return {said["step"]: at for at, said in checkpoints_of(folder)}


def outputs(folder):
    """The files that a run gives, but for loop.parquet, which has its name, and the list of the skipped households."""
    files = [p for p in Layout(folder).outputs.rglob("*") if p.is_file() and p.suffix != ".parquet"]
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in files}


def assert_same_run(one, folder, tables=TABLES, exact=True):
    many = load(folder)
    if exact:
        assert_same_choices(one, many)
    else:  # what several processes add up is rounded in another order
        assert_frame_equal(*(cg.log.choices().sort("model", "key").drop("run") for cg in (one, many)))
    for table, key in tables:
        assert_frame_equal(one.view(table).sort(key), many.view(table).sort(key))
    a, b = outputs(one.run_dir), outputs(folder)
    assert a.keys() == b.keys() and [name for name in a if a[name] != b[name]] == []
    assert one._skip.summary() == many._skip.summary()
    assert not status(folder).stale


# ------------------------------------------------------------------ what a run in blocks can make
def test_a_run_in_blocks_can_have_a_checkpoint_until_a_step_leaves_work_for_its_end(tmp_path):
    plan = plan_of(with_steps(tmp_path / "steps", crowding=1))
    assert plan.places() == [1, 2, 3, 4, 5]  # not after the last step: that is the finished run
    plan = plan_of(city_project(tmp_path))
    assert [str(plan.steps[p - 1]) for p in plan.places()] == ["travel.make_tours", "travel.tour_mode"]
    assert str(plan.steps[plan.left_from]) == "travel.od_matrices.demand"
    loop = tmp_path / "loop"
    loop.mkdir()
    assert plan_of(loop_with_shared_phase(loop)).places() == []  # its first step is in the loop


def test_a_checkpoint_that_blocks_cannot_make_is_said_before_the_run(tmp_path, monkeypatch, capsys):
    from choicegraph.core import launch

    project = city_project(tmp_path)
    split = []
    monkeypatch.setattr(launch, "_carry_out", lambda request, body, **_: split.append(body.keywords.get("split")))
    execute(RunRequest(project, blocks=2, checkpoint="od_matrices.demand"))
    assert "no checkpoint after travel.od_matrices.demand, which leaves work for the end" in capsys.readouterr().out
    assert (
        "as asked for od_matrices.demand" in split[0].plan.whole_because
    )  # so a run nobody divides stays in one piece
    execute(RunRequest(project, blocks=2, checkpoint="tour_mode"))
    assert not split[1].plan.whole_because and "no checkpoint after" not in capsys.readouterr().out
    with pytest.raises(NotRun, match="--checkpoint needs the tables and the choices"):
        execute(RunRequest(project, blocks=2, checkpoint="all", options={"save.state": False}))


# ------------------------------------------------------------------ carrying on from one
@pytest.mark.slow
@pytest.mark.parametrize("n, to", [(3, 2), (2, 3), (1, 2)])
def test_a_run_carries_on_from_every_checkpoint_of_blocks_in_any_number(tmp_path, capsys, n, to):
    """From the shared phase, from blocks, from every household together and from a part with its own number of blocks."""
    project = with_steps(tmp_path / "project", crowding=1, look_back=3)
    one = whole_run(project, tmp_path / "one")
    run(project, tmp_path / "many", n, checkpoint="all")
    assert_same_run(one, tmp_path / "many")
    steps = ["workplace_location", "make_tours", "commute_mode", "crowding", "look_back"]
    assert list(made(tmp_path / "many")) == steps
    for k, (step, folder) in enumerate(made(tmp_path / "many").items()):
        run(None, tmp_path / step, to, resume_from=folder, checkpoint="all")
        assert f": {one.log.count():,} choice rows in {to} blocks" in capsys.readouterr().out
        assert_same_run(one, tmp_path / step)
        assert list(made(tmp_path / step)) == steps[k + 1 :]  # it makes the rest of them
        saved = [{p.name for p in where.iterdir()} for where in (tmp_path / step, tmp_path / "many")]
        assert saved[0] == saved[1]
        said = [json.loads((tmp_path / name / "run.json").read_text()) for name in (step, "many")]
        assert said[0]["carried_on"] == {"run": "many", "after": f"work.{step}"}
        assert said[0].keys() - said[1].keys() == {"carried_on"}
    last = made(tmp_path / "make_tours")["look_back"]  # of a run that carried on itself
    run(None, tmp_path / "again", n, resume_from=last)
    assert_same_run(one, tmp_path / "again")


@pytest.mark.slow
def test_one_process_and_blocks_carry_on_from_the_checkpoints_of_each_other(tmp_path):
    project = with_steps(tmp_path / "project", crowding=1)
    one = whole_run(project, tmp_path / "one")
    run(project, tmp_path / "many", 3, checkpoint="all")
    whole = execute(RunRequest(project, out=tmp_path / "whole", quiet=True, compile=False, checkpoint="all"))
    assert whole.error is None
    for step, folder in made(tmp_path / "many").items():
        opened = load(folder)  # which one process reads
        assert opened.log.count() == load(made(tmp_path / "whole")[step]).log.count()
        choicegraph.resume(folder, into=tmp_path / f"{step}_1").finish().save(tmp_path / f"{step}_1")
        assert_same_run(one, tmp_path / f"{step}_1")
        run(None, tmp_path / f"{step}_3", 3, resume_from=made(tmp_path / "whole")[step])
        assert_same_run(one, tmp_path / f"{step}_3")


LOST = [("attrs: [period]", "attrs: [period, lost]")]
NO_WAY = "availability:\n" + "".join(f"  {mode}: not chooser.lost\n" for mode in ("car", "bus", "walk"))


@pytest.mark.slow
def test_the_households_skipped_before_a_checkpoint_stay_skipped(tmp_path):
    project = with_steps(tmp_path / "project", crowding=1)
    work = project / "packages" / "work"
    edit(work / "entities.yaml", *LOST)
    edit(
        work / "steps.py",
        ('"tour_id": keys, ', '"tour_id": keys, "lost": p["person_id"] % 97 == 5, '),
    )
    edit(work / "models" / "commute_mode.yaml", more=NO_WAY)
    edit(project / "project.yaml", more="skip_failed_households: 10%\n")
    one = whole_run(project, tmp_path / "one")
    assert one._skip.summary()["households"] > 5
    run(project, tmp_path / "many", 3, checkpoint="all")
    assert_same_run(one, tmp_path / "many")
    for step, folder in made(tmp_path / "many").items():
        run(None, tmp_path / step, 2, resume_from=folder)
        assert_same_run(one, tmp_path / step)
        gone = [pl.read_parquet(Layout(tmp_path / name).skipped) for name in ("one", step)]
        assert_frame_equal(*(df.sort(df.columns) for df in gone))


@pytest.mark.slow
def test_prices_that_several_processes_add_up_are_carried_on(tmp_path):
    project = shadow_with_tours(tmp_path / "project", "expected")
    one = whole_run(project, tmp_path / "one")
    run(project, tmp_path / "many", 4, workers=2, checkpoint="workplace_location")
    run(None, tmp_path / "rest", 2, resume_from=made(tmp_path / "many")["workplace_location"])
    for name in ("many", "rest"):
        assert_same_run(one, tmp_path / name, [], exact=False)
        prices = [pl.read_parquet(Layout(tmp_path / at).shadow / "workplace_location.parquet") for at in ("one", name)]
        assert_frame_equal(*prices)


EARLY = """

def early(step):
    step.attach("persons", step.table("persons").select("person_id", early=pl.col("person_id") * 2))


def early_again(step):
    step.attach("persons", step.table("persons").select("person_id", again=pl.col("early") * 2))
"""
EARLY_STEPS = """  - stage: early
    python: steps.early
    reads: [persons]
    writes: [persons.early]
  - python: steps.early_again
    reads: [persons]
    writes: [persons.again]
  - stage: demand_supply
"""


@pytest.mark.slow
def test_a_run_carries_on_from_before_its_loop(tmp_path):
    project = loop_with_shared_phase(tmp_path)
    travel = project / "packages" / "travel"
    edit(travel / "package.yaml", ("  - stage: demand_supply\n", EARLY_STEPS))
    edit(travel / "steps.py", more=EARLY)
    edit(project / "project.yaml", ("run:\n", "run:\n  - travel.early\n"))
    one = whole_run(project, tmp_path / "one")
    run(project, tmp_path / "many", 2, checkpoint="all")
    assert list(made(tmp_path / "many")) == ["early", "early_again"]
    for step, folder in made(tmp_path / "many").items():
        got = run(None, tmp_path / step, 3, resume_from=folder)
        assert_same_run(one, tmp_path / step, TABLES[:2])
        check_loop_run(one, got, TABLES[:2])


# ------------------------------------------------------------------ the command
@pytest.mark.slow
def test_the_command_carries_on_in_blocks_after_a_failure_and_an_edit(tmp_path, capsys):
    project = city_project(tmp_path)
    quiet = ["-q", "--no-compile"]
    travel = project / "packages" / "travel"
    edit(travel / "package.yaml", ("python: steps.note", "python: last.note"))
    (travel / "last.py").write_text(NOTE.replace("demand =", 'raise ValueError("no disk")\n    demand ='))
    assert main(["run", str(project), "--blocks", "2", "--checkpoint", "all", *quiet]) == 1
    broken = project / "runs" / "base"
    assert list(made(broken)) == ["make_tours", "tour_mode"]  # which are there although the run failed
    (travel / "last.py").write_text(NOTE)
    one = whole_run(project, tmp_path / "one")
    capsys.readouterr()
    carry_on = ["run", "--from", str(broken), "--resume-after", "tour_mode", "--blocks", "3", "--workers", "2"]
    assert main([*carry_on, "--name", "rest", *quiet]) == 0
    assert "in 3 blocks, 2 at once" in capsys.readouterr().out
    assert_same_run(one, project / "runs" / "rest", TABLES[:2])
    edit(travel / "models" / "tour_mode.csv", ("b_cost,,-0.35", "b_cost,,-0.36"))  # which a step before it read
    assert main([*carry_on, "--name", "other", *quiet]) == 1
    said = capsys.readouterr().err
    assert "002_travel_tour_mode: what steps the checkpoint already ran read has changed" in said
    edit(travel / "models" / "tour_mode.csv", ("b_cost,,-0.36", "b_cost,,-0.35"))
    latest = ["--checkpoint", "all", "--checkpoint-keep", "latest"]
    assert main(["run", str(project), "--name", "latest", "--blocks", "2", *latest, *quiet]) == 0
    (only,) = made(project / "runs" / "latest").items()
    assert only[0] == "tour_mode"
    run(None, tmp_path / "last", 2, resume_from=only[1])
    assert_same_run(one, tmp_path / "last", TABLES[:2])


@pytest.mark.slow
def test_blocks_do_not_carry_on_from_where_a_step_left_work_for_the_end(tmp_path, capsys):
    project = city_project(tmp_path)
    one = whole_run(project, tmp_path / "one")
    args = ["run", str(project), "--checkpoint", "od_matrices.demand", "-q", "--no-compile"]
    assert main([*args, "--out", str(tmp_path / "whole")]) == 0
    folder = made(tmp_path / "whole")["od_matrices.demand"]
    capsys.readouterr()
    run(None, tmp_path / "rest", 2, resume_from=folder)
    assert "goes on in one piece: a run in blocks can start from no checkpoint after" in capsys.readouterr().out
    assert_same_run(one, tmp_path / "rest", TABLES[:2])
    assert not runs.read(tmp_path / "rest").get("block")
