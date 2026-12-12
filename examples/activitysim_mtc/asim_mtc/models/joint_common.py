"""Shared glue for the joint tour steps: time-window overlaps and household counts.

Time windows follow ActivitySim's timetable for prototype_mtc: periods 4..24 are the
columns (the first and last are buffers). A scheduled tour from s to e makes the periods
s+1..e-1 unavailable (MIDDLE); its start and end periods stay available. The overlap of two
persons is the longest run of periods both have available, counting only the inner columns
(overlap.rle drops the buffer columns). Checked against ActivitySim's rle on random windows
and against the traced time_window_overlap values.
"""

from __future__ import annotations

import numpy as np
import polars as pl

FIRST, LAST = 4, 24
NPER = LAST - FIRST + 1


def availability(person_ids: np.ndarray, tours: pl.DataFrame) -> np.ndarray:
    """1 where the person is free (not in the middle of a scheduled tour), one row per person."""
    pos = {int(p): i for i, p in enumerate(person_ids)}
    A = np.ones((len(person_ids), NPER), dtype=np.int8)
    t = tours.filter(pl.col("start").is_not_null() & pl.col("person_id").is_in(list(pos)))
    for pid, s, e in zip(t["person_id"].to_list(), t["start"].to_list(), t["end"].to_list()):
        s, e = int(s), int(e)
        if e - s > 1:
            A[pos[int(pid)], s + 1 - FIRST : e - FIRST] = 0
    return A


def max_run(A: np.ndarray) -> np.ndarray:
    """Longest run of 1s per row over the inner columns (ActivitySim's rle drops the buffers)."""
    inner = A[:, 1:-1].astype(np.int32)
    best = np.zeros(len(A), dtype=np.int32)
    cur = np.zeros(len(A), dtype=np.int32)
    for j in range(inner.shape[1]):
        cur = np.where(inner[:, j] == 1, cur + 1, 0)
        best = np.maximum(best, cur)
    return best


def pairs(persons: pl.DataFrame) -> pl.DataFrame:
    """ActivitySim's person_pairs: every pair person1 < person2 in a household with p2p_type aa/ac/cc."""
    p = persons.select("household_id", "person_id", pl.col("adult").cast(pl.Int8))
    pp = p.join(p, on="household_id", suffix="_2").filter(pl.col("person_id") < pl.col("person_id_2"))
    return (
        pp.with_columns(p2p_type=pl.col("adult") + pl.col("adult_2"))
        .with_columns(p2p_type=pl.col("p2p_type").replace_strict({0: "cc", 1: "ac", 2: "aa"}, return_dtype=pl.String))
        .select(
            "household_id", pl.col("person_id").alias("person1"), pl.col("person_id_2").alias("person2"), "p2p_type"
        )
    )


def _pair_overlaps(persons: pl.DataFrame, tours: pl.DataFrame) -> pl.DataFrame:
    pp = pairs(persons)
    ids = persons["person_id"].to_numpy()
    A = availability(ids, tours)
    row = {int(p): i for i, p in enumerate(ids)}
    i1 = np.array([row[int(x)] for x in pp["person1"].to_list()], dtype=np.int64)
    i2 = np.array([row[int(x)] for x in pp["person2"].to_list()], dtype=np.int64)
    ov = max_run(A[i1] * A[i2]) if len(i1) else np.zeros(0, dtype=np.int32)
    return pp.with_columns(max_overlap=pl.Series(ov, dtype=pl.Int32))


def _wide(df: pl.DataFrame, key: str) -> pl.DataFrame:
    w = df.group_by(key, "p2p_type").agg(pl.col("max_overlap").max())
    out = df.select(key).unique()
    for c in ("aa", "cc", "ac"):
        out = out.join(
            w.filter(pl.col("p2p_type") == c).select(key, pl.col("max_overlap").alias(c)), on=key, how="left"
        )
    return out.with_columns(pl.col(c).fill_null(0) for c in ("aa", "cc", "ac"))


def hh_overlaps(households: pl.DataFrame, persons: pl.DataFrame, tours: pl.DataFrame) -> pl.DataFrame:
    """hh_time_window_overlap: household_id, aa, cc, ac (max over pairs of that type, 0 when none)."""
    p = persons.filter(pl.col("household_id").is_in(households["household_id"].implode()))
    w = _wide(_pair_overlaps(p, tours), "household_id")
    return (
        households.select("household_id")
        .join(w, on="household_id", how="left")
        .with_columns(pl.col(c).fill_null(0) for c in ("aa", "cc", "ac"))
    )


def person_overlaps(persons: pl.DataFrame, tours: pl.DataFrame) -> pl.DataFrame:
    """person_time_window_overlap: person_id, aa, cc, ac (each person's max over the pairs it is in)."""
    po = _pair_overlaps(persons, tours)
    long = pl.concat(
        [
            po.select(pl.col("person1").alias("person_id"), "p2p_type", "max_overlap"),
            po.select(pl.col("person2").alias("person_id"), "p2p_type", "max_overlap"),
        ]
    )
    w = _wide(long, "person_id")
    return (
        persons.select("person_id")
        .join(w, on="person_id", how="left")
        .with_columns(pl.col(c).fill_null(0) for c in ("aa", "cc", "ac"))
    )


def ptype_counts(households: pl.DataFrame, persons: pl.DataFrame, exprs: dict) -> pl.DataFrame:
    """households + one count column per {name: polars person filter} (0 where none)."""
    agg = persons.group_by("household_id").agg(**{k: v.cast(pl.Int32).sum() for k, v in exprs.items()})
    return households.join(agg, on="household_id", how="left").with_columns(pl.col(k).fill_null(0) for k in exprs)
