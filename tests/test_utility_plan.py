"""The plan of the utilities of a model over an alternatives table (utility_plan): one
utility and one availability for each chooser and each row of the table.

No kernel reads the plan yet. A reference evaluator, below, does what a kernel will: it
loops over choosers and alternatives, reads only the arrays `utility_data` and
`utility_coefficients` make, and writes the three arrays `BoundModel._accumulate` returns.
Its cells are Python source from the expressions registry's scalar forms, the source a
kernel is made of. The plan is right when its three arrays are the engine's."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph.engine import compile_model
from choicegraph.spec import load_spec, parse_spec
from choicegraph.data import DataContext, DataError, Skims  # noqa: E402
from choicegraph.engine import BoundModel  # noqa: E402
from choicegraph.expressions import OPERATIONS  # noqa: E402
from choicegraph.logsum_plan import Leg, NotPlanned  # noqa: E402
from choicegraph.utility_plan import (  # noqa: E402
    TextValue,
    UtilityPlan,
    plan_utilities,
    reads_a_column,
    refresh_parameters,
    utility_coefficients,
    utility_data,
    utility_inputs,
)
from toy_data import build_context  # noqa: E402


@pytest.fixture(autouse=True)
def nan_is_compared(monkeypatch):
    """These tests compare engines on blank (NaN) values too, so one must not stop the bind."""
    from choicegraph import engine as _engine

    monkeypatch.setattr(_engine, "BLANK_STOPS", False)


OD = {
    "orig": "chooser.home_zone",
    "period": "chooser.period",
    "back_period": "chooser.back_period",
    "primary": "chooser.primary",
    "via": "chooser.via",
}
COEFS = {"b": 0.3, "c": -0.2, "size": 0.7}
MTC = ROOT / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"
SANDAG = ROOT / "choicegraph/extensions/activitysim/projects/sandag/packages/activitysim/models"


@pytest.fixture(scope="module")
def ctx():
    base = build_context(n_tours=40)
    zone_ids = base.skims.zone_ids
    rng = np.random.default_rng(11)
    mats = dict(base.skims._m)
    for period in ("AM", "IP"):  # not symmetric: the direction of a leg shows
        mats[("asym", period)] = rng.uniform(1, 30, (len(zone_ids), len(zone_ids)))
    n = base.table("tours").height
    via = rng.choice(zone_ids, n).astype(float)
    via[rng.random(n) < 0.3] = np.nan  # tours with no park and ride lot
    tours = base.table("tours").with_columns(
        back_period=pl.Series(rng.choice(["AM", "IP"], n)).cast(pl.Categorical),
        x=pl.Series(rng.uniform(-2, 2, n)),
        primary=pl.Series(rng.choice(zone_ids, n)),
        via=pl.Series(via),
        dest_zone=pl.Series(rng.choice(zone_ids, n)),
        flag=pl.Series(rng.random(n) < 0.5),
        kind=pl.Series(rng.choice(["a", "b"], n)),
    )
    kinds = pl.DataFrame(
        {
            "kind_id": np.arange(1, 7),
            "price": rng.uniform(1, 9, 6),
            "cat": ["a", "b", "a", "c", "b", "a"],
            "weight": rng.uniform(0, 3, 6),
        }
    )
    tables = {**base.tables, "tours": tours, "kinds": kinds}
    return DataContext(tables, {**base.ids, "kinds": "kind_id"}, base.relations, Skims(zone_ids, mats), base.zones)


def _spec(utilities, table="zones", availability=None, od=None, **extra):
    raw = {
        "model": "m",
        "unit": "tours",
        "od": OD if od is None else od,
        "alternatives_from": table,
        "alternatives": ["alt"],
        "utilities": utilities,
    } | extra
    if availability is not None:
        raw["availability"] = {"alt": availability}
    return parse_spec(raw)


def _model(utilities, **kw):
    return compile_model(_spec(utilities, **kw), COEFS)


# ---------------------------------------------------------------- the reference evaluator
TABLES: list = [[]]  # the tables of the plan being evaluated


def _cell(v, atoms):
    """Python source of value v for chooser i, alternative row t and coefficients row g."""
    if v[0] == "const":
        return "np.nan" if v[1] != v[1] else repr(float(v[1]))
    if v[0] == "table":  # a sub-expression read from its table: worked out here from its own values
        return _cell(TABLES[-1][v[1]], atoms)
    if v[0] in atoms:
        return atoms[v[0]].format(v[1])
    scalar = OPERATIONS[v[0]].scalar
    assert scalar is not None
    return scalar([_cell(c, atoms) for c in v[1:]])


def evaluate(plan: UtilityPlan, data, coefs, n: int, columns: int):
    """(linear, fixed, available) as the engine's `_accumulate` makes them, from the plan and
    its arrays alone. Only an available alternative's terms are worked out, as a kernel
    would, so the other cells are left at 0."""
    atoms = {"row": "R[i, {}]", "alt": "A[t, {}]", "coef": "B[g, {}]", "skim": "K({})"}
    TABLES.append(plan.tables)
    part_of = np.empty(n, dtype=int)
    for p, part in enumerate(data.parts):
        part_of[part.rows] = p
    env = {"np": np, "R": data.row_values, "A": data.alt_values, "B": coefs.coefs}

    def skim(k):
        leg = plan.legs[k]
        i, t = env["i"], env["t"]
        at = [data.alt_pos[t] if end == "alt" else data.ends[i, plan.ends.index(end)] for end in (leg.frm, leg.to)]
        if min(at) < 0:
            return np.nan  # an end with no zone
        matrix = data.parts[part_of[i]].skims[k]
        return float(matrix[at[1], at[0]] if reads_a_column(leg) else matrix[at[0], at[1]])  # given transposed

    env["K"] = skim
    code = lambda v: compile(_cell(v, atoms), "<cell>", "eval")
    available = None if plan.available is None else code(plan.available)
    terms = [(coef, code(v)) for coef, v in plan.terms]
    linear, fixed = np.zeros((n, columns)), np.zeros((n, columns))
    avail = np.ones((n, columns), dtype=bool)
    for i in range(n):
        for c in range(columns):
            env.update(i=i, g=coefs.group[i], t=c if data.drawn is None else data.drawn[i, c])
            if available is not None:
                avail[i, c] = eval(available, env) != 0.0
            if not avail[i, c]:
                continue
            for coef, source in terms:
                value = eval(source, env)
                if coef is None:
                    fixed[i, c] += value
                else:
                    linear[i, c] += value * coefs.coefs[coefs.group[i], coef]
    return linear, fixed, avail


def _engine(model, ctx, rows=None, drawn=None):
    """The model's own three arrays, on all rows of its table or on the rows `drawn` holds."""
    tours = ctx.table("tours")
    bound = BoundModel(model, ctx, tours if rows is None else tours[rows], build=False)
    if drawn is not None:
        bound._hold_drawn(drawn)
    bound._compute_utilities()
    return bound


def _same_as_engine(model, ctx, drawn=None):
    plan = plan_utilities(model.spec)
    bound = _engine(model, ctx, drawn=drawn)
    inputs = utility_inputs(plan, bound)
    linear, fixed, avail = evaluate(plan, inputs.data, inputs.coefs, bound.n, bound.J)
    assert (avail == bound.avail).all()
    assert np.allclose(fixed[avail], bound.fixed[avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    assert np.allclose(linear[avail], bound._linear[avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    return plan, bound


def _drawn(n, table_rows, width=4, seed=3):
    """Rows of the table each chooser drew; the first is row 0, which no model here makes unavailable."""
    drawn = np.random.default_rng(seed).integers(0, table_rows, (n, width))
    drawn[:, 0] = 0
    return drawn


# values of each kind, and legs of each kind
CASES = {
    "row": ["p.b * chooser.x", "p.c * (chooser.purpose == 'work')", "p.b * orig.jobs * hh.income_k"],
    "alt": ["p.b * dest.jobs", "log(1 + dest.parking_cost)", "p.c * alt.is_cbd"],
    "mixed": ["p.b * (chooser.x * dest.jobs)", "p.c * where(chooser.x > 0, dest.jobs, -alt.jobs)"],
    "fixed": ["log(dest.jobs)", "chooser.x * alt.parking_cost"],
    "outbound": ["p.b * od.dist", "p.c * od.car_time * chooser.x"],
    "return": ["p.b * do.asym", "p.c * od_back.asym", "p.b * do_out.asym"],
    "detour": ["p.b * (od.dist + dp.dist)", "p.c * dp.asym"],
    "via": ["p.b * (ov.asym + vd.asym)", "p.c * (dv.asym + vo.asym)"],
    "functions": [
        "p.b * clip(od.dist, 2, 9)",
        "p.c * min(dest.jobs / 1000, od.car_time, 4)",
        "p.b * abs(chooser.x - od.dist)",
    ],
    "text": [
        "p.b * (chooser.kind == 'a') * od.dist",
        "p.c * (alt.is_cbd in [1, 0])",
        "p.b * (chooser.purpose in ['work', 'other'])",
    ],
    "parameter inside": ["log(1 + p.size * dest.jobs * chooser.x ** 2)"],
}


# ---------------------------------------------------------------- the plan
def test_the_plan_sorts_values_by_what_they_vary_with(ctx):
    plan = plan_utilities(
        _spec(
            [
                "p.b * chooser.x",
                "p.c * dest.jobs",
                "p.b * (chooser.x * dest.jobs)",
                "p.c * od.dist",
                "log(dest.parking_cost + 1)",
            ],
            availability="dest.jobs > 1000",
        )
    )
    assert [ast_text(t) for t in plan.rows] == ["chooser.x"]
    assert [ast_text(t) for t in plan.alts] == ["dest.jobs", "log(dest.parking_cost + 1)", "dest.jobs > 1000"]
    assert plan.legs == [Leg("dist", "orig", "alt", "period")] and plan.ends == ["orig"]
    assert plan.coefs == ["b", "c"]
    assert plan.terms == (
        (0, ("row", 0)),
        (1, ("alt", 0)),
        (0, ("mul", ("row", 0), ("alt", 0))),
        (1, ("skim", 0)),
        (None, ("alt", 1)),  # nothing in it varies with the chooser: one value per row of the table
    )
    assert plan.available == ("alt", 2)
    assert [str(r) for r in plan.index_refs] == []


def ast_text(tree):
    import ast

    return ast.unparse(tree)


@pytest.mark.parametrize(
    "term, leg",
    [
        ("od.asym", Leg("asym", "orig", "alt", "period")),
        ("do.asym", Leg("asym", "alt", "orig", "back_period")),
        ("od_back.asym", Leg("asym", "orig", "alt", "back_period")),
        ("do_out.asym", Leg("asym", "alt", "orig", "period")),
        ("dp.asym", Leg("asym", "alt", "primary", "period")),
        # through od.via (a lot): the two that end at the destination read the alternative
        ("vd.asym", Leg("asym", "via", "alt", "period", partial=True)),
        ("dv.asym", Leg("asym", "alt", "via", "back_period", partial=True)),
    ],
)
def test_each_end_of_a_leg_is_the_origin_the_alternative_or_another_zone_of_the_chooser(term, leg):
    plan = plan_utilities(_spec([f"p.b * {term}"]))
    assert plan.legs == [leg]
    assert plan.ends == [end for end in (leg.frm, leg.to) if end != "alt"]


def test_with_od_via_alt_the_lot_is_the_alternative():
    od = {**OD, "via": "alt"}
    plan = plan_utilities(_spec(["p.b * ov.asym", "p.c * vo.asym"], od=od))
    assert plan.legs == [
        Leg("asym", "orig", "alt", "period", partial=True),
        Leg("asym", "alt", "orig", "back_period", partial=True),
    ]
    assert plan.ends == ["orig"]


def test_a_leg_to_the_destination_ends_at_the_alternative_unless_od_names_a_destination():
    plan = plan_utilities(_spec(["p.b * vd.asym"]))
    assert plan.legs == [Leg("asym", "via", "alt", "period", partial=True)] and plan.ends == ["via"]
    plan = plan_utilities(_spec(["p.b * vd.asym"], od={**OD, "dest": "chooser.dest_zone"}))
    assert plan.legs == [] and [ast_text(t) for t in plan.rows] == ["vd.asym"]  # the lot to the chooser's own zone


def test_a_leg_between_two_zones_of_the_chooser_is_a_row_value():
    plan = plan_utilities(_spec(["p.b * ov.asym", "p.c * vo.asym"]))  # origin to lot and back: no alternative
    assert [ast_text(t) for t in plan.rows] == ["ov.asym", "vo.asym"] and plan.legs == [] and plan.ends == []


def test_param_slots_name_the_values_that_read_a_parameter_inside_an_expression():
    plan = plan_utilities(_spec(["log(1 + p.size * dest.jobs * chooser.x ** 2)", "p.b * chooser.x"]))
    assert list(plan.param_slots) == ["size"]  # b is a coefficient: it is in coefs, not in a value
    ((tag, k),) = plan.param_slots["size"]
    assert tag == "row" and ast_text(plan.rows[k]) == "p.size"  # the parameter is a row value of its own


def test_what_the_plan_cannot_read_is_refused_with_its_text():
    with pytest.raises(NotPlanned, match="named alternatives"):
        plan_utilities(parse_spec({"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": [0, 1]}))
    with pytest.raises(NotPlanned, match="od: has no primary"):
        plan_utilities(_spec(["p.b * dp.dist"], od={"orig": "chooser.home_zone", "period": "chooser.period"}))
    with pytest.raises(NotPlanned, match="a parameter inside"):  # a given is worked out once, whatever p holds
        plan_utilities(_spec(["p.b * (where(chooser.x > 0, alt.cat, p.size) == 'a') * od.dist"]))


def test_text_in_a_mixed_value_is_refused():
    with pytest.raises(NotPlanned, match="text in a value"):  # the spec shows it
        plan_utilities(_spec(["p.b * where(chooser.x > 0, dest.jobs, 'far')"]))


def test_text_compared_across_chooser_and_alternative_is_a_given_once_the_data_shows_it(ctx):
    model = _model(["p.b * (chooser.kind == alt.cat)"], table="kinds", od={})
    plan = plan_utilities(model.spec)  # the spec alone cannot know that both are text
    assert plan.givens == []
    with pytest.raises(TextValue) as shown:
        utility_data(plan, _engine_uncomputed(model, ctx))
    assert "chooser.kind" in str(shown.value)
    again = plan_utilities(model.spec, shown.value.keys)  # the comparison is a given now
    assert [ast_text(t) for t in again.givens] == ["chooser.kind == alt.cat"] and again.rows == []
    utility_data(again, _engine_uncomputed(model, ctx))


def test_a_string_in_a_comparison_with_a_mixed_value_is_a_given():
    plan = plan_utilities(_spec(["p.b * (where(chooser.x > 0, dest.kind, alt.cat) == 'a') * od.dist"]))
    assert [ast_text(t) for t in plan.givens] == ["where(chooser.x > 0, dest.kind, alt.cat) == 'a'"]
    assert plan.terms[0][1][0] == "mul"


def _engine_uncomputed(model, ctx):
    return BoundModel(model, ctx, ctx.table("tours"), build=False)


# ---------------------------------------------------------------- the arrays, against the engine
@pytest.mark.parametrize("name", CASES)
def test_the_plan_gives_the_engines_utilities_on_every_row(ctx, name):
    model = _model(CASES[name])
    plan, bound = _same_as_engine(model, ctx)
    assert bound.J == 8


@pytest.mark.parametrize("name", CASES)
def test_the_plan_gives_the_engines_utilities_on_the_rows_each_chooser_drew(ctx, name):
    model = _model(CASES[name])
    plan, bound = _same_as_engine(model, ctx, drawn=_drawn(40, 8))
    assert bound.drawn is not None and bound.J == 4


def test_an_availability_rule_and_every_kind_of_value_together(ctx):
    utilities = [t for kind in CASES.values() for t in kind if "p.size" not in t]
    model = _model(utilities, availability="dest.jobs > 1000 and not (chooser.x > 1.5 and od.dist > 10)")
    for drawn in (None, _drawn(40, 8, width=5)):
        plan, bound = _same_as_engine(model, ctx, drawn=drawn)
        assert 0 < bound.avail.mean() < 1  # some alternatives are not available, some are


def test_a_leg_with_no_zone_is_nan_and_an_alternative_that_needs_it_is_unavailable(ctx):
    # tours with no lot read vd as NaN: "less than" is false, so only the CBD (zone 101) is left for them
    model = _model(["p.b * vd.asym", "p.c * od.dist"], availability="vd.asym < 20 or dest.is_cbd == 1")
    for drawn in (None, _drawn(40, 8, width=5)):
        plan, bound = _same_as_engine(model, ctx, drawn=drawn)
        no_lot = np.isnan(ctx.table("tours")["via"].to_numpy())
        assert (
            (~bound.avail[no_lot]).any()
            and bound.avail[no_lot].any()
            and (bound._linear[no_lot][bound.avail[no_lot]] != 0).any()
        )


def test_the_plan_holds_nothing_that_names_the_model(ctx):
    utilities = ["p.b * dest.jobs", "p.c * od.dist"]
    a, b = (plan_utilities(_spec(utilities, availability="dest.jobs > 1000", model=name)) for name in ("one", "other"))
    assert (a.model, b.model) == ("one", "other")
    left, right = vars(a).copy(), vars(b).copy()
    del left["model"], right["model"]
    for key in ("rows", "alts"):  # trees compare by identity: compare their text
        assert [ast_text(t) for t in left.pop(key)] == [ast_text(t) for t in right.pop(key)]
    assert left == right


def test_a_table_that_is_not_zones_has_values_per_row_and_no_skims(ctx):
    utilities = [
        "p.b * alt.price * chooser.x",
        "p.c * (alt.cat == 'a') * alt.weight",
        "p.b * where(chooser.kind == 'a', alt.price, 0)",
        "log(1 + alt.weight)",
    ]
    model = _model(utilities, table="kinds", od={}, availability="alt.weight > 0.5")
    plan, bound = _same_as_engine(model, ctx)
    assert plan.legs == [] and bound.J == 6
    _same_as_engine(model, ctx, drawn=_drawn(40, 6, width=3))


def test_the_matrices_are_the_skims_own_and_one_part_is_made_for_each_pair_of_periods(ctx):
    model = _model(["p.b * (od.dist + do.dist)"])
    plan = plan_utilities(model.spec)
    data = utility_data(plan, _engine_uncomputed(model, ctx))
    tours = ctx.table("tours")
    pairs = {(p, b) for p, b in zip(tours["period"].to_list(), tours["back_period"].to_list())}
    assert len(data.parts) == len(pairs) > 1
    assert sorted(np.concatenate([p.rows for p in data.parts])) == list(range(tours.height))  # each chooser once
    for part in data.parts:
        for leg, matrix in zip(plan.legs, part.skims):
            if reads_a_column(leg):  # from each zone to the origin: given as its transpose, read along a row
                assert any(np.array_equal(matrix, ctx.skims.matrix(leg.name, label).T) for label in ("AM", "IP"))
            else:
                assert any(np.shares_memory(matrix, ctx.skims.matrix(leg.name, label)) for label in ("AM", "IP"))


def test_coefficients_are_apart_from_the_data(ctx):
    model = _model(["p.b * dest.jobs", "p.c * od.dist"])
    plan = plan_utilities(model.spec)
    bound = _engine_uncomputed(model, ctx)
    data = utility_data(plan, bound)
    other = compile_model(model.spec, {**COEFS, "b": 9.0, "c": 4.0})
    changed = utility_coefficients(plan, other, bound)
    assert changed.coefs.shape == (1, 2) and list(changed.coefs[0]) == [9.0, 4.0]
    again = utility_data(plan, bound)  # the data does not read a coefficient
    assert np.array_equal(again.alt_values, data.alt_values) and np.array_equal(again.row_values, data.row_values)
    # and the new coefficients give the other model's utilities
    linear, _, _ = evaluate(plan, data, changed, bound.n, bound.J)
    assert np.allclose(linear, _engine(other, ctx)._linear)


def test_coefficients_indexed_by_data_have_a_row_for_each_value(ctx):
    spec = _spec(["p.b[chooser.purpose] * dest.jobs", "p.c * od.dist"])
    purposes = sorted(set(ctx.table("tours")["purpose"].cast(str).to_list()))
    table = pl.DataFrame(
        {"name": ["b"] * len(purposes), "index": purposes, "value": np.linspace(0.1, 0.5, len(purposes))}
    )
    model = compile_model(spec, pl.concat([table, pl.DataFrame({"name": ["c"], "index": [""], "value": [-0.2]})]))
    plan, bound = _same_as_engine(model, ctx)
    coefs = utility_coefficients(plan, model, bound)
    assert coefs.coefs.shape == (len(purposes), 2) and len(set(coefs.group.tolist())) == len(purposes)


def test_a_combination_of_the_data_the_coefficients_are_indexed_by_is_worked_out_once_for_all_chunks(ctx, monkeypatch):
    spec = _spec(["p.b[chooser.purpose] * dest.jobs", "p.c * od.dist"])
    tours = ctx.table("tours")
    purposes = sorted(set(tours["purpose"].cast(str).to_list()))
    table = pl.DataFrame(
        {"name": ["b"] * len(purposes), "index": purposes, "value": np.linspace(0.1, 0.5, len(purposes))}
    )
    coefficients = pl.concat([table, pl.DataFrame({"name": ["c"], "index": [""], "value": [-0.2]})])
    plan = plan_utilities(spec)

    def asked(model, rows):
        return utility_coefficients(plan, model, BoundModel(model, ctx, tours[rows], build=False))

    whole = asked(compile_model(spec, coefficients), np.arange(tours.height))
    model = compile_model(spec, coefficients)
    half = tours.height // 2
    first, second = asked(model, np.arange(half)), asked(model, np.arange(half, tours.height))
    assert len(model._coef_rows[(tuple(plan.coefs), plan.index_refs, None)]) == len(purposes)
    for chunk, rows in ((first, np.arange(half)), (second, np.arange(half, tours.height))):  # as the one bind gave
        assert np.array_equal(chunk.coefs[chunk.group], whole.coefs[whole.group][rows])
    monkeypatch.setattr(BoundModel, "_coef", lambda *a: pytest.fail("a kept row was worked out again"))
    again = asked(model, np.arange(half, tours.height))
    assert np.array_equal(again.coefs[again.group], second.coefs[second.group])


def test_a_changed_parameter_inside_an_expression_refreshes_only_the_values_that_read_it(ctx):
    model = _model(["log(1 + p.size * dest.jobs * chooser.x ** 2)", "p.b * dest.jobs", "p.c * od.dist"])
    plan = plan_utilities(model.spec)
    bound = _engine_uncomputed(model, ctx)
    data = utility_data(plan, bound)
    other = compile_model(model.spec, {**COEFS, "size": 2.5, "b": 1.0})
    now = BoundModel(other, ctx, ctx.table("tours"), build=False)
    fresh = utility_data(plan, now)
    refreshed = refresh_parameters(plan, data, now, {"size"})
    assert np.array_equal(refreshed.row_values, fresh.row_values) and np.array_equal(
        refreshed.alt_values, fresh.alt_values
    )
    assert not np.array_equal(refreshed.row_values, data.row_values) or not np.array_equal(
        refreshed.alt_values, data.alt_values
    )
    assert refreshed.parts is data.parts and refreshed.ends is data.ends  # skims and ends are shared, not made again
    nothing = refresh_parameters(plan, data, now, {"b"})  # a coefficient is no value's parameter
    assert np.array_equal(nothing.row_values, data.row_values) and np.array_equal(nothing.alt_values, data.alt_values)


def test_a_via_end_with_no_zone_is_minus_one_and_a_missing_zone_elsewhere_is_an_error(ctx):
    model = _model(["p.b * vd.asym", "p.c * od.dist"])
    plan = plan_utilities(model.spec)
    assert plan.ends == ["via", "orig"]
    data = utility_data(plan, _engine_uncomputed(model, ctx))
    no_lot = np.isnan(ctx.table("tours")["via"].to_numpy())
    assert no_lot.any() and (data.ends[no_lot, 0] == -1).all() and (data.ends[~no_lot, 0] >= 0).all()
    assert (data.ends[:, 1] >= 0).all()
    bad = ctx.table("tours").with_columns(home_zone=pl.lit(9999))
    with pytest.raises(DataError, match="not in skim zone system"):  # od.dist may not lack a zone, as in the engine
        utility_data(plan, BoundModel(model, ctx.with_table("tours", bad, "tour_id"), bad, build=False))


def test_no_choosers_no_parts(ctx):
    model = _model(["p.b * dest.jobs", "p.c * od.dist"])
    bound = BoundModel(model, ctx, ctx.table("tours")[:0], build=False)
    data = utility_data(plan_utilities(model.spec), bound)
    assert data.parts == [] and data.row_values.shape[0] == 0 and data.alt_values.shape == (8, 1)


# ---------------------------------------------------------------- the MTC and SANDAG specs
PLANS = {
    "mtc": [
        "workplace_location_sample",
        "school_location_sample",
        "non_mandatory_tour_destination_sample",
        "atwork_subtour_destination_sample",
        "trip_destination_sample",
        "non_mandatory_tour_frequency",
        "vehicle_type_choice",
    ],
    "sandag": [
        "workplace_location_sample",
        "school_location_sample",
        "non_mandatory_tour_destination_sample",
        "atwork_subtour_destination_sample",
        "trip_destination_sample",
        "non_mandatory_tour_frequency",
        "vehicle_type_choice",
    ],
}
GIVENS = {  # the sub-expressions each reads as a value the engine hands the kernel
    "workplace_location": {"logsum.tour_mode_choice"},
    "school_location": {"logsum.tour_mode_choice"},
    "non_mandatory_tour_destination": {"logsum.tour_mode_choice"},
    "trip_destination": {"logsum.trip_mode_out", "logsum.trip_mode_back"},
    "mandatory_tour_scheduling_work": {
        "logsum.tour_mode_choice",
        "tt.fits",
        "tt.ends_at_start",
        "tt.begins_at_end",
        "tt.adjacent_before",
        "tt.adjacent_after",
        "tt.remaining",
    },
    "non_mandatory_tour_scheduling": {
        "tt.fits",
        "tt.ends_at_start",
        "tt.begins_at_end",
        "tt.adjacent_before",
        "tt.adjacent_after",
        "tt.remaining",
    },
}


@pytest.mark.parametrize("project, name", [(p, n) for p, names in PLANS.items() for n in names])
def test_the_models_that_should_plan_do(project, name):
    folder = MTC if project == "mtc" else SANDAG
    spec = load_spec(folder / f"{name}.yaml")
    plan = plan_utilities(spec)
    assert plan.terms and plan.coefs


@pytest.mark.parametrize("name, given", GIVENS.items())
def test_the_models_with_a_logsum_or_a_timetable_plan_with_them_as_givens(name, given):
    plan = plan_utilities(load_spec(MTC / f"{name}.yaml"))
    assert {ast_text(t) for t in plan.givens} == given
