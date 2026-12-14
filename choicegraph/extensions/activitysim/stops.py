"""The stops kind: each stop's zone, one stop at a time (ActivitySim's trip_destination).

A trip's destination model reads where the trip starts, and an intermediate trip
starts where the stop before it ended. So the kind chooses in rounds, in ascending
order of the round column (trip_num): each round prepares the choosers afresh, runs
the project's spec on that round's trips, sets their link (destination) to the
chosen zone, and sets the next trip of the same leg (the same tour and direction,
round + 1) to start there. The step's with: names the columns:

    with: {round: trip_num, leg: [tour, direction], next: origin}

A trip with no zone available (every zone fails the spec's availability, or the
sample draws none) fails, as in ActivitySim: it keeps its destination, the next trip
starts from where it started, and its id is listed in the step's failed column
(trips.failed, true from that year) for a later step to deal with.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.core.choice import ChoiceResult, run_named
from choicegraph.core.rounds import combine
from choicegraph.spec import SpecError

_KEYS = {"round", "leg", "next"}


def stops(step, model, compiled):
    where = f"{model.name} (kind activitysim.stops)"
    opts = step.step.options.get("with") or {}
    if set(opts) != _KEYS:
        raise SpecError(
            f"{where}: with: takes round (the column that orders the stops), leg (the columns "
            f"a trip shares with the next one) and next (the next trip's link that starts at the stop)"
        )
    if step.mode != "micro":
        raise SpecError(f"{where}: each stop starts where the one before ended, so it runs in micro mode only")
    link_name = step.step.options.get("link")
    if not link_name:
        raise SpecError(f"{where}: names no link: for the chosen zone (e.g. destination)")
    decl = step.project.declarations
    chooser = model.choosers
    key = decl.entities[chooser].key
    out_link, next_link = decl.link(chooser, link_name), decl.link(chooser, str(opts["next"]))
    for name, link in ((link_name, out_link), (opts["next"], next_link)):
        if link is None:
            raise SpecError(f"{where}: {name!r} is not a link of {chooser}")
    entity = model.alternatives_from
    if entity not in decl.entities:
        raise SpecError(f"{where}: the spec's alternatives_from must be a table (e.g. zones)")
    leg = [str(c) for c in (opts["leg"] if isinstance(opts["leg"], list) else [opts["leg"]])]
    rnd = str(opts["round"])
    compiled.allow_stranded = True  # a stop with no zone available fails
    for sub in compiled.submodels.values():
        sub.allow_stranded = True  # a leg with no mode available: logsum -inf

    everyone = step.table(chooser)
    missing = [c for c in [rnd, *leg] if c not in everyone.columns]
    if missing:
        raise SpecError(f"{where}: with: names {missing}, which {chooser} lacks")
    order = everyone.select(key, rnd, *leg)
    parts, failed = [], []
    for r in sorted(order[rnd].drop_nulls().unique().to_list()):
        snap = step.snapshot  # what the rounds before set
        choosers = step.choosers(model).filter(pl.col(rnd) == r)
        data = snap.context(chooser, choosers=choosers, table=step.table)
        res = run_named(compiled, data, choosers, year=step.year, streams=step.project.streams, entity=entity)
        if len(res.keys) == 0:
            continue
        ok = res.prob > 0
        ended = pl.DataFrame({"_k": res.keys[ok], "_at": res.options[ok]}, schema={"_k": pl.Int64, "_at": pl.Int64})
        if not ok.all():  # a failed stop: the next trip starts where it started
            bad = res.keys[~ok]
            failed.append(bad)
            res = _subset(res, ok)
            starts = choosers.filter(pl.col(key).cast(pl.Int64).is_in(pl.Series(bad, dtype=pl.Int64).implode())).select(
                pl.col(key).cast(pl.Int64).alias("_k"), pl.col(next_link.name).cast(pl.Int64).alias("_at")
            )
            ended = pl.concat([ended, starts])
        if len(res.keys):
            step.world.link(out_link.id, res.keys, res.options, step.year)
        nxt = (
            order.with_columns(pl.col(key).cast(pl.Int64))
            .join(ended.rename({"_k": key}), on=key, how="inner")
            .select(*leg, pl.col(rnd) + 1, "_at")
            .join(order, on=[*leg, rnd], how="inner")
        )
        if nxt.height:
            step.world.link(next_link.id, nxt[key].to_numpy(), nxt["_at"].to_numpy(), step.year)
        parts.append(res)
    _mark_failed(step, chooser, key, np.concatenate(failed) if failed else np.array([], dtype=np.int64))
    return combine(parts, model, alternatives=entity)


def writes(model, options) -> dict[str, list[str]]:
    """Where the next trip starts and which stops found no zone, for lint and the graph."""
    return {model.choosers: [options["next"], "failed"]}


def reads(model, options) -> dict[str, list[str]]:
    leg = options["leg"]
    return {model.choosers: [options["round"], *(leg if isinstance(leg, list) else [leg])]}


stops.writes, stops.reads = writes, reads  # type: ignore[attr-defined]  # function attributes, read by core.graph via getattr


def _subset(res: ChoiceResult, keep: np.ndarray) -> ChoiceResult:
    """The result's rows where keep is true (the stops that found a zone)."""
    reasons = res.reasons
    if reasons is not None:
        reasons = reasons.filter(pl.col("key").is_in(res.keys[keep]))
    return ChoiceResult(
        res.model,
        res.chooser,
        res.keys[keep],
        res.options[keep],
        res.prob[keep],
        res.logsum[keep],
        res.weight[keep],
        res.kind,
        labels=res.labels,
        alternatives=res.alternatives,
        reasons=reasons,
        margin=res.margin[keep] if res.margin is not None else None,
    )


def _mark_failed(step, chooser: str, key: str, ids: np.ndarray) -> None:
    if "failed" not in step.project.declarations.entities[chooser].attrs:
        if ids.size:
            raise SpecError(
                f"{chooser}: {ids.size} stops found no zone (e.g. {ids[:5].tolist()}); "
                f"declare {chooser}.failed to keep them"
            )
        return
    t = step.table(chooser).select(key)
    step.world.update(
        chooser,
        t.with_columns(pl.col(key).is_in(pl.Series(ids, dtype=t[key].dtype).implode()).alias("failed")),
        step.year,
    )
