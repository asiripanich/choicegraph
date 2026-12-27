"""The plan of the utilities of a model over an alternatives table (utility_plan): one
utility and one availability for each chooser and each row of the table.

A reference evaluator, kerneldata.evaluate, does what a kernel does: it loops over
choosers and alternatives, reads only the arrays `utility_data` and `utility_coefficients`
make, and writes the three arrays `BoundModel._accumulate` returns. Its cells are Python
source from the expressions registry's scalar forms, the source a kernel is made of. The
plan is right when its three arrays are the engine's."""

import ast
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from choicegraph.engine import compile_model
from choicegraph.errors import DataError
from choicegraph.evaluator import Evaluator
from choicegraph.kernels.plan import Leg, NotPlanned, TextValue
from choicegraph.kernels.utility_plan import (
    plan_utilities,
    reads_a_column,
    utility_coefficients,
    utility_data,
)
from choicegraph.spec import parse_spec
from choicegraph.spec_files import load_sample_spec, load_spec
from kerneldata import (
    CASES,
    COEFS,
    TABLE_OD,
    bind_tours,
    drawn_rows,
    evaluate,
    same_as_engine,
    table_context,
    table_model,
    table_spec,
)

pytestmark = pytest.mark.usefixtures("nan_is_compared")


@pytest.fixture(scope="module")
def ctx():
    return table_context()


ROOT = Path(__file__).resolve().parents[1]
MTC = ROOT / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"
SANDAG = ROOT / "choicegraph/extensions/activitysim/projects/sandag/packages/activitysim/models"


# ---------------------------------------------------------------- the reference evaluator


# ---------------------------------------------------------------- the plan
def test_the_plan_sorts_values_by_what_they_vary_with(ctx):
    plan = plan_utilities(
        table_spec(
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
    assert [ast.unparse(t) for t in plan.rows] == ["chooser.x"]
    assert [ast.unparse(t) for t in plan.alts] == ["dest.jobs", "log(dest.parking_cost + 1)", "dest.jobs > 1000"]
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
    plan = plan_utilities(table_spec([f"p.b * {term}"]))
    assert plan.legs == [leg]
    assert plan.ends == [end for end in (leg.frm, leg.to) if end != "alt"]


def test_with_od_via_alt_the_lot_is_the_alternative():
    od = {**TABLE_OD, "via": "alt"}
    plan = plan_utilities(table_spec(["p.b * ov.asym", "p.c * vo.asym"], od=od))
    assert plan.legs == [
        Leg("asym", "orig", "alt", "period", partial=True),
        Leg("asym", "alt", "orig", "back_period", partial=True),
    ]
    assert plan.ends == ["orig"]


def test_a_leg_to_the_destination_ends_at_the_alternative_unless_od_names_a_destination():
    plan = plan_utilities(table_spec(["p.b * vd.asym"]))
    assert plan.legs == [Leg("asym", "via", "alt", "period", partial=True)] and plan.ends == ["via"]
    plan = plan_utilities(table_spec(["p.b * vd.asym"], od={**TABLE_OD, "dest": "chooser.dest_zone"}))
    assert plan.legs == [] and [ast.unparse(t) for t in plan.rows] == ["vd.asym"]  # the lot to the chooser's own zone


def test_a_leg_between_two_zones_of_the_chooser_is_a_row_value():
    plan = plan_utilities(table_spec(["p.b * ov.asym", "p.c * vo.asym"]))  # origin to lot and back: no alternative
    assert [ast.unparse(t) for t in plan.rows] == ["ov.asym", "vo.asym"] and plan.legs == [] and plan.ends == []


def test_what_the_plan_cannot_read_is_refused_with_its_text():
    with pytest.raises(NotPlanned, match="named alternatives"):
        plan_utilities(parse_spec({"model": "m", "unit": "tours", "alternatives": ["a", "b"], "utilities": [0, 1]}))
    with pytest.raises(NotPlanned, match="od: has no primary"):
        plan_utilities(table_spec(["p.b * dp.dist"], od={"orig": "chooser.home_zone", "period": "chooser.period"}))
    with pytest.raises(NotPlanned, match="a parameter inside"):  # a given is worked out once, whatever p holds
        plan_utilities(table_spec(["p.b * (where(chooser.x > 0, alt.cat, p.size) == 'a') * od.dist"]))


def test_text_in_a_mixed_value_is_refused():
    with pytest.raises(NotPlanned, match="text in a value"):  # the spec shows it
        plan_utilities(table_spec(["p.b * where(chooser.x > 0, dest.jobs, 'far')"]))


def test_text_compared_across_chooser_and_alternative_is_a_given_once_the_data_shows_it(ctx):
    model = table_model(["p.b * (chooser.kind == alt.cat)"], table="kinds", od={})
    plan = plan_utilities(model.spec)  # the spec alone cannot know that both are text
    assert plan.givens == []
    with pytest.raises(TextValue) as shown:
        utility_data(plan, Evaluator(model, ctx, ctx.table("tours")))
    assert "chooser.kind" in str(shown.value)
    again = plan_utilities(model.spec, shown.value.keys)  # the comparison is a given now
    assert [ast.unparse(t) for t in again.givens] == ["chooser.kind == alt.cat"] and again.rows == []
    utility_data(again, Evaluator(model, ctx, ctx.table("tours")))


def test_a_string_in_a_comparison_with_a_mixed_value_is_a_given():
    plan = plan_utilities(table_spec(["p.b * (where(chooser.x > 0, dest.kind, alt.cat) == 'a') * od.dist"]))
    assert [ast.unparse(t) for t in plan.givens] == ["where(chooser.x > 0, dest.kind, alt.cat) == 'a'"]
    assert plan.terms[0][1][0] == "mul"


# ---------------------------------------------------------------- the arrays, against the engine
@pytest.mark.parametrize("name", CASES)
def test_the_plan_gives_the_engines_utilities_on_every_row(ctx, name):
    model = table_model(CASES[name])
    plan, bound = same_as_engine(model, ctx)
    assert bound.J == 8


@pytest.mark.parametrize("name", CASES)
def test_the_plan_gives_the_engines_utilities_on_the_rows_each_chooser_drew(ctx, name):
    model = table_model(CASES[name])
    plan, bound = same_as_engine(model, ctx, drawn=drawn_rows(40, 8))
    assert bound.drawn is not None and bound.J == 4


def test_an_availability_rule_and_every_kind_of_value_together(ctx):
    utilities = [t for kind in CASES.values() for t in kind if "p.size" not in t]
    model = table_model(utilities, availability="dest.jobs > 1000 and not (chooser.x > 1.5 and od.dist > 10)")
    for drawn in (None, drawn_rows(40, 8, width=5)):
        plan, bound = same_as_engine(model, ctx, drawn=drawn)
        assert 0 < bound.avail.mean() < 1  # some alternatives are not available, some are


def test_a_leg_with_no_zone_is_nan_and_an_alternative_that_needs_it_is_unavailable(ctx):
    # tours with no lot read vd as NaN: "less than" is false, so only the CBD (zone 101) is left for them
    model = table_model(["p.b * vd.asym", "p.c * od.dist"], availability="vd.asym < 20 or dest.is_cbd == 1")
    for drawn in (None, drawn_rows(40, 8, width=5)):
        plan, bound = same_as_engine(model, ctx, drawn=drawn)
        no_lot = np.isnan(ctx.table("tours")["via"].to_numpy())
        assert (
            (~bound.avail[no_lot]).any()
            and bound.avail[no_lot].any()
            and (bound._accumulate()[0][no_lot][bound.avail[no_lot]] != 0).any()
        )


def test_the_plan_holds_nothing_that_names_the_model(ctx):
    utilities = ["p.b * dest.jobs", "p.c * od.dist"]
    a, b = (
        plan_utilities(table_spec(utilities, availability="dest.jobs > 1000", model=name)) for name in ("one", "other")
    )
    assert (a.model, b.model) == ("one", "other")
    left, right = vars(a).copy(), vars(b).copy()
    del left["model"], right["model"]
    for key in ("rows", "alts"):  # trees compare by identity: compare their text
        assert [ast.unparse(t) for t in left.pop(key)] == [ast.unparse(t) for t in right.pop(key)]
    assert left == right


def test_a_table_that_is_not_zones_has_values_per_row_and_no_skims(ctx):
    utilities = [
        "p.b * alt.price * chooser.x",
        "p.c * (alt.cat == 'a') * alt.weight",
        "p.b * where(chooser.kind == 'a', alt.price, 0)",
        "log(1 + alt.weight)",
    ]
    model = table_model(utilities, table="kinds", od={}, availability="alt.weight > 0.5")
    plan, bound = same_as_engine(model, ctx)
    assert plan.legs == [] and bound.J == 6
    same_as_engine(model, ctx, drawn=drawn_rows(40, 6, width=3))


def test_the_matrices_are_the_skims_own_and_one_part_is_made_for_each_pair_of_periods(ctx):
    model = table_model(["p.b * (od.dist + do.dist)"])
    plan = plan_utilities(model.spec)
    data = utility_data(plan, Evaluator(model, ctx, ctx.table("tours")))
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
    model = table_model(["p.b * dest.jobs", "p.c * od.dist"])
    plan = plan_utilities(model.spec)
    bound = Evaluator(model, ctx, ctx.table("tours"))
    data = utility_data(plan, bound)
    other = compile_model(model.spec, {**COEFS, "b": 9.0, "c": 4.0})
    changed = utility_coefficients(plan, other, bound)
    assert changed.coefs.shape == (1, 2) and list(changed.coefs[0]) == [9.0, 4.0]
    again = utility_data(plan, bound)  # the data does not read a coefficient
    assert np.array_equal(again.alt_values, data.alt_values) and np.array_equal(again.row_values, data.row_values)
    # and the new coefficients give the other model's utilities
    linear, _, _ = evaluate(plan, data, changed, bound.n, bound.J)
    assert np.allclose(linear, bind_tours(other, ctx, True)._accumulate()[0])


def test_coefficients_indexed_by_data_have_a_row_for_each_value(ctx):
    spec = table_spec(["p.b[chooser.purpose] * dest.jobs", "p.c * od.dist"])
    purposes = sorted(set(ctx.table("tours")["purpose"].cast(str).to_list()))
    table = pl.DataFrame(
        {"name": ["b"] * len(purposes), "index": purposes, "value": np.linspace(0.1, 0.5, len(purposes))}
    )
    model = compile_model(spec, pl.concat([table, pl.DataFrame({"name": ["c"], "index": [""], "value": [-0.2]})]))
    plan, bound = same_as_engine(model, ctx)
    coefs = utility_coefficients(plan, model, bound)
    assert coefs.coefs.shape == (len(purposes), 2) and len(set(coefs.group.tolist())) == len(purposes)


def test_a_combination_of_the_data_the_coefficients_are_indexed_by_is_worked_out_once_for_all_chunks(ctx, monkeypatch):
    spec = table_spec(["p.b[chooser.purpose] * dest.jobs", "p.c * od.dist"])
    tours = ctx.table("tours")
    purposes = sorted(set(tours["purpose"].cast(str).to_list()))
    table = pl.DataFrame(
        {"name": ["b"] * len(purposes), "index": purposes, "value": np.linspace(0.1, 0.5, len(purposes))}
    )
    coefficients = pl.concat([table, pl.DataFrame({"name": ["c"], "index": [""], "value": [-0.2]})])
    plan = plan_utilities(spec)

    def asked(model, rows):
        return utility_coefficients(plan, model, Evaluator(model, ctx, tours[rows]))

    whole = asked(compile_model(spec, coefficients), np.arange(tours.height))
    model = compile_model(spec, coefficients)
    half = tours.height // 2
    first, second = asked(model, np.arange(half)), asked(model, np.arange(half, tours.height))
    assert len(model._coef_rows[(tuple(plan.coefs), plan.index_refs, None)]) == len(purposes)
    for chunk, rows in ((first, np.arange(half)), (second, np.arange(half, tours.height))):  # as the one bind gave
        assert np.array_equal(chunk.coefs[chunk.group], whole.coefs[whole.group][rows])
    monkeypatch.setattr(Evaluator, "coef", lambda *a: pytest.fail("a kept row was worked out again"))
    again = asked(model, np.arange(half, tours.height))
    assert np.array_equal(again.coefs[again.group], second.coefs[second.group])


def test_a_via_end_with_no_zone_is_minus_one_and_a_missing_zone_elsewhere_is_an_error(ctx):
    model = table_model(["p.b * vd.asym", "p.c * od.dist"])
    plan = plan_utilities(model.spec)
    assert plan.ends == ["via", "orig"]
    data = utility_data(plan, Evaluator(model, ctx, ctx.table("tours")))
    no_lot = np.isnan(ctx.table("tours")["via"].to_numpy())
    assert no_lot.any() and (data.ends[no_lot, 0] == -1).all() and (data.ends[~no_lot, 0] >= 0).all()
    assert (data.ends[:, 1] >= 0).all()
    bad = ctx.table("tours").with_columns(home_zone=pl.lit(9999))
    with pytest.raises(DataError, match="not in skim zone system"):  # od.dist may not lack a zone, as in the engine
        utility_data(plan, Evaluator(model, ctx.with_table("tours", bad, "tour_id"), bad))


def test_no_choosers_no_parts(ctx):
    model = table_model(["p.b * dest.jobs", "p.c * od.dist"])
    bound = Evaluator(model, ctx, ctx.table("tours")[:0])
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
    spec = load_spec(folder / f"{name.removesuffix('_sample')}.yaml")
    spec = load_sample_spec(spec) if name.endswith("_sample") else spec
    assert spec.name == name
    plan = plan_utilities(spec)
    assert plan.terms and plan.coefs


@pytest.mark.parametrize("name, given", GIVENS.items())
def test_the_models_with_a_logsum_or_a_timetable_plan_with_them_as_givens(name, given):
    plan = plan_utilities(load_spec(MTC / f"{name}.yaml"))
    assert {ast.unparse(t) for t in plan.givens} == given
