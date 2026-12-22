"""The fit of core.fit: its likelihood and derivatives against others worked out here, and choices made at known values."""

from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from choicegraph.core import fit

ALTS = ["car", "bus", "train", "walk"]
COEFFICIENTS = {  # as a bundle writes them; the last two are the nests' scales
    "asc_bus": "p.asc[group, 'bus']",
    "asc_train": "p.asc[group, 'train']",
    "asc_walk": "p.asc_walk",
    "b_cost": "p.b_cost",
    "b_cost*vot": "p.b_cost * p.vot / 60",
    "mu_motor": "p.mu_motor",
    "mu_pt": "p.mu_pt",
}
VALUES = {"asc_bus_a": 0.4, "asc_bus_b": -0.6, "asc_train_a": 0.2, "asc_train_b": 0.5, "asc_walk": 0.8}
VALUES |= {"b_cost": -0.7, "vot": 9.0, "mu_motor": 0.8, "mu_pt": 0.5}
ROWS = list(VALUES)
NESTS = [
    {"name": "motor", "scale": "mu_motor", "members": ["car", "pt"]},
    {"name": "pt", "scale": "mu_pt", "members": ["bus", "train"]},
]
FREE = 7  # the rows before the scales


def bundle(n: int, nests: list = NESTS, seed: int = 0, weight=None, parts: int = 3, household: int = 3):
    """A bundle in memory, its choices drawn at VALUES: what fit.Data reads of core.bundle.Bundle."""
    rng = np.random.default_rng(seed)
    group = rng.integers(0, 2, n)
    parameters = {
        "id": np.arange(n),
        "p.asc[group, 'bus']": group,
        "p.asc[group, 'train']": 2 + group,
        **{f"p.{name}": np.full(n, ROWS.index(name)) for name in ROWS[4:]},
    }
    x = np.zeros((n, 4, len(COEFFICIENTS)))
    x[:, 1, 0] = x[:, 2, 1] = x[:, 3, 2] = 1
    x[:, :3, 3] = rng.uniform(1, 6, (n, 3))
    x[:, :, 4] = rng.uniform(5, 40, (n, 4)) * [1, 1.5, 1.2, 0]
    fixed = np.where(np.arange(4) == 3, -0.05 * rng.uniform(5, 60, (n, 4)), 0.1)
    can = np.ones((n, 4), bool)
    can[:, 0] = rng.random(n) < 0.7
    can[:, 2] = rng.random(n) < 0.6
    V = np.where(can, fixed + np.einsum("njk,nk->nj", x, effective(np.array(list(VALUES.values())), group)), -np.inf)
    P = np.exp(log_probabilities(V, nests, VALUES["mu_motor"], VALUES["mu_pt"]))
    chosen = (P.cumsum(1) > rng.random(n)[:, None] * P.sum(1, keepdims=True)).argmax(1)
    r, c = np.nonzero(can)
    long = pl.DataFrame(
        {
            "id": r,
            "alternative": np.array(ALTS)[c],
            "fixed": fixed[r, c],
            "chosen": chosen[r] == c,
            **{name: x[r, c, k] for k, name in enumerate(COEFFICIENTS) if not name.startswith("mu")},
        }
    ).select("id", "alternative", "chosen", "fixed", pl.exclude("id", "alternative", "chosen", "fixed"))
    cuts = np.linspace(0, n, parts + 1).astype(int)
    return SimpleNamespace(
        key="id",
        about={"coefficients": COEFFICIENTS, "alternatives": ALTS, "nests": nests},
        coefficients=pl.DataFrame({"name": ROWS, "value": list(VALUES.values())}),
        parameters=pl.DataFrame(parameters),
        choosers=pl.DataFrame(
            {
                "id": np.arange(n),
                "weight": np.ones(n) if weight is None else weight,
                "household": np.arange(n) // household,
            }
        ),
        parts=lambda: (long.filter(pl.col("id").is_between(a, b - 1)) for a, b in zip(cuts, cuts[1:])),
        dense=(x, fixed, can, chosen, group),
    )


def effective(v: np.ndarray, group: np.ndarray) -> np.ndarray:
    one = np.ones(len(group))
    b_cost, vot = v[5], v[6]
    return np.stack(
        [v[group], v[2 + group], v[4] * one, b_cost * one, b_cost * vot / 60 * one, v[7] * one, v[8] * one], axis=1
    )


def log_probabilities(V: np.ndarray, nests: list, motor: float, pt: float) -> np.ndarray:
    """The nests above (or none), written out."""

    def lse(*columns: np.ndarray) -> np.ndarray:
        return np.logaddexp.reduce(np.stack(columns), axis=0)

    with np.errstate(invalid="ignore"):
        if not nests:
            return V - lse(*V.T)[:, None]
        iv_pt = pt * lse(V[:, 1] / pt, V[:, 2] / pt)
        iv_motor = motor * lse(V[:, 0] / motor, iv_pt / motor)
        root = lse(iv_motor, V[:, 3])
        up = iv_motor - root
        down = up + (iv_pt - iv_motor) / motor
        inside = [up + (V[:, 0] - iv_motor) / motor, *[down + (V[:, j] - iv_pt) / pt for j in (1, 2)], V[:, 3] - root]
        return np.where(np.isfinite(V), np.nan_to_num(np.stack(inside, axis=1), nan=-np.inf), -np.inf)


def likelihood(b, x: np.ndarray, nests: list) -> float:
    X, fixed, can, chosen, group = b.dense
    v = np.array([*x, *list(VALUES.values())[len(x) :]])
    V = np.where(can, fixed + np.einsum("njk,nk->nj", X, effective(v, group)), -np.inf)
    logp = log_probabilities(V, nests, v[7], v[8])[np.arange(len(chosen)), chosen]
    return float(b.choosers["weight"].to_numpy() @ logp)


def takes(free: int = FREE) -> np.ndarray:
    return np.where(np.arange(len(ROWS)) < free, np.arange(len(ROWS)), -1)


def differences(f, x: np.ndarray, h: float = 1e-5) -> np.ndarray:
    return np.stack([(f(x + h * e) - f(x - h * e)) / (2 * h) for e in np.eye(len(x))])


@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
@pytest.mark.parametrize("chunk", [fit.CHUNK, 500])
def test_the_likelihood_and_its_derivatives(monkeypatch, nests, chunk):
    monkeypatch.setattr(fit, "CHUNK", chunk)
    b = bundle(200, nests, weight=np.random.default_rng(1).uniform(0.5, 3, 200))
    data = fit.Data(b, takes(), FREE)
    x = np.array([0.1, 0.2, -0.3, 0.1, 0.5, -0.5, 12.0])
    at = data.evaluate(x, second=True)
    assert at.value == pytest.approx(likelihood(b, x, nests), rel=1e-12)
    np.testing.assert_allclose(at.gradient, differences(lambda v: likelihood(b, v, nests), x), rtol=1e-6, atol=1e-6)
    second = differences(lambda v: data.evaluate(v).gradient, x)
    np.testing.assert_allclose(at.curvature, -second, rtol=1e-6, atol=1e-5)
    # a household's score is the sum of its choosers'
    middle, households = at.grouped()
    assert households == 67
    np.testing.assert_allclose(np.linalg.eigvalsh(middle) > 0, True)


def test_the_expected_information_is_the_mean_of_the_squared_scores():
    """Over the choices each chooser might have made, by their probabilities."""
    b = bundle(6)
    x = np.array([0.1, 0.2, -0.3, 0.1, 0.5, -0.5, 12.0])
    X, fixed, can, chosen, group = b.dense
    v = np.array([*x, 0.8, 0.5])
    P = np.exp(
        log_probabilities(
            np.where(can, fixed + np.einsum("njk,nk->nj", X, effective(v, group)), -np.inf), NESTS, 0.8, 0.5
        )
    )
    data = fit.Data(b, takes(), FREE)
    order = np.argsort(group, kind="stable")  # how Data keeps the choosers
    total = np.zeros((FREE, FREE))
    for j in range(4):
        for i in np.flatnonzero(can[order, j]):
            data.chosen[i] = j
            keep = data.weight.copy()
            data.weight[:] = np.arange(6) == i
            g = data.evaluate(x).gradient
            data.weight[:] = keep
            total += P[order[i], j] * np.outer(g, g)
    np.testing.assert_allclose(data.evaluate(x).information, total, rtol=1e-8, atol=1e-10)


def solve(b, free=None, x=None, lo=-np.inf, hi=np.inf, **kw):
    data = [fit.Data(b, takes(), FREE)]
    x = np.zeros(FREE) if x is None else x
    free = np.ones(FREE, bool) if free is None else free
    return fit.fit(
        data, x, np.full(FREE, lo) if np.isscalar(lo) else lo, np.full(FREE, hi) if np.isscalar(hi) else hi, free, **kw
    )


START = np.array([0, 0, 0, 0, 0, -0.1, 5.0])
TRUTH = np.array(list(VALUES.values())[:FREE])


@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
def test_known_coefficients_are_found(nests):
    found = solve(bundle(6000, nests, household=1), x=START)
    assert found.converged and not found.flat and not found.weak and not found.loose
    z = (found.x - TRUTH) / found.se
    assert np.abs(z).max() < 3 and (found.se < [0.2] * 6 + [2.0]).all()
    assert found.value > found.start


def test_a_weight_counts_a_chooser_that_often_and_its_scale_changes_nothing():
    n = 900
    b = bundle(n)
    w = np.random.default_rng(5).integers(1, 4, n).astype(float)
    b.choosers = b.choosers.with_columns(weight=pl.Series(w))
    once = solve(b, x=START)
    b.choosers = b.choosers.with_columns(pl.col("weight") * 37.5)
    more = solve(b, x=START)
    np.testing.assert_allclose(more.x, once.x, rtol=1e-6)
    np.testing.assert_allclose(more.se, once.se, rtol=1e-6)
    assert more.value == pytest.approx(37.5 * once.value)


def test_errors_are_grouped_by_household():
    """Each chooser four times over: one household each says no more than once, apart they seem to say four times."""
    b = bundle(700, household=1)
    one = solve(b, x=START)
    parts = list(b.parts())
    b.choosers = pl.concat([b.choosers.with_columns(pl.col("id") + 700 * k) for k in range(4)])
    b.parameters = pl.concat([b.parameters.with_columns(pl.col("id") + 700 * k) for k in range(4)])
    b.parts = lambda: (p.with_columns(pl.col("id") + 700 * k) for k in range(4) for p in parts)
    together = solve(b, x=START)
    np.testing.assert_allclose(together.x, one.x, rtol=1e-6)
    np.testing.assert_allclose(together.se, one.se, rtol=1e-5)
    assert together.households == 700
    b.choosers = b.choosers.with_columns(household=pl.lit(None, pl.Int64))
    apart = solve(b, x=START)
    assert apart.households == 2800
    np.testing.assert_allclose(apart.se, one.se / 2, rtol=1e-3)


def test_a_limit_stops_a_coefficient_and_the_others_carry_on():
    b = bundle(2000)
    hi = np.array([np.inf] * 4 + [0.3, np.inf, np.inf])
    found = solve(b, x=START, hi=hi)
    assert found.converged and found.x[4] == 0.3 and found.at_limit.tolist() == [False] * 4 + [True, False, False]
    assert np.isnan(found.se[4]) and np.isfinite(np.delete(found.se, 4)).all()
    held = solve(b, x=np.where(np.arange(FREE) == 4, 0.3, START), free=np.arange(FREE) != 4)
    np.testing.assert_allclose(held.x, found.x, atol=1e-5)


def test_what_the_survey_cannot_tell():
    b = bundle(400)
    data = fit.Data(b, takes(), FREE)
    support = data.support(START)
    X, _, can, chosen, group = b.dense
    assert support.up[0] == ((chosen == 1) & (group == 0)).sum()  # who took the bus
    assert support.down[0] == ((chosen != 1) & (group == 0)).sum()
    zero = START.copy()
    zero[5] = 0.0  # no cost coefficient: the value of time moves nothing
    assert data.support(zero).reached[6] == 0
    # every alternative of everyone gets a constant: only their differences count
    H = data.evaluate(START).information
    assert fit.dependent(H, np.ones(FREE, bool)) == {}
    both = np.zeros((FREE + 1, FREE + 1))
    T = np.vstack([np.eye(FREE), [1, 0, 0, 0, 1, 0, 0]])  # a parameter that moves what 0 and 4 move
    both[:] = T @ H @ T.T
    assert fit.dependent(both, np.ones(FREE + 1, bool)).keys() == {FREE}
    assert set(fit.dependent(both, np.ones(FREE + 1, bool))[FREE]) == {0, 4}
    assert fit.dependent(both, np.arange(FREE + 1) != 4) == {}


def test_a_coefficient_that_grows_for_ever_is_named():
    b = bundle(400)
    parts = [p.with_columns(chosen=pl.col("chosen")) for p in b.parts()]
    never = {i for p in parts for i, a, c in p.select("id", "alternative", "chosen").iter_rows() if a == "walk" and c}
    b.parts = lambda: (p.filter(~pl.col("id").is_in(list(never))) for p in parts)
    keep = ~pl.col("id").is_in(list(never))
    b.choosers, b.parameters = b.choosers.filter(keep), b.parameters.filter(keep)
    found = solve(b, x=START)
    assert found.x[4] < -8 and 4 in [*found.loose, *found.flat]
