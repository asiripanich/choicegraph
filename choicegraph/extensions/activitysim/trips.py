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

from dataclasses import dataclass

import polars as pl

from choicegraph.core.choice import ChoiceResult, run_named
from choicegraph.core.project import StepContext
from choicegraph.spec import SpecError

from choicegraph.extensions.activitysim.stops import stops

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

    for n in range(1, tries + 1):
        trips = ctx.table(TRIPS)
        if not trips["failed"].fill_null(False).any():
            return
        legs = _legs(trips, key)
        retry = legs.filter(pl.col("bad"))[key]
        _try(ctx, purpose, n, retry, column)
        _try(ctx, destination, n, retry, None)
    _cleanup(ctx, key)


def _legs(trips: pl.DataFrame, key: str) -> pl.DataFrame:
    """key, tour, direction and bad: the trip's leg (tour and direction) has a failed trip."""
    t = trips.select(key, "tour", "direction", "trip_num", "trip_count", pl.col("failed").fill_null(False))
    return t.with_columns(bad=pl.col("failed").any().over("tour", "direction"))


@dataclass
class _Only(StepContext):
    """A step context that sees only some trips, so a step runs again on them alone."""

    keys: pl.Series | None = None

    def table(self, entity: str) -> pl.DataFrame:
        t = super().table(entity)
        if entity != TRIPS or self.keys is None:
            return t
        key = self.project.declarations.entities[TRIPS].key
        return t.filter(pl.col(key).is_in(self.keys.cast(t.schema[key]).implode()))


class _Streams:
    """The project's random numbers, apart for each try (name#retry<n>@year)."""

    def __init__(self, streams, n: int):
        self._s, self._n = streams, n

    def step(self, name: str):
        head, at, year = name.rpartition("@")
        return self._s.step(f"{head}#retry{self._n}@{year}" if at else f"{name}#retry{self._n}")


def _try(ctx, step, n: int, keys: pl.Series, column: str | None) -> None:
    """Run a model step again on the given trips, log it as <model>.retry<n>, and keep the
    purpose column (column) or let the stops kind set the zones."""
    project = ctx.project
    sub = _Only(project, project.declarations.packages[step.package], step, ctx.year, ctx.mode, keys=keys)
    model, compiled = project.compiled(step)
    real = project.streams
    project.streams = _Streams(real, n)
    try:
        if column is None:
            result = stops(sub, model, compiled)
        else:
            choosers = sub.choosers(model)
            data = sub.snapshot.context(model.choosers, choosers=choosers, table=sub.table)
            result = run_named(compiled, data, choosers, year=ctx.year, streams=project.streams, kind=ctx.mode)
    finally:
        project.streams = real
    if result is None or len(result.keys) == 0:
        return
    name = f"{result.model}.retry{n}"
    _record(ctx, result, name)
    if column is not None:
        key = project.declarations.entities[TRIPS].key
        v = ctx.log.view(name, year=ctx.year, run=project.run_id, name=column).select("key", column)
        ctx.world.update(TRIPS, v.rename({"key": key}), ctx.year)


def _record(ctx, r: ChoiceResult, name: str) -> None:
    ctx.log.record(
        run=ctx.project.run_id,
        year=ctx.year,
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
    trips = ctx.table(TRIPS)
    failed = trips.filter(pl.col("failed").fill_null(False))
    if not failed.height:
        return
    legs = _legs(trips, key)
    ctx.world.remove(TRIPS, failed[key].cast(pl.Int64).to_numpy(), ctx.year)
    left = legs.filter(~pl.col("failed")).sort("tour", pl.col("direction") != "out", "trip_num")
    patch = left.filter(pl.col("bad")).with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over("tour", "direction"),
        trip_count=pl.len().over("tour", "direction"),
    )
    ctx.world.update(TRIPS, patch.select(key, "trip_num", "trip_count", failed=pl.lit(False)), ctx.year)
    # the origin of every trip but the first out is where the trip before it in the tour ended
    decl = ctx.project.declarations
    origin, dest = decl.link(TRIPS, "origin"), decl.link(TRIPS, "destination")
    if origin is None or dest is None:
        raise SpecError("trips.trip_purpose_and_destination: trips need origin and destination links")
    tours = set(patch["tour"].to_list())
    now = ctx.table(TRIPS).filter(pl.col("tour").is_in(list(tours)))
    now = now.sort("tour", pl.col("direction") != "out", "trip_num").with_columns(
        prev=pl.col(dest.name).shift(1).over("tour")
    )
    move = now.filter(~((pl.col("direction") == "out") & (pl.col("trip_num") == 1)) & pl.col("prev").is_not_null())
    if move.height:
        ctx.world.link(origin.id, move[key].cast(pl.Int64).to_numpy(), move["prev"].cast(pl.Int64).to_numpy(), ctx.year)
