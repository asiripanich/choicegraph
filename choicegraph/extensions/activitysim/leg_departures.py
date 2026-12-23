"""The leg_departures kind: the hour each trip leaves, from the hours its tour gave each
leg (ARC's trip_departure_choice, the second stage after trip_scheduling_choice).

A tour's leg out (or back) has `leg_duration` hours for its stops, which the spec's
prepare: block gives every trip (trip_scheduling_choice chose them). The first trip
out leaves at the tour's start and the last trip out `leg_duration` hours later; the
first trip back leaves `leg_duration` hours before the tour's end and the last at its
end. A leg with trips in between splits its hours into one part per trip but the last:
the first part is the time before the second trip leaves, each next part the hours at
the stop before the next trip. The spec computes utilities for each trip in between (its filter: picks
them) for every number of hours at the stop before it, among a grid of
stop_time_duration values; a split's utility is the sum of its trips' utilities. Each leg
draws one split, and each trip leaves when the stops before it on the leg are done.

As in ActivitySim, the splits of a leg are ordered by their name (the parts joined by "_",
so 0_10_2 comes before 0_1_11), which only matters for which split a random number picks.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import (
    METHOD,
    ChoiceResult,
    DataError,
    Kind,
    SpecError,
    StepStream,
    alt_keys,
    never,
    pick_with_errors,
)

from . import settings

COLUMN = "stop_time_duration"
_KEPT = ("tour", "outbound", "trip_num", "trip_count", "leg_duration")


def leg_departures(step, model, compiled):
    where = f"{model.name} (kind activitysim.leg_departures)"
    if step.mode != "micro":
        raise SpecError(f"{where}: each leg draws one split of its hours, so it runs in micro mode only")
    table = model.alternatives_table
    if table is None or COLUMN not in table.columns:
        raise SpecError(
            f"{where}: the spec chooses among a grid of hours at a stop, "
            f"alternatives_from: {{grid: {{{COLUMN}: 0..23}}}}"
        )
    if model.prepare is None or "leg_duration" not in model.prepare.columns:
        raise SpecError(f"{where}: the spec's prepare: block must give each trip its leg's hours as leg_duration")
    if not step.table(model.choosers).height:
        return None
    hours = dict(zip(table[model.alternatives[0].name].to_list(), table[COLUMN].to_list()))
    id_parts, U_parts, kept = [], [], []
    # a chunk of the trips at a time: each is prepared as it is bound, and only its small columns are kept
    for bound in step.model_chunks(compiled, model, keep=_KEPT):
        kept.append(bound.kept)
        id_parts.append(np.asarray(bound.ids).astype(np.int64))
        col = np.array([hours[a] for a in np.asarray(bound.alt_ids).tolist()], dtype=np.int64)
        U_parts.append(_by_hours(np.asarray(bound.utilities(), dtype=np.float64), col))
        del bound
    trips = _trips(step, pl.concat(kept))
    side = trips.filter(~pl.col("fixed"))
    ids = np.concatenate(id_parts)
    width = max(u.shape[1] for u in U_parts)
    U = np.concatenate(
        [
            u if u.shape[1] == width else np.pad(u, ((0, 0), (0, width - u.shape[1])), constant_values=-np.inf)
            for u in U_parts
        ]
    )
    del id_parts, U_parts
    if not np.array_equal(np.sort(ids), np.sort(side["trip_id"].to_numpy())):
        raise SpecError(
            f"{where}: the spec's filter: must pick the trips in between: "
            "chooser.trip_num > 1 and chooser.trip_num < chooser.trip_count"
        )
    rows = _rows(ids)

    stops, prob, ahead = _choose(side, U, rows, step.project.streams.step(f"{model.name}"))
    depart = _departs(trips, stops)
    keys = trips["trip_id"].to_numpy()
    p = np.ones(len(keys))
    between = ~trips["fixed"].to_numpy()
    p[between] = np.array([prob[k] for k in side["trip_id"].to_list()])
    margin = None
    if METHOD.get() == "eet":  # a trip in between carries its leg's margin; the fixed ones chose nothing
        margin = np.full(len(keys), np.nan)
        margin[between] = np.array([ahead[k] for k in side["trip_id"].to_list()])
    return ChoiceResult(
        model.name, model.choosers, keys, depart, p, np.zeros(len(keys)), np.ones(len(keys)), "micro", margin=margin
    )


def _trips(step, kept) -> pl.DataFrame:
    """trip_id, tour, outbound, trip_num, trip_count, leg_duration, start, end, fixed. None of them blank."""
    decl = step.project.declarations
    key = decl.entities["trips"].key
    tours = step.table("tours").select(pl.col(decl.entities["tours"].key).cast(pl.Int64).alias("tour"), "start", "end")
    trips = (
        kept.select(
            pl.col(key).cast(pl.Int64).alias("trip_id"),
            pl.col("tour").cast(pl.Int64),
            pl.col("outbound"),
            pl.col("trip_num").cast(pl.Int64),
            pl.col("trip_count").cast(pl.Int64),
            pl.col("leg_duration").cast(pl.Int64),
        )
        .join(tours, on="tour", how="left")
        .with_columns(fixed=(pl.col("trip_num") == 1) | (pl.col("trip_num") == pl.col("trip_count")))
        .sort("trip_id")
    )
    for col in ("leg_duration", "start", "end"):
        blank = trips.filter(pl.col(col).is_null())["trip_id"].to_list()
        if blank:
            raise DataError(f"{len(blank)} trips have no {col}, so they get no hour, e.g. {key} {blank[:5]}")
    return trips


def _rows(ids: np.ndarray):
    """A function from trip ids to their rows of U (ids found by searching the sorted keys)."""
    order = np.argsort(ids, kind="stable")
    sorted_ids = ids[order]

    def rows(keys: np.ndarray) -> np.ndarray:
        return order[np.searchsorted(sorted_ids, keys)]

    return rows


def _by_hours(U, col) -> np.ndarray:
    """The utilities with column h for h hours at the stop (-inf where the grid has no h)."""
    out = np.full((U.shape[0], int(col.max()) + 1), -np.inf)
    out[:, col] = U
    return out


def splits(parts: int, hours: int) -> np.ndarray:
    """Every way to split `hours` into `parts` parts of 0 or more, ordered by name as in
    ActivitySim (the parts joined by "_", so 0_10_2 comes before 0_1_11)."""
    if parts == 1:
        return np.array([[hours]], dtype=np.int64)
    out = [
        np.column_stack([np.full(len(rest), h), rest])
        for h in range(hours + 1)
        for rest in [splits(parts - 1, hours - h)]
    ]
    sp = np.concatenate(out)
    names = ["_".join(map(str, r)) for r in sp.tolist()]
    return sp[np.argsort(np.array(names), kind="stable")]


def _choose(
    side: pl.DataFrame, U: np.ndarray, rows, stream: StepStream
) -> tuple[dict[int, int], dict[int, float], dict[int, float]]:
    """Each trip in between: the hours at the stop before it, its leg's split's probability
    and, with error terms, the margin the split won by."""
    stops: dict[int, int] = {}
    prob: dict[int, float] = {}
    margin: dict[int, float] = {}
    legs = (
        side.sort("trip_num")
        .group_by("tour", "outbound", maintain_order=True)
        .agg("trip_id", pl.col("trip_count").first(), pl.col("leg_duration").first())
        .sort("tour", "outbound")
    )
    for (count, hours), group in legs.group_by("trip_count", "leg_duration"):
        sp = splits(int(count) - 1, int(hours))[:, 1:]  # the first part is the time before trip 2
        members = np.array(group["trip_id"].to_list(), dtype=np.int64)  # legs x trips 2..count-1
        r = rows(members)
        V = sum(U[r[:, t][:, None], sp[None, :, t]] for t in range(sp.shape[1]))
        with np.errstate(invalid="ignore", over="ignore"):
            top = V.max(axis=1, keepdims=True)
            e = np.exp(V - top)
            P = e / e.sum(axis=1, keepdims=True)
        leg = group["tour"].to_numpy().astype(np.int64) * 2 + (~group["outbound"].to_numpy()).astype(np.int64)
        if METHOD.get() == "eet":  # an error per leg and way to split its hours, keyed by the split
            ways = alt_keys(np.array(["_".join(map(str, row)) for row in sp.tolist()], dtype=object))
            pick, ahead = pick_with_errors(np.where(np.isnan(V), -np.inf, V), leg, ways, stream)
            margin.update(zip(members.ravel().tolist(), np.repeat(ahead, members.shape[1]).tolist()))
        else:
            u = stream.uniform(leg)[:, 0]
            pick = np.minimum((np.cumsum(P, axis=1) <= u[:, None]).sum(axis=1), P.shape[1] - 1)
        chosen = sp[pick]
        stops.update(zip(members.ravel().tolist(), chosen.ravel().tolist()))
        p = P[np.arange(len(pick)), pick]
        prob.update(zip(members.ravel().tolist(), np.repeat(p, members.shape[1]).tolist()))
    return stops, prob, margin


def _departs(trips, stops) -> np.ndarray:
    """Each trip's hour: the leg's first trip from the tour's ends, the trips in between
    from the hours at the stops before them, the last at the leg's end."""
    t = trips.with_columns(
        hours=pl.Series([stops.get(k, 0) for k in trips["trip_id"].to_list()], dtype=pl.Int64),
        first=pl.when(pl.col("outbound")).then(pl.col("start")).otherwise(pl.col("end") - pl.col("leg_duration")),
        last=pl.when(pl.col("outbound")).then(pl.col("start") + pl.col("leg_duration")).otherwise(pl.col("end")),
    )
    t = t.sort("tour", "outbound", "trip_num").with_columns(
        before=pl.col("hours").cum_sum().over("tour", "outbound"),
    )
    t = t.with_columns(
        depart=pl.when(pl.col("trip_num") == pl.col("trip_count"))
        .then(pl.col("last"))
        .otherwise(pl.col("first") + pl.col("before"))
    ).sort("trip_id")
    return t["depart"].to_numpy().astype(np.int64)


def reads(model, options) -> list[str]:
    """The tours' hours and the trips' order, for the graph."""
    return ["tours.start", "tours.end", *(f"trips.{c}" for c in ("tour", "outbound", "trip_num", "trip_count"))]


def check(model, options) -> None:
    """The kind has no settings."""
    settings.takes(options, (), "")


KIND = Kind(run=leg_departures, reads=reads, meets=never, check=check)
