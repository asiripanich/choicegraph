"""Faults of ActivitySim 1.6's own that a differing choice can be traced to for certain.

A fault here is told, not forgiven: the choice still differs. `CHOICES` has them by ActivitySim's step, `COLUMNS` by the
column that comes out wrong.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from .tables import Tables

AT_ONCE = {"shopping": "num_hh_shop_tours", "othmaint": "num_hh_maint_tours"}


@dataclass(frozen=True)
class Fault:
    """says: what ActivitySim does. bound: our bound model, wrong in the same way (None where it cannot be made so): a
    choice that then comes out as ActivitySim's is the fault's. rows: which of these choosers hold a choice that the
    fault put there, told by ActivitySim's tables alone."""

    says: str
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


CHOICES = {  # by ActivitySim's step
    "stop_frequency": Fault(
        "ActivitySim counts the shopping and maintenance tours of the household whose number is the person's",
        bound=_household_of_the_persons_number,
    ),
    "trip_mode_choice": Fault(
        "ActivitySim gives a driver escorting to school the mode drawn for the child, not the child the driver's",
        rows=_drivers_with_a_childs_mode,
    ),
}

# (table, column) -> what ActivitySim does, and the rows of its table that show it
COLUMNS = {
    ("tours", "duration"): (
        "ActivitySim keeps the duration a tour had before its school escort moved it",
        pl.col("duration") != pl.col("end") - pl.col("start"),
    ),
    ("trips", "origin"): (
        "ActivitySim starts a child's escorted trip home at home, and puts it right in trip_destination",
        pl.col("origin") == pl.col("destination"),
    ),
}
