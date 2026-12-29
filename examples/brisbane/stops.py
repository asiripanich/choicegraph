"""What the stops of a tour are for, and when the trips from and to them leave: shares, counted in the survey.

A run has no model for either, and draws from these two tables instead (trip_purpose and trip_scheduling). Where a group has few stops
in the survey, the first table takes some from all groups that differ from it only in what the tour is for, and the second from tours
that had nearly as much time left."""

from __future__ import annotations

import numpy as np
import polars as pl

FEW = 30  # a group with fewer stops than this is filled up to it
PURPOSES = ["escort", "work", "school", "shopping", "othmaint", "othdiscr", "eatout", "social"]
TOURS = ["work", "school", "univ", "escort", "shopping", "eatout", "othmaint", "social", "othdiscr", "atwork"]
LONGEST = 39  # half hours: the most that a tour has left


def shares(rows: pl.DataFrame, group: dict[str, list], kind: str, answer: str, names: list[str]) -> pl.DataFrame:
    """For every group, how often each of `names` is the `answer`. `kind`: the column of `group` that says what the tour is for."""
    every = pl.DataFrame({kind: group[kind]})
    for column, values in group.items():
        if column != kind:
            every = every.join(pl.DataFrame({column: values}), how="cross")

    def count(by: list[str], suffix: str) -> pl.DataFrame:
        each = [(pl.col(answer) == name).sum().cast(pl.Float64).alias(name + suffix) for name in names]
        return every.join(rows.group_by(by).agg(each), on=by, how="left").select(pl.col(f"^.*{suffix}$").fill_null(0))

    own = count(list(group), " own")
    like = count([column for column in group if column != kind], " like")
    lack = (FEW - own.sum_horizontal()).clip(lower_bound=0) / like.sum_horizontal().clip(lower_bound=1)
    filled = pl.DataFrame({name: own[f"{name} own"] + lack * like[f"{name} like"] for name in names})
    total = filled.sum_horizontal()
    # a group that nobody in the survey is like: the first name
    first = pl.DataFrame(
        {
            name: total.is_null() | (total == 0) if name == names[0] else pl.zeros(len(total), eager=True)
            for name in names
        }
    )
    filled = filled.with_columns(filled[name] + first[name].cast(pl.Float64) for name in names)
    return (
        every.select(list(group))
        .hstack(filled / filled.sum_horizontal())
        .with_columns(pl.col(names).round(5))
        .sort(list(group))
    )


def waits(rows: pl.DataFrame, kinds: list[str]) -> pl.DataFrame:
    """For every kind of tour, direction and `window`, the half hours that the tour has left: how often the next trip leaves 0, 1, 2
    ... half hours `after` the one before it. A window with fewer than FEW stops takes those of the nearest windows too."""
    out = []
    for kind in kinds:
        for outbound in (False, True):
            of = rows.filter(pl.col("tour_kind") == kind, pl.col("outbound") == outbound)
            seen = np.zeros((LONGEST + 1, LONGEST + 1))
            np.add.at(seen, (of["window"].to_numpy(), of["after"].to_numpy()), 1)
            for window in range(LONGEST + 1):
                for near in range(LONGEST + 1):
                    count = seen[max(window - near, 0) : window + near + 1].sum(axis=0)
                    count[window + 1 :] = 0
                    if count.sum() >= FEW:
                        break
                share = count / count.sum()
                each = {str(k): round(float(x), 5) for k, x in enumerate(share)}
                out.append({"tour_kind": kind, "outbound": outbound, "window": window} | each)
    return pl.DataFrame(out).sort("tour_kind", "outbound", "window")


def tables(persons: pl.DataFrame, tours: pl.DataFrame, trips: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """The two tables, by file name."""
    tours = tours.join(persons.select("person_id", "ptype", "age"), on="person_id")
    at_work, student = pl.col("tour_category") == "atwork", pl.col("ptype") == 3
    tours = tours.select(
        "tour_id", "start", "end",
        primary_purpose=pl.when(at_work).then(pl.lit("atwork")).when(pl.col("tour_type") == "school", student).then(pl.lit("univ"))
        .otherwise("tour_type"),
        child=pl.col("age") < 18,
        early=pl.col("start") < 18,
    )  # fmt: skip
    of_trip = ["tour_id", "trip_id", "outbound", "trip_num", "trip_count", "purpose", "depart", "school_escort"]
    rows = trips.select(of_trip).join(tours, on="tour_id")
    rows = rows.sort("tour_id", "trip_id").with_columns(before=pl.col("depart").shift(1).over("tour_id"))
    rows = rows.filter(~pl.col("school_escort"))  # a school run says itself where it stops, and when
    to_stop = pl.col("trip_num") < pl.col("trip_count")
    yes_no = [False, True]

    group = {"primary_purpose": TOURS, "outbound": yes_no, "early": yes_no, "child": yes_no}
    purposes = shares(rows.filter(to_stop), group, "primary_purpose", "purpose", PURPOSES)

    # of a tour from home, all trips but the first out and the last back draw when they leave
    tour = pl.col("primary_purpose")
    kind = tour.replace_strict(
        {"work": "work", "school": "school", "univ": "school", "escort": "escort"}, default="other"
    )
    rows = rows.filter(tour != "atwork", pl.when("outbound").then(pl.col("trip_num") > 1).otherwise(to_stop))
    left, after = pl.col("end") - pl.col("before"), pl.col("depart") - pl.col("before")
    rows = rows.with_columns(tour_kind=kind, window=left, after=after).filter(after.is_between(0, left))
    return {"stop_purposes": purposes, "stop_hours": waits(rows, ["work", "school", "escort", "other"])}
