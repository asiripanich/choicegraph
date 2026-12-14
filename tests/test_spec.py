"""Spec grammar: p. parameters, indexes, templates, attributes, WTP space, Box-Cox."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from per_alternative import per_alternative

from choicegraph import SpecError, compile_model, load_spec, parse_spec  # noqa: E402
from choicegraph.engine import _FUNCS, BRANCH_ID  # noqa: E402
from choicegraph.fused import compile_fused  # noqa: E402
from bench_fused import numpy_path  # noqa: E402
from run_fractional import CARS, TOURS, car, freq  # noqa: E402
from toy_data import build_context, build_fractional_context  # noqa: E402

EX = ROOT / "examples"
OD = {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"}


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=800)


@pytest.fixture(scope="module")
def mode7():
    return compile_model(load_spec(EX / "specs/tour_mode_wtp.yaml"))


def make_spec(utilities, **extra):
    return parse_spec(
        {
            "model": "m",
            "unit": "tours",
            "od": OD,
            "alternatives": list(extra.pop("alternatives", utilities)),
            **per_alternative(utilities, extra.pop("attributes", None)),
            **extra,
        }
    )


# ---------------------------------------------------------------- the user's draft
def test_draft_as_received_names_what_is_missing():
    with pytest.raises(SpecError, match="no nests are given"):
        load_spec(EX / "specs/user_draft_original.yaml")


def test_draft_with_fixes_loads_and_expands():
    m = load_spec(EX / "specs/user_draft.yaml")
    assert m.alternative_names == ("drive_alone", "shared_ride", "train", "bus", "ferry", "walk", "bike")
    assert any("'vot' is never used" in n for n in m.notes)
    keys = set(m.effective)
    assert {"b_cost*wtp_auto_time", "b_cost*wtp_ivt[alt] @ ferry", "asc[person.income_group,alt] @ train"} <= keys
    assert {"od.ferry_transfers", "household.autos", "person.income_group"} <= {str(r) for r in m.requires()}
    assert "person.value_of_time" not in {str(r) for r in m.requires()}  # unused local adds no need
    assert [(n.name, n.scale) for n in m.nests] == [("auto", "mu[auto]"), ("pt", "mu[pt]")]


# ---------------------------------------------------------------- grammar
@pytest.mark.parametrize(
    "utility, message",
    [
        ("b_cost * od.car_time", "unknown name 'b_cost'; parameters need the p. prefix"),
        ("p.b * od.car_time[0]", "only parameters can be indexed"),
        ("p.b * p.x[p.y]", "a parameter index must be"),
        ("p.b * open(od.dist)", "unknown function"),
        ("p.b * od.dist.km", "not a data reference or parameter"),
    ],
)
def test_grammar_errors(utility, message):
    with pytest.raises(SpecError, match=message):
        make_spec({"a": [utility], "b": ["p.k"]})


@pytest.mark.parametrize(
    "extra, message",
    [
        ({"attributes": {"x": "p.b * od.dist"}}, "attributes are data only"),
        ({"availability": {"a": "od.dist < p.limit"}}, "availability conditions are data only"),
        ({"type": "nested_logit"}, "no nests are given"),
        ({"nests": ["a", "b"]}, "give a mapping of each nest"),
        ({"nests": {"n": "p.mu_n"}}, "give the nest's members"),
        ({"nests": {"n": []}}, "give the nest's members"),
        ({"nests": {"n": ["a", "z"]}}, "lists unknown member 'z'"),
        ({"nests": {"n": ["a"], "m": ["a"]}}, "appears in more than one nest"),
        ({"nests": {"root": ["a"], "n": ["a", "b"]}}, "in no nest"),
    ],
)
def test_structure_errors(extra, message):
    with pytest.raises(SpecError, match=message):
        make_spec({"a": ["p.ka", "p.b * od.dist"], "b": ["p.kb"]}, **extra)


def test_template_errors():
    with pytest.raises(SpecError, match="unknown set 'rail'"):
        make_spec({"a": ["p.k"]}, availability={"for m in rail": "od.dist < 1"})
    with pytest.raises(SpecError, match="'a' is defined more than once"):
        make_spec(
            {"a": ["p.k"], "b": [0]},
            availability={"a": "od.dist < 1", "for m in s": "od.dist < 2"},
            sets={"s": ["a", "b"]},
        )


# ---------------------------------------------------------------- same model, different spellings
def test_wtp_space_equals_preference_space(ctx):
    wtp = make_spec(
        {
            "car": ["p.b_cost * (od.car_cost + p.wtp_time * od.car_time)"],
            "pt": ["p.asc_pt", "p.b_cost * (od.pt_fare + p.wtp_time * od.pt_ivt)"],
        },
        availability={"pt": "od.pt_ivt < 999"},
    )
    pref = make_spec(
        {
            "car": ["p.b_cost * od.car_cost", "p.b_time * od.car_time"],
            "pt": ["p.asc_pt", "p.b_cost * od.pt_fare", "p.b_time * od.pt_ivt"],
        },
        availability={"pt": "od.pt_ivt < 999"},
    )
    b_cost, wtp_time = -0.3, 0.25
    P1 = compile_model(wtp, {"b_cost": b_cost, "wtp_time": wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    P2 = compile_model(pref, {"b_cost": b_cost, "b_time": b_cost * wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    assert np.allclose(P1, P2, rtol=0, atol=1e-14)
    assert set(wtp.effective) == {"asc_pt", "b_cost", "b_cost*wtp_time"}


def test_split_utilities_equal_the_expression_as_written(ctx, mode7):
    """Linearising into effective coefficient x data must not change any utility."""
    b = mode7.bind(ctx)
    U = b.utilities()
    for j, alt in enumerate(mode7.spec.alternatives):
        direct = np.broadcast_to(np.asarray(b._eval(alt.utility.tree, False), float), (b.n,))
        ok = b.avail[:, j]
        assert np.allclose(U[ok, j], direct[ok], rtol=1e-12, atol=1e-12), alt.name


# ---------------------------------------------------------------- parameters
def test_most_specific_index_wins(ctx, mode7):
    b = mode7.bind(ctx)
    k = mode7.coef_names.index("asc[hh.income_group,alt] @ train")
    group = ctx.related(b.choosers, "hh", "income_group")
    assert np.allclose(b.beta[group == "low", k], 0.1)  # asc,train|low
    assert np.allclose(b.beta[group != "low", k], -0.2)  # asc,train|*


def test_missing_index_value_is_reported(ctx, mode7):
    is_ferry = (pl.col("name") == "asc") & (pl.col("alt") == "ferry")
    none = mode7.with_coefficients(mode7.coefficients.filter(~is_ferry))  # a blank column: no term
    ferry = none.spec.alternatives[none.spec.alternative_names.index("ferry")]
    assert not any(t.coef and t.coef.startswith("asc") for t in ferry.terms)
    low_only = mode7.coefficients.with_columns(index=pl.when(is_ferry).then(pl.lit("low")).otherwise(pl.col("index")))
    with pytest.raises(SpecError, match=r"no value for asc\[\w+, ferry\]"):  # other incomes: when bound
        mode7.with_coefficients(low_only).bind(ctx)


def test_boxcox_parameter_is_applied_when_bound(ctx, mode7):
    walk = mode7.spec.alternative_names.index("walk")
    b = mode7.bind(ctx)
    ok = b.avail[:, walk]
    flat = mode7.with_coefficients(
        mode7.coefficients.with_columns(
            value=pl.when(pl.col("name") == "lambda_walk").then(0.0).otherwise(pl.col("value"))
        )
    ).bind(ctx)
    k_a, k_b = (mode7.coef_names.index(c) for c in ("asc[hh.income_group,alt] @ walk", "b_walk_dist[alt] @ walk"))
    dist = b._resolve(next(r for r in mode7.spec.requires() if str(r) == "od.dist"), False)
    expected = flat.beta[ok, k_a] + flat.beta[ok, k_b] * np.log(dist[ok])  # lambda = 0 -> log
    assert np.allclose(flat.utilities()[ok, walk], expected)
    assert not np.allclose(flat.utilities()[ok, walk], b.utilities()[ok, walk])


def test_design_matrix_columns_are_effective_coefficients(ctx, mode7):
    b = mode7.bind(ctx)
    X = b.design_matrix()
    assert "b_cost*wtp_ivt[alt] @ bus" in X.columns
    U = (b.X * b.beta[:, None, :]).sum(-1) + b.fixed
    assert np.allclose(np.where(b.avail, U, -np.inf), b.utilities())


# ---------------------------------------------------------------- compiled kernel
@pytest.mark.slow
def test_kernel_runs_the_wtp_model_and_matches_numpy():
    dest = compile_model(
        load_spec(EX / "specs/work_destination.yaml"),
        submodels={"tour_mode": compile_model(load_spec(EX / "specs/tour_mode_wtp.yaml"))},
    )
    mode = dest.submodels["tour_mode"]
    ctx = build_fractional_context(zones=12)
    seg = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    ctx = ctx.with_table("segments", seg, id_column=BRANCH_ID)
    ctx = ctx.with_table("tours", seg.with_columns(w=pl.col("w") * freq.bind(ctx).expected(TOURS)), id_column=BRANCH_ID)
    R = numpy_path(ctx, dest, mode)
    fused = compile_fused(dest, mode)
    M = fused.run(ctx, "w")
    for key, m in M.items():
        assert np.allclose(m, R.get(key, 0.0), rtol=1e-10, atol=1e-10), key
    kinds = {(alt, key): kind for _, alt, key, kind in fused.explain_terms()}
    assert kinds[("walk", "b_walk_dist[alt] @ walk")] == "od"  # boxcox with fixed lambda
    assert kinds[("bus", "b_cost*wtp_ivt[alt] @ bus")] == "mixed"  # skim / income
    assert kinds[("train", "asc[hh.income_group,alt] @ train")] == "segment"


def test_min_and_max_take_any_number_of_values():
    """numpy's own take a third argument as the array to write to, not as a value."""
    a, b, c = np.array([3.0, 5.0]), np.array([4.0, 1.0]), np.array([2.0, 9.0])
    assert _FUNCS["min"](a, b, c).tolist() == [2, 1]
    assert _FUNCS["max"](a, b, c).tolist() == [4, 9]
    assert c.tolist() == [2, 9]
