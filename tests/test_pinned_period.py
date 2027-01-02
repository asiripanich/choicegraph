"""A skim named NAME__PERIOD (od.asym__IP) is that skim at that period, whatever the chooser's periods are.

ActivitySim's fixed-period lookups, od_skims[('SOV_TIME', 'MD')], are written this way, as the OMX file names
the matrix. The engine, the utility plan and the kernel all read it."""

import numpy as np
import polars as pl
import pytest

from choicegraph.engine import compile_model
from choicegraph.expression_values import Evaluator
from choicegraph.kernels.utility_plan import plan_utilities, utility_data
from choicegraph.spec import parse_spec
from choicegraph.spec_expressions import split_period
from kerneldata import COEFS, assert_same_bind, bind_both, table_context, table_model

pytestmark = pytest.mark.usefixtures("nan_is_compared")


@pytest.fixture(scope="module")
def ctx():
    return table_context()


OD = {"orig": "chooser.home_zone", "dest": "chooser.dest_zone"}
PERIOD = {"period": "chooser.period"}


def _spec(od, **x):
    """b * x, with an x for each alternative."""
    raw = {"model": "m", "unit": "tours", "od": od, "alternatives": [*x], "utilities": ["p.b * x"]}
    return parse_spec(raw | {"attributes": {alt: {"x": value} for alt, value in x.items()}})


def _to_zones(od, utilities, coefs):
    raw = {"model": "m", "unit": "tours", "od": od, "alternatives_from": "zones", "alternatives": ["zone"]}
    return compile_model(parse_spec(raw | {"utilities": utilities}), coefs)


def _at(ctx, name, period, orig, dest):
    """The skim at a period for each tour, from the matrix itself."""
    tours = ctx.table("tours")
    o = ctx.skims.positions(tours[orig].to_numpy())
    d = ctx.skims.positions(tours[dest].to_numpy())
    return np.asarray(ctx.skims.matrix(name, period))[o, d]


def test_the_period_is_what_follows_the_last_double_underscore():
    assert split_period("CAR_TIME__MD") == ("CAR_TIME", "MD")
    assert split_period("a__b__AM") == ("a__b", "AM")
    for name in ("CAR_TIME", "__AM", "CAR_TIME__"):
        assert split_period(name) == (name, None)


def test_a_pinned_skim_ignores_the_choosers_period(ctx):
    spec = _spec(OD | PERIOD, a="od.asym__IP", b="od.asym")
    U = compile_model(spec, {"b": 1.0}).bind(ctx).utilities()
    assert np.allclose(U[:, 0], _at(ctx, "asym", "IP", "home_zone", "dest_zone"))
    own = ctx.table("tours")["period"].cast(pl.Utf8).to_numpy()
    assert (own == "AM").any() and (own == "IP").any()
    am = _at(ctx, "asym", "AM", "home_zone", "dest_zone")
    assert np.allclose(U[:, 1], np.where(own == "AM", am, _at(ctx, "asym", "IP", "home_zone", "dest_zone")))


def test_every_leg_can_be_pinned_and_a_model_of_pinned_skims_needs_no_period(ctx):
    spec = _spec(OD, a="od.asym__AM + do.asym__IP", b="od_back.asym__IP - do_out.asym__AM")
    U = compile_model(spec, {"b": 1.0}).bind(ctx).utilities()
    out = _at(ctx, "asym", "AM", "home_zone", "dest_zone")
    back = _at(ctx, "asym", "IP", "dest_zone", "home_zone")
    assert np.allclose(U[:, 0], out + back)
    assert np.allclose(
        U[:, 1], _at(ctx, "asym", "IP", "home_zone", "dest_zone") - _at(ctx, "asym", "AM", "dest_zone", "home_zone")
    )


def test_destination_choice_reads_the_pinned_skim_to_each_destination(ctx):
    od = {"orig": "chooser.home_zone"} | PERIOD
    U = _to_zones(od, ["p.b * od.asym__IP", "p.b * do.asym__AM"], {"b": 1.0}).bind(ctx).utilities()
    tours = ctx.table("tours")
    o = ctx.skims.positions(tours["home_zone"].to_numpy())
    want = np.asarray(ctx.skims.matrix("asym", "IP"))[o, :] + np.asarray(ctx.skims.matrix("asym", "AM"))[:, o].T
    assert np.allclose(U, want)


def test_a_pinned_skim_the_store_lacks_is_reported(ctx):
    spec = _spec(OD | PERIOD, a="od.nope__IP + od.asym__NIGHT", b="od.asym__AM")
    problems = ctx.check(ctx.table("tours"), set(spec.requires()))
    assert any("od.nope__IP" in p and "no skim named 'nope'" in p for p in problems)
    assert any("od.asym__NIGHT" in p and "no period 'NIGHT'" in p for p in problems)
    assert not any("asym__AM" in p for p in problems)


# ---------------------------------------------------------------- the plan and the kernel
PINNED = {
    "only pinned": ["p.b * od.asym__IP", "p.c * (do.asym__AM + dest.jobs / 1000)"],
    "pinned with the choosers' own": ["p.b * (od.asym__IP + od.asym)", "p.c * do.asym__AM * do.asym"],
}


def test_a_model_of_pinned_legs_makes_one_part_and_the_fixed_matrices(ctx):
    model = table_model(PINNED["only pinned"])
    plan = plan_utilities(model.spec)
    data = utility_data(plan, Evaluator(model, ctx, ctx.table("tours")))
    assert len(data.parts) == 1 and len(data.parts[0].rows) == ctx.table("tours").height
    for leg, matrix in zip(plan.legs, data.parts[0].skims):
        assert leg.pinned is not None
        assert np.shares_memory(matrix, ctx.skims.matrix(leg.name, leg.pinned)) or np.array_equal(
            matrix, ctx.skims.matrix(leg.name, leg.pinned).T
        )


def test_pinned_legs_make_no_part_of_their_own_with_the_choosers_periods(ctx):
    model = table_model(PINNED["pinned with the choosers' own"])
    data = utility_data(plan_utilities(model.spec), Evaluator(model, ctx, ctx.table("tours")))
    tours = ctx.table("tours")
    pairs = set(zip(tours["period"].to_list(), tours["back_period"].to_list()))
    assert len(data.parts) == len(pairs)


@pytest.mark.parametrize("name", PINNED)
def test_the_kernel_gives_the_engines_utilities_with_pinned_legs(ctx, plain_utilities, name):
    assert_same_bind(*bind_both(table_model(PINNED[name]), ctx))


def test_a_pinned_leg_needs_no_od_period_in_the_plan(ctx, plain_utilities):
    model = _to_zones({"orig": "chooser.home_zone"}, ["p.b * od.asym__IP", "p.c * do.asym__AM"], COEFS)
    assert_same_bind(*bind_both(model, ctx))
