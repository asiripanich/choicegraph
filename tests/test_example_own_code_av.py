"""examples/own_code/cg_av: the extension kind av.target_share, which makes a choice come out at a target share.
The quick tests solve the share on made-up probabilities and check the step's settings. The benchmark test needs
ActivitySim's prototype_mtc data (ASIM_EXAMPLE, the folder that holds data/): the kind in the example's run."""

import os
from pathlib import Path

import cg_av
import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.core.choices.models import load_model
from choicegraph.core.packages.block_phases import SHARED
from choicegraph.core.packages.extensions import find_kind
from choicegraph.core.parallel import blocks
from choicegraph.core.parallel.block_plan import make_plan
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.start_run import RunRequest
from choicegraph.errors import SpecError

STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "own_code"
SPEC = EXAMPLE / "packages" / "mysteps" / "models" / "av_ownership.yaml"
OPTIONS = {"target": 0.10, "constant": "coef_av_target_share"}


def test_the_kind_is_found_through_the_entry_point_and_says_where_households_meet():
    kind = find_kind("av.target_share")
    assert kind.plain and kind.run is cg_av.target_share
    model = load_model(SPEC)
    assert kind.why_meet(model, OPTIONS) == "a target share of all households"


@pytest.mark.parametrize("target", [0.02, 0.93])
def test_the_solved_shift_gives_the_target_share_with_weights(target):
    rng = np.random.default_rng(3)
    gap = rng.normal(-1.5, 2.0, 400)
    gap[:5], gap[5:8] = -np.inf, np.inf  # five cannot choose it, three can choose nothing else
    weight = rng.integers(1, 4, 400).astype(float)
    shift, share = cg_av.solve_shift(gap, weight, target, 1e-4)
    p = 1 / (1 + np.exp(-(gap + shift)))
    assert share == pytest.approx(float(weight @ p) / weight.sum())
    assert abs(share - target) <= 1e-4
    assert np.isfinite(shift)


@pytest.mark.parametrize("target", [0.0, 1.0])
def test_a_target_of_none_or_all_is_reached_by_a_shift_that_leaves_nobody_or_everybody(target):
    gap = np.random.default_rng(4).normal(0, 3, 300)
    shift, share = cg_av.solve_shift(gap, np.ones(300), target, 1e-4)
    assert abs(share - target) <= 1e-4 and abs(shift) < 100


def test_a_target_nobody_can_reach_is_refused():
    gap = np.full(10, -np.inf)  # nobody can choose the first alternative
    with pytest.raises(SpecError, match="cannot be reached"):
        cg_av.solve_shift(gap, np.ones(10), 0.5, 1e-3)


@pytest.mark.parametrize(
    "given, message",
    [
        ({}, "with: needs target and constant"),
        ({**OPTIONS, "target": 1.5}, "target: is a share from 0 to 1"),
        ({**OPTIONS, "target": "ten"}, "target: is a share from 0 to 1"),
        ({**OPTIONS, "constant": 3}, "constant: names a coefficient"),
        ({**OPTIONS, "constant": "coef_nothing"}, "not a coefficient the spec reads"),
        ({**OPTIONS, "tolerance": 0}, "tolerance: is a share above 0"),
        ({**OPTIONS, "when": "always"}, "with: takes target, constant and tolerance, not \\['when'\\]"),
    ],
)
def test_bad_settings_are_refused(given, message):
    with pytest.raises(SpecError, match=message):
        cg_av.options(load_model(SPEC), given, None)


def test_the_settings_are_the_targets_and_a_tolerance_of_a_tenth_of_a_point_when_none_is_given():
    assert cg_av.options(load_model(SPEC), OPTIONS, None) == {**OPTIONS, "target": 0.1, "tolerance": 0.001}


@pytest.mark.slow  # reads the starter's 33 specs
def test_passes_check_and_the_steps_run_where_run_puts_them_and_in_blocks_with_the_location_models():
    d = describe(EXAMPLE)
    assert not d.problems, d.problems
    assert "activitysim.accessibility → mysteps.av → activitysim: long_term .. trips → mysteps.cars" in d.order_text
    assert d.order_text.endswith("→ activitysim.outputs")
    plan = make_plan(Project(ProjectDecl.load(EXAMPLE), None, build=False), d)
    assert not plan.problems, plan.problems
    shared = [str(s) for s in plan.in_phase(SHARED)]
    assert "mysteps.av_ownership" in shared and "activitysim.workplace_location" in shared
    assert str(plan.split) == "activitysim.auto_ownership"


@pytest.mark.slow
@pytest.mark.benchmark
def test_the_share_is_the_target_in_one_piece_and_in_blocks_and_nothing_else_changes(tmp_path):
    """500 households of prototype_mtc: the expected share (the probabilities of the choices) is the target, the share
    chosen is the target to within the noise of drawing, a run in 2 blocks chooses the same, and every other
    model chooses as it does without the step. The other steps of the example add columns alone, and its summary
    counts every household."""
    data = Path(os.environ.get("ASIM_EXAMPLE", "")) / "data"
    if not (data / "skims.omx").exists():
        pytest.skip("set ASIM_EXAMPLE to ActivitySim's prototype_mtc folder")
    kids = tmp_path / "data"
    kids.mkdir()
    for f in ("land_use.csv", "persons.csv", "skims.omx"):
        (kids / f).symlink_to(data / f)
    pl.read_csv(data / "households.csv").sort("HHID").head(500).write_csv(kids / "households.csv")
    options = {"inputs_dir": str(kids), "skims_dir": str(tmp_path / "skims")}

    one = Project(ProjectDecl.load(EXAMPLE), options=options)
    one.simulate()
    chosen = one.log.choices("av_ownership")  # one row a household: the alternative it took and that one's probability
    assert chosen.height == 500
    owns = chosen["option"] == 0  # the log holds the alternative's place in the spec: owns_av is its first
    expected = chosen.select(pl.when(owns).then(pl.col("prob")).otherwise(1 - pl.col("prob")).mean()).item()
    assert expected == pytest.approx(0.10, abs=1e-3)
    assert abs(owns.mean() - 0.10) <= 3 * np.sqrt(0.1 * 0.9 / 500)

    # what the kind adds is its own model: the starter, on the same households and seed, chooses what the example does
    starter = Project(ProjectDecl.load(STARTER), options=options)
    starter.simulate()
    for table in ("persons", "tours", "trips"):
        assert_frame_equal(one.view(table), starter.view(table))
    households = one.view("households")
    assert {"cars_per_worker", "av_ownership"} <= set(households.columns)
    assert_frame_equal(households.drop("cars_per_worker", "av_ownership"), starter.view("households"))
    summary = pl.read_csv(one.save(tmp_path / "run") / "outputs" / "mysteps" / "summaries" / "car_sufficiency.csv")
    assert set(summary["group"]) <= {"no car", "fewer cars than workers", "enough cars"}
    assert summary["households"].sum() == households.height
    models = sorted(starter.log.models)
    assert len(models) > 20 and set(models) <= set(one.log.models)
    for model in models:
        assert_frame_equal(
            one.log.choices(model).sort("key", "option"), starter.log.choices(model).sort("key", "option")
        )

    plan = make_plan(Project(ProjectDecl.load(EXAMPLE), None, build=False, options=options), describe(EXAMPLE, None))
    blocks.run(RunRequest(EXAMPLE, options=options, quiet=True), plan, 2, 1, out=tmp_path / "many")
    many = load(tmp_path / "many")
    assert_frame_equal(chosen.sort("key"), many.log.choices("av_ownership").sort("key"))
    assert_frame_equal(one.view("households").sort("household_id"), many.view("households").sort("household_id"))
