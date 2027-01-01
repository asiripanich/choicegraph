"""How many people work in each zone: what is known of it, before the census's own count by small area is in.

- What the places on the map say: a school has more jobs than a cafe (`JOBS`). This is a guess, and it only shares out the rest.
- Within the City of Brisbane, how the council says its jobs are spread over suburbs (its estimate for 2026).
- For each of the region's eleven areas (SA4), how many of the region's workers had their workplace there on census day in 2021.

Each line is held to the one after it: the areas have the census's numbers, the suburbs of Brisbane the council's shares of them, and
the zones of a suburb what the map says. A run then sends the workers to these jobs by shadow prices, so only the shares count."""

from __future__ import annotations

import io
from pathlib import Path

import polars as pl

# How many offices a place of each kind is worth to those who look for a workplace: workplace_location fitted for
# all lines of work together, rounded
JOBS = {
    "offices": 1,
    "shops": 0.35,
    "food": 0.55,
    "health": 1.3,
    "personal": 0.1,
    "leisure": 0.3,
    "schools": 11,
    "colleges": 15,
}
AREAS = {
    "Brisbane - East": 301,
    "Brisbane - North": 302,
    "Brisbane - South": 303,
    "Brisbane - West": 304,
    "Brisbane Inner City": 305,
    "Gold Coast": 309,
    "Ipswich": 310,
    "Logan - Beaudesert": 311,
    "Moreton Bay - North": 313,
    "Moreton Bay - South": 314,
    "Sunshine Coast": 316,
}


def commutes(book: Path) -> pl.DataFrame:
    """How many workers live in one area (`home`) and have their workplace in another (`work`), on census day in 2021."""
    lines = book.read_bytes().decode("latin-1").replace("\r", "").split("\n")
    first = next(i for i, line in enumerate(lines) if "Brisbane - East," in line)
    table = pl.read_csv(io.StringIO("\n".join(lines[first:])), infer_schema=False, truncate_ragged_lines=True)
    home = table.columns[0]
    number = pl.col("workers").str.replace_all("[, ]", "").cast(pl.Float64)
    table = table.filter(pl.col(home).is_in(list(AREAS))).select(home, *AREAS)
    long = table.unpivot(index=home, variable_name="work", value_name="workers")
    return long.select(
        home=pl.col(home).replace_strict(AREAS), work=pl.col("work").replace_strict(AREAS), workers=number
    )


def council(book: Path) -> pl.DataFrame:
    """The jobs of each suburb of the City of Brisbane, as the council's model has them for 2026."""
    rows = pl.read_csv(book, infer_schema=False).rename(lambda c: c.lstrip("\ufeff"))
    return rows.group_by(suburb="sa2_name").agg(known=pl.col("sc2_2026").cast(pl.Float64).sum())


def make(zones: pl.DataFrame, to_work: pl.DataFrame, brisbane: pl.DataFrame) -> pl.DataFrame:
    """The zones with their `jobs`."""
    total = to_work.group_by(area="work").agg(workers=pl.col("workers").sum())
    table = zones.select("zone_id", "suburb", area=pl.col("sa2") // 1_000_000)
    table = table.with_columns(jobs=pl.sum_horizontal(zones[kind] * worth for kind, worth in JOBS.items()))
    # the council names suburbs as in 2011: the few that were split or named again since keep what the map says
    table = table.join(brisbane, on="suburb", how="left", maintain_order="left")
    known, suburb = pl.col("known").is_not_null(), ("area", "suburb")
    first = pl.when(pl.int_range(pl.len()).over(suburb) == 0).then("known")
    to_suburb = pl.col("jobs").filter(known).sum().over("area") * pl.col("known") / first.sum().over("area")
    table = table.with_columns(
        jobs=pl.when(known).then(pl.col("jobs") / pl.col("jobs").sum().over(suburb) * to_suburb).otherwise("jobs")
    )
    table = table.join(total, on="area", how="left", maintain_order="left")
    jobs = pl.col("jobs") / pl.col("jobs").sum().over("area") * pl.col("workers")
    return zones.with_columns(jobs=table.select(jobs.round(1)).to_series())
