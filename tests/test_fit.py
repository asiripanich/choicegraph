"""The fit of core.estimation.fit: its likelihood and derivatives against others worked out here, and choices made at known values."""

from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from choicegraph.core.estimation import fit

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
ALL = 9


def bundle(n: int, nests: list = NESTS, seed: int = 0, weight=None, parts: int = 3, household: int = 3, **others):
    """A bundle in memory, its choices drawn at VALUES (others: in place of those): what fit.Data reads of
    core.estimation.bundle.Bundle."""
    values = VALUES | others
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
    V = np.where(can, fixed + np.einsum("njk,nk->nj", x, effective(np.array(list(values.values())), group)), -np.inf)
    P = np.exp(log_probabilities(V, nests, values["mu_motor"], values["mu_pt"]))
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
        coefficients=pl.DataFrame({"name": ROWS, "value": list(values.values())}),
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


@pytest.mark.parametrize("nests, n", [(NESTS, FREE), (NESTS, ALL), ([], FREE)], ids=["nested", "scales", "plain"])
@pytest.mark.parametrize("chunk", [fit.CHUNK, 500])
def test_the_likelihood_and_its_derivatives(monkeypatch, nests, n, chunk):
    monkeypatch.setattr(fit, "CHUNK", chunk)
    b = bundle(200, nests, weight=np.random.default_rng(1).uniform(0.5, 3, 200))
    data = fit.Data(b, takes(n), n)
    x = np.array([0.1, 0.2, -0.3, 0.1, 0.5, -0.5, 12.0, 0.7, 0.4][:n])
    at = data.evaluate(x, second=True)
    assert at.value == pytest.approx(likelihood(b, x, nests), rel=1e-12)
    np.testing.assert_allclose(at.gradient, differences(lambda v: likelihood(b, v, nests), x), rtol=1e-6, atol=1e-6)
    second = differences(lambda v: data.evaluate(v).gradient, x)
    np.testing.assert_allclose(at.curvature, -second, rtol=1e-6, atol=1e-5)
    # a household's score is the sum of its choosers'
    middle, households = at.grouped()
    assert households == 67
    np.testing.assert_allclose(np.linalg.eigvalsh(middle) > 0, True)


def test_a_nest_of_every_alternative_may_list_them_in_any_order():
    b, x = bundle(300, []), np.array([0.1, 0.2, -0.3, 0.1, 0.5, -0.5, 12.0, 0.6])

    def at(members: list):
        b.about["nests"] = [{"name": "every", "scale": "mu_motor", "members": members}]
        return fit.Data(b, takes(8), 8).evaluate(x, second=True)

    want, got = at(ALTS), at(["walk", "bus", "car", "train"])
    assert got.value == pytest.approx(want.value, rel=1e-12)
    for name in ("gradient", "information", "curvature"):
        np.testing.assert_allclose(getattr(got, name), getattr(want, name), rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(got.shares[0], want.shares[0], rtol=1e-9)


@pytest.mark.parametrize("n", [FREE, ALL])
def test_the_expected_information_is_the_mean_of_the_squared_scores(n):
    """Over the choices each chooser might have made, by their probabilities."""
    b = bundle(6)
    v = np.array([0.1, 0.2, -0.3, 0.1, 0.5, -0.5, 12.0, 0.8, 0.5])
    x = v[:n]
    X, fixed, can, chosen, group = b.dense
    P = np.exp(
        log_probabilities(
            np.where(can, fixed + np.einsum("njk,nk->nj", X, effective(v, group)), -np.inf), NESTS, 0.8, 0.5
        )
    )
    data = fit.Data(b, takes(n), n)
    order = np.argsort(group, kind="stable")  # how Data keeps the choosers
    total = np.zeros((n, n))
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


@pytest.mark.parametrize("nests, free", [([], range(5)), (NESTS, [0, 1, 2, 3, 4, 5, 7, 8])], ids=["plain", "scales"])
def test_the_likelihood_is_not_worked_out_twice_at_the_same_values(monkeypatch, nests, free):
    """The errors come from the last step's own look. A nested logit takes one more, for the second derivatives where it
    first needs them."""
    b, looks = bundle(1500, nests, household=1), []
    at = fit.Data.evaluate
    monkeypatch.setattr(fit.Data, "evaluate", lambda self, x, *how: looks.append(x.tobytes()) or at(self, x, *how))
    x, those = np.array(list(VALUES.values())) / 2, np.isin(np.arange(ALL), free)
    data = [fit.Data(b, np.where(those, np.arange(ALL), -1), ALL)]
    found = fit.fit(data, x, np.full(ALL, -np.inf), WIDE, those, at=fit.evaluate(data, x))
    assert found.converged and found.steps > 1 and len(looks) == len(set(looks)) + (1 if nests else 0)
    monkeypatch.undo()
    one = fit.evaluate(data, found.x, second=True)
    assert found.value == one.value and (found.shares[0] == one.shares[0]).all()
    assert nests or (one.curvature == one.information).all()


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
    np.testing.assert_allclose(together.x, one.x, rtol=1e-4)
    np.testing.assert_allclose(together.se, one.se, rtol=1e-4)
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
    np.testing.assert_allclose(held.x, found.x, atol=1e-4)


@pytest.mark.parametrize("start", [-300.0, -71.9, -20.0, 60.0])
def test_a_constant_that_starts_far_away_comes_back(start):
    """No one, or everyone, is expected to walk there, so the expected information is next to nothing."""
    b = bundle(1500, household=1)
    constants = np.arange(FREE) < 5
    near = solve(b, constants, np.where(constants, 0.0, TRUTH))
    far = solve(b, constants, np.where(constants, [0.0] * 4 + [start] + [0.0] * 2, TRUTH))
    assert far.converged and far.value == pytest.approx(near.value, abs=1e-6)


LIMIT = np.where(np.arange(FREE) == 5, 0.0, np.inf)  # of a cost that keeps its sign


@pytest.mark.parametrize("cost", [-0.02, 0.1])
@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
def test_a_cost_crosses_0_though_a_value_of_time_multiplies_it(nests, cost):
    b = bundle(800, nests, household=1)
    top, found = solve(b, x=TRUTH), solve(b, x=np.array([0, 0, 0, 0, 0, cost, 5.0]))
    assert found.converged and found.value == pytest.approx(top.value, abs=1e-6)
    np.testing.assert_allclose(found.x[5:], top.x[5:], rtol=1e-3)


def test_the_products_that_a_step_takes_as_one():
    b = bundle(300, [])
    data = fit.Data(b, takes(), FREE)
    assert fit._products([data]) == ({6: 5}, {5})  # the value of time by the cost, which also stands alone
    # in the cost and the product a plain logit has no more second derivatives than are expected of it
    at = data.evaluate(START, True, np.arange(FREE) == 6)
    np.testing.assert_allclose(at.curvature, at.information, rtol=1e-9, atol=1e-7)
    # two costs with one value of time, one of them read only times it; and a value of time inside something else
    b.about = {**b.about, "coefficients": {**COEFFICIENTS, "asc_walk": "p.asc_walk * p.vot"}}
    assert fit._products([fit.Data(b, takes(), FREE)]) == ({4: 6}, {4, 5, 6})
    b.about = {**b.about, "coefficients": {**COEFFICIENTS, "asc_walk": "exp(p.vot)"}}
    assert fit._products([fit.Data(b, takes(), FREE)]) == ({}, set())


def test_a_cost_that_keeps_its_sign_does_not_stop_at_0():
    """There the value of time has no slope, so 0 looks like the top."""
    b = bundle(800, [], household=1)
    found = solve(b, x=np.array([0, 0, 0, 0, 0, -0.02, 5.0]), hi=LIMIT)
    assert found.converged and not found.beyond and found.value == pytest.approx(solve(b, x=TRUTH).value, abs=1e-6)


def test_a_cost_that_starts_far_from_its_best_gets_there_within_its_limits():
    """It is cut to a tenth several times while the likelihood still climbs, which says nothing against its sign."""
    b = bundle(800, [], household=1)
    low = np.where(np.arange(FREE) == 6, 0.0, -np.inf)
    found = solve(b, x=np.array([0, 0, 0, 0, 0, -0.001, 10.0]), lo=low, hi=LIMIT)
    assert found.converged and not found.beyond and found.value == pytest.approx(solve(b, x=TRUTH).value, abs=1e-6)


def test_a_cost_leaves_0_when_a_value_of_time_of_the_other_sign_is_better():
    """At 0 the value of time has no slope, whichever sign it has; here a step takes the cost there on its way."""
    rng = np.random.default_rng(2188)
    n, cost, vot = (
        float(rng.choice(those)) for those in ([150, 400, 1500], [-0.7, -0.2, -0.05, -0.01], [2, 9, 30, 100])
    )
    b = bundle(int(n), [], seed=2188, household=2, b_cost=cost, vot=vot)
    start = np.array([*rng.normal(0, 1, 5), -(10 ** rng.uniform(-3, 1)), 10 ** rng.uniform(-1, 2.5)])
    found = solve(b, x=start, hi=LIMIT)
    assert found.converged and found.x[5] < 0 and found.value == pytest.approx(solve(b, x=TRUTH).value, abs=1e-6)


def test_choices_that_are_all_but_certain_stop_with_a_result():
    """The second derivatives are too small for their products."""
    assert fit._bends_down(np.diag([1e-170, 1e-160]), np.ones(2, bool))


@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
def test_choices_that_want_a_cost_above_its_limit_of_0(nests):
    b = bundle(1500, nests, seed=1, household=1, b_cost=0.05, vot=-100.0)
    found = solve(b, x=np.array([0, 0, 0, 0, 0, -0.05, 9.0]), hi=LIMIT)
    assert not found.converged and found.beyond == [5] and found.steps < 20
    # with a value of time that can only be 5 the likelihood is best at the limit itself
    b = bundle(1500, nests, household=1, b_cost=0.3, vot=8.0)
    low, high = (np.where(np.arange(FREE) == 6, v, w) for v, w in ((5.0, -np.inf), (10.0, LIMIT)))
    found = solve(b, x=np.array([0, 0, 0, 0, 0, -0.05, 7.0]), lo=low, hi=high)
    assert found.converged and found.x[5] == 0 and found.at_limit[5] and not found.beyond


def test_a_start_where_everyone_is_sure_of_their_choice():
    """The information is next to nothing there, so a step that is damped as much as ever is still a long one."""
    b = bundle(8000, [], seed=1, household=1)
    free = np.arange(FREE) != 6
    found = solve(b, free, np.array([0, 0, 0, 0, 10.0, -5.0, 9.0]))
    assert found.converged and found.value == pytest.approx(solve(b, free, TRUTH).value, abs=1e-5)


@pytest.mark.parametrize("size", [100.0, 1e4, 1e8])
def test_a_few_long_journeys_do_not_make_a_coefficient_unknown(size):
    """Three buses at a price nobody would pay: what most choosers say of the cost is a clean peak."""
    b = bundle(3000, [], seed=2, household=1)
    rows = pl.concat(list(b.parts()))
    dear = rows.filter((pl.col("alternative") == "bus") & ~pl.col("chosen"))["id"][:3].implode()
    here = (pl.col("alternative") == "bus") & pl.col("id").is_in(dear)
    b.parts = lambda: [rows.with_columns(b_cost=pl.when(here).then(size).otherwise("b_cost"))]
    found = solve(b, np.arange(FREE) != 6, TRUTH)
    assert found.converged and found.loose == [] and found.x[5] / found.se[5] < -10


@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
def test_the_shares_of_the_alternatives(nests):
    weight = np.random.default_rng(1).uniform(0.5, 3, 900)
    b = bundle(900, nests, weight=weight, household=1)
    data = fit.Data(b, takes(), FREE)
    X, fixed, can, chosen, group = b.dense
    V = np.where(can, fixed + np.einsum("njk,nk->nj", X, effective(np.array([*VALUES.values()]), group)), -np.inf)
    by_name = np.argsort(data.alternatives) if data.alternatives != ALTS else np.arange(4)
    want = weight @ np.exp(log_probabilities(V, nests, 0.8, 0.5))
    np.testing.assert_allclose(data.evaluate(TRUTH).shares[0], want[by_name], rtol=1e-9)
    np.testing.assert_allclose(data.observed, np.bincount(chosen, weight, 4)[by_name])
    if not nests:  # with every constant fitted, a plain logit gives the shares there are
        fitted = solve(b, x=TRUTH).shares[0]
        np.testing.assert_allclose(fitted, data.observed, rtol=1e-5)
    both = fit.evaluate([data, data], TRUTH).shares
    assert len(both) == 2 and both[0].sum() == pytest.approx(weight.sum())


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


@pytest.mark.parametrize("weight", [1.0, 1e-9])
@pytest.mark.parametrize("nests", [NESTS, []], ids=["nested", "plain"])
def test_coefficients_that_grow_for_ever_together_are_named(nests, weight):
    """Everyone takes the cheapest and walks above a price: the constant and the cost settle that between them, and either
    has its peak while the other stays. A few who choose otherwise give the two a peak as well."""
    b = bundle(400, nests, weight=np.full(400, weight))
    X, _, can, _, _ = b.dense
    cost, parts = np.where(can[:, :3], X[:, :3, 3], np.inf), list(b.parts())

    def found(others: int) -> fit.Fitted:
        way = np.where((cost.min(axis=1) > 3.5) != (np.arange(400) < others), 3, cost.argmin(axis=1))
        chose = pl.DataFrame({"id": np.arange(400), "way": np.array(ALTS)[way]})
        b.parts = lambda: (
            p.join(chose, on="id").with_columns(chosen=pl.col("way") == pl.col("alternative")).drop("way")
            for p in parts
        )
        return solve(b, x=START)

    (grows, those), *more = found(0).flat.items()
    assert {grows, those[0]} == {4, 5} and not more
    told = found(10)
    assert told.converged and not told.flat and not told.loose and np.abs(told.x).max() < 20


@pytest.mark.parametrize("weight", [1.0, 1000.0])
def test_columns_that_are_nearly_one_are_both_fitted(weight):
    """They differ by one part in 10,000: their coefficients are large, with large errors, but do not grow for ever."""
    b = bundle(400, seed=1, weight=np.full(400, weight))
    rng = np.random.default_rng(1)
    parts = [p.with_columns(asc_walk=p["b_cost"] * (1 + 1e-4 * rng.normal(size=p.height))) for p in b.parts()]
    b.parts = lambda: iter(parts)
    found = solve(b, x=START)
    assert found.converged and not found.flat and set(found.weak) == {4, 5}


# ---------------------------------------------------------------- the nests' scales
FROM = np.array([0, 0, 0, 0, 0, -0.1, 5.0, 1.0, 1.0])
WIDE = np.full(ALL, np.inf)
EACH = np.arange(ALL)


def with_scales(b, takes=EACH, x=FROM, lo=-WIDE, hi=WIDE):
    n = len(x)
    return fit.fit([fit.Data(b, takes, n)], x, lo[:n], hi[:n], np.ones(n, bool))


def test_known_scales_are_found():
    found = with_scales(bundle(6000, household=1, mu_motor=0.7, mu_pt=0.35))
    assert found.converged and not found.at_limit.any()
    truth = np.array(list((VALUES | {"mu_motor": 0.7, "mu_pt": 0.35}).values()))
    assert np.abs((found.x - truth) / found.se).max() < 3 and (found.se[7:] < 0.15).all()
    np.testing.assert_allclose(np.sqrt(np.diag(found.cov)), found.se)


def test_a_scale_stops_at_that_of_the_nest_around_it():
    """People who see no more likeness between bus and train than between either and the car: the inner scale would pass
    the outer one, so the two are one number, with its error."""
    b = bundle(3000, seed=4, household=1, mu_motor=0.6, mu_pt=0.6)
    found = with_scales(b)
    assert found.converged and found.x[7] == found.x[8] and found.at_limit.tolist() == [False] * 8 + [True]
    one = with_scales(b, np.minimum(np.arange(ALL), 7), FROM[:8])
    np.testing.assert_allclose(found.x[:8], one.x, rtol=1e-5)
    np.testing.assert_allclose(found.se, [*one.se, one.se[7]], rtol=1e-5)
    assert abs(found.x[7] - 0.6) < 3 * found.se[7]
    apart = fit.evaluate([fit.Data(b, np.arange(ALL), ALL)], found.x).gradient
    assert apart[8] > 0 > apart[7] and apart[7] + apart[8] == pytest.approx(0, abs=0.01)  # each wants to pass the other


def test_a_scale_that_few_choices_tell():
    """Six choices of the train: steps by the expected information alone still go to and fro after 100."""
    b = bundle(1500, seed=3, household=1, mu_motor=0.8, asc_train_a=-2.0, asc_train_b=-2.0)
    found = with_scales(b)
    assert (b.dense[3] == 2).sum() == 6 and found.converged and found.steps < 30


def test_a_scale_that_keeps_its_value_limits_the_others():
    b = bundle(3000, household=1, mu_motor=0.5, mu_pt=0.5)
    held = b.coefficients
    b.coefficients = held.with_columns(value=pl.when(pl.col("name") == "mu_pt").then(0.9).otherwise("value"))
    outer = with_scales(b, np.where(np.arange(ALL) == 8, -1, np.arange(ALL)), FROM[:8])
    assert outer.converged and outer.x[7] == 0.9 and np.isnan(outer.se[7]) and outer.at_limit[7]
    b.coefficients = held.with_columns(value=pl.when(pl.col("name") == "mu_motor").then(0.3).otherwise("value"))
    start = np.array([*FROM[:7], 0.2])
    inner = with_scales(b, np.array([*range(7), -1, 7]), start)
    assert inner.converged and inner.x[7] == 0.3 and inner.at_limit[7]
    with pytest.raises(fit.ScaleOrder):
        with_scales(b, np.array([*range(7), -1, 7]), np.array([*FROM[:7], 0.4]))


def test_a_step_is_the_best_within_its_limits():
    rng = np.random.default_rng(0)
    pairs = [(1, 0), (2, 1), (4, 3)]
    for _ in range(40):
        half = rng.normal(size=(6, 6))
        H, g = half @ half.T + 0.1 * np.eye(6), rng.normal(size=6) * 5
        lo, hi = np.full(6, 0.0), np.array([1, 1, 1, np.inf, np.inf, 0.4])
        x = np.array([0.9, rng.choice([0.9, 0.5]), 0.5, 0.3, 0.3, rng.choice([0.0, 0.4])])
        to = x + fit._step(H, g, x, lo, hi, 0.0, pairs)
        assert (to >= lo).all() and (to <= hi).all() and all(to[a] <= to[b] for a, b in pairs)
        slope = g - H @ (to - x)  # no way within the limits goes up from there
        ways = np.where(rng.random((4000, 6)) < 0.5, 0, rng.normal(size=(4000, 6)))
        ways[:, [1, 2]] = np.where(rng.random((4000, 1)) < 0.3, ways[:, [0]], ways[:, [1, 2]])
        ways[:, 4] = np.where(rng.random(4000) < 0.3, ways[:, 3], ways[:, 4])
        there = to + 1e-6 * ways
        ok = (there >= lo).all(1) & (there <= hi).all(1) & np.all([there[:, a] <= there[:, b] for a, b in pairs], 0)
        assert ok.sum() > 20 and (ways[ok] @ slope).max() < 1e-8


def test_a_scale_nobody_tells():
    """The sign of a chooser's score says which way a scale would go; without the nest's own choosers it is one way."""
    b = bundle(400)
    chosen = b.dense[3]
    s = fit.Data(b, np.arange(ALL), ALL).support(np.array(list(VALUES.values())))
    assert (
        0 < s.up[8] <= np.isin(chosen, [1, 2]).sum() and s.down[8] >= (chosen == 3).sum() - (b.dense[2][:, 2] < 1).sum()
    )
    assert s.reached[8] == b.dense[2][:, 2].sum()  # both of the nest are there: with one of them it says nothing
