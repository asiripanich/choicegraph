"""cg.model(name): one model scored on the tables as they stand, and run_until to stop before it."""

import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.data import DataError
from choicegraph.spec import SpecError

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LOOP, URBAN = EXAMPLES / "travel_loop", EXAMPLES / "urban"


def loop_copy(folder: Path) -> Path:
    """A copy of the travel loop to run in: a run writes its skim versions beside project.yaml,
    and tests (and test workers) that share the example's folder clear each other's."""
    shutil.copytree(LOOP, folder, ignore=shutil.ignore_patterns("__pycache__", "runs"))
    text = (folder / "project.yaml").read_text()
    (folder / "project.yaml").write_text(
        text.replace("data: ../urban/data.py:build", f"data: {URBAN / 'data.py'}:build")
    )
    return folder


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    """The travel loop run to the end: the choices a call must reproduce."""
    cg = choicegraph.open(loop_copy(tmp_path_factory.mktemp("full") / "loop"), households=150)
    cg.simulate()
    return cg


@pytest.fixture()
def stopped(tmp_path):
    """A fresh project stopped before tour_mode, a step inside the loop."""
    cg = choicegraph.open(loop_copy(tmp_path / "loop"), households=150)
    cg.run_until("tour_mode")
    return cg


def test_a_call_gives_the_probability_and_logsum_a_run_logged(full_run, stopped):
    """Inside a loop the call sees the last iteration's tables: the choices the log kept."""
    logged = full_run.log.labelled(full_run.log.choices("tour_mode", 2025)).select("key", "label", "prob", "logsum")
    m = stopped.model("tour_mode")
    taken = m.probabilities().join(logged, left_on=["key", "alternative"], right_on=["key", "label"])
    assert taken.height == logged.height
    assert np.allclose(taken["prob"], taken["prob_right"], rtol=0, atol=1e-12)
    ls = m.logsums().join(logged, on="key")
    assert np.allclose(ls["logsum"], ls["logsum_right"], rtol=0, atol=1e-12)


def test_nested_probabilities_sum_to_one_and_nests_show_their_inclusive_values(stopped):
    m = stopped.model("tour_mode")
    assert np.allclose(m.probabilities().group_by("key").agg(pl.col("prob").sum())["prob"], 1.0)
    u = m.utilities(nests=True)
    assert set(u["alternative"]) >= {"drive_alone", "walk", "auto", "pt"}
    plain = m.utilities()
    assert plain.height < u.height
    assert plain.filter(~pl.col("available"))["utility"].null_count() == plain.filter(~pl.col("available")).height


def test_calling_twice_changes_nothing(stopped):
    before = (stopped.log.frame.height, stopped.world.snapshot(2025).table("tours").height)
    first = stopped.model("tour_mode")
    a, b = first.probabilities(), stopped.model("tour_mode").probabilities()
    assert a.equals(b) and first.utilities().equals(first.utilities())
    assert (stopped.log.frame.height, stopped.world.snapshot(2025).table("tours").height) == before


def test_shares_sum_weight_times_probability_within_groups(stopped):
    m = stopped.model("tour_mode")
    p = m.probabilities().join(m.choosers.select("tour_id", "period"), left_on="key", right_on="tour_id")
    by_period = m.shares(by="period")
    assert set(by_period.columns) == {"period", "alternative", "weight", "share"}
    assert np.allclose(by_period.group_by("period").agg(pl.col("share").sum())["share"], 1.0)
    want = p.group_by("period", "alternative").agg(pl.col("prob").sum()).sort("period", "alternative")
    assert np.allclose(by_period.sort("period", "alternative")["weight"], want["prob"])  # one tour counts once
    total = m.shares()
    assert total["share"].sum() == pytest.approx(1.0) and total["weight"].sum() == pytest.approx(m.choosers.height)
    weighted = m.shares(weight="od_weight") if "od_weight" in m.choosers.columns else None
    assert weighted is None
    with pytest.raises(DataError, match="not a column"):
        m.shares(weight="nope")
    with pytest.raises(DataError, match="not columns"):
        m.shares(by="nope")


def test_terms_add_up_to_the_utility(stopped):
    m = stopped.model("tour_mode")
    key = int(m.choosers["tour_id"][0])
    t = m.terms(key)
    assert t["key"].unique().to_list() == [key]
    t = t.filter(pl.col("available").is_null() | pl.col("available"))  # an alternative the chooser cannot take has none
    open_ = t.filter(pl.col("term") == "= utility")["alternative"]
    t = t.filter(pl.col("alternative").is_in(open_))
    parts = t.filter(pl.col("term") != "= utility").group_by("alternative").agg(pl.col("value").sum())
    total = t.filter(pl.col("term") == "= utility").select("alternative", utility="value")
    both = parts.join(total, on="alternative")
    assert np.allclose(both["value"], both["utility"])
    with pytest.raises(DataError, match="no chooser"):
        m.terms(-1)


def test_coefficients_and_inspection(stopped):
    m = stopped.model("tour_mode")
    assert m.coefficients().columns == ["name", "index", "value", "alt"]
    assert m.alternatives[0] == "drive_alone" and m.spec.name == "tour_mode"
    assert m.choosers.height == m.utilities()["key"].n_unique()


def test_run_until_stops_before_the_step_and_carries_on_from_there():
    cg = choicegraph.open(URBAN, households=150, packages=["travel"])
    cg.run_until("tour_mode")
    assert cg.log.frame.height == 0 and cg.view("tours", 2025).height > 0  # tours made, none chosen
    m = cg.model("tour_mode")
    assert m.probabilities().height > 0
    cg.run_until("accessibility")  # the next step: tour_mode runs now
    assert cg.log.choices("tour_mode", 2025).height == m.choosers.height
    with pytest.raises(SpecError, match="already past"):
        cg.run_until("tour_mode")
    with pytest.raises(SpecError, match="does not run in 1999"):
        choicegraph.open(URBAN, households=150, packages=["travel"]).run_until("tour_mode", year=1999)


def test_run_until_inside_a_loop_cannot_carry_on(stopped):
    stopped.run_until("tour_mode")  # the same step again: nothing to do
    with pytest.raises(SpecError, match="inside a loop"):
        stopped.run_until("assign")


def test_the_step_is_found_by_name(stopped):
    assert stopped.model("travel.tour_mode").step is stopped.model("tour_mode").step
    with pytest.raises(KeyError, match="no step"):
        stopped.model("nope")
    with pytest.raises(SpecError, match="destination model"):
        stopped.model("tour_mode", sample="all")


def test_shares_equal_what_a_fractional_run_logs():
    ran = choicegraph.open(URBAN, households=150, packages=["travel"])
    ran.run("travel", 2025, mode="fractional")
    logged = ran.log.labelled(ran.log.choices("tour_mode", 2025)).group_by("label").agg(pl.col("weight").sum())
    cg = choicegraph.open(URBAN, households=150, packages=["travel"])
    cg.run_until("tour_mode")
    got = cg.model("tour_mode").shares().join(logged, left_on="alternative", right_on="label")
    assert got.height == logged.height
    assert np.allclose(got["weight"], got["weight_right"], rtol=0, atol=1e-9)
