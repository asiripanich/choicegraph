"""For the experiment only: each child's parents work where those of a neighbour's child do."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
from scipy.spatial import cKDTree

sys.path.append(str(Path(__file__).resolve().parent))
import parents


def work_zones(step, pupils):
    mine = parents.work_zones(step, pupils)
    who = step.table("persons").select("person_id", "household", home="home_zone_id")
    xy = step.table("zones").select(home="zone_id", x="x", y="y")
    rng = np.random.default_rng(1)
    t = mine.join(who, on="person_id", how="left", maintain_order="left").join(
        xy, on="home", how="left", maintain_order="left"
    )
    homes = t.filter(pl.col("p1_work").is_not_null() | pl.col("p2_work").is_not_null()).unique(
        "household", keep="first", maintain_order=True
    )
    homes = homes.with_columns(kind=pl.col("p1_work").is_not_null() * 2 + pl.col("p2_work").is_not_null() * 1)
    swaps = []
    for _, g in homes.group_by("kind", maintain_order=True):
        at = np.column_stack([g["x"], g["y"]]) + rng.normal(0, 1, (len(g), 2))
        near = cKDTree(at).query(at, k=2)[1][:, 1]  # the nearest other home
        swaps.append(g.select("household").with_columns(g[["p1_work", "p2_work"]][near]))
    swap = pl.concat(swaps)
    out = t.drop("p1_work", "p2_work").join(swap, on="household", how="left", maintain_order="left")
    return out.select(mine.columns)
