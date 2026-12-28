"""What a run counts that its summaries can't write as a share or a mean of one table."""

from __future__ import annotations

import polars as pl


def trips_for(persons: pl.DataFrame, tours: pl.DataFrame, trips: pl.DataFrame) -> pl.DataFrame:
    """Trips a person a day, by what they are for. What several do together is counted apart, once for all of them. A business call
    counts as work, as in the survey. With a `weight` in persons, each stands for so many."""
    weight = pl.col("weight") if "weight" in persons.columns else pl.lit(1.0)
    people = persons.filter(pl.col("cdap_activity").is_not_null()).select(person="person_id", weight=weight)
    of = tours.select("person", "tour_category", tour="tour_id")
    kind = (
        pl.when(pl.col("tour_category") == "joint")
        .then(pl.lit("together"))
        .otherwise(pl.col("purpose").replace("business", "work"))
    )
    made = trips.select("tour", "purpose").join(of, on="tour").join(people, on="person").with_columns(purpose=kind)
    return made.group_by("purpose").agg(trips=pl.col("weight").sum() / people["weight"].sum()).sort("purpose")
