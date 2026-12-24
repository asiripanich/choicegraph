"""Return-leg skims: do.X is looked up at (dest, orig, back_period), od.X at (orig, dest, period)."""

import numpy as np
import pytest


from choicegraph import SpecError
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from toy_models import OD, expected_leg, leg_model, legs_context, skim_code


@pytest.fixture(scope="module")
def ctx():
    return legs_context()


def test_return_leg_reads_dest_to_orig_at_the_return_period(ctx):
    m = leg_model({"out": "od.asym", "back": "do.asym"})
    U = m.bind(ctx).utilities()
    assert np.array_equal(U[:, 0], expected_leg(ctx, "home_zone", "dest_zone", "period"))
    assert np.array_equal(U[:, 1], expected_leg(ctx, "dest_zone", "home_zone", "back_period"))


def test_round_trip_is_the_sum_of_both_legs(ctx):
    m = leg_model({"trip": "od.asym + do.asym", "zero": "0"})
    U = m.bind(ctx).utilities()
    expected = expected_leg(ctx, "home_zone", "dest_zone", "period") + expected_leg(
        ctx, "dest_zone", "home_zone", "back_period"
    )
    assert np.array_equal(U[:, 0], expected)


def test_return_leg_works_in_set_templates(ctx):
    spec = parse_spec(
        {
            "model": "rt",
            "unit": "tours",
            "od": OD,
            "alternatives": ["train", "bus"],
            "sets": {"pt": ["train", "bus"]},
            "attributes": {"for alt in pt": {"out": "od[alt].asym", "back": "do[alt].asym"}},
            "utilities": ["p.b * (out + 1000000 * back)"],
        }
    )
    U = compile_model(spec, {"b": 1.0}).bind(ctx).utilities()
    out = expected_leg(ctx, "home_zone", "dest_zone", "period")
    ret = expected_leg(ctx, "dest_zone", "home_zone", "back_period")
    for k, shift in enumerate((0.25, 0.5)):
        assert np.array_equal(U[:, k], (out + shift) + 1000000 * (ret + shift))


def test_missing_return_skim_is_reported(ctx):
    spec = parse_spec(
        {
            "model": "rt",
            "unit": "tours",
            "od": OD,
            "alternatives": ["a", "b"],
            "utilities": ["is_a * p.b * do.nope", "is_b * 0 * p.b"],
            "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}},
        }
    )
    problems = ctx.check(ctx.table("tours"), set(spec.requires()))
    assert any("do.nope" in p and "no skim named" in p for p in problems)


def test_destination_choice_reads_every_leg_for_each_destination(ctx):
    od = {"orig": "chooser.home_zone", "period": "chooser.period", "back_period": "chooser.back_period"}
    tours = ctx.table("tours")
    zones = ctx.skims.zone_ids
    pos = {z: k for k, z in enumerate(zones)}
    o = np.array([pos[z] for z in tours["home_zone"].to_list()])
    d = np.arange(len(zones))[None, :]
    period, back = tours["period"].to_numpy()[:, None], tours["back_period"].to_numpy()[:, None]
    expected = {
        "od": skim_code(o[:, None], d, period),
        "do": skim_code(d, o[:, None], back),
        "od_back": skim_code(o[:, None], d, back),
        "do_out": skim_code(d, o[:, None], period),
    }
    for ns, want in expected.items():
        spec = parse_spec(
            {
                "model": f"dest_{ns}",
                "unit": "tours",
                "alternatives_from": "zones",
                "od": od,
                "alternatives": ["zone"],
                "utilities": [f"p.b * {ns}.asym"],
            }
        )
        U = compile_model(spec, {"b": 1.0}).bind(ctx).utilities()
        assert np.array_equal(U, want), ns


def test_local_names_cannot_shadow_namespaces():
    for name in ("od", "do"):
        with pytest.raises(SpecError, match="not a valid attribute name"):
            parse_spec(
                {
                    "model": "m",
                    "unit": "tours",
                    "od": OD,
                    "alternatives": ["a"],
                    "attributes": {name: "od.asym"},
                    "utilities": ["p.b * od.asym"],
                }
            )
