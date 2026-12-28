"""Group the households that are alike into segments: one row each, weighted by the households it stands for."""

from pathlib import Path

import polars as pl

# where the utility of car ownership bends in income (30, 75 and 125 thousand), and steps in between: inside a band the
# households are close enough to take their mean income
INCOME_EDGES = [0, 15_000, 30_000, 50_000, 75_000, 100_000, 125_000]


def segments(world, households: pl.DataFrame, inputs_dir: Path) -> pl.DataFrame:
    """One household of each segment, with the segment's size as its weight and its mean income. Its persons stay, so
    the model counts drivers and children as for any household; those of the other households go with them."""
    age = pl.col("age")
    people = (
        pl.read_csv(inputs_dir / "persons.csv")
        .group_by("household_id")
        .agg(
            drivers=(age >= 16).sum(),
            age_0_5=(age <= 5).sum(),
            age_5_15=age.is_between(5, 15).sum(),
            age_16_17=age.is_between(16, 17).sum(),
            age_18_24=age.is_between(18, 24).sum(),
            age_25_34=age.is_between(25, 34).sum(),
        )
    )
    # what auto_ownership's utility tells apart, and no more
    alike = [
        pl.col("home_zone_id"),
        pl.col("drivers").clip(1, 4),
        pl.col("num_workers").clip(upper_bound=3).alias("workers"),
        (pl.col("age_0_5") > 0).alias("young_children"),
        (pl.col("age_5_15") + pl.col("age_16_17") > 0).alias("school_children"),
        pl.col("age_16_17"),
        pl.col("age_18_24"),
        pl.col("age_25_34"),
        pl.sum_horizontal(pl.col("income") > edge for edge in INCOME_EDGES).alias("income_band"),
    ]
    return (
        households.join(people, on="household_id", how="left")
        .sort("household_id")
        .group_by(alike, maintain_order=True)
        .agg(
            pl.col(households.columns).exclude("home_zone_id", "income").first(),
            income=pl.col("income").clip(lower_bound=0).mean(),
            weight=pl.len().cast(pl.Float64),
        )
        .select(*households.columns, "weight")
    )
