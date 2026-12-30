"""The parents of each child and the zones where they work, for the choice of a school."""

from __future__ import annotations

import polars as pl

PARENT = 31  # years older than the child, about, as in school_runs.py
YOUNGEST, OLDEST = 15, 50  # years older than the child: a parent, and no brother, sister or grandparent


def work_zones(step, pupils: pl.DataFrame) -> pl.DataFrame:
    """The zones where the parents of each child under 18 work, `work_1` and `work_2`: the same one twice where one parent has a workplace,
    and the home's where none has (`parent_works` is false). `teaches_1` and `teaches_2` are those of parents who work in education, -1 for none.

    Parents are the adults of the home from 15 to 50 years older than the child, at most two, the nearest to 31 years. The survey says who
    is whose child: 99 of 100 adults found this way are parents. `known_workplace` is in a run the one that the model chose, and in the
    survey the one whose address is known (entities.yaml of each)."""
    people = step.table("persons").select(
        "person_id", "household", "age", home="home_zone_id", work="known_workplace", teaches=pl.col("industry") == "education"
    )  # fmt: skip
    kids = people.filter(pl.col("age") < 18).select("household", kid="person_id", kid_age="age")
    pairs = kids.join(people.filter(pl.col("age") >= 18), on="household")
    pairs = pairs.with_columns(older=pl.col("age") - pl.col("kid_age"))
    pairs = pairs.filter(pl.col("older").is_between(YOUNGEST, OLDEST))
    pairs = (
        pairs.sort("kid", (pl.col("older") - PARENT).abs(), "person_id").group_by("kid", maintain_order=True).head(2)
    )
    pairs = pairs.filter(pl.col("work").is_not_null())
    school = pl.when("teaches").then("work")
    works = pairs.group_by(person_id="kid", maintain_order=True).agg(
        parent_works=pl.lit(True), work_1=pl.col("work").first(), work_2=pl.col("work").last(),
        teaches_1=school.first(), teaches_2=school.last(),
    )  # fmt: skip
    out = pupils.select("person_id").join(works, on="person_id", how="left", maintain_order="left")
    out = out.join(people.select("person_id", "home"), on="person_id", how="left", maintain_order="left")
    return out.select(
        "person_id", pl.col("parent_works").fill_null(False), pl.col("work_1", "work_2").fill_null(pl.col("home")),
        pl.col("teaches_1", "teaches_2").fill_null(-1),
    )  # fmt: skip
