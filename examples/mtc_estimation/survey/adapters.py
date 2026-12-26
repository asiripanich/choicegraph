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


# the order in which a run makes a person's tours, and so numbers and schedules them
TYPES = ["work", "school", "escort", "shopping", "othmaint", "othdiscr", "eatout", "social", "eat", "business", "maint"]
JOINT_TYPES = ["shopping", "othmaint", "eatout", "social", "othdiscr"]


def tours(world, df, inputs_dir):
    """How long a tour lasts, how many people make it, and its number among the tours made with it: the person's of its
    category, the household's joint tours, or those from one work tour."""
    party = pl.read_csv(Path(inputs_dir) / "joint_tour_participants.csv")
    party = party.group_by("tour_id").agg(number_of_participants=pl.len().cast(pl.Int64))
    df = df.join(party, on="tour_id", how="left", maintain_order="left")
    place = {t: i for i, t in enumerate(TYPES)}, {t: i for i, t in enumerate(JOINT_TYPES)}
    kind = pl.col("tour_type")
    df = df.with_columns(
        pl.col("number_of_participants").fill_null(1),
        duration=pl.col("end") - pl.col("start"),
        _order=pl.when(pl.col("tour_category") == "joint")
        .then(kind.replace_strict(place[1], default=None))
        .otherwise(kind.replace_strict(place[0], default=None)),
        _with=pl.coalesce("parent_tour_id", "person_id"),
    )
    made = ["tour_category", "_with"]
    number = lambda *by: pl.int_range(1, pl.len() + 1).over(*by, order_by=["_order", "tour_id"]).cast(pl.Int64)
    return df.with_columns(
        tour_num=number(*made),
        tour_count=pl.len().over(*made).cast(pl.Int64),
        tour_type_num=number(*made, "tour_type"),
        tour_type_count=pl.len().over(*made, "tour_type").cast(pl.Int64),
    ).drop("_order", "_with")


def trips(world, df):
    """How many trips the tour has in the same direction. None is an escort to school that a household planned
    (school_escorting), which this survey does not know."""
    return df.with_columns(trip_count=pl.len().over("tour_id", "outbound").cast(pl.Int64), school_escort=False)
