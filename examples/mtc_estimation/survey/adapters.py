"""The survey's files as the models read them. It adds the columns that a run works out as it goes."""

import hashlib
from pathlib import Path

import numpy as np
import polars as pl


def households(world, df):
    """The cars of the household, and the random draw behind its value of time.

    ActivitySim draws that value at random, and its survey was simulated with it. A real survey would leave this out: the
    fit then takes a draw of choicegraph's own. This one repeats ActivitySim's draw, so that its published
    estimates can be compared with ours."""
    seed = sum(int(hashlib.md5(name).hexdigest(), 16) for name in (b"households", b"initialize_households"))
    draws = [np.random.RandomState((seed + h) % 2**32).normal() for h in df["household_id"].to_list()]
    return df.with_columns(auto_ownership_input=pl.col("auto_ownership"), hh_value_of_time_draw=pl.Series(draws))


def persons(world, df):
    """No school or no workplace is -1 in the files, and empty here."""
    return df.with_columns(pl.col(c).replace(-1, None) for c in ("school_zone_id", "workplace_zone_id"))


def tours(world, df, inputs_dir):
    """How long a tour lasts, and how many people make it."""
    party = pl.read_csv(Path(inputs_dir) / "joint_tour_participants.csv")
    party = party.group_by("tour_id").agg(number_of_participants=pl.len().cast(pl.Int64))
    df = df.join(party, on="tour_id", how="left", maintain_order="left")
    return df.with_columns(pl.col("number_of_participants").fill_null(1), duration=pl.col("end") - pl.col("start"))


def trips(world, df):
    """How many trips the tour has in the same direction."""
    return df.with_columns(trip_count=pl.len().over("tour_id", "outbound").cast(pl.Int64))
