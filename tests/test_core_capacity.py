"""Shadow prices for a choice among entities: balance match and ceiling."""

import numpy as np
import pytest

from choicegraph.core.choices.capacity import balance
from choicegraph.errors import DataError


# ===================================================================== capacity
def _utilities(n=400, j=6, seed=1):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 1, (n, j)) + np.linspace(1, 0, j)[None, :], rng.uniform(1, 3, n)


def test_match_balance_is_the_zone_update_rule():
    """balance: match gives the same constants as the loop sp += ln(T/A), written out here."""
    U, d = _utilities()
    T = np.array([3.0, 1.0, 1.0, 2.0, 0.5, 1.5])
    res = balance(U, d, T, "match", tol=1e-9, max_iter=500)
    targets = T / T.sum() * d.sum()
    sp = np.zeros(6)
    for _ in range(500):
        e = np.exp(U + sp[None, :])
        A = d @ (e / e.sum(axis=1, keepdims=True))
        if np.abs(A / targets - 1).max() < 1e-9:
            break
        sp = sp + np.log(targets / A)
    assert res.converged
    np.testing.assert_allclose(res.constants, sp, atol=1e-8)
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
    sunk = balance(U, d, S, "ceiling", tol=1e-6, max_iter=500, start=res.constants - 60)
    assert sunk.converged and sunk.iterations <= 1  # the same less for every alternative moves nobody
    with pytest.raises(ValueError, match="mode must be one of"):
        balance(U, d, S, "price")
    with pytest.raises(DataError, match="more than total supply"):
        balance(U, d, np.full(6, d.sum() / 10), "ceiling")


@pytest.mark.parametrize("ruled_out", [-np.inf, -999.0])
def test_an_alternative_that_nobody_can_take_is_left_out_of_the_fit(ruled_out):
    U, d = _utilities()
    U[:, 5] = ruled_out
    S = np.array([3.0, 1.0, 1.0, 2.0, 0.5, 1.5])
    res = balance(U, d, S, "match", tol=1e-6)
    assert res.converged and res.iterations < 50
    np.testing.assert_allclose(res.demand[:5], S[:5] / S[:5].sum() * d.sum(), rtol=1e-5)
    assert res.constants[5] == 0
    room = S / S.sum() * d.sum() * 1.05  # for everybody, but only with the last one's
    with pytest.raises(DataError) as e:
        balance(U, d, room, "ceiling")
    assert f"more than the supply that can be taken, {room[:5].sum():,.1f}" in str(e.value)
    assert f"the rest of the total supply of {room.sum():,.1f} is at alternatives that no chooser can take" in str(
        e.value
    )


def test_no_supply_says_whether_there_is_some_that_nobody_can_take():
    U, d = _utilities()
    with pytest.raises(DataError, match="supply is zero for every alternative$"):
        balance(U, d, np.zeros(6))
    U[:, 5] = -np.inf
    with pytest.raises(DataError, match="every alternative that can be taken; all 20.0 is at alternatives that no"):
        balance(U, d, np.array([0.0, 0, 0, 0, 0, 20]))


@pytest.mark.parametrize("mode", ["match", "ceiling"])
@pytest.mark.parametrize("start", [-30.0, -800.0, 3.0])
def test_the_prices_of_another_run_leave_no_alternative_out(mode, start):
    """At -30 nobody takes the alternatives with that price, and at -800 their demand is 0 in the machine too. That is
    what the prices do, not the alternatives."""
    U, d = _utilities()
    S = np.array([3.0, 1.0, 1.0, 2.0, 0.5, 1.5]) / 9 * d.sum() * (1 if mode == "match" else 1.5)
    cold = balance(U, d, S, mode, tol=1e-6, max_iter=500)
    far = balance(U, d, S, mode, tol=1e-6, max_iter=500, start=np.array([start, 0, start, start, 0, start]))
    assert cold.converged and far.converged
    np.testing.assert_allclose(far.demand, cold.demand, rtol=1e-4)
    assert mode == "match" or (far.constants <= 0).all()


def test_an_alternative_far_below_the_others_is_not_ruled_out():
    """400 choosers take the last one 6e-9 times with no prices: only a price brings it in, or a lower one of the others."""
    U = np.tile([25.0, 5.0, 0.0], (400, 1))
    share = balance(U, np.ones(400), np.array([1.0, 1.0, 2.0]), "match", tol=1e-6)
    assert share.converged
    np.testing.assert_allclose(share.demand, [100, 100, 200], rtol=1e-5)
    room = balance(U, np.ones(400), np.array([150.0, 150.0, 200.0]), "ceiling", tol=1e-6, max_iter=500)
    assert room.converged
    np.testing.assert_allclose(room.demand, [150, 150, 100], rtol=1e-5)
