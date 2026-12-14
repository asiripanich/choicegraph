"""Compiled destination x mode kernel: must match the NumPy path, and refuse what it cannot do."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from per_alternative import per_alternative

from choicegraph import compile_model, parse_spec  # noqa: E402
from choicegraph.fused import FusedSpecError, compile_fused  # noqa: E402
from bench_fused import numpy_path  # noqa: E402
from run_fractional import dest, mode, tours_from_segments  # noqa: E402
from toy_data import build_fractional_context  # noqa: E402


@pytest.mark.slow
@pytest.mark.parametrize("zones", [8, 30])
def test_kernel_matches_numpy_path(zones):
    ctx = tours_from_segments(build_fractional_context(zones=zones))
    M = compile_fused(dest, mode).run(ctx, "w")
    R = numpy_path(ctx)
    assert set(R) <= set(M)
    for key, m in M.items():
        assert np.allclose(m, R.get(key, 0.0), rtol=1e-10, atol=1e-10), key
    assert np.isclose(sum(m.sum() for m in M.values()), ctx.table("tours")["w"].sum())


def test_terms_are_sorted_by_what_they_vary_with():
    f = compile_fused(dest, mode)
    assert f.summary() == {"od": 8, "segment": 5, "mixed": 2, "od_factors": 8}


def _mode_variant(availability=None, **alts):
    utilities = {"car": ["p.b_ivt * od.car_time"], "walk": ["p.asc_walk", "p.b_walk * od.dist"], **alts}
    raw = {
        "model": "tour_mode",
        "unit": "tours",
        "od": {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"},
        "alternatives": list(utilities),
        **per_alternative(utilities),
        "availability": availability or {},
    }
    return parse_spec(raw)


def _compile(spec):
    values = {n: -0.1 for n in spec.parameter_names() if n != "mu"}
    rows = [(n, "", v) for n, v in values.items()] + [("mu", nest, 0.5) for nest in (n.name for n in spec.nests)]
    return compile_model(spec, pl.DataFrame(rows, schema=["name", "index", "value"], orient="row"))


def test_non_separable_mixed_term_is_refused():
    m = _compile(_mode_variant(pt=["p.asc_pt", "p.b_x * min(od.dist, hh.income_k)"]))
    with pytest.raises(FusedSpecError, match="not a simple product"):
        compile_fused(dest, m)


def test_mixed_availability_is_refused():
    m = _compile(_mode_variant(pt=["p.asc_pt"], availability={"pt": "od.dist < hh.income_k"}))
    with pytest.raises(FusedSpecError, match="availability"):
        compile_fused(dest, m)


def test_deep_nests_are_refused():
    raw = {
        "model": "tour_mode",
        "unit": "tours",
        "od": {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"},
        "alternatives": ["a", "b", "c"],
        "utilities": ["is_a * p.k_a * od.dist", "is_b * p.k_b * od.dist", "is_c * p.k_c * od.dist"],
        "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}, "c": {"is_c": 1}},
        "nests": {"inner": ["a", "b"], "outer": ["inner", "c"]},
    }
    with pytest.raises(FusedSpecError, match="deeper than one level"):
        compile_fused(dest, _compile(parse_spec(raw)))
