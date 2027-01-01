"""ActivitySim's summarize: the distances its preprocessor works out for each trip, and
the summaries summaries.yaml cannot say (ratios by zone and rank-based quantiles). Those take the
summaries they are worked out from (`summaries:` in summaries.yaml), which a run in blocks adds up block by
block, rather than the trips and persons tables.

    # models/trip_distances.yaml
    with:
      columns:
        auto_distance:                        # skim by trip mode; other modes get 0
          DRIVEALONEFREE: SOV_DIST
          DRIVE_LOC: [DRV_LOC_WLK_DDIST, 0.01]  # [skim, what to multiply it by]

The step writes each column on the trips and reads the skims its columns name.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import polars as pl

from choicegraph.extend import Declarations, StepContext
from choicegraph.extensions.activitysim import settings  # not from .: a project loads this file by itself

SAYS = "columns: (new trips column: {trip mode: skim, or [skim, what to multiply it by]})"  # trip_distances' with:


def skim_of(given: object) -> str | None:
    """The skim a trip_distances mode names (`SOV_DIST` or `[SOV_DIST, 0.01]`), or None when it is neither."""
    if isinstance(given, str) and given:
        return given
    if isinstance(given, list) and len(given) == 2 and isinstance(given[0], str) and isinstance(given[1], int | float):
        return given[0]
    return None


def skims_of(options: dict) -> list[str]:
    """The skims trip_distances reads, each once, in the order its columns name them."""
    return list(dict.fromkeys(str(skim_of(s)) for by_mode in options["columns"].values() for s in by_mode.values()))


def check(options: dict, decl: Declarations, known: Callable[[str], set[str]] | None = None) -> list[str]:
    """What check says about the settings: whether the trips can have the modes the columns name."""
    have = decl.labels_of("trips", "trip_mode") or []
    return [
        wrong
        for column, by_mode in options["columns"].items()
        for wrong in settings.not_among(f"columns: {column}:", by_mode, have, "a mode of the trips")
        if have
    ]


def trip_distances(step: StepContext) -> None:
    """Each trip's distance by its mode, from the skim of its period, origin to destination."""
    columns = step.options["columns"]  # checked by the step's options (steps.py)
    trips = step.table("trips")
    modes = trips["trip_mode"].cast(pl.String).to_numpy()
    orig, dest = trips["origin"].to_numpy(), trips["destination"].to_numpy()
    periods = trips["depart_period"].cast(pl.String).to_numpy()
    out = {}
    for column, by_mode in columns.items():
        values = np.zeros(trips.height)
        for mode, skim in by_mode.items():
            name, factor = skim if isinstance(skim, list) else (skim, 1.0)
            rows = np.flatnonzero(modes == mode)
            if len(rows):
                values[rows] = factor * step.skims.lookup(str(name), orig[rows], dest[rows], periods[rows])
        out[str(column)] = values
    step.attach("trips", trips.select("trip_id").with_columns([pl.Series(c, v) for c, v in out.items()]))


def vmt_per_capita(total_vmt: pl.DataFrame, persons_count: pl.DataFrame) -> pl.DataFrame:
    return pl.DataFrame({"vmt_per_capita": [total_vmt["sum"][0] / persons_count["count"][0]]})


def _per_capita_by(zone: str, vmt: pl.DataFrame, persons: pl.DataFrame) -> pl.DataFrame:
    """Each zone's auto distance, of the trips of the people it is the `zone` of, per
    such person, from the summaries of both by zone. People with no such zone (-1 as their workplace) are one row."""
    clean = pl.when(pl.col(zone) > 0).then(pl.col(zone)).otherwise(-1).cast(pl.Int64).alias(zone)
    people = persons.select(clean, "count").group_by(zone).agg(pl.col("count").sum().alias("persons"))
    vmt = vmt.select(clean, "sum").group_by(zone).agg(pl.col("sum").sum().alias("vmt"))
    return (
        people.join(vmt, on=zone, how="left")
        .select(zone, (pl.col("vmt").fill_null(0.0) / pl.col("persons")).alias("vmt_per_capita"))
        .sort(zone)
    )


def vmt_per_capita_by_home_taz(vmt_by_home_zone: pl.DataFrame, persons_by_home_zone: pl.DataFrame) -> pl.DataFrame:
    return _per_capita_by("home_zone_id", vmt_by_home_zone, persons_by_home_zone)


def vmt_per_capita_by_work_taz(vmt_by_work_zone: pl.DataFrame, persons_by_work_zone: pl.DataFrame) -> pl.DataFrame:
    return _per_capita_by("workplace_zone_id", vmt_by_work_zone, persons_by_work_zone)


def _quantile(df: pl.DataFrame, value: str, n: int) -> pl.DataFrame:
    """df with `quantile`, 1 (lowest) to n: pandas qcut of the values' ranks, ties in
    zone order, so that many equal values can fall in different quantiles. As in
    ActivitySim, only the quantiles that hold a value are numbered, so with fewer values
    than n the numbers run from 1 without gaps."""
    zone = df.columns[0]
    df = df.sort(value, zone, nulls_last=True)
    count = df.height - df[value].null_count()
    edges = 1 + (count - 1) * np.arange(1, n + 1) / n
    rank = np.arange(1, count + 1)
    held = np.unique(np.searchsorted(edges, rank, side="left"), return_inverse=True)[1]
    quantile = [int(q) + 1 for q in held] + [None] * (df.height - count)
    return df.with_columns(pl.Series("quantile", quantile, dtype=pl.Int64)).sort(zone)


def vmt_per_capita_by_home_taz_quintiles(
    vmt_by_home_zone: pl.DataFrame, persons_by_home_zone: pl.DataFrame
) -> pl.DataFrame:
    by_zone = vmt_per_capita_by_home_taz(vmt_by_home_zone, persons_by_home_zone)
    return _quantile(by_zone, "vmt_per_capita", 5).drop("vmt_per_capita")


def taz_population_density_quintiles(zones: pl.DataFrame) -> pl.DataFrame:
    density = zones.select("zone_id", (pl.col("TOTPOP") / pl.col("TOTACRE")).alias("density"))
    return _quantile(density, "density", 5).drop("density")


def low_income_share_by_taz_deciles(
    low_income_persons_by_home_zone: pl.DataFrame, persons_by_home_zone: pl.DataFrame
) -> pl.DataFrame:
    """Home zones by the decile of their share of people in households under $50,000;
    a zone with none of them has no decile."""
    low = low_income_persons_by_home_zone.select("home_zone_id", pl.col("count").alias("low"))
    share = persons_by_home_zone.join(low, on="home_zone_id", how="left", nulls_equal=True)
    share = share.select(
        "home_zone_id", pl.when(pl.col("low") > 0).then(pl.col("low") / pl.col("count")).alias("share")
    )
    return _quantile(share, "share", 10).drop("share")


def tours_per_household(person_tours: pl.DataFrame, households_count: pl.DataFrame) -> pl.DataFrame:
    """Person tours per household: a joint tour counts each participant."""
    return pl.DataFrame({"tours_per_household": [person_tours["sum"][0] / households_count["count"][0]]})


def trips_per_household(person_trips: pl.DataFrame, households_count: pl.DataFrame) -> pl.DataFrame:
    """Person trips per household: a joint trip counts each participant."""
    return pl.DataFrame({"trips_per_household": [person_trips["sum"][0] / households_count["count"][0]]})
