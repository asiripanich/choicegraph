"""The hours a person has free in the day, as a prepare function the specs name (ABM3's
person_available_periods)."""

from __future__ import annotations

import polars as pl

from choicegraph.extensions.activitysim.windows import longest_run, person_free_periods

PERIODS_7AM_TO_10PM = (9, 38)  # half hours, counted from 3 am


def daytime_hours(ctx, persons: pl.DataFrame) -> pl.DataFrame:
    """free_hours and longest_free_hours: how much of 7 am to 10 pm a person is free, in hours,
    in all and at a stretch. A half hour is free unless it lies strictly inside a tour."""
    key = ctx.project.declarations.entities["persons"].key
    ids = persons[key].to_numpy()
    first, last = PERIODS_7AM_TO_10PM
    free = person_free_periods(ctx, ids, first, last)
    return pl.DataFrame({key: ids, "free_hours": free.sum(axis=1) / 2, "longest_free_hours": longest_run(free) / 2})
