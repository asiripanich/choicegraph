"""Python steps of the travel package."""

import numpy as np
import polars as pl


def make_tours(step):
    """One work tour per working person aged under 67.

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
    step.world.add("tours", tours)
    step.world.link("tours.person", keys, p["person_id"].to_numpy())


def accessibility(step):
    """Labour market access of each zone: the log of the sum of exp(mode
    logsum) over this year's work tours to it, from the choice log. A zone
    that many workers reach easily computes utilities for high, so the CBD comes out on top."""
    log = step.log.frame.filter(
        (pl.col("model") == "tour_mode") & (pl.col("year") == step.year) & (pl.col("run") == step.project.run_id)
    )
    per_tour = log.group_by("key").agg(pl.col("logsum").first(), pl.col("weight").sum())
    tours = step.table("tours").select(pl.col("tour_id").alias("key"), "dest_zone")
    t = per_tour.join(tours, on="key")
    m = t["logsum"].max()
    by_zone = t.group_by("dest_zone").agg(((pl.col("logsum") - m).exp() * pl.col("weight")).sum().alias("s"))
    by_zone = by_zone.with_columns(value=pl.col("s").log() + m)
    zones = step.table("zones").select(pl.col("zone_id").alias("key"))
    out = zones.join(by_zone.select(pl.col("dest_zone").alias("key"), "value"), on="key", how="left")
    out = out.with_columns(pl.col("value").fill_null(out["value"].min()), purpose=pl.lit("work"))
    step.publish("travel.logsum", out)


def assign(step):
    """A stand-in for a road assignment: driving to a zone takes 6 minutes, and 0.3
    more for each car arriving there in the period. A real project assigns the
    matrices to its road network here."""
    demand = step.matrices("demand")  # inside a loop: the average over the iterations so far
    with step.write_skims() as w:
        for cls, period in demand.keys():
            trips = demand.dense((cls, period))
            w.add("car_time", period, np.broadcast_to(6 + 0.3 * trips.sum(axis=0), trips.shape))
