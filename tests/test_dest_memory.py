"""Destination choice in bounded memory: the kernel runs one block of origins at
a time, micro runs draw inside the kernel, and nothing leaks between chunks.
Small fixtures only (8 to 30 zones); the 5,000-zone numbers come from
benchmarks/dest_memory/profile_dest.py, not from the test suite. Tests that
compile the Numba kernel are marked slow, as in tests/test_fused.py."""

import gc
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import RandomStreams, ShadowPrices, compile_model, load_spec  # noqa: E402
from choicegraph.engine import BoundModel  # noqa: E402
from choicegraph.fused import FusedSpecError, compile_fused  # noqa: E402
from run_fractional import dest, mode, tours_from_segments  # noqa: E402
from toy_data import build_context, build_fractional_context  # noqa: E402

SPECS = ROOT / "examples" / "specs"


@pytest.fixture(scope="module")
def micro():
    return build_context(n_tours=1500)


@pytest.fixture(scope="module")
def frac():
    return tours_from_segments(build_fractional_context(zones=30))


def _numpy_choices(model, ctx, chunk=None, shadow=None, method="monte_carlo"):
    return model.simulate(ctx, RandomStreams(3), chunk_size=chunk, shadow=shadow, engine="numpy", method=method)


@pytest.mark.slow
def test_auto_engine_uses_the_kernel_for_destination_with_mode_logsum():
    assert dest.fused() is not None
    assert mode.fused() is None  # not a destination model


@pytest.mark.slow
@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
@pytest.mark.parametrize("block", [None, 1, 3])
def test_micro_choices_match_numpy_path(micro, block, method):
    want = _numpy_choices(dest, micro, chunk=200, method=method)
    got = dest.simulate(micro, RandomStreams(3), engine="fused", block=block, method=method)
    assert got.columns == want.columns
    assert np.array_equal(got["tour_id"].to_numpy(), want["tour_id"].to_numpy())
    assert np.array_equal(got["work_destination"].to_numpy(), want["work_destination"].to_numpy())


@pytest.mark.slow
def test_micro_choices_follow_zones_table_order_not_skim_order(micro):
    """Draws walk alternatives in the zones table's order, as the NumPy path does."""
    zones = micro.table("zones")
    shuffled = micro.with_table("zones", zones.sample(fraction=1.0, shuffle=True, seed=1), id_column="zone_id")
    want = _numpy_choices(dest, shuffled)
    got = dest.simulate(shuffled, RandomStreams(3))
    assert np.array_equal(got["work_destination"].to_numpy(), want["work_destination"].to_numpy())


@pytest.mark.slow
def test_probabilities_match_numpy_path(micro):
    P_np = dest.bind(micro).probabilities()
    P_k = dest.fused().destination_probabilities(micro, block=2)
    assert P_k.shape == P_np.shape
    assert np.abs(P_k - P_np).max() < 1e-12


@pytest.mark.slow
def test_od_matrices_do_not_depend_on_block_size(frac):
    k = compile_fused(dest, mode)
    full = k.run(frac, "w", block=10_000)
    for b in (1, 4, 7):
        other = k.run(frac, "w", block=b)
        for key, m in full.items():
            assert np.array_equal(m, other[key]), (b, key)


@pytest.mark.slow
def test_float32_and_disk_output(frac, tmp_path):
    k = compile_fused(dest, mode)
    ref = k.run(frac, "w")
    f32 = k.run(frac, "w", dtype=np.float32)
    disk = k.run(frac, "w", dtype=np.float32, out_dir=tmp_path / "od")
    for key, m in ref.items():
        assert f32[key].dtype == np.float32
        assert np.array_equal(f32[key], m.astype(np.float32))  # summed in float64, rounded once
        assert isinstance(disk[key], np.memmap)
        assert np.array_equal(np.asarray(disk[key]), f32[key])
    assert (tmp_path / "od" / "manifest.json").exists()


@pytest.mark.slow
def test_micro_with_shadow_prices_matches_numpy_path(micro):
    dsp = compile_model(load_spec(SPECS / "work_destination_sp.yaml"), submodels={"tour_mode": mode})
    bound = dsp.bind(micro)
    segments = tuple(sorted(set(bound.shadow_segments().astype(str).tolist())))
    rng = np.random.default_rng(5)
    values = rng.normal(0, 0.5, (len(segments), len(bound.alt_ids)))
    values[:, 2] = -np.inf  # a zone with no target
    prices = ShadowPrices(np.asarray(bound.alt_ids), segments, values)
    for method in ("monte_carlo", "eet"):
        want = _numpy_choices(dsp, micro, shadow=prices, method=method)
        got = dsp.simulate(micro, RandomStreams(3), shadow=prices, engine="fused", method=method)
        assert np.array_equal(got["work_destination"].to_numpy(), want["work_destination"].to_numpy())
        assert not np.isin(got["work_destination"].to_numpy(), bound.alt_ids[2]).any()
    # an error term belongs to the zone, not to its place: the zones' order changes no choice
    zones = micro.table("zones")
    shuffled = micro.with_table("zones", zones.sample(fraction=1.0, shuffle=True, seed=1), id_column="zone_id")
    moved = dsp.simulate(shuffled, RandomStreams(3), shadow=prices, engine="fused", method="eet")
    assert np.array_equal(got["work_destination"].to_numpy(), moved["work_destination"].to_numpy())


@pytest.mark.slow
def test_error_term_choices_have_the_models_shares(micro):
    """Over many seeds the kernel's error-term choices fill the zones as the probabilities say."""
    P = dest.bind(micro).probabilities()
    ids = np.asarray(dest.bind(micro).alt_ids)
    counts, seeds = np.zeros(len(ids)), 40
    for seed in range(seeds):
        got = dest.simulate(micro, RandomStreams(seed), engine="fused", method="eet")["work_destination"].to_numpy()
        counts += (got[:, None] == ids[None, :]).sum(axis=0)
    share, want = counts / counts.sum(), P.mean(axis=0)
    se = np.sqrt((P * (1 - P)).sum(axis=0)) / len(P) / np.sqrt(seeds)
    assert (np.abs(share - want) < 4 * se + 1e-9).all()
    with pytest.raises(ValueError, match="unknown method"):
        dest.fused().simulate(micro, RandomStreams(1), method="gumbel")


def test_fused_engine_refuses_a_model_it_cannot_run(micro):
    with pytest.raises(FusedSpecError):
        mode.simulate(micro, RandomStreams(3), engine="fused")


def test_bound_models_are_freed_without_the_cycle_collector(micro):
    """Recursive closures in probabilities() used to keep every chunk's arrays
    alive until Python's cycle collector ran (about 0.5 GB a chunk at 5,000 zones)."""
    gc.collect()
    gc.disable()
    try:
        before = sum(isinstance(o, BoundModel) for o in gc.get_objects())
        b = dest.bind(micro)
        b.probabilities()
        b.logsums()
        del b
        after = sum(isinstance(o, BoundModel) for o in gc.get_objects())
    finally:
        gc.enable()
    assert after == before
