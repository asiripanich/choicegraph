"""Return-leg skims: do.X is looked up at (dest, orig, back_period), od.X at (orig, dest, period)."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from per_alternative import per_alternative

from choicegraph import SpecError, compile_model, load_spec, parse_spec  # noqa: E402
from choicegraph.data import DataContext, Skims  # noqa: E402
from choicegraph.fused import FusedSpecError, compile_fused  # noqa: E402
from toy_data import build_context  # noqa: E402

EX = ROOT / "examples"
OD = {
    "orig": "chooser.home_zone",
    "dest": "chooser.dest_zone",
    "period": "chooser.period",
    "back_period": "chooser.back_period",
}


def _code(i, j, period):
    """A value that tells origin, destination and period apart."""
    return 1000.0 * (period == "IP") + 100.0 * i + j


@pytest.fixture(scope="module")
def ctx():
    base = build_context(n_tours=600)
    zone_ids = base.skims.zone_ids
    Z = len(zone_ids)
    mats = dict(base.skims._m)
    i, j = np.meshgrid(np.arange(Z), np.arange(Z), indexing="ij")
    for period in ("AM", "IP"):
        mats[("asym", period)] = _code(i, j, period)
        mats[("train_asym", period)] = _code(i, j, period) + 0.25
        mats[("bus_asym", period)] = _code(i, j, period) + 0.5
    tours = base.table("tours")
    rng = np.random.default_rng(3)
    tours = tours.with_columns(back_period=pl.Series(rng.choice(["AM", "IP"], tours.height)).cast(pl.Categorical))
    ctx = DataContext({**base.tables, "tours": tours}, base.ids, base.relations, Skims(zone_ids, mats), base.zones)
    return ctx


def _model(ctx, utilities, **extra):
    spec = parse_spec(
        {
            "model": "rt",
            "unit": "tours",
            "od": OD,
            "alternatives": list(utilities),
            **per_alternative({a: [u] for a, u in utilities.items()}),
            **extra,
        }
    )
    return compile_model(spec, {"b": 1.0})


def _expected(ctx, orig_col, dest_col, period_col):
    tours = ctx.table("tours")
    o = ctx.skims.positions(tours[orig_col].to_numpy())
    d = ctx.skims.positions(tours[dest_col].to_numpy())
    p = tours[period_col].cast(pl.Utf8).to_numpy()
    return np.array([_code(a, b, c) for a, b, c in zip(o, d, p)])


def test_return_leg_reads_dest_to_orig_at_the_return_period(ctx):
    m = _model(ctx, {"out": "p.b * od.asym", "back": "p.b * do.asym"})
    U = m.bind(ctx).utilities()
    assert np.array_equal(U[:, 0], _expected(ctx, "home_zone", "dest_zone", "period"))
    assert np.array_equal(U[:, 1], _expected(ctx, "dest_zone", "home_zone", "back_period"))


def test_round_trip_is_the_sum_of_both_legs(ctx):
    m = _model(ctx, {"trip": "p.b * (od.asym + do.asym)", "zero": "0 * p.b"})
    U = m.bind(ctx).utilities()
    expected = _expected(ctx, "home_zone", "dest_zone", "period") + _expected(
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
    out = _expected(ctx, "home_zone", "dest_zone", "period")
    ret = _expected(ctx, "dest_zone", "home_zone", "back_period")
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
        "od": _code(o[:, None], d, period),
        "do": _code(d, o[:, None], back),
        "od_back": _code(o[:, None], d, back),
        "do_out": _code(d, o[:, None], period),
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


def test_kernel_refuses_return_leg_mode_models():
    mode = compile_model(
        parse_spec(
            {
                "model": "tour_mode",
                "unit": "tours",
                "od": OD,
                "alternatives": ["car", "pt"],
                "utilities": ["is_car * p.b * od.car_time", "is_pt * p.b * do.pt_ivt"],
                "attributes": {"car": {"is_car": 1}, "pt": {"is_pt": 1}},
            }
        ),
        {"b": -0.1},
    )
    dest = compile_model(
        load_spec(EX / "specs/work_destination.yaml"),
        submodels={"tour_mode": compile_model(load_spec(EX / "specs/tour_mode.yaml"))},
    )
    with pytest.raises(FusedSpecError, match=r"do\."):
        compile_fused(dest, mode)


# ---------------------------------------------------------------- old names
@pytest.mark.parametrize(
    "utility, old, new",
    [
        ("p.b * skim.asym", "skim", "od"),
        ("p.b * skim_back.asym", "skim_back", "do"),
    ],
)
def test_old_names_are_errors_that_name_the_new_one(utility, old, new):
    with pytest.raises(SpecError, match=rf"'{old}\.' was renamed; write '{new}\.'"):
        parse_spec(
            {
                "model": "m",
                "unit": "tours",
                "od": OD,
                "alternatives": ["a", "z"],
                "utilities": [utility, "0 * p.b"],
            }
        )


def test_old_names_are_errors_in_templates_and_refs():
    with pytest.raises(SpecError, match=r"'skim_back\.' was renamed; write 'do\.'"):
        parse_spec(
            {
                "model": "rt",
                "unit": "tours",
                "od": OD,
                "alternatives": ["train", "bus"],
                "sets": {"pt": ["train", "bus"]},
                "attributes": {"for alt in pt": {"both": "od[alt].asym + skim_back[alt].asym"}},
                "utilities": ["p.b * both"],
            }
        )
    with pytest.raises(SpecError, match=r"'skim\.' was renamed"):
        parse_spec(
            {
                "model": "rt",
                "unit": "tours",
                "od": {**OD, "dest": "skim.asym"},
                "alternatives": ["a", "z"],
                "utilities": ["is_a * p.b * od.asym", "is_z * 0 * p.b"],
                "attributes": {"a": {"is_a": 1}, "z": {"is_z": 1}},
            }
        )


def test_local_names_cannot_shadow_namespaces():
    for name in ("od", "do", "skim"):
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
