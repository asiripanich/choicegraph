"""The steps that a scenario's run takes from the run it starts from (core.reused_steps), and what makes it run every step."""

import json
import shutil

import polars as pl
import pytest

from blockdata import assert_same_run, edit, with_steps
from choicegraph.core.check.graph import describe
from choicegraph.core.project import load
from choicegraph.core.reused_steps import take
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.start_run import RunRequest, execute
from choicegraph.core.world.skim_catalog import INPUTS_OPTION
from citydata import PACKAGES, copy_city


def run(project, n=1, **asked):
    """The project in n blocks, saved under its usual name unless another is asked for."""
    done = execute(RunRequest(project, blocks=None if n == 1 else n, quiet=True, compile=False, **asked))
    if done.error is not None:
        raise done.error
    return done.folder


@pytest.mark.slow
@pytest.mark.parametrize("n, to", [(1, 1), (1, 3), (3, 1), (3, 2)])
def test_a_scenario_ends_as_one_that_ran_every_step(tmp_path, capsys, n, to):
    project = with_steps(tmp_path / "project", crowding=1, look_back=3)
    edit(project / "project.yaml", more="save: {checkpoints: all}\n")
    (project / "scenarios").mkdir()
    (project / "scenarios" / "bus.yaml").write_text("coefficients: {commute_mode: {'asc[bus]': 0.7}}\n")
    run(project, n)
    whole = run(project, scenario="bus", name="whole", checkpoint="all")
    capsys.readouterr()
    folder = run(project, to, scenario="bus")
    assert "taking 2 of 6 steps from runs/base, starting at commute_mode\n" in capsys.readouterr().out
    assert_same_run(load(whole), folder)


# ------------------------------------------------------------------ what a run asks of the one it starts from
LATE = "coefficients: {household_move: {asc_move_home: -2.0}}\n"
EARLY = "coefficients: {tour_mode: {'asc[low/bus]': 0.7}}\n"


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """The test city with a run of its own, a file of inputs, and scenarios that change its last and its first package."""
    city = copy_city(tmp_path_factory.mktemp("reuse") / "city", *PACKAGES)
    edit(city / "project.yaml", ("households: 3000", "households: 200"), ("firms: 2000", "firms: 100"))
    for name, text in {"scenarios/late.yaml": LATE, "scenarios/early.yaml": EARLY, "inputs/jobs.csv": "a\n1\n"}.items():
        (city / name).parent.mkdir(exist_ok=True)
        (city / name).write_text(text)
    run(city)
    return city


@pytest.fixture
def city(ran, tmp_path):
    shutil.copytree(ran, tmp_path / "city")
    return tmp_path / "city"


def found(project, scenario="late", options=(), **asked):
    """What a run of the scenario takes: its line, or why it takes nothing."""
    given = {"base": None, "into": None, "beside": None, **asked}
    decl, options = ProjectDecl.load(project, scenario=scenario), dict(options)
    taken, why = take(decl, describe(project, options=options, scenario=scenario), None, options, "micro", **given)
    return why if taken is None else taken.line()


def test_steps_are_taken_up_to_the_last_checkpoint_before_the_change(city):
    assert found(city) == "taking 6 of 9 steps from runs/base, starting at household_move"
    assert "no checkpoint before tour_mode, the first step that changes" in found(city, "early")


CHANGES = {
    "a file of the inputs": ("inputs/jobs.csv", "a\n2\n3\n", "inputs/jobs.csv changed since runs/base ran"),
    "a new file": ("inputs/more.csv", "a\n", "inputs/more.csv is new since runs/base ran"),
    "Python": ("data.py", None, "data.py changed since runs/base ran"),
}


@pytest.mark.parametrize("change", CHANGES)
def test_every_step_runs_when_a_file_that_no_step_names_changed(city, change):
    file, text, said = CHANGES[change]
    with (city / file).open("w" if text else "a") as f:
        f.write(text or "\n# another way to read it\n")
    assert said in found(city)


def test_what_a_run_makes_in_the_skim_store_is_no_new_input(city):
    made = city / "inputs/skims/transposed/0123"  # a matrix with its axes swapped, when a step first asks for it
    made.mkdir(parents=True)
    (city / "inputs/skims/manifest.json").write_text("{}")
    (made / "TIME__AM.npy").write_text("")
    assert found(city) == "taking 6 of 9 steps from runs/base, starting at household_move"


def test_every_step_runs_when_nobody_can_say_what_the_run_read(city):
    record = city / "runs" / "base" / "run.json"
    was = json.loads(record.read_text())
    for change, said in {
        "engine": "choicegraph's own code, or a library that it uses, changed since runs/base ran",
        "logs": "its choice log has",
        "skims": "the skims changed since runs/base ran",
    }.items():
        record.write_text(json.dumps(was | {"state": was["state"] | {change: "other"}}))
        assert said in found(city)
    del was["state"]["python"]
    record.write_text(json.dumps(was))
    assert "it kept no record of its inputs and code" in found(city)
    record.write_text(json.dumps(was | {"choicegraph": "0.1"}))
    assert "was made with choicegraph 0.1, and this is" in found(city)
    record.write_text(json.dumps(was | {"status": "failed"}))
    assert "runs/base is failed, not finished" in found(city)
    shutil.rmtree(city / "runs" / "base")
    assert "there is no base run at runs/base" in found(city)


def test_every_step_runs_with_other_options_or_another_seed(city):
    assert "ran with firms=100, this run with firms=90" in found(city, options={"firms": 90})
    edit(city / "project.yaml", ("seed: 42", "seed: 43"))
    assert "ran with seed 42, this run with 43" in found(city)


@pytest.mark.slow  # runs the whole MTC starter
def test_what_the_steps_of_the_mtc_starter_read_says_how_many_are_taken(starter_run, tmp_path):
    for changes, said in {
        "coefficients: {trip_mode_choice: {'coef_ivt[work]': -0.05}}": "taking 33 of 45 steps from runs/base, starting at",
        "constants: {costPerMile: 25}": "taking 2 of 45 steps from runs/base, starting at school_location",
        "skims: {times: {'*_FAR': 1.2}}": "changes the skims",
    }.items():
        (tmp_path / "one.yaml").write_text(changes)
        assert said in found(starter_run, str(tmp_path / "one.yaml"), {INPUTS_OPTION: str(starter_run.parent / "data")})


def test_a_run_says_what_it_takes_and_keeps_it(city, capsys):
    whole = load(run(city, scenario="late", name="whole", cold=True))
    assert "running every step: --cold asks for it\n" in capsys.readouterr().out
    folder = run(city, scenario="late")
    assert "taking 6 of 9 steps from runs/base, starting at household_move\n" in capsys.readouterr().out
    assert_same_run(whole, folder, [("households", "hh_id"), ("firms", "firm_id")])
    meta = json.loads((folder / "run.json").read_text())
    assert meta["carried_on"]["run"] == "base" and meta["scenario"] == "late"
    steps = pl.read_csv(folder / "steps.csv")
    assert steps["taken_from"].to_list() == ["base"] * 6 + [None] * 3
    shutil.rmtree(city / "runs" / "base")  # the run has all that it took
    assert_same_run(whole, folder, [("households", "hh_id")])


def test_a_run_that_others_start_from_keeps_checkpoints(city, capsys):
    def kept(folder):
        there = folder / "state" / "checkpoints"
        return [p.name for p in sorted(there.iterdir())] if there.is_dir() else []

    ends = ["001_travel_accessibility", "002_landuse_firm_location"]
    assert kept(city / "runs" / "base") == ends  # the project's own
    assert not kept(run(city, name="other"))
    (city / "scenarios" / "later.yaml").write_text(f"extends: early\n{LATE}")
    assert kept(run(city, scenario="early")) == ends
    capsys.readouterr()
    run(city, scenario="later")  # of the two runs that it starts from, the one that has most
    assert "taking 6 of 9 steps from runs/early, starting at household_move\n" in capsys.readouterr().out
    assert not kept(run(city, checkpoint="none")) and "runs/base has no checkpoints" in found(city)


def test_steps_come_from_another_run_than_the_shadow_prices(city):
    """The `again` of a study: the project once more, from where its run ended."""
    (city / "scenarios" / "again.yaml").write_text("description: as it is\n")
    run(city, scenario="again", base="base", checkpoint="stages")
    assert found(city, base="base", beside=city / "runs" / "again").startswith("taking 6 of 9 steps from runs/again")
