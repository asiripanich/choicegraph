"""Faults of ActivitySim 1.6's own that a differing choice can be traced to for certain.

A fault here is told, not forgiven: the choice still differs. `CHOICES` has them by ActivitySim's step, `COLUMNS` by the
column that comes out wrong.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl

from .tables import Tables

LAST_HOUR = 48  # the most periods that a day has: half hours
AT_ONCE = {"shopping": "num_hh_shop_tours", "othmaint": "num_hh_maint_tours"}


@dataclass(frozen=True)
class Fault:
    """says: what ActivitySim does. bound: our bound model, wrong in the same way (None where it cannot be made so): a
    choice that then comes out as ActivitySim's is the fault's. rows: which of these choosers hold a choice that the
    fault put there, told by ActivitySim's tables alone. moved_by: the step after which a tour it moved
    still takes up its old hours: a choice that comes out as ActivitySim's with those hours taken is the fault's."""

    says: str
    moved_by: str = ""
    bound: Callable[[Any, Tables], Any | None] = lambda bound, tables: None
    rows: Callable[[np.ndarray, Tables], np.ndarray] = lambda ids, tables: np.zeros(len(ids), dtype=bool)


def _household_of_the_persons_number(bound: Any, tables: Tables) -> Any | None:
    """Stop frequency reads the shopping and maintenance tours of the household whose number is the person's
    (reindex_i(..., df.person_id) in stop_frequency_annotate_tours_preprocessor.csv)."""
    tours, choosers = tables.theirs("tours"), bound.choosers
    if tours is None or not set(AT_ONCE.values()) <= set(choosers.columns):
        return None
    ids = pl.DataFrame({"tour": bound.ids}).join(tours.select(pl.col("tour_id").alias("tour"), "person_id"), on="tour")
    counts = []
    for tour_type, column in AT_ONCE.items():
        of_household = tours.filter(pl.col("tour_type") == tour_type)["household_id"].value_counts(name="n")
        n = ids.join(of_household, left_on="person_id", right_on="household_id", how="left", maintain_order="left")["n"]
        counts.append(n.fill_null(0).cast(choosers[column].dtype).alias(column))
    return bound.compiled.bind(bound.ctx, choosers.with_columns(counts), apply_filter=False, unit=bound.unit)


def _drivers_with_a_childs_mode(ids: np.ndarray, tables: Tables) -> np.ndarray:
    """School escort trips of a driver that hold the mode of a child in the car
    (force_escortee_trip_modes_to_match_chauffeur joins the trips the wrong way round)."""
    trips = tables.theirs("trips", tables.at + 1)
    if trips is None or "escort_participants" not in trips.columns:
        return np.zeros(len(ids), dtype=bool)
    riding = trips.filter(pl.col("escort_participants").fill_null("") != "").with_columns(
        child=pl.col("escort_participants").str.split("_").list.contains(pl.col("person_id").cast(pl.String))
    )
    drivers = riding.filter(~pl.col("child")).join(
        riding.filter("child"),
        on=["household_id", "origin", "destination", "depart", "escort_participants", "trip_mode"],
        how="semi",
    )
    return np.isin(ids, drivers["trip_id"].to_numpy())


def _counts_in_8_bits(bound: Any, tables: Tables) -> Any | None:
    """A schedule's terms `num_escort_tours * start`: ActivitySim holds both in 8 bits, where 8 * 16 is -128."""
    tours, persons = tables.theirs("tours"), tables.theirs("persons")
    small = [] if persons is None else [c for c in persons.columns if c[:4] == "num_" and persons[c].dtype == pl.Int8]
    if tours is None or persons is None or not small:
        return None
    over = pl.any_horizontal(pl.col(c).cast(pl.Int64) * LAST_HOUR > 127 for c in small)
    many = persons.filter(over)["person_id"]
    rows = np.flatnonzero(
        np.isin(bound.ids, tours.filter(pl.col("person_id").is_in(many.implode()))["tour_id"].to_numpy())
    )
    if not len(rows):
        return None
    P = bound.probabilities().copy()
    some = bound.compiled.bind(bound.ctx, bound.choosers[rows], apply_filter=False, unit=bound.unit)
    counts = np.array([np.array_equal(x, np.rint(x)) for x in np.moveaxis(some.X, -1, 0)])
    wrapped = np.where((some.X > 127) & counts, -256.0, 0.0)
    P[rows] = some.priced((wrapped * some.beta[:, None, :]).sum(axis=2)).probabilities()
    return SimpleNamespace(probabilities=lambda: P)


OLD_HOURS = Fault(
    "ActivitySim takes the hours a tour had before school escorting moved it for busy still",
    moved_by="school_escorting",
)
CHOICES = {  # by ActivitySim's step
    "joint_tour_frequency": OLD_HOURS,
    "joint_tour_composition": OLD_HOURS,
    "joint_tour_participation": OLD_HOURS,
    "non_mandatory_tour_frequency": OLD_HOURS,
    "non_mandatory_tour_scheduling": Fault(
        "ActivitySim multiplies a count of tours by an hour in 8 bits, where 8 times 16 is -128",
        bound=_counts_in_8_bits,
    ),
    "stop_frequency": Fault(
        "ActivitySim counts the shopping and maintenance tours of the household whose number is the person's",
        bound=_household_of_the_persons_number,
    ),
    "trip_mode_choice": Fault(
        "ActivitySim gives a driver escorting to school the mode drawn for the child, not the child the driver's",
        rows=_drivers_with_a_childs_mode,
    ),
}

FROM_SCHOOL = (pl.col("school_escort_direction") == "inbound") & (pl.col("trip_num") == 1)
HOME = pl.col("origin").filter("outbound").first().over("tour_id")
SCHOOL = pl.col("destination").filter("outbound").last().over("tour_id")
# (table, column) -> what ActivitySim does: the rows of its table that show it
COLUMNS = {
    ("tours", "duration"): {
        "ActivitySim keeps the duration a tour had before its school escort moved it": (
            pl.col("duration") != pl.col("end") - pl.col("start")
        ),
    },
    ("tours", "destination"): {
        "ActivitySim gives a pick-up tour of several children the last school as its destination, not the first": (
            pl.col("num_escortees") > 1
        ),
    },
    ("trips", "origin"): {
        "ActivitySim starts a child's escorted trips home at home, and puts them right in trip_destination": (
            FROM_SCHOOL & (pl.col("primary_purpose") != "escort") & (pl.col("origin") == HOME)
        ),
        "ActivitySim starts the way home of a pick-up tour of several children at the last school": (
            FROM_SCHOOL & (pl.col("primary_purpose") == "escort") & (pl.col("origin") == SCHOOL)
        ),
    },
    ("trips", "primary_purpose"): {
        "ActivitySim gives the trips of an escorted university student the purpose school": (
            pl.col("escort_participants").is_not_null() & (pl.col("primary_purpose") == "school")
        ),
    },
}
