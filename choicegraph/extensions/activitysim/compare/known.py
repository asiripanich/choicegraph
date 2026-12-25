"""Faults of ActivitySim 1.6's own that a differing choice can be traced to for certain.

A fault here is told, not forgiven: the choice still differs. `FAULTS` says for a step how to bind the project's model as
ActivitySim's fault has it; a choice that differs, and then comes out as ActivitySim's, is that fault's.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import polars as pl

from .tables import Tables

AT_ONCE = {"shopping": "num_hh_shop_tours", "othmaint": "num_hh_maint_tours"}


@dataclass(frozen=True)
class Fault:
    """says: what ActivitySim does. bound: our bound model, wrong in the same way; None where it cannot be made so."""

    says: str
    bound: Callable[[Any, Tables], Any | None]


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


FAULTS = {
    "stop_frequency": Fault(
        "ActivitySim counts the shopping and maintenance tours of the household whose number is the person's",
        _household_of_the_persons_number,
    ),
}
