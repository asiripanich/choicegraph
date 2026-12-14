"""The two other direction x period legs (od_back, do_out), alt. columns and mixed-shape and/or.

ActivitySim's MTC tour mode choice charges bridge tolls on the outbound direction at the return
period and on the return direction at the outbound period, so it needs all four legs."""

import numpy as np
import pytest

from per_alternative import per_alternative

from choicegraph import SpecError, compile_model, parse_spec
from test_return_leg import OD, _expected, ctx  # noqa: F401  (fixture)


def _model(utilities, **extra):
    spec = parse_spec(
        {
            "model": "legs",
            "unit": "tours",
            "od": OD,
            "alternatives": list(utilities),
            **per_alternative({a: [u] for a, u in utilities.items()}),
            **extra,
        }
    )
    return compile_model(spec, {"b": 1.0})


def test_all_four_legs(ctx):
    m = _model(
        {"od": "p.b * od.asym", "do": "p.b * do.asym", "od_back": "p.b * od_back.asym", "do_out": "p.b * do_out.asym"}
    )
    U = m.bind(ctx).utilities()
    assert np.array_equal(U[:, 0], _expected(ctx, "home_zone", "dest_zone", "period"))
    assert np.array_equal(U[:, 1], _expected(ctx, "dest_zone", "home_zone", "back_period"))
    assert np.array_equal(U[:, 2], _expected(ctx, "home_zone", "dest_zone", "back_period"))
    assert np.array_equal(U[:, 3], _expected(ctx, "dest_zone", "home_zone", "period"))


def test_unknown_skim_on_a_new_leg_is_reported(ctx):
    m = _model({"a": "p.b * od_back.no_such_matrix", "b": "0 * p.b"})
    assert any("no_such_matrix" in p for p in ctx.check(ctx.table("tours"), m.spec.requires()))


def test_mixed_shape_and_or(ctx):
    # chooser column (n,) combined with a scalar comparison and an (n,) one: reduce must broadcast
    m = _model(
        {
            "a": "p.b * where(chooser.home_zone > 2 and 1 > 0 or chooser.dest_zone == 1, 1, 0)",
            "b": "p.b * where(chooser.home_zone > 2 and 1 > 0, 1, 0)",
            "c": "0 * p.b",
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
        _model({"a": "p.b * alt.anything", "b": "0 * p.b"}).bind(ctx).utilities()
