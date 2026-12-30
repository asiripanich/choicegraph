"""The parents of each child and where they work, for the choice of a school."""

from __future__ import annotations

import polars as pl

PARENT = 31  # years older than the child, about (the same as in school_runs)
YOUNGEST, OLDEST = 15, 50  # years older than the child: brothers, sisters and grandparents are not parents


def work_zones(step, pupils: pl.DataFrame) -> pl.DataFrame:
    """The zones where the parents of each child under 18 work, blank where a parent has none. The parents are the adults of the home
    from 15 to 50 years older than the child, at most two, the nearest to 31 years. In the survey's homes that say who is whose child,
    99 of 100 of those picked are parents. `known_workplace` is the column that both a run and the survey have (entities.yaml)."""
    people = step.table("persons").select("person_id", "household", "age", "sex", "industry", work="known_workplace")
    kids = people.filter(pl.col("age") < 18).select("household", kid="person_id", kid_age="age")
    adults = people.filter(pl.col("age") >= 18)
    pairs = kids.join(adults, on="household").with_columns(older=pl.col("age") - pl.col("kid_age"))
    pairs = pairs.filter(pl.col("older").is_between(YOUNGEST, OLDEST))
    pairs = pairs.sort("kid", (pl.col("older") - PARENT).abs(), "person_id")
    pairs = pairs.with_columns(nth=pl.int_range(1, pl.len() + 1).over("kid")).filter(pl.col("nth") <= 2)
    of = lambda n, column: pl.col(column).filter(pl.col("nth") == n).first()
    found = pairs.group_by(person_id="kid").agg(
        p1_work=of(1, "work"), p2_work=of(2, "work"), p1_mother=of(1, "sex") == 2, p2_mother=of(2, "sex") == 2,
        p1_teaches=of(1, "industry") == "education", p2_teaches=of(2, "industry") == "education",
    )  # fmt: skip
    out = pupils.select("person_id").join(found, on="person_id", how="left", maintain_order="left")
    return out.with_columns(pl.col("^p[12]_(mother|teaches)$").fill_null(False))
