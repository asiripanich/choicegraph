"""Steps on the vehicles table: initialize_vehicles and scale_operating_cost.

initialize_vehicles is ActivitySim's: one vehicles row per car each household owns.

A project lists it after auto ownership, which writes the households column of the number of cars:

    vehicles: [initialize_vehicles, vehicle_type_choice]

Each household with n cars gets vehicles numbered 1..n (vehicle_num), keyed
household_id * 10 + vehicle_num as in ActivitySim, linked to the household
(vehicles.household). Columns the project declares on vehicles beyond
vehicle_num start empty, for vehicle_type_choice to fill. The rows last for the
run.

scale_operating_cost is SANDAG ABM3's adjust_auto_operating_cost: after vehicle_type_choice, it
multiplies every vehicle's operating cost by one number, so that their mean is the cost per mile
the skims were built with:

    # models/scale_operating_cost.yaml
    with: {mean: 32.5}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import SpecError

from .tour_and_stop_generation import numbers

CARS = "auto_ownership"  # the households column auto_ownership's as: makes


def initialize_vehicles(ctx) -> None:
    hh = ctx.table("households")
    if CARS not in hh.columns:
        raise SpecError(f"initialize_vehicles reads households.{CARS}; run activitysim.auto_ownership first")
    n = hh[CARS].fill_null(0).cast(pl.Int64).to_numpy()
    if (n > 9).any():
        raise SpecError("initialize_vehicles keys vehicles household_id * 10 + vehicle_num, so at most 9 cars")
    parent = np.repeat(hh["household_id"].to_numpy(), n)
    if not parent.size:
        return
    num = numbers(n)
    df = pl.DataFrame({"vehicle_id": parent * 10 + num, "vehicle_num": num})
    if "weight" in hh.columns:
        df = df.with_columns(pl.Series("weight", np.repeat(hh["weight"].to_numpy(), n)))
    ctx.world.add_rows("vehicles", df, {"household": parent})


def scale_operating_cost(ctx) -> None:
    mean = ctx.options["mean"]  # checked by the step's options (steps.py)
    key = ctx.key("vehicles")
    cost = ctx.table("vehicles").select(key, "auto_operating_cost")
    known = cost["auto_operating_cost"].cast(pl.Float64)
    # each process of a run in blocks holds the vehicles of its households, perhaps none
    total, n = ctx.team.sum("operating costs of all vehicles", np.array([known.sum(), known.count()], dtype=float))
    if n:
        ctx.world.update("vehicles", cost.with_columns(pl.col("auto_operating_cost") * float(mean / (total / n))))
