"""Tests for the prototype. Each layer is tested on its own, then together."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from per_alternative import per_alternative

from choicegraph import DataError, RandomStreams, SpecError, compile_model, load_spec, parse_spec  # noqa: E402
from toy_data import build_context  # noqa: E402

SPECS = ROOT / "examples" / "specs"


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=600)


@pytest.fixture(scope="module")
def mode():
    return compile_model(load_spec(SPECS / "tour_mode.yaml"))


def mnl_spec(pt_asc_name="asc_pt", alternatives=("car", "pt", "walk")):
    """The mode model without the nest, written inline as a dict."""
    return parse_spec(
        {
            "model": "tour_mode_mnl",
            "unit": "tours",
            "od": {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"},
            "alternatives": list(alternatives),
            **per_alternative(
                {
                    "car": ["p.b_ivt * od.car_time", "p.b_cost * od.car_cost / hh.income_k"],
                    "pt": [f"p.{pt_asc_name}", "p.b_ivt * od.pt_ivt", "p.b_cost * od.pt_fare / hh.income_k"],
                    "walk": ["p.asc_walk", "p.b_walk * od.dist"],
                }
            ),
            "availability": {"car": "hh.cars > 0", "pt": "od.pt_ivt < 999"},
        }
    )


MNL_COEFS = {"b_ivt": -0.03, "b_cost": -15.0, "asc_pt": -0.3, "asc_walk": 0.5, "b_walk": -1.0}


# ---------------------------------------------------------------- spec layer
@pytest.mark.parametrize(
    "bad, message",
    [
        ("__import__('os').system('ls')", "unknown function"),
        ("p.b_ivt * (lambda: 1)", "not allowed"),
        ("p.b_ivt * od.car_time[0]", "only parameters can be indexed"),
    ],
)
def test_grammar_rejects_unsafe_expressions(bad, message):
    with pytest.raises(SpecError, match=message):
        parse_spec({"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": [bad]})


def test_spec_without_utilities_is_rejected():
    with pytest.raises(SpecError, match="needs a utilities: list"):
        parse_spec({"model": "m", "unit": "tours", "alternatives": {"a": {"utility": "b * od.dist"}}})


def test_requires_is_derived_from_expressions():
    req = {str(r) for r in mnl_spec().requires()}
    assert {"od.car_time", "hh.income_k", "hh.cars", "chooser.home_zone"} <= req


def test_terms_split_into_coefficient_and_data():
    alt = mnl_spec().alternatives[0]
    assert [t.coef for t in alt.terms] == ["b_ivt", "b_cost"]
    assert alt.terms[1].expr.source == "od.car_cost / hh.income_k"


# ---------------------------------------------------------------- compile + bind checks
def test_missing_coefficients_fail_at_compile():
    with pytest.raises(SpecError, match="asc_walk"):
        compile_model(mnl_spec(), {k: v for k, v in MNL_COEFS.items() if k != "asc_walk"})


def test_missing_data_listed_before_any_computation(ctx):
    model = compile_model(mnl_spec(), MNL_COEFS)
    broken = ctx.with_table("households", ctx.table("households").drop(["income_k", "cars"]))
    with pytest.raises(DataError) as err:
        model.bind(broken)
    assert "hh.income_k" in str(err.value) and "hh.cars" in str(err.value)


# ---------------------------------------------------------------- engine maths
def test_probabilities_sum_to_one_and_respect_availability(ctx, mode):
    b = mode.bind(ctx)
    P = b.probabilities()
    assert np.allclose(P.sum(1), 1)
    assert (P[~b.avail] == 0).all()


def test_nest_scale_of_one_equals_mnl(ctx, mode):
    coefs = mode.coefficients.with_columns(value=pl.when(pl.col("name") == "mu").then(1.0).otherwise(pl.col("value")))
    nl = mode.with_coefficients(coefs).bind(ctx)
    flat = compile_model(
        parse_spec({**_raw(SPECS / "tour_mode.yaml"), "type": "mnl", "nests": None}),
        coefs.filter(pl.col("name") != "mu"),
    ).bind(ctx)
    assert np.allclose(nl.probabilities(), flat.probabilities())
    assert np.allclose(nl.logsums(), flat.logsums())


def test_parameters_indexed_by_purpose_apply_per_chooser(ctx, mode):
    b = mode.bind(ctx)
    k = mode.coef_names.index("b_ivt[chooser.purpose]")
    purpose = b.choosers["purpose"].to_numpy()
    assert np.allclose(b.beta[purpose == "work", k], -0.035)
    assert np.allclose(b.beta[purpose == "education", k], -0.025)


def test_enumerate_is_sum_of_probabilities(ctx, mode):
    b = mode.bind(ctx)
    assert np.allclose(b.enumerate()["expected"].to_numpy(), b.probabilities().sum(0))


def test_explain_adds_up_to_utility(ctx, mode):
    b = mode.bind(ctx)
    ex = b.explain(b.ids[5])
    U = b.utilities()[5]
    for j, alt in enumerate(b.alt_names):
        rows = ex.filter((pl.col("alternative") == alt) & (pl.col("term") != "= utility"))
        if np.isfinite(U[j]):
            assert np.isclose(rows["contribution"].sum(), U[j])


# ---------------------------------------------------------------- randomness
def test_results_do_not_depend_on_chunk_size(ctx, mode):
    s = RandomStreams(1)
    whole = mode.simulate(ctx, s)
    chunked = mode.simulate(ctx, s, chunk_size=37)
    assert whole.equals(chunked)


def test_same_seed_same_answer_different_seed_different_answer(ctx, mode):
    b = mode.bind(ctx)
    assert b.simulate(RandomStreams(5)).equals(b.simulate(RandomStreams(5)))
    assert not b.simulate(RandomStreams(5)).equals(b.simulate(RandomStreams(6)))


def test_eet_only_moves_people_toward_the_improved_alternative(ctx):
    """With common random numbers + explicit error terms, a walk improvement can only
    pull choosers INTO walk. Monte Carlo on cumulative probabilities also reshuffles
    choosers between the unchanged alternatives (here car -> pt)."""
    base = compile_model(mnl_spec(), MNL_COEFS).bind(ctx)
    better = compile_model(mnl_spec(), {**MNL_COEFS, "asc_walk": 1.5}).bind(ctx)
    s = RandomStreams(11)

    eet_b, eet_p = base.choose(s, "eet"), better.choose(s, "eet")
    moved = eet_b != eet_p
    assert moved.any() and (eet_p[moved] == "walk").all()

    mc_b, mc_p = base.choose(s), better.choose(s)
    mc_moved = mc_b != mc_p
    assert (mc_p[mc_moved] != "walk").any()  # spurious switches between unchanged modes


def test_eet_choices_do_not_depend_on_the_order_of_the_alternatives(ctx):
    """An error term is keyed by the alternative's name, not its place in the spec."""
    s = RandomStreams(11)
    listed = compile_model(mnl_spec(), MNL_COEFS).bind(ctx).choose(s, "eet")
    turned = compile_model(mnl_spec(alternatives=("walk", "car", "pt")), MNL_COEFS).bind(ctx).choose(s, "eet")
    assert len(set(listed)) == 3 and (listed == turned).all()


def test_eet_on_a_nested_model_follows_its_probabilities(ctx, mode):
    """Each chooser has their own probabilities, so compare the chosen counts with their
    sum, each within five standard errors."""
    b = mode.bind(ctx)
    assert b.spec.nests
    P = b.probabilities()
    chosen = b.choose(RandomStreams(3), "eet")
    assert (P[np.arange(b.n), [b.alt_names.index(c) for c in chosen]] > 0).all()  # only what is available
    for j, alt in enumerate(b.alt_names):
        se = np.sqrt((P[:, j] * (1 - P[:, j])).sum())
        assert abs((chosen == alt).sum() - P[:, j].sum()) < 5 * se + 1e-9, alt


def test_eet_on_a_few_rows_of_a_nested_model_picks_as_for_everyone(ctx, mode):
    """A few choosers drawing again keep their own nest scales and errors."""
    b = mode.bind(ctx)
    stream = RandomStreams(5).step(b.spec.name)
    every, margin = b.pick_with_errors(stream)
    rows = np.arange(1, b.n, 3)
    few, few_margin = b.pick_with_errors(stream, rows)
    assert (few == every[rows]).all() and np.allclose(few_margin, margin[rows])


def test_eet_reads_nests_inside_nests_parents_first(ctx):
    """rail is listed before transit, the nest that holds it."""
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["walk", "lrt", "car", "bus", "hvy"],
            "utilities": ["p.asc"],
            "nests": {"rail": ["lrt", "hvy"], "transit": ["bus", "rail"], "auto": ["car"]},
        }
    )
    coefs = pl.DataFrame(
        {
            "name": ["asc", "mu", "mu", "mu"],
            "index": ["*", "rail", "transit", "auto"],
            "value": [0.0, 0.3, 0.6, 0.8],
        }
    )
    b = compile_model(spec, coefs).bind(ctx)
    nk = b._nest_keys()
    names = {float(m): n for m, n in zip([0.3, 0.6, 0.8], ["rail", "transit", "auto"])}
    order = [names[m] for m in nk.mu[0].tolist()]
    assert order.index("transit") < order.index("rail")
    assert [(-1 if p < 0 else order[p]) for p in nk.parent] == [{"rail": "transit"}.get(n, -1) for n in order]
    held = dict(zip(b.alt_names, [(-1 if k < 0 else order[k]) for k in nk.leaf]))
    assert held == {"walk": -1, "lrt": "rail", "car": "auto", "bus": "transit", "hvy": "rail"}
    P = b.probabilities()
    chosen = b.choose(RandomStreams(8), "eet")
    for j, alt in enumerate(b.alt_names):
        se = np.sqrt((P[:, j] * (1 - P[:, j])).sum())
        assert abs((chosen == alt).sum() - P[:, j].sum()) < 5 * se, alt


def test_explain_shows_the_error_terms_behind_an_eet_choice(ctx, mode):
    """The alternative with the highest utility plus error is the one chosen."""
    for bound in (mode.bind(ctx), compile_model(mnl_spec(), MNL_COEFS).bind(ctx)):
        stream = RandomStreams(4).step(bound.spec.name)
        chosen = bound.choose(stream, "eet")
        for i in (0, 17, 300):
            table = bound.explain(bound.ids[i], errors=stream)
            total = table.filter(pl.col("term") == "= utility + error").sort("contribution")
            assert total["alternative"][-1] == chosen[i]
            parts = table.filter(pl.col("term").is_in(["= utility", "error term"]) & pl.col("contribution").is_finite())
            sums = parts.group_by("alternative").agg(pl.col("contribution").sum()).sort("contribution")
            assert sums.height == total.height  # an unavailable alternative has no error term
            assert np.allclose(sums["contribution"], total["contribution"])
        plain = bound.explain(bound.ids[0])
        assert "error term" not in plain["term"].to_list()


def test_choosers_with_no_alternative_are_reported(ctx):
    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a"],
            "utilities": ["p.k * 1"],
            "availability": {"a": "hh.cars > 99"},
        }
    )
    with pytest.raises(DataError, match="no available alternative"):
        compile_model(spec, {"k": 1.0}).bind(ctx)


# ---------------------------------------------------------------- composition
def test_destination_logsum_matches_mode_model(ctx, mode):
    dest = compile_model(load_spec(SPECS / "work_destination.yaml"), submodels={"tour_mode": mode})
    b = dest.bind(ctx)
    ls = b._resolve(next(r for r in dest.spec.requires() if r.ns == "logsum"), template=True)
    j = 4
    one = b.choosers.head(1).with_columns(dest_zone=pl.lit(int(b.alt_ids[j])))
    direct = mode.bind(ctx, one, apply_filter=False).logsums()[0]
    assert np.isclose(ls[0, j], direct)
    assert set(b.choosers["purpose"].to_list()) == {"work"}


def test_design_matrix_round_trip(ctx):
    model = compile_model(mnl_spec(), MNL_COEFS)
    b = model.bind(ctx)
    X = b.design_matrix(b.simulate(RandomStreams(3)))
    U = X.select(model.coef_names).to_numpy() @ np.array([MNL_COEFS[c] for c in model.coef_names])
    U = np.where(X["available"].to_numpy(), U + X["fixed"].to_numpy(), -np.inf).reshape(b.n, b.J)
    assert np.allclose(U, b.utilities())
    assert (X.group_by("chooser_id").agg(pl.col("chosen").sum())["chosen"] == 1).all()


def _raw(path):
    import yaml

    raw = yaml.safe_load(Path(path).read_text())
    raw.pop("coefficients", None)
    return raw


def test_conditions_added_together_count_each_one():
    """p.c * (x > 0) + p.c * (y > 0) is merged into one term; both conditions true must give 2c."""
    from choicegraph.data import DataContext

    spec = parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "alternatives": ["a", "b"],
            "utilities": [
                "is_a * (p.c * (chooser.x > 0))",
                "is_a * (p.c * (chooser.y > 0))",
                "is_a * (-p.c * (chooser.x > 5))",
            ],
            "attributes": {"a": {"is_a": 1}},
        }
    )
    df = pl.DataFrame({"tour_id": [1, 2, 3], "x": [1, 1, 9], "y": [1, 0, 1]})
    ctx = DataContext(tables={"tours": df}, ids={"tours": "tour_id"})
    U = compile_model(spec, {"c": 1.0}).bind(ctx, df).utilities()
    assert U[:, 0].tolist() == [2.0, 1.0, 1.0]
