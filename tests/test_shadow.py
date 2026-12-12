"""Shadow pricing: spec, targets, convergence (fractional and micro, NumPy and
compiled kernel), and the four appraisal switches."""
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml
from yaml import safe_load

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import (  # noqa: E402
    DataContext, RandomStreams, ShadowPrices, Skims, SpecError, apply_shadow_prices, compile_model,
    load_spec, parse_spec, run_destination, solve_shadow_prices,
)
from choicegraph.fused import compile_fused  # noqa: E402
from run_fractional import mode, tours_from_segments  # noqa: E402
from toy_data import build_context, build_fractional_context  # noqa: E402

SPECS = ROOT / "examples" / "specs"
TOL = 0.005
PROJECT_ZONE = 105


@pytest.fixture(scope="module")
def dsp():
    return compile_model(load_spec(SPECS / "work_destination_sp.yaml"), submodels={"tour_mode": mode})


@pytest.fixture(scope="module")
def frac():
    return tours_from_segments(build_fractional_context())


@pytest.fixture(scope="module")
def micro():
    return build_context(n_tours=3000)


@pytest.fixture(scope="module")
def kernel(dsp):
    return compile_fused(dsp, mode)


@pytest.fixture(scope="module")
def base(dsp, frac):
    return run_destination(dsp, frac, weight="w", how="branch")


def project(ctx: DataContext) -> DataContext:
    """A new line: car and PT in-vehicle times to and from one zone halved."""
    s = ctx.skims
    j = int(np.flatnonzero(s.zone_ids == PROJECT_ZONE)[0])
    mats = {}
    for (name, per), m in s._m.items():
        m = np.array(m, dtype=float)
        if name in ("car_time", "pt_ivt"):
            m[:, j] *= 0.5
            m[j, :] *= 0.5
        mats[(name, per)] = m
    return DataContext(ctx.tables, ctx.ids, ctx.relations, Skims(s.zone_ids, mats), ctx.zones)


# ---------------------------------------------------------------- spec
BASE_YAML = """
model: d
choosers: tours
alternatives_from: zones
od: {orig: chooser.home_zone}
alternatives:
  zone:
    utility: b * od.dist
"""


def test_spec_parses_shadow_price_block():
    spec = load_spec(SPECS / "work_destination_sp.yaml")
    assert str(spec.shadow_price.target) == "dest.jobs"
    assert str(spec.shadow_price.segment) == "hh.income_group"
    names = {str(r) for r in spec.requires()}
    assert {"dest.jobs", "hh.income_group"} <= names


@pytest.mark.parametrize("block, message", [
    ("shadow_price: {target: chooser.x}", "dest"),
    ("shadow_price: {target: dest.jobs, segment: od.dist}", "segment"),
    ("shadow_price: {target: dest.jobs, weight: 2}", "weight"),
    ("shadow_price: dest.jobs", "mapping"),
])
def test_spec_rejects_bad_shadow_price(block, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(yaml.safe_load(BASE_YAML + block))


def test_shadow_price_needs_destination_model():
    yaml = """
model: m
choosers: tours
shadow_price: {target: dest.jobs}
alternatives:
  a: {utility: '0'}
  b: {utility: '1'}
"""
    with pytest.raises(SpecError, match="alternatives_from"):
        parse_spec(safe_load(yaml))


def test_dsl_shadow_price_matches_yaml():
    from choicegraph.dsl import alternative, chooser, coef, dest, hh, logsum, model, od
    spec = model(
        "work_destination", choosers="tours", filter=chooser.purpose == "work", alternatives_from="zones",
        od=dict(orig=chooser.home_zone, period=chooser.period),
        coefficients="../coefficients/work_destination.csv",
        shadow_price=dict(target=dest.jobs, segment=hh.income_group),
        alternatives=dict(zone=alternative(dest.log_jobs + coef.theta_logsum * logsum.tour_mode
                                           + coef.b_dist * od.dist + coef.b_cbd * dest.is_cbd)),
    )
    assert spec.shadow_price == load_spec(SPECS / "work_destination_sp.yaml").shadow_price


# ---------------------------------------------------------------- price table
def test_targets_are_scaled_to_modelled_totals(dsp, frac):
    bound = dsp.bind(frac)
    segments, T = bound.shadow_targets("w")
    totals = bound.shadow_totals("w")
    assert set(segments) <= {"high", "low", "mid"} and len(segments) >= 2
    for s, row in zip(segments, T):
        assert row.sum() == pytest.approx(totals[s])
    jobs = frac.table("zones")["jobs"].to_numpy()
    np.testing.assert_allclose(T[0] / T[0].sum(), jobs / jobs.sum())


def test_update_rule_and_zero_targets():
    zones = np.array([1, 2, 3])
    T = np.array([[10.0, 0.0, 30.0]])
    sp = ShadowPrices.from_targets(zones, ("*",), T)
    assert np.isneginf(sp.values[0, 1]) and sp.values[0, 0] == 0
    A = np.array([[20.0, 0.0, 15.0]])
    new = sp.update(A, T, damping=0.5)
    np.testing.assert_allclose(new.values[0, [0, 2]], 0.5 * np.log([0.5, 2.0]))
    assert np.isneginf(new.values[0, 1])
    assert ShadowPrices.max_relative_error(A, T) == pytest.approx(1.0)


def test_parquet_roundtrip(tmp_path, dsp, frac):
    res = solve_shadow_prices(dsp, frac, "w", save=tmp_path / "sp.parquet")
    back = ShadowPrices.load(tmp_path / "sp.parquet")
    assert back.segments == res.prices.segments
    np.testing.assert_array_equal(back.zone_ids, res.prices.zone_ids)
    np.testing.assert_array_equal(back.values, res.prices.values)
    assert set(pl.read_parquet(tmp_path / "sp.parquet").columns) == {"segment", "zone", "shadow_price"}


# ---------------------------------------------------------------- convergence
def test_converges_fractional_numpy(dsp, frac):
    res = solve_shadow_prices(dsp, frac, "w")
    assert res.converged and res.max_relative_error < TOL
    assert res.history[0] > TOL                       # it had work to do
    np.testing.assert_allclose(res.attractions.sum(1), res.targets.sum(1), rtol=1e-9)


def test_converges_micro_and_simulated_choices_follow_targets(dsp, micro):
    res = solve_shadow_prices(dsp, micro)
    assert res.converged and res.max_relative_error < TOL
    out = run_destination(dsp, micro, how="simulate", streams=RandomStreams(11))
    chosen = out.rows["dest_zone"].value_counts().sort("dest_zone")
    target = res.targets.sum(0)
    got = dict(zip(chosen["dest_zone"].to_list(), chosen["count"].to_list()))
    counts = np.array([got.get(z, 0) for z in res.prices.zone_ids])
    # sampling noise only: within 4 standard deviations of the target count
    assert np.all(np.abs(counts - target) < 4 * np.sqrt(target) + 1)


def test_damping_still_converges(dsp, frac):
    res = solve_shadow_prices(dsp, frac, "w", damping=0.5)
    assert res.converged and res.iterations > solve_shadow_prices(dsp, frac, "w").iterations


@pytest.mark.slow
def test_kernel_matches_numpy(dsp, frac, kernel):
    a = solve_shadow_prices(dsp, frac, "w")
    b = solve_shadow_prices(dsp, frac, "w", kernel=kernel)
    assert a.iterations == b.iterations
    np.testing.assert_allclose(np.nan_to_num(a.prices.values, neginf=-1e9),
                               np.nan_to_num(b.prices.values, neginf=-1e9), atol=1e-9)
    np.testing.assert_allclose(a.logsums(), b.logsums(), atol=1e-9)
    np.testing.assert_allclose(a.logsums(shadow=False), b.logsums(shadow=False), atol=1e-9)


@pytest.mark.slow
def test_kernel_float32_halves_memory_and_converges(dsp, frac, kernel):
    d64 = kernel.destination_utilities(frac, "w")
    d32 = kernel.destination_utilities(frac, "w", dtype=np.float32)
    assert d32.nbytes * 2 == d64.nbytes
    res = solve_shadow_prices(dsp, frac, "w", kernel=kernel, dtype=np.float32)
    assert res.converged and res.max_relative_error < TOL


@pytest.mark.slow
def test_kernel_od_matrices_hit_targets(dsp, frac, kernel):
    res = solve_shadow_prices(dsp, frac, "w", kernel=kernel)
    od = kernel.run(frac, "w", shadow=res.prices)
    by_dest = sum(m for m in od.values()).sum(0)       # zones in skim order
    pos = {z: i for i, z in enumerate(frac.skims.zone_ids.tolist())}
    by_dest = by_dest[[pos[z] for z in res.prices.zone_ids.tolist()]]
    rel = np.abs(by_dest - res.targets.sum(0)) / res.targets.sum(0)
    assert rel.max() < TOL


def test_zero_target_zone_is_unavailable(dsp, frac):
    zones = frac.table("zones").with_columns(
        jobs=pl.when(pl.col("zone_id") == 103).then(0.0).otherwise(pl.col("jobs")))
    ctx = frac.with_table("zones", zones)
    res = solve_shadow_prices(dsp, ctx, "w")
    j = int(np.flatnonzero(res.prices.zone_ids == 103)[0])
    assert np.all(np.isneginf(res.prices.values[:, j]))
    assert np.all(res.attractions[:, j] == 0)
    assert res.converged


def test_explain_shows_the_shadow_price_term(dsp, micro):
    res = solve_shadow_prices(dsp, micro)
    bound = dsp.bind(micro, shadow=res.prices)
    first = int(bound.choosers["tour_id"][0])
    table = bound.explain(first)
    assert "shadow_price" in table["term"].to_list()


def test_attractions_table(dsp, frac):
    res = solve_shadow_prices(dsp, frac, "w")
    att = dsp.bind(frac, shadow=res.prices).attractions("w")
    assert set(att.columns) == {"segment", "zone", "attractions"}
    assert att["attractions"].sum() == pytest.approx(res.targets.sum())


# ---------------------------------------------------------------- appraisal switches
def test_strip_from_logsums_equals_logsum_without_prices(dsp, frac, base):
    stripped = base.shadow.logsums(shadow=False)
    counted = base.shadow.logsums(shadow=True)
    plain = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    np.testing.assert_allclose(stripped, plain.bind(frac).logsums(), atol=1e-12)
    assert not np.allclose(stripped, counted)


def test_project_resolved_meets_targets(dsp, frac, base):
    proj = run_destination(dsp, project(frac), weight="w", how="branch", base=base)
    assert proj.shadow.converged and proj.shadow.max_relative_error < TOL
    j = int(np.flatnonzero(proj.shadow.prices.zone_ids == PROJECT_ZONE)[0])
    # the price at the improved zone falls to hold attractions at the target
    assert np.all(proj.shadow.prices.values[:, j] < base.shadow.prices.values[:, j])


def test_project_frozen_prices_reports_misses(dsp, frac, base):
    resolved = run_destination(dsp, project(frac), weight="w", how="branch", base=base)
    frozen = run_destination(dsp, project(frac), weight="w", how="branch", base=base,
                             treatment="freeze_prices")
    assert frozen.treatment == "freeze_prices"
    np.testing.assert_array_equal(frozen.shadow.prices.values, base.shadow.prices.values)
    assert frozen.shadow.max_relative_error > TOL      # the project pulls demand off target
    report = frozen.shadow.report().filter(pl.col("zone") == PROJECT_ZONE)
    assert (report["relative_error"] > TOL).all()      # overshoot at the improved zone
    j = int(np.flatnonzero(frozen.shadow.prices.zone_ids == PROJECT_ZONE)[0])
    assert frozen.shadow.attractions[:, j].sum() > resolved.shadow.attractions[:, j].sum()
    # re-solving the prices claws the benefit back, so frozen prices give the larger gain
    gain_frozen = frozen.shadow.logsums() - base.shadow.logsums()
    gain_resolved = resolved.shadow.logsums() - base.shadow.logsums()
    w = frac.table("tours")["w"].to_numpy()
    assert (w * gain_frozen).sum() > (w * gain_resolved).sum()


def test_project_frozen_locations_reuses_base(dsp, frac, base):
    frozen = run_destination(dsp, project(frac), weight="w", how="branch", base=base,
                             treatment="freeze_locations")
    assert frozen.rows.equals(base.rows)
    resolved = run_destination(dsp, project(frac), weight="w", how="branch", base=base)
    assert not resolved.rows.equals(base.rows)


def test_treatments_need_a_base(dsp, frac):
    with pytest.raises(ValueError, match="base"):
        run_destination(dsp, frac, weight="w", treatment="freeze_prices")
    with pytest.raises(ValueError, match="treatment"):
        run_destination(dsp, frac, weight="w", treatment="other")


def test_apply_prices_from_parquet(tmp_path, dsp, frac, base):
    base.shadow.prices.save(tmp_path / "base.parquet")
    again = apply_shadow_prices(dsp, frac, ShadowPrices.load(tmp_path / "base.parquet"), "w")
    assert again.max_relative_error < TOL             # same data, same prices, still on target


def test_models_without_block_refuse_prices(frac):
    plain = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    with pytest.raises(SpecError, match="shadow_price"):
        solve_shadow_prices(plain, frac, "w")
