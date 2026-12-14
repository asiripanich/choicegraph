"""Nest scales are absolute, each relative to the root (the Daly form): every scale is
in (0, 1], and a nest inside another has a scale no larger than its parent's. An
ActivitySim nest coefficient is relative to its parent, so its scale here is the
product of the coefficients down its path."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import SpecError, compile_model, parse_spec  # noqa: E402
from choicegraph.engine import check_nest_scales  # noqa: E402
from toy_data import build_context  # noqa: E402

U = {"a": 0.4, "b": -0.2, "c": 0.1, "d": 0.0}


def _spec(scale_in="p.mu_in"):
    return parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": list(U),
            "utilities": ["is_a * p.ua", "is_a * p.ub * 0", "is_b * p.ub", "is_c * p.uc"],
            "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}, "c": {"is_c": 1}},
            "nests": {
                "inner": {"scale": scale_in, "members": ["a", "b"]},
                "outer": {"scale": "p.mu_out", "members": ["inner", "c"]},
            },
        }
    )


def _coefs(mu_in, mu_out):
    return {"ua": U["a"], "ub": U["b"], "uc": U["c"], "mu_in": mu_in, "mu_out": mu_out}


def test_probabilities_match_activitysims_relative_coefficients():
    """ActivitySim coefficients 0.7 (outer) and 0.5 (inner, relative to outer) give
    absolute scales 0.7 and 0.35 here, and the same probabilities."""
    c_out, c_in = 0.7, 0.5
    b = compile_model(_spec(), _coefs(c_out * c_in, c_out)).bind(build_context(n_tours=20))
    P = b.probabilities()[0]
    # ActivitySim: leaves divided by the product of coefficients down the path,
    # each nest's logsum multiplied by its own (relative) coefficient
    ev = {k: np.exp(v / (c_out * c_in)) for k, v in U.items() if k in "ab"}
    iv_in = c_in * np.log(sum(ev.values()))
    e_out = {"inner": np.exp(iv_in), "c": np.exp(U["c"] / c_out)}
    iv_out = c_out * np.log(sum(e_out.values()))
    root = np.exp(iv_out) + np.exp(U["d"])
    p_out = np.exp(iv_out) / root
    expected = {
        "a": p_out * e_out["inner"] / sum(e_out.values()) * ev["a"] / sum(ev.values()),
        "b": p_out * e_out["inner"] / sum(e_out.values()) * ev["b"] / sum(ev.values()),
        "c": p_out * e_out["c"] / sum(e_out.values()),
        "d": np.exp(U["d"]) / root,
    }
    assert np.allclose(P, [expected[k] for k in U])
    assert np.isclose(b.logsums()[0], np.log(root))


def test_a_nested_scale_above_its_parents_is_refused_at_compile():
    with pytest.raises(SpecError, match=r"nest inner sits inside nest outer, so its scale p.mu_in \(0.9\)"):
        compile_model(_spec(), _coefs(0.9, 0.7))


@pytest.mark.parametrize("mu", [0.0, -0.3, 1.2])
def test_a_scale_outside_zero_to_one_is_refused(mu):
    with pytest.raises(SpecError, match=r"nest outer's scale p.mu_out must be in \(0, 1\]"):
        compile_model(_spec(), _coefs(0.2, mu))


def test_scales_that_vary_by_chooser_are_checked_per_chooser():
    spec = _spec()
    check_nest_scales(spec, {"mu_in": np.array([0.3, 0.5]), "mu_out": np.array([0.4, 0.5])})
    with pytest.raises(SpecError, match=r"\(0.3 to 0.6\) must be no larger than p.mu_out \(0.4 to 0.5\)"):
        check_nest_scales(spec, {"mu_in": np.array([0.3, 0.6]), "mu_out": np.array([0.4, 0.5])})


def test_a_scale_by_segment_is_left_to_the_run():
    """p.mu[chooser.purpose] has no single value when the model compiles."""
    spec = _spec("p.mu_in[chooser.purpose]")
    coefs = {k: v for k, v in _coefs(0.2, 0.5).items() if k != "mu_in"}
    table = pl.DataFrame(
        {
            "name": list(coefs) + ["mu_in", "mu_in"],
            "index": [""] * len(coefs) + ["work", "*"],
            "value": list(coefs.values()) + [0.9, 0.3],
        }
    )
    compiled = compile_model(spec, table)  # no error yet
    with pytest.raises(SpecError, match="nest inner sits inside nest outer"):
        compiled.bind(build_context(n_tours=200)).probabilities()
