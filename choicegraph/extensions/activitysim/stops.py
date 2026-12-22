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

from choicegraph.core import expr as cexpr
from choicegraph.core.choice import ChoiceResult
from choicegraph.core.extensions import Kind, never
from choicegraph.core.rounds import combine
from choicegraph.spec import SpecError

from . import settings

_KEYS = {"round", "leg", "next"}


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


def plan(step, model, compiled) -> Plan:
    """Check the step's with: and links; ready the compiled model for stops that find no zone."""
    where = f"{model.name} (kind activitysim.stops)"
    opts = step.step.options.get("with") or {}
    if step.mode != "micro":
        raise SpecError(f"{where}: each stop starts where the one before ended, so it runs in micro mode only")
    link_name = step.step.options.get("link")
    if not link_name:
        raise SpecError(f"{where}: names no link: for the chosen zone (e.g. destination)")
    decl = step.project.declarations
    chooser = model.choosers
    out_link, next_link = decl.link(chooser, link_name), decl.link(chooser, str(opts["next"]))
    for name, link in ((link_name, out_link), (opts["next"], next_link)):
        if link is None:
            raise SpecError(f"{where}: {name!r} is not a link of {chooser}")
    entity = model.alternatives_from
    if entity not in decl.entities:
        raise SpecError(f"{where}: the spec's alternatives_from must be a table (e.g. zones)")
    compiled.allow_stranded = True  # a stop with no zone available fails
    for sub in compiled.submodels.values():
        sub.allow_stranded = True  # a leg with no mode available: logsum -inf
    leg = [str(c) for c in (opts["leg"] if isinstance(opts["leg"], list) else [opts["leg"]])]
    return Plan(where, chooser, decl.entities[chooser].key, out_link, next_link, entity, leg, str(opts["round"]))


def choose(step, model, compiled, p: Plan, rows: pl.DataFrame, changed: frozenset[str] = frozenset()) -> Stops:
    """Choose the stops of `rows`, round by round, each starting where the one before ended.

    rows: the trips taking part, as the project's table has them, except for the columns
    named in `changed` (what an earlier try set in them). The world is not written to, so
    the table views are built once, not after each round: the only column a round changes
    for the next is the origin, kept here, and only the round's own rows are prepared. The
    derived columns that read a changed column or the origin are worked out again."""
    missing = [c for c in [p.rnd, *p.leg] if c not in rows.columns]
    if missing:
        raise SpecError(f"{p.where}: with: names {missing}, which {p.chooser} lacks")
    key, nxt_name = p.key, p.next_link.name
    order = rows.select(pl.col(key).cast(pl.Int64), p.rnd, *p.leg)
    snap = step.snapshot
    seen: dict[str, pl.DataFrame] = {}  # the other tables, which no round changes
    indexes: dict = {}  # the key index of each table a link path crosses, built once for every round
    wide = {snap.world.zones, p.entity}  # the engine reads the zones' columns whole: they are handed wide

    def others(name: str) -> pl.DataFrame:
        if name not in seen:
            seen[name] = step.table(name, small=name not in wide)  # as stored: a chunk is widened when it is cut
        return seen[name]

    stale = {True: _reading(step, p, changed | {nxt_name}), False: _reading(step, p, changed)}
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
        mine = _derive(step, p, mine, stale[bool(starts)], snap, others, indexes)
        # the round's trips are prepared a chunk at a time as they are bound; the trips table the links read is theirs
        res = step.run(
            model,
            compiled,
            mine,
            table=lambda name, mine=mine: others(name) if name != p.chooser else mine,
            entity=p.entity,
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
    cat = lambda xs, i: np.concatenate([x[i] for x in xs]) if xs else np.array([], dtype=np.int64)  # noqa: E731
    return Stops(
        parts,
        np.concatenate(failed) if failed else np.array([], dtype=np.int64),
        (cat(zones, 0), cat(zones, 1)),
        pl.concat(starts) if starts else pl.DataFrame(schema={key: pl.Int64, "_at": pl.Int64}),
    )


def _reading(step, p: Plan, columns: frozenset[str] | set[str]) -> dict[str, Any]:
    """The chooser's derived columns that read any of `columns`, directly or through other
    derived columns, as parsed formulas."""
    derived = step.project.declarations.entities[p.chooser].derived
    trees = {n: cexpr.parse(src, f"{p.chooser}.{n}") for n, src in derived.items()}
    hit: dict[str, Any] = {}
    grew = True
    while grew:
        grew = False
        for n, tree in trees.items():
            reads = cexpr.names(tree) | {q.split(".")[0] for q in cexpr.paths(tree)}
            if n not in hit and reads & (set(columns) | set(hit)):
                if cexpr.aggregates(tree):
                    raise SpecError(
                        f"{p.where}: {p.chooser}.{n} counts or sums other rows and reads "
                        f"{sorted(reads & (set(columns) | set(hit)))}, which change from round to round; "
                        f"derive it from the chooser's own columns and links"
                    )
                hit[n], grew = tree, True
    return hit


def _derive(step, p: Plan, df: pl.DataFrame, stale: dict[str, Any], snap, table, indexes: dict) -> pl.DataFrame:
    """The derived columns in `stale` worked out again over the rows of df."""
    skims = step.project.world.current_skims()
    constants = step.project.declarations.constants
    pending = dict(stale)
    while pending:
        ready = [n for n, tree in pending.items() if not cexpr.names(tree) & set(pending)]
        if not ready:
            raise SpecError(f"{p.where}: derived columns {sorted(pending)} read each other in a loop")
        for n in ready:
            tree = pending.pop(n)
            paths = sorted(cexpr.paths(tree))
            for path in paths:
                df = df.with_columns(snap.path_values(p.chooser, df, path, table, indexes).alias(path))
            df = df.with_columns(cexpr.to_polars(tree, skims, df.schema, constants).alias(n)).drop(paths)
    return df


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


def writes(model, options) -> dict[str, list[str]]:
    """Where the next trip starts and which stops found no zone, for lint and the graph."""
    return {model.choosers: [options["next"], "failed"]}


def reads(model, options) -> dict[str, list[str]]:
    leg = options["leg"]
    return {model.choosers: [options["round"], *(leg if isinstance(leg, list) else [leg])]}


def check(model, options) -> None:
    """The step's with:, for lint and before the step runs."""
    says = (
        "round (the column that orders the stops), leg (the columns a trip shares with the next one) "
        "and next (the next trip's link that starts at the stop)"
    )
    settings.takes(options, _KEYS, says, needs=("round", "leg", "next"))


KIND = Kind(run=stops, writes=writes, reads=reads, meets=never, check=check)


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
    if "failed" not in step.project.declarations.entities[chooser].attrs:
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
