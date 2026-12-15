"""Choices are scored term by term. The design array (choosers x alternatives x
coefficients) is for estimation only, so a simulation must never build it, and the
sums that replaced it must give what the array gives."""

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

import choicegraph  # noqa: E402
from choicegraph import RandomStreams, engine  # noqa: E402
from choicegraph.engine import BoundModel  # noqa: E402
from choicegraph import compile_model, load_spec  # noqa: E402
from toy_data import build_context  # noqa: E402


EX = ROOT / "examples"
mode = compile_model(load_spec(EX / "specs/tour_mode.yaml"))
dest = compile_model(load_spec(EX / "specs/work_destination.yaml"), submodels={"tour_mode": mode})


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=60)


@pytest.mark.parametrize("model", [mode, dest], ids=["mode", "destination"])
def test_utilities_and_reasons_match_the_design_array(ctx, model):
    b = model.bind(ctx)
    dense = np.where(b.avail, np.einsum("njk,nk->nj", b.X, b.beta) + b.fixed, -np.inf)
    np.testing.assert_allclose(b.utilities(), dense, rtol=1e-12)

    P = b.probabilities()
    rows = np.array([5, 0, 5, b.n - 1])  # a sample of the choosers, one of them twice
    cols = P[rows].argmax(axis=1)
    X = np.where(P[..., None] > 0, b.X, 0.0)
    want = (b.X[rows, cols] - np.einsum("njk,nj->nk", X, P)[rows]) * b.beta[rows]
    got = b.contrasts(P, rows, cols)
    assert got
    for k, name in enumerate(b.compiled.coef_names):
        np.testing.assert_allclose(got.get(name, np.zeros(4)), want[:, k], atol=1e-10, err_msg=name)


def test_logsums_do_not_depend_on_the_block_size(ctx, monkeypatch):
    whole = dest.bind(ctx).utilities()
    monkeypatch.setattr(engine, "LOGSUM_ROWS", 7)  # blocks that split a chooser's zones
    np.testing.assert_array_equal(dest.bind(ctx).utilities(), whole)


def test_a_run_never_builds_the_design_array(ctx, monkeypatch):
    def refuse(self):
        raise AssertionError("a simulation built the design array")

    monkeypatch.setattr(BoundModel, "X", property(refuse))
    mode.simulate(ctx, RandomStreams(3))
    dest.simulate(ctx, RandomStreams(3))
    cg = choicegraph.open(ROOT / "examples" / "urban", households=100, firms=60)
    cg.simulate(years="2026")
    assert cg.log.reasons.height


def test_contrasts_of_no_rows_evaluates_no_term(ctx, monkeypatch):
    b = mode.bind(ctx)
    monkeypatch.setattr(BoundModel, "_term_values", lambda self: pytest.fail("a term was evaluated"))
    none = np.array([], dtype=np.int64)
    assert b.contrasts(np.zeros((b.n, b.J)), none, none) == {}
