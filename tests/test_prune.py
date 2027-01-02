"""`choicegraph prune`: what of the runs can go, that only what is asked for goes, and that what stays still opens."""

import os
import shutil

import pytest

import choicegraph
from blockdata import edit
from choicegraph.cli import main
from choicegraph.core import prune
from choicegraph.core.compare_results.results_screen import Board
from choicegraph.core.saved import runs
from choicegraph.errors import DataError, SpecError
from citydata import PACKAGES, copy_city

OPT = ["--option", "households=30", "-q", "--no-compile"]


@pytest.fixture
def city(tmp_path):
    """The city with a scenario, the project's run with its checkpoints, and the scenario's run."""
    root = copy_city(tmp_path / "city")
    (root / "scenarios").mkdir()
    (root / "scenarios" / "dear.yaml").write_text("coefficients: {tour_mode: {b_cost: -0.9}}\n", encoding="utf-8")
    assert main(["run", str(root), "--checkpoint", "all", *OPT]) == 0
    assert main(["run", str(root), "--scenario", "dear", *OPT]) == 0
    return root


def files(root):
    return {p.relative_to(root).as_posix(): p.stat().st_size for p in sorted(root.rglob("*")) if p.is_file()}


def told(root, *asked):
    return prune.freed(prune.paths_of(prune.Survey(root).items(asked)))


def marked(folder, **said):
    """Make run.json say this."""
    runs.put(folder / "run.json", {**runs.read(folder), **said})


def test_nothing_goes_unless_asked_and_the_space_told_is_the_space_freed(city, capsys):
    before = files(city)
    assert main(["prune", str(city)]) == 0
    out = capsys.readouterr().out
    assert files(city) == before and "nothing was deleted" in out
    assert (
        "checkpoints of base" in out
        and "an edit, or running dear, then computes every step again" in out
        and "--checkpoints --run base" in out
    )
    assert main(["prune", str(city), "--checkpoints", "--run", "base"]) == 2  # there is nobody to ask
    assert files(city) == before

    # a file that a run that stays links too frees nothing
    runs_ = city / "runs"
    shared = max((runs_ / "base" / "state" / "world").rglob("*.parquet"), key=lambda p: p.stat().st_size)
    alone = told(city, (prune.RUN, "base"))
    os.link(shared, runs_ / "dear" / "held.parquet")
    assert alone - told(city, (prune.RUN, "base")) == shared.stat().st_size

    was, expected = prune.used(runs_), told(city, (prune.CHECKPOINTS, "base"), (prune.RUN, "dear"))
    done = prune.prune(city, [(prune.CHECKPOINTS, "base"), (prune.RUN, "dear")])
    assert done.freed == expected == was - prune.used(runs_) > 0
    assert not (runs_ / "dear").exists() and not (runs_ / "base" / "state" / "checkpoints").exists()


def test_checkpoints_that_others_start_from_go_only_by_name(city):
    assert main(["run", str(city), "--name", "other", "--checkpoint", "all", *OPT]) == 0
    assert [i.run.name for i in prune.Survey(city).items([(prune.CHECKPOINTS, None)])] == ["other"]
    assert main(["prune", str(city), "--checkpoints", "--yes"]) == 0
    assert (city / "runs" / "base" / "state" / "checkpoints").is_dir()
    assert main(["prune", str(city), "--checkpoints", "--run", "base", "--yes"]) == 0
    assert not (city / "runs" / "base" / "state" / "checkpoints").exists()


def test_a_run_without_its_detail_keeps_its_results_and_says_why(city):
    base = city / "runs" / "base"
    results = files(base / "outputs")
    assert main(["prune", str(city), "--detail", "--yes"]) == 0
    assert not (base / "state" / "world").exists() and (base / "state" / "checkpoints").is_dir()
    assert files(base / "outputs") == {
        **results,
        "panels.parquet": (base / "outputs" / "panels.parquet").stat().st_size,
    }
    with pytest.raises(DataError, match="deleted by choicegraph prune, so it kept its results only"):
        choicegraph.load(base)
    view = Board(city).view("base", ["dear"])  # Results still shows the two
    assert view["columns"] and not view["cannot"]
    assert main(["prune", str(city), "--detail", "--yes"]) == 0  # no more of it to take


def test_a_scenario_opens_after_its_parent_went(city):
    assert main(["prune", str(city), "--run", "base", "--yes"]) == 0
    assert not (city / "runs" / "base").exists()
    assert choicegraph.load(city / "runs" / "dear").log.count() > 0


def test_a_run_that_is_going_and_what_it_takes_from_are_left_alone(city, capsys):
    dear = city / "runs" / "dear"
    marked(dear, status="running", carried_on={"run": "base", "after": "travel.make_tours"}, **runs.process())
    survey = prune.Survey(city)
    assert set(survey.busy) >= {"base", "dear"} and survey.items([(prune.DETAIL, None)]) == []
    for name in ("dear", "base"):
        with pytest.raises(SpecError, match="is left alone"):
            survey.items([(prune.RUN, name)])
    before = files(city)
    assert main(["prune", str(city), "--detail", "--yes"]) == 0
    assert files(city) == before and "nothing to delete" in capsys.readouterr().out
    with pytest.raises(SpecError, match="has no run no_such"):
        survey.items([(prune.RUN, "no_such")])


def test_a_failed_run_goes_and_the_run_it_was_to_replace_comes_back(city):
    base, kept = city / "runs" / "base", city / "runs" / "base.before"
    shutil.copytree(base, kept)
    marked(base, status="failed")
    done = prune.prune(city, [(prune.FAILED, None)])
    assert [i.run.name for i in done.items] == ["base"]
    assert not kept.exists() and runs.read(base)["status"] == "finished"


def test_a_parent_gives_its_steps_without_its_tables_and_none_without_its_checkpoints(tmp_path, capsys):
    root = copy_city(tmp_path / "city", *PACKAGES)
    edit(root / "project.yaml", ("households: 3000", "households: 200"), ("firms: 2000", "firms: 100"))
    (root / "scenarios").mkdir()
    for name, asc in (("late", -2.0), ("later", -3.0)):
        (root / "scenarios" / f"{name}.yaml").write_text(
            f"coefficients: {{household_move: {{asc_move_home: {asc}}}}}\n", encoding="utf-8"
        )
    assert main(["run", str(root), "-q", "--no-compile"]) == 0

    assert main(["prune", str(root), "--detail", "--run", "base", "--yes"]) == 0
    capsys.readouterr()
    assert main(["run", str(root), "--scenario", "late", "--no-compile"]) == 0
    assert "taking 6 of 9 steps from runs/base" in capsys.readouterr().out

    assert main(["prune", str(root), "--checkpoints", "--run", "base", "--yes"]) == 0
    capsys.readouterr()
    assert main(["run", str(root), "--scenario", "later", "--no-compile"]) == 0
    assert "running every step: runs/base has no checkpoints" in capsys.readouterr().out
