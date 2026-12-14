"""Python steps of the demography package: what a choice changes in the world."""

import numpy as np
import polars as pl


def deaths(step, result):
    died = result.options == result.labels.index("die")
    if died.any():
        step.world.remove("persons", result.keys[died], step.year + 1)


def births(step, result):
    born = result.options == result.labels.index("birth")
    if not born.any():
        return
    mothers = step.table("persons").filter(pl.col("person_id").is_in(pl.Series(result.keys[born]).implode()))
    keys = step.world.new_keys("persons", mothers.height)
    babies = pl.DataFrame(
        {
            "person_id": keys,
            "birth_year": np.full(mothers.height, step.year + 1),
            "female": step.draw("female", keys) < 0.49,
            "has_licence": np.zeros(mothers.height, bool),
            "worker": np.zeros(mothers.height, bool),
            "weight": mothers["weight"].to_numpy(),
        }
    )
    cols = [c for c in babies.columns if c in step.world.decl.entities["persons"].columns]
    step.world.add("persons", babies.select(cols), step.year + 1)
    step.world.link("persons.household", keys, mothers["household"].to_numpy(), step.year + 1)


def start_work(step):
    p = step.table("persons").filter((pl.col("age") == 22) & ~pl.col("worker"))
    if not p.height:
        return
    joins = step.draw("start_work", p["person_id"]) < 0.8
    licence = step.draw("licence", p["person_id"]) < 0.85
    upd = p.select("person_id").with_columns(worker=pl.Series(joins), has_licence=pl.Series(licence))
    step.world.update("persons", upd, step.year)


def vacant_dwellings(households: pl.DataFrame, zones: pl.DataFrame) -> pl.DataFrame:
    """Dwellings not occupied by households that stay (a table step: this year only,
    since zones do not declare vacant_dwellings)."""
    stay = households.filter(~pl.col("moving"))
    used = stay.group_by(pl.col("home_zone").alias("zone_id")).agg(pl.col("weight").sum().alias("used"))
    z = zones.join(used, on="zone_id", how="left").with_columns(pl.col("used").fill_null(0.0))
    return z.select("zone_id", (pl.col("dwellings") - pl.col("used")).clip(0).alias("vacant_dwellings"))
