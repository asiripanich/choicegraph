"""Shared table bookkeeping for the trip steps: trip rows, ids, merged chooser tables.

All of this is Python glue on Polars tables (creating rows, assigning ids, joining columns),
not choice modelling.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import choosers
from asim_mtc.inputs import period_of_hour

MAX_TRIPS_PER_LEG = 4  # ActivitySim: stops per leg (3) + 1; trip_id = tour_id * 8 + k
TRIP_COLUMNS = [
    "trip_id",
    "person_id",
    "household_id",
    "primary_purpose",
    "trip_num",
    "outbound",
    "trip_count",
    "destination",
    "origin",
    "failed",
    "tour_id",
]
STOP_ALTS = {f"{o}out_{i}in": (o, i) for o in range(4) for i in range(4)}


def primary_purpose(t: pl.DataFrame) -> pl.Expr:
    """stop_frequency preprocessor: tour_type, school -> univ for university students, atwork subtours -> atwork."""
    return (
        pl.when(pl.col("tour_category") == "atwork")
        .then(pl.lit("atwork"))
        .when((pl.col("tour_type") == "school") & pl.col("is_university"))
        .then(pl.lit("univ"))
        .otherwise(pl.col("tour_type"))
        .alias("primary_purpose")
    )


def tours_merged(tours, persons, households, lu) -> pl.DataFrame:
    """ActivitySim's tours_merged: tours + persons_merged (persons, households, home-zone land use)."""
    t = choosers.tours_for_mode(
        tours.drop([c for c in ("primary_purpose",) if c in tours.columns]), persons, households, lu
    )
    return t.with_columns(primary_purpose(t))


def trip_id(tour_id, outbound, trip_num):
    return (
        np.asarray(tour_id) * (2 * MAX_TRIPS_PER_LEG)
        + np.where(np.asarray(outbound), 0, MAX_TRIPS_PER_LEG)
        + np.asarray(trip_num)
    )


def initialize_from_tours(tours: pl.DataFrame) -> pl.DataFrame:
    """trip.initialize_from_tours: one row per trip from tours.stop_frequency ('<o>out_<i>in')."""
    t = tours.select(
        "tour_id", "person_id", "household_id", "primary_purpose", "origin", "destination", "stop_frequency"
    ).sort("tour_id")
    o = t["stop_frequency"].cast(pl.String).str.slice(0, 1).cast(pl.Int64) + 1
    i = t["stop_frequency"].cast(pl.String).str.slice(5, 1).cast(pl.Int64) + 1
    legs = pl.concat(
        [t.with_columns(outbound=pl.lit(True), trip_count=o), t.with_columns(outbound=pl.lit(False), trip_count=i)]
    )
    trips = legs.with_columns(trip_num=pl.int_ranges(1, pl.col("trip_count") + 1)).explode("trip_num")
    trips = trips.with_columns(
        destination=pl.when(pl.col("outbound")).then(pl.col("destination")).otherwise(pl.col("origin")),
        origin=pl.when(pl.col("outbound")).then(pl.col("origin")).otherwise(pl.col("destination")),
        failed=pl.lit(False),
    )
    trips = trips.with_columns(trip_id=pl.Series(trip_id(trips["tour_id"], trips["outbound"], trips["trip_num"])))
    return trips.select(TRIP_COLUMNS).sort("trip_id")


def trips_with_tours(trips: pl.DataFrame, tours_m: pl.DataFrame, cols) -> pl.DataFrame:
    """ActivitySim merges trips with (selected columns of) tours_merged on tour_id."""
    keep = ["tour_id"] + [c for c in cols if c not in trips.columns and c != "tour_id"]
    return trips.join(tours_m.select(keep), on="tour_id", how="left", maintain_order="left")


def period(hours) -> pl.Series:
    return pl.Series(period_of_hour(np.asarray(hours)))
