"""Shadow prices for a choice among entities: balance match and ceiling."""

import numpy as np
import pytest

from choicegraph.core.choices.capacity import balance
from choicegraph.errors import DataError
from choicegraph.shadow import ShadowPrices


# ===================================================================== capacity
def _utilities(n=400, j=6, seed=1):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 1, (n, j)) + np.linspace(1, 0, j)[None, :], rng.uniform(1, 3, n)


def test_match_balance_is_the_zone_update_rule():
    """balance: match gives the same constants as the sp += ln(T/A) loop of ShadowPrices."""
    U, d = _utilities()
    T = np.array([3.0, 1.0, 1.0, 2.0, 0.5, 1.5])
    res = balance(U, d, T, "match", tol=1e-9, max_iter=500)
    targets = T / T.sum() * d.sum()
    sp = ShadowPrices.zeros(np.arange(6))
    for _ in range(500):
        e = np.exp(U + sp.values[0][None, :])
        A = d @ (e / e.sum(axis=1, keepdims=True))
        if np.abs(A / targets - 1).max() < 1e-9:
            break
        sp = sp.update(A[None], targets[None])
    assert res.converged
    np.testing.assert_allclose(res.constants, sp.values[0], atol=1e-8)
    np.testing.assert_allclose(res.demand, targets, rtol=1e-8)


def test_ceiling_balance_only_holds_demand_down():
    U, d = _utilities()
    S = np.full(6, d.sum() / 4)  # room for everybody, but not in one place
    res = balance(U, d, S, "ceiling", tol=1e-6, max_iter=500)
    assert res.converged
    assert (res.demand <= S * (1 + 1e-6)).all()
    assert (res.constants <= 0).all()
    assert np.isclose(res.demand.sum(), d.sum())
    # started from the prices of more demand, it gives back what they hold away for nothing
    low = balance(U, 1.4 * d, S, "ceiling", tol=1e-6, max_iter=500).constants
    again = balance(U, d, S, "ceiling", tol=1e-6, max_iter=500, start=low)
    assert again.converged and (low < res.constants - 0.1).any()
    np.testing.assert_allclose(again.constants, res.constants, atol=1e-4)
    with pytest.raises(ValueError, match="mode must be one of"):
        balance(U, d, S, "price")
    with pytest.raises(DataError, match="more than total supply"):
        balance(U, d, np.full(6, d.sum() / 10), "ceiling")


def test_an_alternative_that_nobody_can_take_is_left_out_of_the_fit():
    U, d = _utilities()
    U[:, 5] = -np.inf
    S = np.array([3.0, 1.0, 1.0, 2.0, 0.5, 1.5])
    res = balance(U, d, S, "match", tol=1e-6)
    assert res.converged
    np.testing.assert_allclose(res.demand[:5], S[:5] / S[:5].sum() * d.sum(), rtol=1e-5)
    with pytest.raises(DataError, match="more than total supply"):  # room for everybody, but only with the last one's
        balance(U, d, S / S.sum() * d.sum() * 1.05, "ceiling")
