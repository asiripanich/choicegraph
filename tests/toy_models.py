"""Small models over the tables of toy_data.py: each leg of a round trip read from skims that name it, and a choice of a
destination, with the sampler and the mode choice it may read."""

import numpy as np
import polars as pl

from choicegraph.data import DataContext, Skims
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from toy_data import build_context

OD = {
    "orig": "chooser.home_zone",
    "dest": "chooser.dest_zone",
    "period": "chooser.period",
    "back_period": "chooser.back_period",
}


def skim_code(i, j, period):
    """A value that tells origin, destination and period apart."""
    return 1000.0 * (period == "IP") + 100.0 * i + j


def legs_context() -> DataContext:
    """toy_data's tables with skims whose values tell origin, destination and period apart, and a return period."""
    base = build_context(n_tours=600)
    zone_ids = base.skims.zone_ids
    Z = len(zone_ids)
    mats = dict(base.skims._m)
    i, j = np.meshgrid(np.arange(Z), np.arange(Z), indexing="ij")
    for period in ("AM", "IP"):
        mats[("asym", period)] = skim_code(i, j, period)
        mats[("train_asym", period)] = skim_code(i, j, period) + 0.25
        mats[("bus_asym", period)] = skim_code(i, j, period) + 0.5
    tours = base.table("tours")
    rng = np.random.default_rng(3)
    tours = tours.with_columns(back_period=pl.Series(rng.choice(["AM", "IP"], tours.height)).cast(pl.Categorical))
    return DataContext({**base.tables, "tours": tours}, base.ids, base.relations, Skims(zone_ids, mats), base.zones)


def leg_model(values, **extra):
    """One alternative per entry; its utility is b times the entry's expression (its own attribute x)."""
    spec = parse_spec(
        {
            "model": "rt",
            "unit": "tours",
            "od": OD,
            "alternatives": list(values),
            "attributes": {a: {"x": expr} for a, expr in values.items()},
            "utilities": ["p.b * x"],
            **extra,
        }
    )
    return compile_model(spec, {"b": 1.0})


def expected_leg(ctx, orig_col, dest_col, period_col):
    tours = ctx.table("tours")
    o = ctx.skims.positions(tours[orig_col].to_numpy())
    d = ctx.skims.positions(tours[dest_col].to_numpy())
    p = tours[period_col].cast(pl.Utf8).to_numpy()
    return np.array([skim_code(a, b, c) for a, b, c in zip(o, d, p)])


PLACE_OD = {"orig": "chooser.home_zone", "period": "chooser.period"}

PLACE = ["log(dest.jobs)", "p.b_dist * od.dist"]


def place_spec(utility, sample=None, logsums=None, method=None):
    raw = {
        "model": "place",
        "unit": "tours",
        "od": PLACE_OD,
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "utilities": utility,
    }
    if sample is not None:
        raw["sample"] = {"size": sample, "spec": "place_sample.yaml"} | ({"method": method} if method else {})
    if logsums:
        raw["logsums"] = logsums
    return parse_spec(raw)


def place_sampler():
    return compile_model(
        parse_spec(
            {
                "model": "place_sample",
                "unit": "tours",
                "od": PLACE_OD,
                "alternatives_from": "zones",
                "alternatives": ["zone"],
                "utilities": PLACE,
            }
        ),
        {"b_dist": -0.3},
    )


def mode_model():
    return compile_model(
        parse_spec(
            {
                "model": "mode",
                "unit": "tours",
                "od": {**PLACE_OD, "dest": "chooser.dest_zone"},
                "alternatives": ["walk", "car"],
                "utilities": ["is_walk * p.b_walk * od.dist", "is_car * p.b_time * od.car_time"],
                "attributes": {"walk": {"is_walk": 1}, "car": {"is_car": 1}},
            }
        ),
        {"b_walk": -1.0, "b_time": -0.1},
    )
