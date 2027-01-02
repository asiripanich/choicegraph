"""The stops kind: each stop's zone, one stop at a time (ActivitySim's trip_destination).

A trip's destination model reads where the trip starts, and an intermediate trip
starts where the stop before it ended. So the kind chooses in rounds, in ascending
order of the round column (trip_num): each round prepares that round's trips, runs
the project's spec on them, and sets the next trip of the same leg (the same tour and
outbound, round + 1) to start at the chosen zone. The rounds work on one frame of the
trips, so the table is built once, and the derived columns that read the origin are worked
out again for each round's trips; the links (destination, and the next trip's origin) are
written once, after the last round. The step's with: names the columns:

    with: {round: trip_num, leg: [tour, outbound], next: origin}

A trip with no zone available (every zone fails the spec's availability, or the
sample draws none) fails, as in ActivitySim: it keeps its destination, the next trip
starts from where it started, and its id is listed in the step's failed column
(trips.failed) for a later step to deal with.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from choicegraph.extend import ChoiceResult, DataError, Kind, SpecError, combine, never

from . import settings

_KEYS = ("round", "leg", "next")


@dataclass
class Plan:
    """What the step's with: and links say, checked once."""

    where: str
    chooser: str
    key: str
    out_link: Any
    next_link: Any
    entity: str
    leg: list[str]
    rnd: str


@dataclass
class Stops:
    """What a run of rounds chose, not yet written anywhere.

    parts: each round's result (stops that found no zone left out); failed: their keys;
    zones: (trip keys, zones) to link as the trips' destinations; starts: (trip keys,
    zones) to link as the trips' origins, one row per trip that follows a stop."""

    parts: list[ChoiceResult]
    failed: np.ndarray
    zones: tuple[np.ndarray, np.ndarray]
    starts: pl.DataFrame


def options(model, given, decl) -> dict:
    says = (
        "round (the column that orders the stops), leg (the columns "
        "a trip shares with the next one) and next (the next trip's link that starts at the stop)"
    )
    settings.takes(given, _KEYS, says, needs=_KEYS)
    order, after = (settings.name(f"with: {key}:", given[key]) for key in ("round", "next"))
    leg = settings.names("with: leg:", given["leg"])
    if decl.link(model.choosers, after) is None:
        raise SpecError(f"{after!r} is not a link of {model.choosers}")
    return {"round": order, "leg": leg, "next": after}


def plan(step, model, compiled) -> Plan:
    """Check the step's links; ready the compiled model for stops that find no zone."""
    where = f"{model.name} (kind activitysim.stops)"
    opts = step.options
    link_name = step.step.options.get("link")
    if not link_name:
        raise SpecError(f"{where}: names no link: for the chosen zone (e.g. destination)")
    decl = step.declarations
    chooser = model.choosers
    out_link, next_link = decl.link(chooser, link_name), decl.link(chooser, opts["next"])
    if out_link is None:
        raise SpecError(f"{where}: {link_name!r} is not a link of {chooser}")
    entity = model.alternatives_from
    if entity not in decl.entities:
        raise SpecError(f"{where}: the spec's alternatives_from must be a table (e.g. zones)")
    compiled.allow_stranded = True  # a stop with no zone available fails
    for sub in compiled.submodels.values():
        sub.allow_stranded = True  # a leg with no mode available: logsum -inf
    return Plan(where, chooser, decl.entities[chooser].key, out_link, next_link, entity, opts["leg"], opts["round"])


def choose(step, model, compiled, p: Plan, rows: pl.DataFrame) -> Stops:
    """Choose the stops of `rows`, round by round, each starting where the one before ended.

    rows: the trips taking part, which need not be as the project's table has them. The world is not written to, so
    the table views are built once, not after each round: the only column a round changes for the next is the origin,
    kept here, and only the round's own rows are prepared, with the derived columns that read the origin worked out
    again."""
    missing = [c for c in [p.rnd, *p.leg] if c not in rows.columns]
    if missing:
        raise SpecError(f"{p.where}: with: names {missing}, which {p.chooser} lacks")
    key, nxt_name = p.key, p.next_link.name
    order = rows.select(pl.col(key).cast(pl.Int64), p.rnd, *p.leg)
    seen: dict[str, pl.DataFrame] = {}  # the other tables, which no round changes
    wide = {step.world.zones, p.entity}  # the engine reads the zones' columns whole: they are handed wide

    def others(name: str) -> pl.DataFrame:
        if name not in seen:
            seen[name] = step.table(name, small=name not in wide)  # as stored: a chunk is widened when it is cut
        return seen[name]

    rederive = step.rederive(p.chooser, rows.columns, {nxt_name}, p.where)
    parts: list[ChoiceResult] = []
    failed: list[np.ndarray] = []
    zones: list[tuple[np.ndarray, np.ndarray]] = []
    starts: list[pl.DataFrame] = []
    for r in sorted(order[p.rnd].drop_nulls().unique().to_list()):
        mine = rows.filter(pl.col(p.rnd) == r)
        if starts:  # where the stops before it ended: the round before is the only one that gives them
            at = starts[-1].rename({key: "_k"})
            mine = (
                mine.join(at, left_on=pl.col(key).cast(pl.Int64), right_on="_k", how="left", maintain_order="left")
                .with_columns(pl.coalesce(pl.col("_at"), pl.col(nxt_name).cast(pl.Int64)).alias(nxt_name))
                .drop("_at")
            )
            mine = rederive(mine)
        # the round's trips are prepared a chunk at a time as they are bound; the trips table the links read is theirs
        res = step.run(
            model,
            compiled,
            mine,
            table=lambda name, mine=mine: others(name) if name != p.chooser else mine,
        )
        if len(res.keys) == 0:
            continue
        ok = res.prob > 0
        ended = pl.DataFrame({"_k": res.keys[ok], "_at": res.options[ok]}, schema={"_k": pl.Int64, "_at": pl.Int64})
        if not ok.all():  # a failed stop: the next trip starts where it started
            bad = res.keys[~ok]
            failed.append(bad)
            res = _subset(res, ok)
            begun = mine.filter(pl.col(key).cast(pl.Int64).is_in(pl.Series(bad, dtype=pl.Int64).implode())).select(
                pl.col(key).cast(pl.Int64).alias("_k"), pl.col(nxt_name).cast(pl.Int64).alias("_at")
            )
            ended = pl.concat([ended, begun])
        if len(res.keys):
            zones.append((res.keys, res.options))
        follow = (
            order.join(ended.rename({"_k": key}), on=key, how="inner")
            .select(*p.leg, pl.col(p.rnd) + 1, "_at")
            .join(order, on=[*p.leg, p.rnd], how="inner")
            .select(key, "_at")
        )
        starts.append(follow)
        parts.append(res)
    cat = lambda xs, i: np.concatenate([x[i] for x in xs]) if xs else np.array([], dtype=np.int64)
    return Stops(
        parts,
        np.concatenate(failed) if failed else np.array([], dtype=np.int64),
        (cat(zones, 0), cat(zones, 1)),
        pl.concat(starts) if starts else pl.DataFrame(schema={key: pl.Int64, "_at": pl.Int64}),
    )


def write(step, p: Plan, out: Stops) -> None:
    """Link the chosen zones and the next trips' origins, once for all the rounds."""
    if len(out.zones[0]):
        step.world.link(p.out_link.id, *out.zones)
    if out.starts.height:
        step.world.link(p.next_link.id, out.starts[p.key].to_numpy(), out.starts["_at"].to_numpy())


def stops(step, model, compiled):
    p = plan(step, model, compiled)
    everyone = step.table(
        p.chooser, small=True
    )  # as stored (narrow integers, Enum labels): each round widens its own chunks
    keys = everyone[p.key]  # the key alone: the writes below drop the table's views, and reading it again builds them
    out = choose(step, model, compiled, p, everyone)
    del everyone
    write(step, p, out)
    _mark_failed(step, p.chooser, keys, out.failed)
    return combine(out.parts, model, alternatives=p.entity)


def on_survey(step, model, observed=()) -> None:
    """Point each trip at the end of its leg, where a run has it going until its stop is chosen: the logsum of the way
    on from a zone is to there. A leg ends where its last trip does."""
    chooser, opts, link = model.choosers, step.options, step.step.options["link"]
    key = step.key(chooser)
    trips = step.table(chooser).select(key, opts["round"], *opts["leg"], link)
    last = pl.col(link).sort_by(opts["round"]).last().over(opts["leg"])
    trips = trips.select(key, end=last).drop_nulls()
    step.world.link(f"{chooser}.{link}", trips[key].to_numpy(), trips["end"].cast(pl.Int64).to_numpy())


def before(step, model, compiled) -> list[str]:
    """The trips as they were when each stop was chosen, for a call on its own: a trip starts where the stop before it
    ended, which the run has left there, and goes to the end of its leg."""
    p = plan(step, model, compiled)
    if model.name not in step.log.models:
        raise DataError(
            f"{p.where}: a stop starts where the stop before it ended, and this project has none yet. Run it past the step, "
            "or open a finished run with choicegraph.load(folder); a call on a project stopped before the step is not supported"
        )
    on_survey(step, model)
    return [f"{model.choosers}.{step.step.options['link']}"]


def writes(model, options) -> list[str]:
    """Where the next trip starts and which stops found no zone, for check and the graph."""
    return [f"{model.choosers}.{options['next']}", f"{model.choosers}.failed"]


def reads(model, options) -> list[str]:
    return [f"{model.choosers}.{c}" for c in (options["round"], *options["leg"])]


KIND = Kind(
    run=stops,
    options=options,
    writes=writes,
    reads=reads,
    on_survey=on_survey,
    before=before,
    meets=never,
    micro="each stop starts where the one before ended",
)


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


def _mark_failed(step, chooser: str, keys: pl.Series, ids: np.ndarray) -> None:
    if "failed" not in step.declarations.entities[chooser].attrs:
        if ids.size:
            raise SpecError(
                f"{chooser}: {ids.size} stops found no zone (e.g. {ids[:5].tolist()}); "
                f"declare {chooser}.failed to keep them"
            )
        return
    step.world.update(
        chooser,
        pl.DataFrame(
            {keys.name: keys, "failed": keys.is_in(pl.Series(ids, dtype=keys.dtype).implode())},
        ),
    )
