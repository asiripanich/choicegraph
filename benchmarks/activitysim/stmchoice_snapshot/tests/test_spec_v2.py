"""Format 2: p. parameters, indexes, templates, derived locals, WTP space, Box-Cox."""
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from stmchoice import SpecError, compile_model, load_spec, parse_spec  # noqa: E402
from stmchoice.engine import BRANCH_ID  # noqa: E402
from stmchoice.fused import compile_fused  # noqa: E402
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
    return compile_model(load_spec(EX / "specs_v2/tour_mode.yaml"))


def v2(utilities, **extra):
    return parse_spec({"model": "m", "unit": "tours", "od": OD,
                       "alternatives": list(extra.pop("alternatives", utilities)),
                       "utilities": utilities, **extra})


# ---------------------------------------------------------------- the user's draft
def test_draft_as_received_names_what_is_missing():
    with pytest.raises(SpecError, match=r"no utility for \['shared_ride', 'bike'\]"):
        load_spec(EX / "specs_v2/user_draft_original.yaml")


def test_draft_with_fixes_loads_and_expands():
    m = load_spec(EX / "specs_v2/user_draft.yaml")
    assert m.alternative_names == ("drive_alone", "shared_ride", "train", "bus", "ferry", "walk", "bike")
    assert any("'vot' is never used" in n for n in m.notes)
    keys = set(m.effective)
    assert {"b_cost*wtp_auto_time", "b_cost*wtp_ivt[ferry]", "asc[train,person.income_group]"} <= keys
    assert {"skim.ferry_transfers", "household.autos", "person.income_group"} <= {str(r) for r in m.requires()}
    assert "person.value_of_time" not in {str(r) for r in m.requires()}       # unused local adds no need
    assert [(n.name, n.scale) for n in m.nests] == [("auto", "mu_auto"), ("pt", "mu_pt")]


# ---------------------------------------------------------------- grammar
@pytest.mark.parametrize("utility, message", [
    ("b_cost * skim.car_time", "unknown name 'b_cost'; parameters need the p. prefix"),
    ("p.b * skim.car_time[0]", "only parameters can be indexed"),
    ("p.b * p.x[p.y]", "a parameter index must be"),
    ("p.b * open(skim.dist)", "unknown function"),
    ("p.b * skim.dist.km", "not a data reference or parameter"),
])
def test_grammar_errors(utility, message):
    with pytest.raises(SpecError, match=message):
        v2({"a": utility, "b": "p.k"})


@pytest.mark.parametrize("extra, message", [
    ({"derived": {"x": "p.b * skim.dist"}}, "derived variables are data only"),
    ({"availability": {"a": "skim.dist < p.limit"}}, "availability conditions are data only"),
    ({"type": "nested_logit"}, "no nests are given"),
    ({"nests": {"n": {"scale": "skim.dist", "members": ["a", "b"]}}}, "the scale must be a parameter"),
])
def test_structure_errors(extra, message):
    with pytest.raises(SpecError, match=message):
        v2({"a": "p.ka + p.b * skim.dist", "b": "p.kb"}, **extra)


def test_template_errors():
    with pytest.raises(SpecError, match="unknown set 'rail'"):
        v2({"for m in rail": "p.k[m]"}, alternatives=["a"])
    with pytest.raises(SpecError, match="'a' is defined more than once"):
        v2({"a": "p.k", "for m in s": "p.k[m]"}, alternatives=["a", "b"], sets={"s": ["a", "b"]})


# ---------------------------------------------------------------- same model, different spellings
def test_wtp_space_equals_preference_space(ctx):
    wtp = v2({"car": "p.b_cost * (skim.car_cost + p.wtp_time * skim.car_time)",
              "pt": "p.asc_pt + p.b_cost * (skim.pt_fare + p.wtp_time * skim.pt_ivt)"},
             availability={"pt": "skim.pt_ivt < 999"})
    pref = v2({"car": "p.b_cost * skim.car_cost + p.b_time * skim.car_time",
               "pt": "p.asc_pt + p.b_cost * skim.pt_fare + p.b_time * skim.pt_ivt"},
              availability={"pt": "skim.pt_ivt < 999"})
    b_cost, wtp_time = -0.3, 0.25
    P1 = compile_model(wtp, {"b_cost": b_cost, "wtp_time": wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    P2 = compile_model(pref, {"b_cost": b_cost, "b_time": b_cost * wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    assert np.allclose(P1, P2, rtol=0, atol=1e-14)
    assert set(wtp.effective) == {"asc_pt", "b_cost", "b_cost*wtp_time"}


def test_format_1_and_format_2_give_the_same_model(ctx):
    a = compile_model(load_spec(EX / "specs/tour_mode.yaml")).bind(ctx)
    b = compile_model(load_spec(EX / "specs_v2/tour_mode_compat.yaml")).bind(ctx)
    assert np.allclose(a.probabilities(), b.probabilities(), rtol=0, atol=1e-14)
    assert np.allclose(a.logsums(), b.logsums(), rtol=0, atol=1e-12)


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
    k = mode7.coef_names.index("asc[train,hh.income_group]")
    group = ctx.related(b.choosers, "hh", "income_group")
    assert np.allclose(b.beta[group == "low", k], 0.1)          # asc,train|low
    assert np.allclose(b.beta[group != "low", k], -0.2)         # asc,train|*


def test_missing_index_value_is_reported(ctx, mode7):
    coefs = mode7.coefficients.filter(~((pl.col("name") == "asc") & pl.col("index").str.starts_with("ferry")))
    with pytest.raises(SpecError, match=r"no value for asc\[ferry, "):
        mode7.with_coefficients(coefs).bind(ctx)


def test_boxcox_parameter_is_applied_when_bound(ctx, mode7):
    walk = mode7.spec.alternative_names.index("walk")
    b = mode7.bind(ctx)
    ok = b.avail[:, walk]
    flat = mode7.with_coefficients(mode7.coefficients.with_columns(
        value=pl.when(pl.col("name") == "lambda_walk").then(0.0).otherwise(pl.col("value")))).bind(ctx)
    k_a, k_b = (mode7.coef_names.index(c) for c in ("asc_walk[hh.income_group]", "b_walk_dist"))
    dist = b._resolve(next(r for r in mode7.spec.requires() if str(r) == "skim.dist"), False)
    expected = flat.beta[ok, k_a] + flat.beta[ok, k_b] * np.log(dist[ok])        # lambda = 0 -> log
    assert np.allclose(flat.utilities()[ok, walk], expected)
    assert not np.allclose(flat.utilities()[ok, walk], b.utilities()[ok, walk])


def test_design_matrix_columns_are_effective_coefficients(ctx, mode7):
    b = mode7.bind(ctx)
    X = b.design_matrix()
    assert "b_cost*wtp_ivt[bus]" in X.columns
    U = (b.X * b.beta[:, None, :]).sum(-1) + b.fixed
    assert np.allclose(np.where(b.avail, U, -np.inf), b.utilities())


# ---------------------------------------------------------------- compiled kernel
def test_kernel_runs_the_format_2_model_and_matches_numpy():
    dest = compile_model(load_spec(EX / "specs/work_destination.yaml"),
                         submodels={"tour_mode": compile_model(load_spec(EX / "specs_v2/tour_mode.yaml"))})
    mode = dest.submodels["tour_mode"]
    ctx = build_fractional_context(zones=12)
    seg = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    ctx = ctx.with_table("segments", seg, id_column=BRANCH_ID)
    ctx = ctx.with_table("tours", seg.with_columns(w=pl.col("w") * freq.bind(ctx).expected(TOURS)),
                         id_column=BRANCH_ID)
    R = numpy_path(ctx, dest, mode)
    fused = compile_fused(dest, mode)
    M = fused.run(ctx, "w")
    for key, m in M.items():
        assert np.allclose(m, R.get(key, 0.0), rtol=1e-10, atol=1e-10), key
    kinds = {(alt, key): kind for _, alt, key, kind in fused.explain_terms()}
    assert kinds[("walk", "b_walk_dist")] == "od"                       # boxcox with fixed lambda
    assert kinds[("bus", "b_cost*wtp_ivt[bus]")] == "mixed"             # skim / income
    assert kinds[("train", "asc[train,hh.income_group]")] == "segment"
