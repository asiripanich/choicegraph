"""examples/mtc_segments: the car ownership of weighted segments of the MTC households, in a fractional run. Run on the
checked-in slice of prototype_mtc (200 households, tests/data/mtc), with no download."""

import shutil
from pathlib import Path

import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from mtcdata import copy_slice

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mtc_segments"
STARTER = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
MODELS = Path("packages/activitysim/models")


def _run(folder: Path, data: Path, one_by_one: bool = False) -> Path:
    """A copy of the example, run on the slice; the folder of its summaries. one_by_one: every household its own row."""
    project = folder / "mtc_segments"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("__pycache__", "inputs", "runs"))
    if one_by_one:
        text = (project / "project.yaml").read_text(encoding="utf-8")
        (project / "project.yaml").write_text(text.replace(":segments", ":one_by_one"), encoding="utf-8")
        with (project / "adapters.py").open("a", encoding="utf-8") as f:
            f.write("\n\ndef one_by_one(world, households):\n    return households.with_columns(weight=pl.lit(1.0))\n")
    assert main(["run", str(project), "--mode", "fractional", "--inputs-dir", str(data), "--name", "base"]) == 0
    return project / "runs/base/outputs/report/summaries"


@pytest.fixture(scope="module")
def data(tmp_path_factory) -> Path:
    return copy_slice(tmp_path_factory.mktemp("segments_data"))


@pytest.fixture(scope="module")
def segments(tmp_path_factory, data) -> Path:
    return _run(tmp_path_factory.mktemp("segments"), data)


def test_the_expected_households_add_up_to_each_zones(data, segments):
    by_zone = pl.read_csv(segments / "cars_by_zone.csv").group_by("zone").agg(pl.col("count").sum()).sort("zone")
    homes = pl.read_csv(data / "households.csv").group_by("TAZ").len().sort("TAZ")
    assert by_zone["zone"].to_list() == homes["TAZ"].to_list()
    assert by_zone["count"].to_list() == pytest.approx(homes["len"].to_list())
    assert pl.read_csv(segments / "cars.csv")["count"].sum() == pytest.approx(200)


def test_grouping_into_segments_changes_little(tmp_path, data, segments):
    every = _run(tmp_path, data, one_by_one=True)
    grouped, alone = (pl.read_csv(folder / "cars.csv")["count"].to_list() for folder in (segments, every))
    assert grouped == pytest.approx(alone, abs=0.5)


def test_car_ownership_is_the_starters_less_the_term_that_needs_a_workplace():
    mine = yaml.safe_load((EXAMPLE / MODELS / "car_ownership.yaml").read_text(encoding="utf-8"))
    theirs = yaml.safe_load((STARTER / MODELS / "auto_ownership.yaml").read_text(encoding="utf-8"))
    left_out = [term for term in theirs["utilities"] if "hh_work_auto_savings_ratio" in term]
    assert len(left_out) == 1
    assert mine["utilities"] == [term for term in theirs["utilities"] if term not in left_out]
    for key in ("type", "unit", "od", "alternatives"):
        assert mine[key] == theirs[key]
