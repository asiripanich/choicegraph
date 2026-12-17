"""The project's own steps: plain Python on Polars tables (see docs/models/steps.md)."""

import polars as pl


def cars_per_worker(households: pl.DataFrame) -> pl.DataFrame:
    """Cars per worker, after auto ownership has run. A household with no workers divides by one."""
    return households.select(
        "household_id",
        cars_per_worker=pl.col("auto_ownership") / pl.max_horizontal(pl.col("num_workers"), 1),
    )


def car_sufficiency(households: pl.DataFrame) -> pl.DataFrame:
    """How many households have no car, fewer cars than workers, or enough cars."""
    group = (
        pl.when(pl.col("auto_ownership") == 0)
        .then(pl.lit("no car"))
        .when(pl.col("cars_per_worker") < 1)
        .then(pl.lit("fewer cars than workers"))
        .otherwise(pl.lit("enough cars"))
    )
    return households.group_by(group.alias("group")).agg(households=pl.len()).sort("group")


def av_ownership(households: pl.DataFrame) -> pl.DataFrame:
    """How many households own an autonomous vehicle, and their share (the kind av.target_share aims for the step's target)."""
    owns = households.group_by(pl.col("av_ownership").alias("owns_av")).agg(households=pl.len()).sort("owns_av")
    return owns.with_columns(share=pl.col("households") / pl.col("households").sum())
