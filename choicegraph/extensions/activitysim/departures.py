"""The departures kind: the hour each trip leaves (ActivitySim's trip_scheduling).

The first trip out leaves at the tour's start and the last trip back at its end; so do
all the trips of an at-work subtour. Every other trip draws its hour from the project's
spec, a probabilities: table (one column per hour, from `first_hour` on), in the
window the trips before it leave: out, in trip_num order, from the hour the trip before
left; back, in reverse order, up to the hour the trip after leaves. A tour's work trips
leave the at-work subtours' time free, and the trips back leave no earlier than the
last trip out. School escort trips (trips.school_escort, made by activitysim.school_escort_trips) keep
the hour escorting gave them and are left out, as ActivitySim leaves them out.

As in ActivitySim (departure mode, logic version 1), the window cuts the table's row
without scaling it up, except for the first trip drawn in each direction; the share it
cuts off is the chance the trip fails. A failed trip's whole direction draws again,
from the start, up to `max_iterations` times; in the last, a trip that fails leaves at
the earliest hour it may (out) or the latest (back). The step's with: names the
options:

    with: {first_hour: 5, max_iterations: 100}

With `relative: true` (ActivitySim's relative mode, as in SANDAG's ABM3) a trip draws how
many periods after the trip before it leaves, not its hour: alternative j is j +
first_hour periods after `earliest`. Both directions go in trip_num order. Out, each
trip's `earliest` is when the trip before it left; back, the first trip's is when the
tour's last trip out left (logic version 2: the tour's start if none was drawn), and
each next one's when the trip before it left. The spec's table row can depend on the
window, so before each round the kind gives the trips drawing in it their `earliest`
and `latest` columns and works out the prepare: block again on them. The rows are not
cut to the window, and no trip fails.
"""

from __future__ import annotations

from contextvars import ContextVar

import numpy as np
import polars as pl

from choicegraph.extend import ChoiceResult, Kind, SpecError, never, positions

from . import settings

AS_ACTIVITYSIM: ContextVar[bool] = ContextVar("AS_ACTIVITYSIM", default=False)  # see _iteration
_OPTS = {"first_hour": 5, "max_iterations": 1, "relative": False}


def options(model, given, decl) -> dict:
    says = "first_hour (the hour of the table's first column), max_iterations and relative"
    settings.takes(given, _OPTS, says)
    settings.whole(given, "first_hour")
    settings.whole(given, "max_iterations", 1)
    settings.yes_no(given, "relative")
    return {**_OPTS, **given}


def departures(step, model, compiled):
    where = f"{model.name} (kind activitysim.departures)"
    opts = step.options
    if step.mode != "micro":
        raise SpecError(f"{where}: each trip leaves after the one before, so it runs in micro mode only")
    if model.prepare is None or model.prepare.lookup is None:
        raise SpecError(f"{where}: the spec is a probabilities: table, one column per hour")
    trips = legs(step)
    if not trips.height:
        return None
    hours = opts["first_hour"] + np.arange(len(model.alternative_names))
    if opts["relative"]:
        depart = relative(step, model, trips, hours, where)
        return _result(model, trips, depart)

    # the table's row for every trip that draws (the spec's filter: picks them)
    id_parts, P_parts = [], []
    for bound in step.model_chunks(compiled, model):  # a chunk of the trips at a time, each prepared as it is bound
        id_parts.append(np.asarray(bound.ids).astype(np.int64))
        P_parts.append(np.asarray(bound.probabilities(), dtype=np.float64))
        del bound
    ids = np.concatenate(id_parts)
    P = np.concatenate(P_parts)
    del id_parts, P_parts
    drawn = trips.filter(~pl.col("fixed"))
    if not np.array_equal(np.sort(ids), np.sort(drawn["trip_id"].to_numpy())):
        raise SpecError(
            f"{where}: the spec's filter: must pick the trips that draw an hour: all but the first "
            f"trip out, the last trip back and the trips of at-work subtours"
        )
    rows = np.full(trips.height, -1)  # each trip's row of P, -1 for the trips that do not draw
    rows[positions(trips["trip_id"].to_numpy(), ids)] = np.arange(len(ids))

    depart = schedule(trips, P, rows, hours, opts["max_iterations"], step.streams, model.name)
    return _result(model, trips, depart)


def _result(model, trips, depart) -> ChoiceResult:
    keys = trips["trip_id"].to_numpy()
    leave, prob = depart[0].astype(np.int64), depart[1].astype(np.float64)
    return ChoiceResult(
        model.name,
        model.choosers,
        keys,
        leave,
        prob,
        np.zeros(len(keys)),
        np.ones(len(keys)),
        "micro",
    )


def relative(step, model, trips, offsets, where) -> tuple[np.ndarray, np.ndarray]:
    """Each trip's hour and probability in relative mode, in the trips' order: one draw a trip, round by round."""
    decl = step.declarations
    key = decl.entities["trips"].key
    table = step.table("trips")
    t = {c: trips[c].to_numpy() for c in trips.columns}
    ids, out, fixed = t["trip_id"].astype(np.int64), t["outbound"].astype(bool), t["fixed"].astype(bool)
    num, tour = t["trip_num"].astype(np.int64), t["tour"].astype(np.int64)
    earliest, latest = t["earliest"].astype(np.int64), t["latest"].astype(np.int64)
    hour, prob = np.full(len(ids), -1, dtype=np.int64), np.zeros(len(ids))
    hour[fixed], prob[fixed] = t["tour_hour"][fixed], 1.0
    u = step.streams.step(f"{model.name}.i1")
    columns = list(model.prepare.lookup.columns)

    def draw(sel):
        df = pl.DataFrame({key: ids[sel], "earliest": earliest[sel], "latest": latest[sel]})
        df = df.join(table.drop("earliest", "latest", strict=False), on=key, how="left", maintain_order="left")
        df = df.with_columns(pl.col(key).cast(table.schema[key]))
        P = step.prepare(model, df).columns(columns).select(columns).to_numpy().astype(np.float64)
        r = u.uniform(ids[sel])[:, 0]
        j = (np.cumsum(P, axis=1) <= r[:, None]).sum(axis=1)
        if (j >= P.shape[1]).any():
            bad = ids[sel][j >= P.shape[1]]
            raise SpecError(
                f"{where}: {len(bad)} trips drew past the last column of the table (e.g. {bad[:5].tolist()})"
            )
        hour[sel] = earliest[sel] + offsets[j]
        prob[sel] = P[np.arange(len(sel)), j]

    def later(sel, which, r):
        """The trips after round r in sel's tours and direction leave no earlier than sel's."""
        at = dict(zip(tour[sel].tolist(), hour[sel].tolist(), strict=True))
        go = np.flatnonzero(which & (num > r) & np.isin(tour, tour[sel]))
        earliest[go] = [at[k] for k in tour[go].tolist()]

    for direction in (out, ~out):
        sched = np.flatnonzero(direction & ~fixed)
        if direction is not out:  # back: from the tour's last trip out, where one was drawn or set
            went = out & (hour >= 0)
            top = pl.DataFrame({"tour": tour[went], "h": hour[went]}).group_by("tour").agg(pl.col("h").max())
            at = dict(top.iter_rows())
            back = np.flatnonzero(~out)
            earliest[back] = [at.get(k, e) for k, e in zip(tour[back].tolist(), earliest[back].tolist(), strict=True)]
        if not sched.size:
            continue
        for r in range(int(num[sched].min()), int(num[sched].max()) + 1):
            sel = sched[num[sched] == r]
            if sel.size:
                draw(sel)
                later(sel, direction & ~fixed, r)
    return hour, prob


def reads(model, options) -> list[str]:
    """The tours' hours and the trips' order, for the graph."""
    tours = ("start", "end", "tour_category", "parent_tour", "tour_num", "tour_count")
    trips = ("tour", "outbound", "trip_num", "trip_count", "school_escort")
    return [*(f"tours.{c}" for c in tours), *(f"trips.{c}" for c in trips)]


KIND = Kind(run=departures, options=options, reads=reads, meets=never)


def legs(step) -> pl.DataFrame:
    """trip_id, tour, outbound, trip_num, trip_count, tour_hour, earliest, latest, fixed:
    each trip with the hours its tour allows (ActivitySim's set_tour_hour)."""
    decl = step.declarations
    tkey = decl.entities["tours"].key
    tours = step.table("tours", small=True)  # as stored: the columns below are the ones the trips are given
    trips = step.table("trips", small=True)
    if "school_escort" in trips.columns:  # activitysim.school_escort_trips gave these their hour
        trips = trips.filter(~pl.col("school_escort").fill_null(False))
    trips = trips.select(
        pl.col(decl.entities["trips"].key).cast(pl.Int64).alias("trip_id"),
        pl.col("tour").cast(pl.Int64),
        "outbound",
        "trip_num",
        "trip_count",
    )
    t = tours.select(
        pl.col(tkey).cast(pl.Int64).alias("tour"), "start", "end", (pl.col("tour_category") == "atwork").alias("sub")
    )
    subs = tours.filter(pl.col("tour_category") == "atwork").select(
        pl.col("parent_tour").cast(pl.Int64).alias("tour"), "tour_num", "tour_count", "start", "end"
    )
    first = subs.filter(pl.col("tour_num") == 1).select("tour", pl.col("start").alias("sub_start"))
    last = subs.filter(pl.col("tour_num") == pl.col("tour_count")).select("tour", pl.col("end").alias("sub_end"))
    out = pl.col("outbound")
    return (
        trips.join(t, on="tour", how="left")
        .join(first, on="tour", how="left")
        .join(last, on="tour", how="left")
        .with_columns(
            tour_hour=pl.when(out).then(pl.col("start")).otherwise(pl.col("end")),
            earliest=pl.when(~out & pl.col("sub_end").is_not_null()).then(pl.col("sub_end")).otherwise(pl.col("start")),
            latest=pl.when(out & pl.col("sub_start").is_not_null()).then(pl.col("sub_start")).otherwise(pl.col("end")),
            fixed=(out & (pl.col("trip_num") == 1))
            | (~out & (pl.col("trip_num") == pl.col("trip_count")))
            | pl.col("sub"),
        )
        .select("trip_id", "tour", "outbound", "trip_num", "trip_count", "tour_hour", "earliest", "latest", "fixed")
        .sort("trip_id")
    )


def schedule(trips, P, rows, hours, max_iterations, streams, name) -> tuple[np.ndarray, np.ndarray]:
    """Each trip's hour and probability, in the trips' order: ActivitySim's iterations over
    failed directions. rows[i] is trip i's row of P (-1: it does not draw)."""
    n = trips.height
    hour_out, prob_out = np.zeros(n, dtype=np.int64), np.zeros(n)
    done = np.zeros(n, dtype=bool)
    todo = trips.with_row_index("pos")
    for it in range(1, max_iterations + 1):
        last = it == max_iterations
        pos = todo["pos"].to_numpy()
        hour, prob = _iteration(todo, P, rows[pos], hours, streams.step(f"{name}.i{it}"), last)
        bad = todo.filter(pl.Series(np.isnan(hour))).select("tour", "outbound").unique()
        again = todo.join(bad, on=["tour", "outbound"], how="semi")
        keep = ~np.isnan(hour) & (last | ~np.isin(pos, again["pos"].to_numpy()))
        hour_out[pos[keep]], prob_out[pos[keep]], done[pos[keep]] = hour[keep].astype(np.int64), prob[keep], True
        todo = again.select(
            "pos", "trip_id", "tour", "outbound", "trip_num", "trip_count", "tour_hour", "earliest", "latest", "fixed"
        )
        if not todo.height or last:
            break
    if not done.all():
        missing = trips["trip_id"].to_numpy()[~done]
        raise SpecError(f"{name}: {missing.size} trips found no hour to leave (e.g. {missing[:5].tolist()})")
    return hour_out, prob_out


def _neighbours(tour: np.ndarray, out: np.ndarray, num: np.ndarray) -> np.ndarray:
    """The trip after (out) or before (back) each trip in its direction of the same tour, -1 for none:
    the trips sorted by tour, direction and trip_num, the pairs next to each other with trip_num one apart."""
    order = np.lexsort((num, out, tour))
    tour, out, num = tour[order], out[order], num[order]
    pair = (tour[1:] == tour[:-1]) & (out[1:] == out[:-1]) & (num[1:] == num[:-1] + 1)
    first, second = order[:-1][pair], order[1:][pair]
    nxt = np.full(len(order), -1, dtype=np.int64)
    going = out[:-1][pair]  # a pair is out or back as both its trips are
    nxt[first[going]] = second[going]
    nxt[second[~going]] = first[~going]
    return nxt


def _iteration(trips, P, rows, hours, u, last) -> tuple[np.ndarray, np.ndarray]:
    """One pass of ActivitySim's run_trip_scheduling over these trips: each trip's hour
    (nan where it failed) and its probability."""
    t = {c: trips[c].to_numpy() for c in trips.columns}
    n = trips.height
    ids, out, fixed = t["trip_id"].astype(np.int64, copy=False), t["outbound"].astype(bool), t["fixed"].astype(bool)
    num, count = t["trip_num"].astype(np.int64, copy=False), t["trip_count"].astype(np.int64, copy=False)
    earliest, latest = t["earliest"].astype(np.float64), t["latest"].astype(np.float64)
    hour, prob = np.full(n, np.nan), np.zeros(n)
    hour[fixed], prob[fixed] = t["tour_hour"][fixed], 1.0
    nxt = _neighbours(t["tour"].astype(np.int64, copy=False), out, num)
    prow = rows

    def draw(sel, first, adjust):
        if not sel.size:
            return
        p = P[prow[sel]] * ((hours >= earliest[sel, None]) & (hours <= latest[sel, None]))  # nan window: none
        if first:  # the first trip drawn in a direction: its window's shares scaled to 1
            s = p.sum(axis=1, keepdims=True)
            p = np.divide(p, s, out=np.zeros_like(p), where=s > 0)
        r = u.uniform(ids[sel])[:, 0]
        j = (np.cumsum(p, axis=1) <= r[:, None]).sum(axis=1)  # past the last column: the trip fails
        ok = j < len(hours)
        hour[sel[ok]], prob[sel[ok]] = hours[j[ok]], p[ok, j[ok]]
        if last:  # ActivitySim's choose_most_initial
            hour[sel[~ok]] = adjust[sel[~ok]]

    def pass_on(sel, bound, is_end):
        go = sel[~is_end[sel] & (nxt[sel] >= 0)]
        bound[nxt[go]] = np.where(np.isnan(hour[go]), bound[go], hour[go])

    # out: trip_num order, each from the hour the one before left
    if out.any():
        sched = np.flatnonzero(out & ~fixed)
        if sched.size:
            lo = int(num[sched].min())
            for r in range(lo, int(num[sched].max()) + 1):
                sel = sched[num[sched] == r]
                draw(sel, r == lo, earliest)
                pass_on(sel, earliest, num == count)
    # the trips back leave no earlier than the last trip out (logic version 1). In a later iteration that trip out is
    # done and no longer here, so the window is empty and the trip fails to the last iteration, which gives it the
    # latest hour. ActivitySim does so only while some tour still has a trip out to place, so there another household
    # decides it; here it always is, and a block of households gives the hours of the whole run (AS_ACTIVITYSIM: not in
    # `choicegraph compare activitysim`, when it looks whether this makes a choice of ActivitySim's)
    if out.any() or not AS_ACTIVITYSIM.get():
        codes, inv = np.unique(t["tour"], return_inverse=True)
        top = np.full(codes.size, np.nan)
        np.fmax.at(top, inv[out], hour[out])
        earliest[~out] = top[inv[~out]]
    # back: from the trip before the last, backwards, each up to the hour the one after left
    sched = np.flatnonzero(~out & ~fixed)
    if sched.size:
        lo = int(num[sched].min())
        for r in range(lo, int(num[sched].max()) + 1):
            sel = sched[num[sched] == count[sched] - r]
            draw(sel, r == lo, latest)
            pass_on(sel, latest, num == 1)
    return hour, prob
