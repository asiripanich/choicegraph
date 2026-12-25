"""Faults of ActivitySim 1.6's own that a differing choice can be traced to for certain.

A fault here is told, not forgiven: the choice still differs. `CHOICES` has them by ActivitySim's step, `COLUMNS` by the
column that comes out wrong. Each asks two things: that ActivitySim's value is the one the fault gives, and that the
project's is the right one. A mistake of the user's in the same column or model is then no known fault.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from .tables import Tables

if TYPE_CHECKING:
    from .watch import Choices

LAST_HOUR = 48  # the most periods that a day has: half hours
AT_ONCE = {"shopping": "num_hh_shop_tours", "othmaint": "num_hh_maint_tours"}


@dataclass(frozen=True)
class Fault:
    """says: what ActivitySim does. bound: our bound model, wrong in the same way (None where it cannot be made so): a
    choice that then comes out as ActivitySim's is the fault's. taken: which of the choices are another chooser's own,
    from all of the model's choices and (key, of), whose choice the project's later step gives to whom. moved_by: the
    step after which a tour it moved still takes up its old hours: a choice that comes out as ActivitySim's with those
    hours taken is the fault's."""

    says: str
    moved_by: str = ""
    bound: Callable[[Any, Tables], Any | None] = lambda bound, tables: None
    taken: Callable[[Choices, pl.DataFrame], np.ndarray] = lambda seen, over: np.zeros(len(seen.ids), dtype=bool)


def _household_of_the_persons_number(bound: Any, tables: Tables) -> Any | None:
    """Stop frequency reads the shopping and maintenance tours of the household whose number is the person's
    (reindex_i(..., df.person_id) in stop_frequency_annotate_tours_preprocessor.csv). A chooser for whom the project's
    own count is not that of the household keeps it: ActivitySim's fault does not explain its choice."""
    tours, choosers = tables.theirs("tours"), bound.choosers
    if tours is None or not set(AT_ONCE.values()) <= set(choosers.columns):
        return None
    of = tours.select(pl.col("tour_id").alias("tour"), "person_id", "household_id")
    ids = pl.DataFrame({"tour": bound.ids}).join(of, on="tour", how="left", maintain_order="left")
    counts, right = {}, pl.Series([True] * ids.height)
    for tour_type, column in AT_ONCE.items():
        by_household = tours.filter(pl.col("tour_type") == tour_type)["household_id"].value_counts(name="n")
        n = {
            whose: ids.join(by_household, left_on=whose, right_on="household_id", how="left", maintain_order="left")[
                "n"
            ]
            for whose in ("person_id", "household_id")
        }
        right &= choosers[column].fill_null(0).cast(pl.Float64) == n["household_id"].fill_null(0).cast(pl.Float64)
        counts[column] = n["person_id"].fill_null(0).cast(choosers[column].dtype)
    wrong = choosers.with_columns(pl.when(right).then(n).otherwise(pl.col(c)).alias(c) for c, n in counts.items())
    return bound.compiled.bind(bound.ctx, wrong, apply_filter=False, unit=bound.unit)


def _a_childs_own(seen: Choices, over: pl.DataFrame) -> np.ndarray:
    """School escort trips of a driver that hold in ActivitySim what was drawn for a child in the car
    (force_escortee_trip_modes_to_match_chauffeur joins the trips the wrong way round), where the project's step gives
    the child the driver's."""
    drawn = (
        pl.DataFrame({"key": seen.ids, "option": seen.ours})
        .join(over, on="key")
        .select(pl.col("of").alias("key"), "option")
    )
    theirs = pl.DataFrame({"key": seen.ids, "option": seen.theirs}).with_row_index("_at")
    told = np.zeros(len(seen.ids), dtype=bool)
    told[theirs.join(drawn, on=["key", "option"], how="semi")["_at"].to_numpy()] = True
    return told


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
        taken=_a_childs_own,
    ),
}


def rows_of(tables: Tables, name: str, at: int) -> pl.DataFrame:
    """ActivitySim's table after the step at this place, with what `COLUMNS` tells the faults by: the first and last
    school of a tour made to pick several children up, the ends of a trip's half tour out, and the mode of the driver
    of an escorted child."""
    theirs = tables.theirs(name, at)
    assert theirs is not None
    bundles = tables.theirs("escort_bundles", at) if name in ("tours", "trips") else None
    if bundles is None:
        return theirs
    schools = pl.col("school_destinations").cast(pl.String).str.split("_").list
    pick_ups = bundles.filter(
        (pl.col("direction") == "inbound") & (pl.col("escort_type") == "pure_escort") & (pl.col("num_escortees") > 1)
    ).select(
        pl.col("chauf_tour_id").cast(pl.Int64).alias("tour_id"),
        schools.first().cast(pl.Int64).alias("first_school"),
        schools.last().cast(pl.Int64).alias("last_school"),
    )
    theirs = theirs.join(pick_ups.unique("tour_id"), on="tour_id", how="left", maintain_order="left")
    if name == "tours" or "escort_participants" not in theirs.columns:
        return theirs
    out = {
        "home": pl.col("origin").filter("outbound").first(),
        "school": pl.col("destination").filter("outbound").last(),
    }
    theirs = theirs.with_columns(value.over("tour_id").alias(end) for end, value in out.items())
    if "trip_mode" not in theirs.columns:
        return theirs
    riding = pl.col("escort_participants").fill_null("").cast(pl.String).str.split("_").list
    child = riding.contains(pl.col("person_id").cast(pl.Int64).cast(pl.String))
    # not where it starts: ActivitySim may have the driver's begin at another school
    car = ["household_id", "outbound", "destination", "depart", "escort_participants"]
    escorted = theirs.filter(pl.col("escort_participants").fill_null("") != "")
    drivers = escorted.filter(~child).select(*car, pl.col("trip_mode").alias("drivers_mode")).unique(car)
    return theirs.join(drivers, on=car, how="left", maintain_order="left").with_columns(
        pl.when(child).then("drivers_mode").alias("drivers_mode")
    )


FROM_SCHOOL = (pl.col("school_escort_direction") == "inbound") & (pl.col("trip_num") == 1)
HERE, THERE = pl.col("choicegraph"), pl.col("activitysim")
A_CHILDS_MODE = CHOICES["trip_mode_choice"].says
# (table, column) -> what ActivitySim does: the rows that show it, of `rows_of` with both sides' values. One that reads a
# column the run does not have (a run without school escorting) is not there
COLUMNS = {
    ("tours", "duration"): {
        "ActivitySim keeps the duration a tour had before its school escort moved it": (
            (THERE != pl.col("end") - pl.col("start")) & (HERE == pl.col("end") - pl.col("start"))
        ),
    },
    ("tours", "destination"): {
        "ActivitySim gives a pick-up tour of several children the last school as its destination, not the first": (
            (THERE == pl.col("last_school")) & (HERE == pl.col("first_school"))
        ),
    },
    ("trips", "origin"): {
        "ActivitySim starts a child's escorted trips home at home, and puts them right in trip_destination": (
            FROM_SCHOOL
            & (pl.col("primary_purpose") != "escort")
            & (THERE == pl.col("home"))
            & (HERE == pl.col("school"))
        ),
        "ActivitySim starts the way home of a pick-up tour of several children at the last school": (
            FROM_SCHOOL & (THERE == pl.col("last_school")) & (HERE == pl.col("first_school"))
        ),
    },
    ("trips", "primary_purpose"): {
        "ActivitySim gives the trips of an escorted university student the purpose school": (
            pl.col("escort_participants").is_not_null() & (THERE == "school") & (HERE == "univ")
        ),
    },
    ("trips", "trip_mode"): {A_CHILDS_MODE: HERE.cast(pl.String) == pl.col("drivers_mode")},
}
