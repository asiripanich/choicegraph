"""Which homes are houses, townhouses and flats.

The census counts the dwellings of each kind by area, and not who lives in them. The survey says who does: 1 in 9 of those who live
alone have a flat, and few families. So each zone's homes are shared over the census's dwellings there, by the survey's odds for a home
like that: how many people it has, and whether children or people of 65 and older are among them.

The survey's own answer for a home is not taken along: it hears from few homes in flats, and the newest file mixes two questions in this
column."""

from __future__ import annotations

import numpy as np
import polars as pl

KINDS = "house", "townhouse", "flat"
ROUNDS = 50  # until each zone has the census's share of each kind: far more than it needs


def like(homes: pl.DataFrame, people: pl.DataFrame) -> pl.DataFrame:
    """`homes` with the group of each, `like`: what the kind of its dwelling goes with."""
    age = pl.col("age")
    who = people.group_by("household_id").agg(child=(age < 18).any(), older=(age >= 65).any())
    group = pl.col("hhsize").clip(1, 5) * 4 + pl.col("child").cast(pl.Int64) * 2 + pl.col("older").cast(pl.Int64)
    return homes.join(who, on="household_id", maintain_order="left").with_columns(like=group).drop("child", "older")


def odds(homes: pl.DataFrame, people: pl.DataFrame) -> pl.DataFrame:
    """How many of the survey's homes of each group live in each of KINDS. One more, shared as all homes are, keeps a small group from a 0."""
    known = like(homes, people).filter(pl.col("dwelling").is_in(KINDS))
    of = [(pl.col("dwelling") == kind).sum().alias(kind) for kind in KINDS]
    every = known.select(of).row(0)
    more = [pl.col(kind) + n / sum(every) for kind, n in zip(KINDS, every, strict=True)]
    return known.group_by("like").agg(of).with_columns(more).sort("like")


def shares(zone: pl.DataFrame, census: pl.DataFrame) -> np.ndarray:
    """The share of each of KINDS in the dwellings of each zone: its suburb's where the census counted too few."""
    t = zone.select("zone_id", "sa2").join(census, on="zone_id", how="left", maintain_order="left")
    t = t.with_columns(pl.col(KINDS).cast(pl.Float64).fill_null(0))
    few = pl.sum_horizontal(KINDS) < 30
    t = t.with_columns(pl.when(few).then(pl.col(k).sum().over("sa2")).otherwise(pl.col(k)).alias(k) for k in KINDS)
    n = t.select(KINDS).to_numpy()
    everywhere = n.sum(0) / n.sum()
    total = n.sum(1, keepdims=True)
    return np.where(total > 0, n / np.maximum(total, 1), everywhere)


def draw(
    homes: pl.DataFrame, people: pl.DataFrame, answers: pl.DataFrame, share: np.ndarray, rng: np.random.Generator
) -> pl.DataFrame:
    """`homes` with their `dwelling`. `answers`: the survey's `odds`. `share`: that of `shares`, zone by zone, from zone 1."""
    table = (
        like(homes, people).select("home_zone_id", "like").join(answers, on="like", how="left", maintain_order="left")
    )
    every = answers.select(pl.col(KINDS).sum()).to_numpy()[0]
    w = table.select(pl.col(KINDS)).to_numpy().astype(float)
    w = np.where(np.isfinite(w), w, every)
    at = table["home_zone_id"].to_numpy() - 1
    total = np.bincount(at, minlength=len(share))[:, None] * share
    for _ in range(ROUNDS):  # each home has one dwelling, and each zone its dwellings of each kind
        w /= w.sum(1, keepdims=True)
        have = np.column_stack([np.bincount(at, w[:, k], len(share)) for k in range(len(KINDS))])
        w *= (total / np.maximum(have, 1e-12))[at]
    w /= w.sum(1, keepdims=True)
    kind = (rng.random(len(w))[:, None] > w.cumsum(1)[:, :-1]).sum(1)
    return homes.with_columns(dwelling=pl.Series(np.array(KINDS)[kind]))
