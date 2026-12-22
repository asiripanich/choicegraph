"""ActivitySim's time-window overlaps, as a prepare function a spec names.

Joint tour models read how long two members of a household are both free
(ActivitySim's hh_time_window_overlap). A spec on households asks for it in
its prepare: block, and the function sits here in the extension:

    prepare:
      python: windows.household_overlaps
      adds: [time_window_overlap_adult, time_window_overlap_child, time_window_overlap_adult_child]

A spec on tours names windows.tour_overlaps instead, for the household of the
tour's person. A spec on joint_tour_participants names windows.participant_overlaps:
the longest overlap of the participant's person with any other member, by kind
(ActivitySim's person_time_window_overlap).

A spec on persons names windows.person_windows, which adds max_window: the
person's longest run of free hours (ActivitySim's person_max_window).

A person is free in an hour unless the hour lies strictly inside one of their
tours (start < hour < end), as in ActivitySim's timetable, over the hours of
the tdd_alts table. A person's tours are those they lead (tours.person) and the
joint tours they go on (joint_tour_participants), once scheduled. For each pair of members, the overlap is the longest run
of hours both are free; a household's value is the longest overlap among its
adult pairs (adult), child pairs (child) and adult-child pairs (adult_child),
0 where it has no such pair. It reads the persons' household link and their
`adult` column, and the tours' person link, start and end.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import SpecError

_PAIRS_AT_ONCE = 100_000  # pairs of persons whose hours are compared in one block (a few MB)
_TOURS_AT_ONCE = 100_000  # tours whose busy hours are marked in one block

OVERLAPS = {
    "aa": "time_window_overlap_adult",
    "cc": "time_window_overlap_child",
    "ac": "time_window_overlap_adult_child",
}


def household_overlaps(ctx, households: pl.DataFrame) -> pl.DataFrame:
    key = ctx.project.declarations.entities["households"].key
    by = _by_household(ctx).rename({"household": key})
    return _fill(households.select(key).join(by, on=key, how="left", maintain_order="left"))


def tour_overlaps(ctx, tours: pl.DataFrame) -> pl.DataFrame:
    key = ctx.project.declarations.entities["tours"].key
    pkey = ctx.project.declarations.entities["persons"].key
    persons = _read(ctx, "persons", {"household"}).select(pl.col(pkey).alias("person"), "household")
    out = tours.select(key, "person").join(persons, on="person", how="left", maintain_order="left")
    out = out.join(_by_household(ctx), on="household", how="left", maintain_order="left")
    return _fill(out.drop("person", "household"))


def participant_overlaps(ctx, participants: pl.DataFrame) -> pl.DataFrame:
    key = ctx.project.declarations.entities["joint_tour_participants"].key
    pairs = _overlapping_pairs(ctx)
    either = pl.concat(
        [
            pairs.select(pl.col("person_id").alias("person"), "kind", "overlap"),
            pairs.select(pl.col("person_id_right").alias("person"), "kind", "overlap"),
        ]
    )
    out = participants.select(key, "person")
    out = out.join(_wide(either, "person"), on="person", how="left", maintain_order="left")
    return _fill(out.drop("person"))


def person_windows(ctx, persons: pl.DataFrame) -> pl.DataFrame:
    key = ctx.project.declarations.entities["persons"].key
    ids = persons[key].to_numpy()
    free = free_hours(ids, _person_tours(ctx), _hours(ctx))
    return pl.DataFrame({key: ids, "max_window": longest_run(free)})


def person_free_periods(ctx, person_ids: np.ndarray, first: int, last: int) -> np.ndarray:
    """(persons x periods) booleans: True where a person is free, from period first to last. For a
    project's own prepare functions, on the periods of its tdd_alts table."""
    return free_hours(person_ids, _person_tours(ctx), np.arange(first, last + 1))


def _person_tours(ctx) -> pl.DataFrame:
    """person, start, end of every tour a person leads or goes on."""
    tkey = ctx.project.declarations.entities["tours"].key
    tours = _read(ctx, "tours", {"person", "start", "end"}).select(tkey, "person", "start", "end")
    if "joint_tour_participants" not in ctx.project.declarations.entities:
        return tours.drop(tkey)
    joint = _read(ctx, "joint_tour_participants", {"tour", "person"}).select("tour", "person")
    joint = joint.join(tours.select(pl.col(tkey).alias("tour"), "start", "end"), on="tour", how="inner").drop("tour")
    return pl.concat([tours.drop(tkey), joint.select(tours.drop(tkey).columns)], how="vertical_relaxed")


def _read(ctx, entity: str, columns: set[str]) -> pl.DataFrame:
    """The entity with the key, its links and these columns: the other derived columns are not worked out
    and nothing else is widened, as ctx.table does for every column of a table a step reads whole."""
    if ctx.contract is not None:
        ctx.contract.read(entity)
    derived = columns & set(ctx.project.declarations.entities[entity].derived)
    return ctx.project.view(entity, derived, frozenset(columns))


def _fill(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(pl.col(c).fill_null(0).cast(pl.Int64) for c in OVERLAPS.values())


def _by_household(ctx) -> pl.DataFrame:
    """household, then the three overlaps, for households with a pair of that kind."""
    return _wide(_overlapping_pairs(ctx), "household")


def _wide(pairs: pl.DataFrame, by: str) -> pl.DataFrame:
    """One row per `by`, with the longest overlap of each kind (null where it has none)."""
    longest = pairs.group_by(by, "kind").agg(pl.col("overlap").max())
    wide = pl.DataFrame({by: longest[by].unique().sort()})
    for kind, col in OVERLAPS.items():
        wide = wide.join(
            longest.filter(pl.col("kind") == kind).select(by, pl.col("overlap").alias(col)), on=by, how="left"
        )
    return wide


def _overlapping_pairs(ctx) -> pl.DataFrame:
    """Each pair of members of a household: household, the two persons, kind and overlap."""
    pkey = ctx.project.declarations.entities["persons"].key
    e = ctx.project.declarations.entities["persons"]
    if "adult" not in e.attrs and "adult" not in e.derived:
        raise SpecError("windows.household_overlaps reads persons.adult; declare it (age >= 18)")
    persons = _read(ctx, "persons", {"household", "adult"}).rename({pkey: "person_id"})
    hours = _hours(ctx)
    free = free_hours(persons["person_id"].to_numpy(), _person_tours(ctx), hours)
    pairs = _pairs(persons.select("person_id", "household", "adult").with_columns(pl.int_range(pl.len()).alias("row")))
    left, right = pairs["row"].to_numpy(), pairs["row_right"].to_numpy()
    run = np.empty(len(left), dtype=np.int64)
    for a in range(0, len(left), _PAIRS_AT_ONCE):  # a block of pairs x hours at a time, not all of them
        b = a + _PAIRS_AT_ONCE
        run[a:b] = longest_run(free[left[a:b]] & free[right[a:b]])
    return pairs.with_columns(pl.Series("overlap", run))


def _hours(ctx) -> np.ndarray:
    """The tdd_alts hours. ActivitySim's timetable pads the day with an hour at each end,
    but its run lengths (overlap.rle) leave the padding out, so it is left out here too."""
    tdd = ctx.table("tdd_alts")
    return np.arange(int(tdd["start"].min()), int(tdd["end"].max()) + 1)


def free_hours(person_ids: np.ndarray, tours: pl.DataFrame, hours: np.ndarray) -> np.ndarray:
    """(persons x hours) booleans: True where the hour is inside none of the person's tours."""
    free = np.ones((len(person_ids), len(hours)), dtype=bool)
    t = tours.filter(pl.col("start").is_not_null() & pl.col("end").is_not_null() & pl.col("person").is_not_null())
    if not t.height:
        return free
    order = np.argsort(person_ids)
    row = order[np.searchsorted(person_ids, t["person"].to_numpy(), sorter=order)]
    start, end = t["start"].to_numpy(), t["end"].to_numpy()
    cols = np.arange(len(hours))
    for a in range(0, len(row), _TOURS_AT_ONCE):  # a block of tours x hours at a time
        b = a + _TOURS_AT_ONCE
        busy = (start[a:b, None] < hours) & (hours < end[a:b, None])
        np.logical_and.at(free, (np.repeat(row[a:b], len(hours)), np.tile(cols, len(row[a:b]))), ~busy.ravel())
    return free


def longest_run(a: np.ndarray) -> np.ndarray:
    """Per row, the longest run of True."""
    cur = np.zeros(a.shape[0], dtype=np.int64)
    best = np.zeros(a.shape[0], dtype=np.int64)
    for j in range(a.shape[1]):
        cur = np.where(a[:, j], cur + 1, 0)
        best = np.maximum(best, cur)
    return best


def _pairs(p: pl.DataFrame) -> pl.DataFrame:
    pairs = p.join(p, on="household", suffix="_right").filter(pl.col("person_id") < pl.col("person_id_right"))
    n = pairs["adult"].cast(pl.Int64) + pairs["adult_right"].cast(pl.Int64)
    return pairs.with_columns(pl.Series("kind", np.array(["cc", "ac", "aa"])[n.to_numpy()]))
