"""Spec grammar: p. parameters, indexes, templates, attributes, WTP space, Box-Cox."""

import numpy as np
import polars as pl
import pytest

from choicegraph import SpecError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.expressions import FUNCTIONS
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_spec
from toy_data import MODE7, SPECS, build_context

OD = {"orig": "chooser.home_zone", "dest": "chooser.dest_zone", "period": "chooser.period"}


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=800)


@pytest.fixture(scope="module")
def mode7():
    return compile_model(load_spec(MODE7))


def make_spec(utilities, **extra):
    """A two-alternative model, a and b, unless alternatives are given."""
    return parse_spec(
        {"model": "m", "unit": "tours", "od": OD, "alternatives": ["a", "b"], "utilities": utilities, **extra}
    )


# ---------------------------------------------------------------- the user's draft
def test_draft_as_received_names_what_is_missing():
    with pytest.raises(SpecError, match="no nests are given"):
        load_spec(SPECS / "user_draft_original.yaml")


def test_draft_with_fixes_loads_and_expands():
    m = load_spec(SPECS / "user_draft.yaml")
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
        ("p.b * exp(od.dist, od.dist)", r"exp takes 1 value, not 2"),
        ("p.b * where(od.dist > 1, 1)", r"where takes 3 values, not 2"),
        ("p.b * min()", r"min takes 1 value or more, not 0"),
        ("p.b * od.dist.km", "not a data reference or parameter"),
    ],
)
def test_grammar_errors(utility, message):
    with pytest.raises(SpecError, match=message):
        make_spec([utility, "p.k"])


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
        ({"nests": {"n": ["a", "n"]}}, "nests go round in a circle: 'n' holds 'n'"),
        ({"nests": {"n": ["a", "m"], "m": ["b", "n"]}}, "nests go round in a circle: 'm' holds 'n' holds 'm'"),
        ({"nests": {"a": ["b"]}}, "nest 'a' has the name of an alternative"),
    ],
)
def test_structure_errors(extra, message):
    with pytest.raises(SpecError, match=message):
        make_spec(["p.ka", "p.b * od.dist"], **extra)


@pytest.mark.parametrize("name", ["../../notes", "a/b", ".hidden", "", "two words"])
def test_a_models_name_is_the_name_of_a_folder_of_the_choice_log(name):
    raw = {"model": name, "unit": "t", "alternatives": ["a", "b"], "utilities": ["p.k"]}
    with pytest.raises(SpecError, match="a model's name is letters, digits"):
        parse_spec(raw)


def test_an_alternatives_name_has_no_line_break():
    with pytest.raises(SpecError, match="alternative 'a.nimport os': a name is on one line"):
        parse_spec({"model": "m", "unit": "t", "alternatives": ["a\nimport os", "b"], "utilities": ["p.k"]})


def test_template_errors():
    with pytest.raises(SpecError, match="unknown set 'rail'"):
        make_spec(["p.k"], availability={"for m in rail": "od.dist < 1"})
    with pytest.raises(SpecError, match="'a' is defined more than once"):
        make_spec(
            ["p.k"],
            availability={"a": "od.dist < 1", "for m in s": "od.dist < 2"},
            sets={"s": ["a", "b"]},
        )


# ---------------------------------------------------------------- same model, different spellings
def test_wtp_space_equals_preference_space(ctx):
    alts = {"alternatives": ["car", "pt"], "availability": {"pt": "od.pt_ivt < 999"}}
    wtp = make_spec(
        ["p.b_cost * (cost + p.wtp_time * time)", "is_pt * p.asc_pt"],
        attributes={
            "car": {"cost": "od.car_cost", "time": "od.car_time"},
            "pt": {"cost": "od.pt_fare", "time": "od.pt_ivt", "is_pt": 1},
        },
        **alts,
    )
    pref = make_spec(
        ["p.b_cost * cost", "p.b_time * time", "is_pt * p.asc_pt"],
        attributes={
            "car": {"cost": "od.car_cost", "time": "od.car_time"},
            "pt": {"cost": "od.pt_fare", "time": "od.pt_ivt", "is_pt": 1},
        },
        **alts,
    )
    b_cost, wtp_time = -0.3, 0.25
    P1 = compile_model(wtp, {"b_cost": b_cost, "wtp_time": wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    P2 = compile_model(pref, {"b_cost": b_cost, "b_time": b_cost * wtp_time, "asc_pt": -0.2}).bind(ctx).probabilities()
    assert np.allclose(P1, P2, rtol=0, atol=1e-14)
    assert set(wtp.effective) == {"asc_pt", "b_cost", "b_cost*wtp_time"}


@pytest.mark.parametrize(
    "utilities, utility, keys",
    [
        (["p.a / (p.b * p.c) * x", "p.a / p.b * p.c * y"], 82, ["a/(b*c)", "a/b*c"]),
        (["-(p.a + p.b) * x", "(-p.a + p.b) * y"], -105, ["-(a+b)", "-a+b"]),
        (["(-p.b) ** p.c * x", "-p.b ** p.c * y"], -81, ["(-b)**c", "-b**c"]),
        (["(p.a > p.b) * p.c * x", "(p.a > p.b * p.c) * y"], 12, ["(a > b)*c", "a > b * c"]),
        (["p.a // (p.b * p.c) * x", "p.a % (p.b + p.c) * y"], 22, ["a//(b*c)", "a%(b+c)"]),
    ],
)
def test_different_coefficient_expressions_have_different_keys(ctx, utilities, utility, keys):
    """A key is an effective coefficient's identity: two that share one would share a value."""
    m = make_spec(utilities, attributes={"x": 1, "y": 10})
    assert np.all(compile_model(m, {"a": 12, "b": 3, "c": 2}).bind(ctx).utilities() == utility)
    assert list(m.effective) == keys


def test_a_quoted_value_that_would_read_as_something_else_keeps_its_quotes_in_a_key():
    items = ["p.g['work', 'am @ peak']", "p.g['a,b']", "p.g['a', 'b']", "p.g['hh.cars']", "p.g[hh.cars]", "p.g['alt']"]
    m = make_spec([f"{item} * hh.size" for item in items])
    assert list(m.effective) == ["g[work,am @ peak]", "g['a,b']", "g[a,b]", "g['hh.cars']", "g[hh.cars]", "g['alt']"]


def test_split_utilities_equal_the_expression_as_written(ctx, mode7):
    """Linearising into effective coefficient x data must not change any utility."""
    b = mode7.bind(ctx)
    U = b.utilities()
    for j, alt in enumerate(mode7.spec.alternatives):
        direct = np.broadcast_to(np.asarray(b.eval(alt.utility.tree, False), float), (b.n,))
        ok = b.avail[:, j]
        assert np.allclose(U[ok, j], direct[ok], rtol=1e-12, atol=1e-12), alt.name


# ---------------------------------------------------------------- parameters
def test_most_specific_index_wins(ctx, mode7):
    b = mode7.bind(ctx)
    k = mode7.coef_names.index("asc[hh.income_group,alt] @ train")
    group = ctx.related(b.choosers, "hh", "income_group")
    assert np.allclose(b.beta[group == "low", k], 0.1)  # asc,train|low
    assert np.allclose(b.beta[group != "low", k], -0.2)  # asc,train|*


@pytest.mark.parametrize(("one", "two"), [("1", "2"), ("1.0", "2.0")])
@pytest.mark.parametrize(
    "codes",
    [
        pl.Series([1, 2, 1, 2]),
        pl.Series([1, 2, 1, None]),  # NumPy reads the column as floats
        pl.Series([1.0, 2.0, 1.0, 2.0]),
        pl.Series(["1.0", "2.0", "1.0", None]),
    ],
    ids=["whole numbers", "an empty cell", "floats", "text"],
)
def test_a_code_finds_its_row_however_the_column_and_the_csv_hold_it(codes, one, two):
    raw = {"model": "m", "unit": "persons", "alternatives": ["car", "bus"], "attributes": {"car": {"is_car": 1}}}
    raw["utilities"] = ["p.t[chooser.k, alt]", "is_car * p.b[chooser.k]"]
    table = pl.DataFrame(
        [("t", one, 3.0, "car"), ("t", two, -3.0, "car"), ("t", "*", 0.0, "car"), ("t", "*", 0.0, "bus")]
        + [("b", one, 0.1, ""), ("b", two, 0.2, ""), ("b", "*", 0.0, "")],
        schema=["name", "index", "value", "alt"],
        orient="row",
    )
    persons = pl.DataFrame({"person_id": [1, 2, 3, 4], "k": codes})
    ctx = DataContext({"persons": persons}, {"persons": "person_id"})
    last = 0.0 if codes[3] is None else -2.8  # a person with no code has the row with *
    bound = compile_model(parse_spec(raw), table).bind(ctx)
    assert bound.utilities()[:, 0].tolist() == pytest.approx([3.1, -2.8, 3.1, last])


def test_two_rows_for_one_code_are_refused():
    raw = {"model": "m", "unit": "persons", "alternatives": ["car", "bus"], "attributes": {"car": {"is_car": 1}}}
    raw["utilities"] = ["is_car * p.b[chooser.k]"]
    table = pl.DataFrame({"name": ["b", "b"], "index": ["1", "1.0"], "value": [0.1, 0.2]})
    with pytest.raises(SpecError, match=r"rows b,1 and b,1\.0 both give b\[1\]"):
        compile_model(parse_spec(raw), table)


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
    dist = b.resolve(next(r for r in mode7.spec.requires() if str(r) == "od.dist"), False)
    expected = flat.beta[ok, k_a] + flat.beta[ok, k_b] * np.log(dist[ok])  # lambda = 0 -> log
    assert np.allclose(flat.utilities()[ok, walk], expected)
    assert not np.allclose(flat.utilities()[ok, walk], b.utilities()[ok, walk])


def test_design_array_columns_are_effective_coefficients(ctx, mode7):
    b = mode7.bind(ctx)
    U = (b.X * b.beta[:, None, :]).sum(-1) + b.fixed
    assert np.allclose(np.where(b.avail, U, -np.inf), b.utilities())


def test_min_and_max_take_any_number_of_values():
    """numpy's own take a third argument as the array to write to, not as a value."""
    a, b, c = np.array([3.0, 5.0]), np.array([4.0, 1.0]), np.array([2.0, 9.0])
    assert FUNCTIONS["min"].numpy(a, b, c).tolist() == [2, 1]
    assert FUNCTIONS["max"].numpy(a, b, c).tolist() == [4, 9]
    assert c.tolist() == [2, 9]
