"""Python steps of the housing package."""

import polars as pl


def vacant_dwellings(households: pl.DataFrame, zones: pl.DataFrame) -> pl.DataFrame:
    """Dwellings not occupied by households that stay (a table step: a table of this run only,
    since zones do not declare vacant_dwellings)."""
    stay = households.filter(~pl.col("moving"))
    used = stay.group_by(pl.col("home_zone").alias("zone_id")).agg(pl.col("weight").sum().alias("used"))
    z = zones.join(used, on="zone_id", how="left").with_columns(pl.col("used").fill_null(0.0))
    return z.select("zone_id", (pl.col("dwellings") - pl.col("used")).clip(0).alias("vacant_dwellings"))
