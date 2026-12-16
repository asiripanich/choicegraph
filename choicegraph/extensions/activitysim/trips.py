"""ActivitySim's trip_purpose_and_destination: another try for the stops that found no zone.

trip_destination (the stops kind) leaves a stop with no zone available in trips.failed.
This step gives each leg with a failed stop (the trips of the same tour and direction)
another go: it draws the leg's purposes again with the project's trip_purpose step, then
its stops' zones with the trip_destination step, up to `max_iterations` times, each try
with its own random numbers. The step's with: names the two steps:

    - python: trips.trip_purpose_and_destination
      with: {purpose: trip_purpose, destination: trip_destination, max_iterations: 5}

What still fails after the last try is dropped as in ActivitySim (cleanup_failed_trips):
the failed trips end, the rest of their leg is numbered again (trip_num, trip_count), and
each trip but the first out starts where the trip before it in the tour ended. Each try's
choices go in the choice log as <model>.retry<n>.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from choicegraph.core.choice import ChoiceResult
from choicegraph.core.project import StepContext
from choicegraph.core.rounds import combine
from choicegraph.narrow import widen
from choicegraph.extensions.activitysim.stops import choose as stops_choose
from choicegraph.extensions.activitysim.stops import plan as stops_plan
from choicegraph.spec import SpecError

TRIPS = "trips"
_KEYS = {"purpose", "destination", "max_iterations"}


def trip_purpose_and_destination(ctx) -> None:
    where = f"{ctx.package.name}.trips.trip_purpose_and_destination"
    opts = ctx.step.options.get("with") or {}
    if not {"purpose", "destination"} <= set(opts) or set(opts) - _KEYS:
        raise SpecError(
            f"{where}: with: takes purpose and destination (the labels of the trip_purpose and "
            "trip_destination steps) and max_iterations (5 if left out)"
        )
    if ctx.mode != "micro":
        raise SpecError(f"{where}: runs in micro mode only, like the stops it tries again")
    tries = int(opts.get("max_iterations", 5))
    if tries < 1:
        raise SpecError(f"{where}: max_iterations must be 1 or more")
    project, decl = ctx.project, ctx.project.declarations
    steps = {s.label: s for p in project.packages for s in decl.packages[p].steps if s.kind == "model"}
    purpose, destination = (steps.get(str(opts[k])) for k in ("purpose", "destination"))
    for name, s in (("purpose", purpose), ("destination", destination)):
        if s is None:
            raise SpecError(f"{where}: with: {name}: {opts[name]!r} is not a model step of the project")
    assert purpose is not None and destination is not None
    column = purpose.options.get("as")
    if not isinstance(column, str):
        raise SpecError(f"{where}: the {purpose.label} step keeps no purpose column (as:)")
    key = decl.entities[TRIPS].key
    if "failed" not in decl.entities[TRIPS].attrs:
        return  # the stops step would have stopped had any failed

    # The tries run on a frame of the legs that failed, as the tries before left them, and
    # the world is written once, after the last: every write drops the views of the whole
    # trips table, and the next read of it builds them again.
    plain = _plain(ctx, {"failed", "tour", "direction"}, wide=False)
    if not plain["failed"].fill_null(False).any():
        return
    # the tries need the legs that failed only, and the columns the two steps read: cut from the stored
    # (narrow) tables the steps are given, so no table of every trip is widened
    state, touched = _failed_legs(ctx, plain, purpose, destination), False
    del plain
    kept = _Kept(key)
    exhausted = True
    for n in range(1, tries + 1):
        if not state["failed"].fill_null(False).any():
            exhausted = False
            break
        state = _bad_legs(state)
        touched = True
        state = _try(ctx, purpose, n, state, column, kept)
        state = _try(ctx, destination, n, state, None, kept)
    if touched:
        _flush(ctx, kept)
    if exhausted:
        _cleanup(ctx, key)


def _plain(ctx, columns: set[str], wide: bool = True) -> pl.DataFrame:
    """The trips with the key, the links and these columns, without the derived columns (which are
    worked out over every trip: a step that reads only these does not need them). wide=False: as stored."""
    if ctx.contract is not None:
        ctx.contract.read(TRIPS)
    return ctx.project.view(TRIPS, derived=set(), columns=frozenset(columns), wide=wide)


def _failed_legs(ctx, plain: pl.DataFrame, *steps) -> pl.DataFrame:
    """The trips of the legs with a failed trip, wide, with the columns each of the steps is given (the
    columns it reads, derived ones worked out) and the failed flag. Each step's table is cut as stored
    and cut down to these legs before the next is made, so no whole table is held or widened."""
    project = ctx.project
    key = project.declarations.entities[TRIPS].key
    legs = _bad_legs(plain)
    base = legs.select(key, "failed", "tour", "direction")
    ids = legs[key]
    for step in steps:
        sub = StepContext(project, project.declarations.packages[step.package], step, ctx.mode)
        mine = sub.table(TRIPS, small=True)
        mine = mine.filter(pl.col(key).is_in(ids.implode()))
        new = [c for c in mine.columns if c not in base.columns]
        base = base.join(mine.select(key, *new), on=key, how="left", maintain_order="left")
    return widen(base)


def _bad_legs(trips: pl.DataFrame) -> pl.DataFrame:
    """The trips whose leg (tour and direction) has a failed trip: the legs found once, then a semi join."""
    legs = trips.filter(pl.col("failed").fill_null(False)).select("tour", "direction").unique()
    return trips.join(legs, on=["tour", "direction"], how="semi", maintain_order="left")


@dataclass
class _Kept:
    """What the tries chose and the world has not seen: per trip, the last value of its purpose
    and failed flag, and of each link it moved."""

    key: str
    columns: dict[str, list[pl.DataFrame]] = field(default_factory=dict)  # name -> (key, value) per try
    links: dict[str, list[pl.DataFrame]] = field(default_factory=dict)  # link id -> (key, target) per try

    def last(self, rows: list[pl.DataFrame]) -> pl.DataFrame:
        return pl.concat(rows).unique(self.key, keep="last", maintain_order=True)


class _Streams:
    """The project's random numbers, apart for each try (name#retry<n>)."""

    def __init__(self, streams, n: int):
        self._s, self._n = streams, n

    def step(self, name: str):
        return self._s.step(f"{name}#retry{self._n}")


def _set(trips: pl.DataFrame, key: str, column: str, new: pl.DataFrame) -> pl.DataFrame:
    """The trips with `column` taken from `new` (the key and the column) for the trips it has."""
    if not new.height:
        return trips
    new = new.select(pl.col(key).cast(pl.Int64).alias("_k"), pl.col(column).alias("_new"))
    return (
        trips.with_columns(_k=pl.col(key).cast(pl.Int64))
        .join(new, on="_k", how="left", maintain_order="left")
        .with_columns(pl.coalesce(pl.col("_new").cast(trips.schema[column]), pl.col(column)).alias(column))
        .drop("_k", "_new")
    )


def _try(ctx, step, n: int, trips: pl.DataFrame, column: str | None, kept: _Kept) -> pl.DataFrame:
    """Run a model step again on the given trips (the legs that failed) and log it as
    <model>.retry<n>. Returns the trips as the step leaves them (the purpose column set, or
    the stops' destinations, origins and failed flags), and puts what it chose in `kept`."""
    project, key = ctx.project, kept.key
    sub = StepContext(project, project.declarations.packages[step.package], step, ctx.mode)
    model, compiled = project.compiled(step)
    real = project.streams
    project.streams = _Streams(real, n)
    plan = out = None
    try:
        if column is None:
            plan = stops_plan(sub, model, compiled)
            moved = {plan.out_link.name, plan.next_link.name} if kept.links else set()
            changed = frozenset(kept.columns) | moved
            out = stops_choose(sub, model, compiled, plan, trips, changed)
            result = combine(out.parts, model, alternatives=plan.entity)
        else:
            wide = {project.world.zones, model.alternatives_from}  # the engine reads the zones' columns whole
            result = sub.run(
                model,
                compiled,
                trips,
                table=lambda name: trips if name == model.choosers else sub.table(name, small=name not in wide),
            )
    finally:
        project.streams = real
    if out is not None:  # the stops kind marks which stops still fail, whether or not any chose
        ids = pl.Series(out.failed, dtype=pl.Int64)
        trips = trips.with_columns(pl.col(key).cast(pl.Int64).is_in(ids.implode()).alias("failed"))
        kept.columns.setdefault("failed", []).append(trips.select(key, "failed"))
    if result is None or len(result.keys) == 0:
        return trips
    _record(ctx, result, f"{result.model}.retry{n}")
    if out is None:
        v = ctx.log.view(f"{result.model}.retry{n}", run=project.run_id, name=column)
        v = v.select("key", column).rename({"key": key})
        kept.columns.setdefault(str(column), []).append(v)
        return _set(trips, key, str(column), v)
    assert plan is not None
    zones = pl.DataFrame({key: out.zones[0], "target": out.zones[1]})
    origins = out.starts.rename({"_at": "target"})
    for link, rows in ((plan.out_link, zones), (plan.next_link, origins)):
        kept.links.setdefault(link.id, []).append(rows)
        trips = _set(trips, key, link.name, rows.rename({"target": link.name}))
    return trips


def _flush(ctx, kept: _Kept) -> None:
    """Write what the tries chose, once: purposes and failed flags, then the links they moved."""
    for rows in kept.columns.values():
        ctx.world.update(TRIPS, kept.last(rows))
    for link, rows in kept.links.items():
        both = kept.last(rows)
        ctx.world.link(link, both[kept.key].to_numpy(), both["target"].to_numpy())


def _record(ctx, r: ChoiceResult, name: str) -> None:
    ctx.log.record(
        run=ctx.project.run_id,
        model=name,
        chooser=r.chooser,
        keys=r.keys,
        options=r.options,
        prob=r.prob,
        logsum=r.logsum,
        weight=r.weight,
        labels=r.labels,
        alternatives=r.alternatives,
        kind=r.kind,
        reasons=r.reasons,
        margin=r.margin,
    )


def _cleanup(ctx, key: str) -> None:
    """Drop the trips that still fail, number their legs again, and start each trip where
    the one before it in the tour ended (ActivitySim's cleanup_failed_trips)."""
    decl = ctx.project.declarations
    origin, dest = decl.link(TRIPS, "origin"), decl.link(TRIPS, "destination")
    if origin is None or dest is None:
        raise SpecError("trips.trip_purpose_and_destination: trips need origin and destination links")
    # only the legs with a failed trip are read, with the columns the step needs
    trips = _bad_legs(_plain(ctx, {"tour", "direction", "trip_num", "failed"}))
    failed = trips.filter(pl.col("failed").fill_null(False))
    if not failed.height:
        return
    ctx.world.remove(TRIPS, failed[key].cast(pl.Int64).to_numpy())
    left = trips.filter(~pl.col("failed").fill_null(False)).sort("tour", pl.col("direction") != "out", "trip_num")
    patch = left.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over("tour", "direction"),
        trip_count=pl.len().over("tour", "direction"),
    )
    ctx.world.update(TRIPS, patch.select(key, "trip_num", "trip_count", failed=pl.lit(False)))
    # the origin of every trip but the first out is where the trip before it in the tour ended
    tours = patch["tour"].unique()
    now = _plain(ctx, {"tour", "direction", "trip_num"}).filter(pl.col("tour").is_in(tours.implode()))
    now = now.sort("tour", pl.col("direction") != "out", "trip_num").with_columns(
        prev=pl.col(dest.name).shift(1).over("tour")
    )
    move = now.filter(~((pl.col("direction") == "out") & (pl.col("trip_num") == 1)) & pl.col("prev").is_not_null())
    if move.height:
        ctx.world.link(origin.id, move[key].cast(pl.Int64).to_numpy(), move["prev"].cast(pl.Int64).to_numpy())
