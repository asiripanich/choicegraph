"""Fractional (sample enumeration) runs: weight bookkeeping and agreement with micro-simulation."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import DataError  # noqa: E402
from choicegraph.engine import BRANCH_ID  # noqa: E402
from run_fractional import (  # noqa: E402
    CARS,
    KEYS,
    TOURS,
    car,
    freq,
    mode,
    run_fractional,
    run_micro,
    tours_from_segments,
)
from toy_data import build_fractional_context, micro_population  # noqa: E402


@pytest.fixture(scope="module")
def ctx():
    return build_fractional_context()


@pytest.fixture(scope="module")
def frac(ctx):
    return run_fractional(ctx)[0]


def _per_parent(out, seg):
    got = out.group_by("seg_id").agg(pl.col("w").sum()).sort("seg_id")
    want = seg.filter(pl.col("seg_id").is_in(got["seg_id"].implode())).sort("seg_id")
    return got["w"].to_numpy(), want["w"].to_numpy()


def test_branch_conserves_weight_per_parent(ctx):
    seg = ctx.table("segments")
    out = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    assert np.isclose(out["w"].sum(), seg["w"].sum())
    assert np.allclose(*_per_parent(out, seg))
    assert set(out["cars"].to_list()) == {0, 1, 2}
    assert out[BRANCH_ID].is_unique().all()


def test_branch_drops_unavailable_alternatives(ctx):
    tctx = tours_from_segments(ctx)
    tours = tctx.table("tours").with_columns(dest_zone=pl.lit(104))  # zone 104 has no PT
    out = mode.bind(tctx.with_table("tours", tours)).branch(weight="w", into="mode")
    assert "pt" not in set(out["mode"].to_list())
    assert np.isclose(out["w"].sum(), tours["w"].sum())


def test_pruning_drops_small_branches_but_keeps_each_parents_weight(ctx):
    seg = ctx.table("segments")
    full = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    pruned = car.bind(ctx).branch(weight="w", into="cars", values=CARS, min_weight=5.0)
    assert pruned.height < full.height
    assert np.allclose(*_per_parent(pruned, seg))


def test_expected_is_probability_weighted_value(ctx):
    seg = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    b = freq.bind(ctx.with_table("segments", seg, id_column=BRANCH_ID))
    assert np.allclose(b.expected(TOURS), b.probabilities() @ np.array([0, 1, 2]))


def test_aggregate_equals_branch_then_sum(ctx):
    tctx = tours_from_segments(ctx)
    tours = tctx.table("tours").with_columns(dest_zone=pl.lit(101))
    b = mode.bind(tctx.with_table("tours", tours))
    agg = b.aggregate(weight="w", by=["home_zone", "alternative"])
    via_branch = (
        b.branch(weight="w", into="alternative")
        .group_by("home_zone", "alternative")
        .agg(pl.col("w").sum())
        .sort("home_zone", "alternative")
    )
    assert np.allclose(agg["weight"].to_numpy(), via_branch["w"].to_numpy())
    assert np.isclose(agg["weight"].sum(), tours["w"].sum())


def test_same_spec_same_probability_for_a_segment_and_an_individual(ctx):
    micro = micro_population(ctx)
    p_seg = car.bind(ctx).probabilities()
    people = micro.table("segments")
    first_of_seg_3 = int(np.flatnonzero(people["seg_id"].to_numpy() == 3)[0])
    p_ind = car.bind(micro).probabilities()
    assert np.allclose(p_seg[2], p_ind[first_of_seg_3])


def test_fractional_chain_matches_micro_simulation_on_average(ctx, frac):
    micro_ctx = micro_population(ctx)
    cells = frac.rename({"weight": "fractional"})
    for seed in range(5):
        cells = cells.join(
            run_micro(micro_ctx, seed).rename({"weight": f"r{seed}"}), on=KEYS, how="full", coalesce=True
        )
    cells = cells.fill_null(0.0).with_columns(micro=pl.mean_horizontal([f"r{s}" for s in range(5)]))
    assert abs(cells["micro"].sum() / cells["fractional"].sum() - 1) < 0.02
    by_mode = cells.group_by("alternative").agg(pl.col("fractional", "micro").sum())
    rel = (by_mode["micro"] / by_mode["fractional"] - 1).abs()
    assert (rel < 0.03).all(), by_mode


def test_fractional_run_is_deterministic(ctx, frac):
    assert run_fractional(ctx)[0].equals(frac)


def test_chooser_relation_reports_missing_columns(ctx):
    seg = ctx.table("segments").drop("income_k")
    with pytest.raises(DataError, match="hh.income_k: no column 'income_k' on the chooser table"):
        car.bind(ctx.with_table("segments", seg))


def test_negative_weights_are_rejected(ctx):
    seg = ctx.table("segments").with_columns(w=pl.when(pl.col("seg_id") == 1).then(-1.0).otherwise(pl.col("w")))
    with pytest.raises(DataError, match="must be finite and >= 0"):
        car.bind(ctx.with_table("segments", seg)).branch(weight="w", into="cars")
