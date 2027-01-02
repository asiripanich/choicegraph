"""Shadow prices for a choice among entities: balance match and ceiling."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.choices.choice import choosing
from choicegraph.core.choices.entity_choice import _choices, parse_entity_choice, prices
from choicegraph.core.choices.entity_shadow_prices import Solve, balance, nearest
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.errors import DataError
from choicegraph.random_draws import RandomStreams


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
@pytest.mark.parametrize("start", [-30.0, -800.0])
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


@pytest.mark.parametrize("start", [None, np.array([0, 0, 0, 0, 959.0])])
def test_an_alternative_with_fewer_takers_than_its_target_gets_them_and_no_more(start):
    """Whatever its price, also one that an earlier run left, and it is not called settled."""
    U = np.random.default_rng(0).normal(0, 1, (1000, 5))
    U[15:, 4] = -999.0
    res = balance(U, np.ones(1000), np.full(5, 200.0), "match", start=start)
    assert not res.converged and res.iterations < 10 and res.supply.tolist() == [200] * 5
    np.testing.assert_allclose(res.demand, [246.25] * 4 + [15], rtol=0.005)
    said = Solve().not_settled("home", "match", np.arange(11, 16), res.supply, res.demand, res.takers)
    assert "home: no shadow prices can fit the demand to the supply: 1 of its alternatives should have more" in said
    assert "such as 15 with 200.0 where 15.0 can" in said


def test_what_an_alternative_leaves_goes_to_the_others_as_far_as_they_can_take_it():
    """The second has room for its share and not for its part of what the first leaves. A segment of its own is left as it
    is, and one of a ceiling with too little room is over it everywhere by the same share."""
    target, takers = np.array([[50.0, 30, 20], [50, 30, 20]]), np.array([[10.0, 40, 100], [100, 100, 100]])
    need = target.sum(axis=1, keepdims=True)
    aim, near = nearest(target, need, takers, "match")
    assert near.tolist() == [[10, 40, 50], [50, 30, 20]] and aim[0].tolist() == [125, 75, 50]
    assert nearest(target, need * 2, takers, "ceiling")[1].tolist() == (target * 2).tolist()


def test_a_household_never_takes_a_dwelling_that_is_ruled_out_for_it():
    """Three of ten can take the first two dwellings, which should have three each: their prices go up in every round."""
    raw = {
        "model": "home",
        "chooser": "households",
        "alternatives": "dwellings",
        "utility": ["p.b * far * chooser.far"],
    }
    model = parse_entity_choice({**raw, "coefficients": "home.csv", "shadow_pricing": {"supply": "free"}})
    homes = pl.DataFrame({"household_id": np.arange(1, 11), "far": [0] * 3 + [1] * 7, "weight": 1.0})
    dwellings = pl.DataFrame({"dwelling_id": [11, 12, 21], "far": [1, 1, 0], "free": [3, 3, 4]})
    keys = {"households": "household_id", "dwellings": "dwelling_id"}
    data = DataContext({"households": homes, "dwellings": dwellings}, keys, zones="dwellings")
    bound = compile_model(model.spec, {"b": -60.0}).bind(data, homes)
    with pytest.warns(UserWarning, match="home: the expected demand is still more than 0.5% off"):
        found = prices(model, bound, dwellings, Solve())
    assert (found.constants[:2] > 60).all()
    with choosing("eet"):
        took = _choices(model, bound, RandomStreams(1), "micro", found)
    assert took.options[3:].tolist() == [21] * 7


@pytest.mark.parametrize("told, column, wrong", [("demand", "people", None), ("supply", "free", float("nan"))])
def test_a_demand_or_supply_that_is_no_amount_names_its_column_and_rows(told, column, wrong):
    raw = {"model": "home", "chooser": "households", "alternatives": "dwellings", "utility": ["p.b * price"]}
    raw |= {"coefficients": "home.csv", "shadow_pricing": {"supply": "free", "demand": "people"}}
    model = parse_entity_choice(raw)
    homes = pl.DataFrame({"household_id": [1, 2, 3, 4], "people": [1.0, 2.0, 3.0, 4.0]})
    dwellings = pl.DataFrame({"dwelling_id": [11, 12, 21, 22], "price": [1.0, 1.0, 0.0, 2.0], "free": [3.0, 3, 4, 9]})
    amounts = pl.Series(column, [1.0, wrong, 2.0, -1.0], strict=False)
    homes, dwellings = (t.with_columns(amounts) if column in t.columns else t for t in (homes, dwellings))
    keys = {"households": "household_id", "dwellings": "dwelling_id"}
    data = DataContext({"households": homes, "dwellings": dwellings}, keys, zones="dwellings")
    bound = compile_model(model.spec, {"b": -1.0}).bind(data, homes)
    rows = {"demand": "households, e.g. ids 2, 4", "supply": "dwellings, e.g. ids 12, 22"}[told]
    with pytest.raises(
        DataError, match=f"shadow_pricing.{told}: {column} is missing, infinite or below 0 for 2 {rows}"
    ):
        prices(model, bound, dwellings, Solve())


def test_an_alternative_far_below_the_others_is_not_ruled_out():
    """400 choosers take the last one 6e-9 times with no prices: only a price brings it in, or a lower one of the others."""
    U = np.tile([25.0, 5.0, 0.0], (400, 1))
    share = balance(U, np.ones(400), np.array([1.0, 1.0, 2.0]), "match", tol=1e-6)
    assert share.converged
    np.testing.assert_allclose(share.demand, [100, 100, 200], rtol=1e-5)
    room = balance(U, np.ones(400), np.array([150.0, 150.0, 200.0]), "ceiling", tol=1e-6, max_iter=500)
    assert room.converged
    np.testing.assert_allclose(room.demand, [150, 150, 100], rtol=1e-5)
