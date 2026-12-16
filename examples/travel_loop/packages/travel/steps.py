"""Python steps of the travel package."""

import numpy as np
import polars as pl


def make_tours(step):
    """One work tour per working person aged under 67, alive for this year only.

    In a fractional run the persons are weighted segments, and each tour row
    carries its person's weight.
    """
    p = step.table("persons").filter(
        pl.col("worker") & (pl.col("age") < 67) & pl.col("work_zone").is_not_null() & pl.col("household").is_not_null()
    )
    if not p.height:
        return
    keys = step.new_keys("tours", p["person_id"])  # the person's key and the tour's number: the same in every run
    am = step.draw("period", p["person_id"]) < 0.7
    tours = pl.DataFrame(
        {
            "tour_id": keys,
            "purpose": np.full(p.height, "work"),
            "period": np.where(am, "AM", "IP"),
            "weight": p["weight"].to_numpy(),
        }
    )
    step.world.add("tours", tours, step.year)
    step.world.link("tours.person", keys, p["person_id"].to_numpy(), step.year)
    step.world.remove("tours", keys, step.year + 1)  # tours last one year


def assign(step):
    """A stand-in for a road assignment: driving to a zone takes 6 minutes, and 0.3
    more for each car arriving there in the period. A real project assigns the
    matrices to its road network here."""
    demand = step.matrices("demand")  # inside a loop: the average over the iterations so far
    with step.write_skims() as w:
        for cls, period in demand.keys():
            trips = demand.dense((cls, period))
            w.add("car_time", period, np.broadcast_to(6 + 0.3 * trips.sum(axis=0), trips.shape))
