"""Chooser tables in ActivitySim's shape (tours merged with persons and households)."""
import numpy as np
import polars as pl
from asim_mtc.inputs import period_of_hour


def merged(left: pl.DataFrame, right: pl.DataFrame, on: str) -> pl.DataFrame:
    keep = [c for c in right.columns if c == on or c not in left.columns]
    return left.join(right.select(keep), on=on, how="left")


def tour_purpose(tours: pl.DataFrame) -> pl.Expr:
    """ActivitySim's mode-choice segment: tour_type, but school tours of university students are 'univ'."""
    return (pl.when((pl.col("tour_type") == "school") & pl.col("is_university"))
            .then(pl.lit("univ")).otherwise(pl.col("tour_type")).alias("tour_purpose"))


def tours_for_mode(tours, persons, households, land_use):
    """ActivitySim merges tours with persons_merged (persons + households + home-zone land use)."""
    t = merged(merged(tours, persons, "person_id"), households, "household_id")
    t = merged(t, land_use.rename({"zone_id": "home_zone_id"}), "home_zone_id")
    t = t.with_columns(tour_purpose(t),
                       out_period=pl.Series(period_of_hour(t["start"].to_numpy())),
                       in_period=pl.Series(period_of_hour(t["end"].to_numpy())))
    return t
