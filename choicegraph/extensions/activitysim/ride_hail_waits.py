"""Random ride-hail waits (SANDAG ABM3's mode choice preprocessors).

ABM3 draws each tour's and trip's wait for a taxi or a ride-hail car from a lognormal
distribution whose mean depends on how dense the zone is. ride_hail_draws makes the
standard normal draws, one per chooser and end of the trip, and the spec turns them
into minutes with each zone's own distribution. One draw serves every destination a
chooser weighs, so destinations differ by their zones and not by luck:

    prepare:
      python: ride_hail_waits.ride_hail_draws
      adds: [orig_taxi_draw, dest_taxi_draw, orig_tnc_draw, dest_tnc_draw]

A spec that uses tour mode choice for its logsum needs the same block.
"""

from __future__ import annotations

import numpy as np
import polars as pl

COLUMNS = ("orig_taxi_draw", "dest_taxi_draw", "orig_tnc_draw", "dest_tnc_draw")


def ride_hail_draws(ctx, choosers: pl.DataFrame) -> pl.DataFrame:
    key = next(c for c in choosers.columns if c in {e.key for e in ctx.declarations.entities.values()})
    ids = choosers[key]

    def normal(name: str) -> np.ndarray:  # Box-Muller, from two keyed uniform draws
        u1, u2 = (ctx.draw(f"{ctx.step.label}.{name}.{part}", ids) for part in "ab")
        return np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2)

    return pl.DataFrame({key: ids, **{name: normal(name) for name in COLUMNS}})
