"""Fractional (sample enumeration) chain, checked against micro-simulation.

The same four specs run two ways:
  fractional : weighted segments, branch / expected / aggregate, no random draws
  micro      : the same population as individuals, simulate at every step
"""

import time
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph import RandomStreams, compile_model, load_spec, od_matrices
from choicegraph.engine import BRANCH_ID
from toy_data import build_fractional_context, micro_population

HERE = Path(__file__).parent
CARS = {"cars_0": 0, "cars_1": 1, "cars_2": 2}
TOURS = {"none": 0, "one": 1, "two": 2}
KEYS = ["home_zone", "dest_zone", "alternative", "period"]

car = compile_model(load_spec(HERE / "specs/car_ownership.yaml"))
freq = compile_model(load_spec(HERE / "specs/tour_frequency.yaml"))
mode = compile_model(load_spec(HERE / "specs/tour_mode.yaml"))
dest = compile_model(load_spec(HERE / "specs/work_destination.yaml"), submodels={"tour_mode": mode})


def tours_from_segments(ctx):
    """Steps 1-2: car ownership branches, then expected work tours as weights."""
    seg = car.bind(ctx).branch(weight="w", into="cars", values=CARS)
    ctx = ctx.with_table("segments", seg, id_column=BRANCH_ID)
    tours = seg.with_columns(w=pl.col("w") * freq.bind(ctx).expected(TOURS))
    return ctx.with_table("tours", tours, id_column=BRANCH_ID)


def run_fractional(ctx):
    """NumPy reference path: branch on destination, then aggregate mode."""
    ctx = tours_from_segments(ctx)
    tours = dest.bind(ctx).branch(weight="w", into="dest_zone")
    ctx = ctx.with_table("tours", tours, id_column=BRANCH_ID)
    return mode.bind(ctx).aggregate(weight="w", by=KEYS), tours.height


def run_micro(ctx, seed):
    s = RandomStreams(seed)
    persons = ctx.table("segments").with_columns(cars=pl.Series(car.bind(ctx).choose(s)).replace_strict(CARS))
    ctx = ctx.with_table("segments", persons)
    n = pl.Series(freq.bind(ctx).choose(s)).replace_strict(TOURS).to_numpy()
    tours = persons[np.repeat(np.arange(persons.height), n)].with_columns(tour_id=pl.int_range(1, n.sum() + 1))
    ctx = ctx.with_table("tours", tours, id_column="tour_id")
    tours = tours.with_columns(dest_zone=pl.Series(dest.bind(ctx).choose(s)))
    ctx = ctx.with_table("tours", tours)
    tours = tours.with_columns(alternative=pl.Series(mode.bind(ctx).choose(s)))
    return tours.group_by(KEYS).agg(weight=pl.len().cast(pl.Float64)).sort(KEYS)


if __name__ == "__main__":
    frac_ctx = build_fractional_context()
    seg = frac_ctx.table("segments")
    print(f"population: {seg['w'].sum():,.0f} people in {seg.height} segments")

    t0 = time.perf_counter()
    frac, rows = run_fractional(frac_ctx)
    t_frac = time.perf_counter() - t0
    print(f"fractional: {frac['weight'].sum():,.1f} tours, {rows:,} rows at most, {t_frac:.2f}s")

    micro_ctx = micro_population(frac_ctx)
    t0 = time.perf_counter()
    runs = [run_micro(micro_ctx, seed).rename({"weight": f"run_{seed}"}) for seed in range(10)]
    t_micro = (time.perf_counter() - t0) / len(runs)
    print(f"micro:      {micro_ctx.table('segments').height:,} people, {t_micro:.2f}s per run")

    cells = frac.rename({"weight": "fractional"})
    for r in runs:
        cells = cells.join(r, on=KEYS, how="full", coalesce=True)
    cells = cells.fill_null(0.0).with_columns(micro_mean=pl.mean_horizontal([f"run_{s}" for s in range(10)]))

    print("\ntours by mode")
    print(
        cells.group_by("alternative")
        .agg(pl.col("fractional", "micro_mean", "run_0").sum().round(0))
        .sort("alternative")
    )

    def misallocated(col):
        return 0.5 * (cells[col] - cells["fractional"]).abs().sum() / cells["fractional"].sum()

    print("\nshare of tours in a different OD-mode-period cell from the fractional result:")
    print(f"  one micro run:          {misallocated('run_0'):.1%}")
    print(f"  mean of 10 micro runs:  {misallocated('micro_mean'):.1%}")

    am_car = od_matrices(frac, frac_ctx.skims.zone_ids, orig="home_zone", dest="dest_zone")[("car_driver", "AM")]
    print(f"\nAM car-driver matrix (fractional): {am_car.shape}, total {am_car.sum():,.1f}")
