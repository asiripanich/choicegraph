"""Steps on the vehicles table: initialize_vehicles and scale_operating_cost.

initialize_vehicles is ActivitySim's: one vehicles row per car each household owns.

A project lists it as a python step after auto ownership, naming the households
column that holds the number of cars:

    - python: vehicles.initialize_vehicles
      description: one vehicle per car each household owns, for the year

Each household with n cars gets vehicles numbered 1..n (vehicle_num), keyed
household_id * 10 + vehicle_num as in ActivitySim, linked to the household
(vehicles.household). Columns the project declares on vehicles beyond
vehicle_num start empty, for vehicle_type_choice to fill. The rows last for the
year, since next year's auto ownership makes them again.

scale_operating_cost is SANDAG ABM3's adjust_auto_operating_cost: after vehicle_type_choice, it
multiplies every vehicle's operating cost by one number, so that their mean is the cost per mile
the skims were built with:

    - python: vehicles.scale_operating_cost
      description: scale what a mile costs in each vehicle to the mean the skims assume
      reads: [vehicles]
      writes: [vehicles.auto_operating_cost]
      with: {mean: 32.5}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.spec import SpecError

CARS = "auto_ownership"  # the households column auto_ownership's as: makes


def initialize_vehicles(ctx) -> None:
    hh = ctx.table("households")
    if CARS not in hh.columns:
        raise SpecError(f"initialize_vehicles reads households.{CARS}; run activitysim.auto_ownership first")
    n = hh[CARS].fill_null(0).cast(pl.Int64).to_numpy()
    if (n > 9).any():
        raise SpecError("initialize_vehicles keys vehicles household_id * 10 + vehicle_num, so at most 9 cars")
    parent = np.repeat(hh["household_id"].to_numpy(), n)
    num = np.concatenate([np.arange(1, k + 1) for k in n]) if n.sum() else np.array([], dtype=np.int64)
    entity = ctx.project.declarations.entities["vehicles"]
    df = pl.DataFrame({"vehicle_id": parent * 10 + num, "vehicle_num": num})
    weight = np.repeat(hh["weight"].to_numpy(), n) if "weight" in hh.columns else None
    for a in entity.attrs:  # filled later, by vehicle_type_choice
        if a not in df.columns:
            df = df.with_columns(pl.lit(None).alias(a))
    if weight is not None:
        df = df.with_columns(pl.Series("weight", weight))
    if not df.height:
        return
    ctx.world.add("vehicles", df, ctx.year)
    ctx.world.link("vehicles.household", df["vehicle_id"].to_numpy(), parent, ctx.year)
    ctx.world.remove("vehicles", df["vehicle_id"].to_numpy(), ctx.year + 1)


def scale_operating_cost(ctx) -> None:
    mean = (ctx.step.options.get("with") or {}).get("mean")
    if not isinstance(mean, int | float) or mean <= 0:
        raise SpecError(f"{ctx.package.name}.vehicles.scale_operating_cost: with: needs mean:, above 0")
    key = ctx.project.declarations.entities["vehicles"].key
    cost = ctx.table("vehicles").select(key, "auto_operating_cost")
    if cost.height:
        scaled = pl.col("auto_operating_cost") * (mean / pl.col("auto_operating_cost").mean())
        ctx.world.update("vehicles", cost.with_columns(scaled), ctx.year)
