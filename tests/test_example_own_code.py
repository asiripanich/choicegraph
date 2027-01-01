"""examples/own_code: the MTC starter project with a Python step and a Python summary of its own, on small frames.
tests/test_example_own_code_av.py checks the example and runs it."""

import importlib.util
from pathlib import Path

import polars as pl
import yaml

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "own_code"
PACKAGE = EXAMPLE / "packages" / "mysteps"


def _load_steps():
    spec = importlib.util.spec_from_file_location("own_code_steps", PACKAGE / "steps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


steps = _load_steps()


def test_holds_only_the_steps_the_summaries_the_av_spec_and_the_run_order():
    files = sorted(
        p.relative_to(EXAMPLE).as_posix()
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
        "extends": "activitysim/mtc",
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
