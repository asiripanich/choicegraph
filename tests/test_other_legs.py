"""The two other direction x period legs (od_back, do_out), alt. columns and mixed-shape and/or.

ActivitySim's MTC tour mode choice charges bridge tolls on the outbound direction at the return
period and on the return direction at the outbound period, so it needs all four legs."""

import numpy as np
import pytest

from choicegraph import SpecError
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from toy_models import expected_leg, leg_model, legs_context


@pytest.fixture(scope="module")
def ctx():
    return legs_context()


def test_all_four_legs(ctx):
    m = leg_model({"od": "od.asym", "do": "do.asym", "od_back": "od_back.asym", "do_out": "do_out.asym"})
    U = m.bind(ctx).utilities()
    assert np.array_equal(U[:, 0], expected_leg(ctx, "home_zone", "dest_zone", "period"))
    assert np.array_equal(U[:, 1], expected_leg(ctx, "dest_zone", "home_zone", "back_period"))
    assert np.array_equal(U[:, 2], expected_leg(ctx, "home_zone", "dest_zone", "back_period"))
    assert np.array_equal(U[:, 3], expected_leg(ctx, "dest_zone", "home_zone", "period"))


def test_unknown_skim_on_a_new_leg_is_reported(ctx):
    m = leg_model({"a": "od_back.no_such_matrix", "b": "0"})
    assert any("no_such_matrix" in p for p in ctx.check(ctx.table("tours"), m.spec.requires()))


def test_mixed_shape_and_or(ctx):
    # chooser column (n,) combined with a scalar comparison and an (n,) one: reduce must broadcast
    m = leg_model(
        {
            "a": "where(chooser.home_zone > 2 and 1 > 0 or chooser.dest_zone == 1, 1, 0)",
            "b": "where(chooser.home_zone > 2 and 1 > 0, 1, 0)",
            "c": "0",
        }
    )
    U = m.bind(ctx).utilities()
    t = ctx.table("tours")
    h, d = t["home_zone"].to_numpy(), t["dest_zone"].to_numpy()
    assert np.array_equal(U[:, 0], ((h > 2) | (d == 1)).astype(float))
    assert np.array_equal(U[:, 1], (h > 2).astype(float))


def test_alt_reads_the_alternatives_table(ctx):
    col = [c for c in ctx.table("zones").columns if c != "zone_id"][0]

    def dest_model(expr):
        spec = parse_spec(
            {
                "model": "d",
                "unit": "tours",
                "alternatives_from": "zones",
                "od": {"orig": "chooser.home_zone"},
                "alternatives": ["zone"],
                "utilities": [expr],
            }
        )
        return compile_model(spec, {"b": 1.0}).bind(ctx).utilities()

    assert np.array_equal(dest_model(f"p.b * alt.{col}"), dest_model(f"p.b * dest.{col}"))


def test_alt_needs_alternatives_from(ctx):
    with pytest.raises(SpecError, match="alternatives_from"):
        leg_model({"a": "alt.anything", "b": "0"}).bind(ctx).utilities()
