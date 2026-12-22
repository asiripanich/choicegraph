"""examples/own_code: the MTC starter project with a Python step and a Python summary of its own.
The quick tests make their own small frames. The benchmark test needs ActivitySim's prototype_mtc data
(ASIM_EXAMPLE, the folder that holds data/) and runs the example and the starter on the same households."""

import importlib.util
import os
from pathlib import Path

import choicegraph
import polars as pl
import pytest
import yaml
from polars.testing import assert_frame_equal

from choicegraph.core.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.project_decl import ProjectDecl

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "own_code"
PACKAGE = EXAMPLE / "packages" / "mysteps"
STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"


def _load_steps():
    spec = importlib.util.spec_from_file_location("own_code_steps", PACKAGE / "steps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


steps = _load_steps()


def test_holds_only_the_steps_the_summaries_the_av_spec_and_the_run_order():
    files = sorted(
        str(p.relative_to(EXAMPLE))
        for p in (EXAMPLE / "packages").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )
    assert files == [
        "packages/mysteps/models/av_ownership.csv",
        "packages/mysteps/models/av_ownership.yaml",
        "packages/mysteps/models/cars_per_worker.yaml",
        "packages/mysteps/models/summaries.yaml",
        "packages/mysteps/package.yaml",
        "packages/mysteps/steps.py",
    ]
    top = yaml.safe_load((EXAMPLE / "project.yaml").read_text())
    assert top == {
        "name": "own_code",
        "extends": "activitysim/mtc",
        "packages": ["activitysim", "mysteps"],
        "run": [
            "activitysim.accessibility",
            "mysteps.av",
            "activitysim.long_term",
            "activitysim",
            "mysteps",
            "activitysim.outputs",
        ],
    }


def test_cars_per_worker_divides_by_workers_and_counts_no_worker_as_one():
    hh = pl.DataFrame({"household_id": [1, 2, 3], "auto_ownership": [2, 1, 0], "num_workers": [1, 2, 0]})
    out = steps.cars_per_worker(hh)
    assert out.columns == ["household_id", "cars_per_worker"]
    assert out["cars_per_worker"].to_list() == [2.0, 0.5, 0.0]


def test_car_sufficiency_counts_the_three_groups():
    hh = pl.DataFrame({"auto_ownership": [0, 1, 2, 3], "cars_per_worker": [0.0, 0.5, 1.0, 2.0]})
    out = steps.car_sufficiency(hh)
    assert out.columns == ["group", "households"]
    assert out.rows() == [("enough cars", 2), ("fewer cars than workers", 1), ("no car", 1)]


def test_av_ownership_counts_the_owners_and_their_share():
    hh = pl.DataFrame({"av_ownership": [True, False, False, False]})
    out = steps.av_ownership(hh)
    assert out.rows() == [(False, 3, 0.75), (True, 1, 0.25)]


@pytest.mark.slow  # reads the starter's 33 specs
def test_lints_clean_and_the_steps_run_where_run_puts_them():
    d = describe(EXAMPLE)
    assert not d.problems, d.problems
    assert "activitysim.accessibility → mysteps.av → activitysim: long_term .. trips → mysteps.cars" in d.order_text
    assert d.order_text.endswith("→ activitysim.outputs")


@pytest.mark.slow
@pytest.mark.benchmark
def test_the_step_changes_no_choice_and_the_summary_counts_every_household(tmp_path):
    """500 households of prototype_mtc, the example and the starter with the same seed: its steps add columns
    and change no choice, and the summary counts every household."""
    data = Path(os.environ.get("ASIM_EXAMPLE", "")) / "data"
    if not (data / "skims.omx").exists():
        pytest.skip("set ASIM_EXAMPLE to ActivitySim's prototype_mtc folder")
    kids = tmp_path / "data"
    kids.mkdir()
    for f in ("land_use.csv", "persons.csv", "skims.omx"):
        (kids / f).symlink_to(data / f)
    pl.read_csv(data / "households.csv").sort("HHID").head(500).write_csv(kids / "households.csv")
    skims = tmp_path / "skims"

    own = Project(ProjectDecl.load(EXAMPLE), data_dir=str(kids), skim_store=str(skims))
    own.simulate()
    starter = Project(ProjectDecl.load(STARTER), data_dir=str(kids), skim_store=str(skims))
    starter.simulate()

    for table in ("persons", "tours", "trips"):
        assert_frame_equal(own.view(table), starter.view(table))
    households = own.view("households")
    assert {"cars_per_worker", "av_ownership"} <= set(households.columns)
    assert_frame_equal(households.drop("cars_per_worker", "av_ownership"), starter.view("households"))

    run = own.save(tmp_path / "run")
    summary = pl.read_csv(run / "outputs" / "mysteps" / "summaries" / "car_sufficiency.csv")
    assert set(summary["group"]) <= {"no car", "fewer cars than workers", "enough cars"}
    assert summary["households"].sum() == households.height
