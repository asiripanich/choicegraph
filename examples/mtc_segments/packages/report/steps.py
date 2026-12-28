"""The report of the run: what the probabilities of the segments add up to in each zone."""

import polars as pl


def count_cars(step):
    """The log holds a row for each segment and number of cars; its weight is households x probability."""
    chosen = step.log.choices("car_ownership", columns=["key", "option", "weight"])
    homes = step.table("households").select(pl.col("household_id").alias("key"), zone="home_zone_id")
    total = (
        chosen.join(homes, on="key")
        .group_by("zone", cars=pl.col("option").cast(pl.Int64))
        .agg(pl.col("weight").sum())
        .sort("zone", "cars")
    )
    rows = total.select(car_ownership_id=pl.col("zone") * 10 + pl.col("cars"), cars="cars", weight="weight")
    step.world.add_rows("car_ownership", rows, {"zone": total["zone"]})
