"""ActivitySim's trip_purpose_and_destination: another try for the stops that found no zone.

trip_destination (the stops kind) leaves a stop with no zone available in trips.failed.
This step gives each leg with a failed stop (the trips of the same tour and direction)
another go: it draws the leg's purposes again with the project's trip_purpose step, then
its stops' zones with the trip_destination step, up to `max_iterations` times, each try
with its own random numbers. The step's with: names the two steps (left out,
trip_purpose and trip_destination):

    # models/trip_purpose_and_destination.yaml
    with: {purpose: trip_purpose, destination: trip_destination, max_iterations: 5}

What still fails after the last try is dropped as in ActivitySim (cleanup_failed_trips):
the failed trips end, the rest of their leg is numbered again (trip_num, trip_count), and
each trip but the first out starts where the trip before it in the tour ended. Each try's
choices go in the choice log as <model>.retry<n>.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import polars as pl

from choicegraph.extend import Declarations, SpecError, StepContext, combine, widen
from choicegraph.extensions.activitysim import settings
from choicegraph.extensions.activitysim.stops import choose as stops_choose, plan as stops_plan

TRIPS = "trips"
KEYS = ("purpose", "destination", "max_iterations")  # its with:


def check(options: dict, decl: Declarations, known: Callable[[str], set[str]] | None = None) -> list[str]:
    """What lint says about the settings: whether the two steps they name are there."""
    return settings.not_model_steps(decl, {f"with: {k}:": options[k] for k in ("purpose", "destination")})


def trip_purpose_and_destination(ctx: StepContext) -> None:
    where = f"{ctx.package.name}.{ctx.step.label}"
    opts = ctx.options  # checked by the step's options (steps.py)
    if ctx.mode != "micro":
        raise SpecError(f"{where}: runs in micro mode only, like the stops it tries again")
    if wrong := check(opts, ctx.declarations):
        raise SpecError(f"{where}: {wrong[0]}")
    purpose, destination = opts["purpose"], opts["destination"]
    column, label = ctx.other_step(purpose)[0].step.as_column or (None, None)
    if column is None or label is not None:
        raise SpecError(f"{where}: the {purpose} step keeps no purpose column (as:)")
    key = ctx.key(TRIPS)
    if "failed" not in ctx.declarations.entities[TRIPS].attrs:
        return  # the stops step would have stopped had any failed

    # The tries run on a frame of the legs that failed, as the tries before left them, and
    # the world is written once, after the last: every write drops the views of the whole
    # trips table, and the next read of it builds them again.
    plain = ctx.table(TRIPS, {"failed", "tour", "outbound"}, small=True)
    if not plain["failed"].fill_null(False).any():
        return
    # the tries need the legs that failed only, and the columns the two steps read: cut from the stored
    # (narrow) tables the steps are given, so no table of every trip is widened
    state, touched = _failed_legs(ctx, plain, purpose, destination), False
    del plain
    kept = _Kept(key)
    exhausted = True
    for n in range(1, opts["max_iterations"] + 1):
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


def _failed_legs(ctx: StepContext, plain: pl.DataFrame, *steps: str) -> pl.DataFrame:
    """The trips of the legs with a failed trip, wide, with the columns each of the steps is given (the
    columns it reads, derived ones worked out) and the failed flag. Each step's table is cut as stored
    and cut down to these legs before the next is made, so no whole table is held or widened."""
    key = ctx.key(TRIPS)
    legs = _bad_legs(plain)
    base = legs.select(key, "failed", "tour", "outbound")
    ids = legs[key]
    for step in steps:
        mine = ctx.other_step(step)[0].table(TRIPS, small=True)
        mine = mine.filter(pl.col(key).is_in(ids.implode()))
        new = [c for c in mine.columns if c not in base.columns]
        base = base.join(mine.select(key, *new), on=key, how="left", maintain_order="left")
    return widen(base)


def _bad_legs(trips: pl.DataFrame) -> pl.DataFrame:
    """The trips whose leg (tour and direction) has a failed trip: the legs found once, then a semi join."""
    legs = trips.filter(pl.col("failed").fill_null(False)).select("tour", "outbound").unique()
    return trips.join(legs, on=["tour", "outbound"], how="semi", maintain_order="left")


@dataclass
class _Kept:
    """What the tries chose and the world has not seen: per trip, the last value of its purpose
    and failed flag, and of each link it moved."""

    key: str
    columns: dict[str, list[pl.DataFrame]] = field(default_factory=dict)  # name -> (key, value) per try
    links: dict[str, list[pl.DataFrame]] = field(default_factory=dict)  # link id -> (key, target) per try

    @property
    def changed(self) -> set[str]:
        """The columns of the trips it holds values for."""
        return {*self.columns, *(link.removeprefix(f"{TRIPS}.") for link in self.links)}

    def last(self, rows: list[pl.DataFrame]) -> pl.DataFrame:
        return pl.concat(rows).unique(self.key, keep="last", maintain_order=True)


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


def _try(ctx: StepContext, step: str, n: int, trips: pl.DataFrame, column: str | None, kept: _Kept) -> pl.DataFrame:
    """Run a model step again on the given trips (the legs that failed) and log it as
    <model>.retry<n>. Returns the trips as the step leaves them (the purpose column set, or
    the stops' destinations, origins and failed flags), and puts what it chose in `kept`."""
    key = kept.key
    sub, model, compiled = ctx.other_step(step, stream=f"retry{n}")
    trips = ctx.rederive(TRIPS, trips.columns, kept.changed, "activitysim.trip_purpose_and_destination")(trips)
    plan = out = None
    if column is None:
        plan = stops_plan(sub, model, compiled)
        out = stops_choose(sub, model, compiled, plan, trips)
        result = combine(out.parts, model, alternatives=plan.entity)
    else:
        wide = {ctx.world.zones, model.alternatives_from}  # the engine reads the zones' columns whole
        result = sub.run(
            model,
            compiled,
            trips,
            table=lambda name: trips if name == model.choosers else sub.table(name, small=name not in wide),
        )
    if out is not None:  # the stops kind marks which stops still fail, whether or not any chose
        ids = pl.Series(out.failed, dtype=pl.Int64)
        trips = trips.with_columns(pl.col(key).cast(pl.Int64).is_in(ids.implode()).alias("failed"))
        kept.columns.setdefault("failed", []).append(trips.select(key, "failed"))
    if result is None or len(result.keys) == 0:
        return trips
    ctx.record(result, f"{result.model}.retry{n}")
    if out is None:
        v = ctx.log.view(f"{result.model}.retry{n}", run=ctx.project.run_id, name=column)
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


def _flush(ctx: StepContext, kept: _Kept) -> None:
    """Write what the tries chose, once: purposes and failed flags, then the links they moved."""
    for rows in kept.columns.values():
        ctx.world.update(TRIPS, kept.last(rows))
    for link, rows in kept.links.items():
        both = kept.last(rows)
        ctx.world.link(link, both[kept.key].to_numpy(), both["target"].to_numpy())


def _cleanup(ctx: StepContext, key: str) -> None:
    """Drop the trips that still fail, number their legs again, and start each trip where
    the one before it in the tour ended (ActivitySim's cleanup_failed_trips)."""
    decl = ctx.declarations
    origin, dest = decl.link(TRIPS, "origin"), decl.link(TRIPS, "destination")
    if origin is None or dest is None:
        raise SpecError("activitysim.trip_purpose_and_destination: trips need origin and destination links")
    # only the legs with a failed trip are read, with the columns the step needs
    trips = _bad_legs(ctx.table(TRIPS, {"tour", "outbound", "trip_num", "failed"}))
    failed = trips.filter(pl.col("failed").fill_null(False))
    if not failed.height:
        return
    ctx.world.remove(TRIPS, failed[key].cast(pl.Int64).to_numpy())
    left = trips.filter(~pl.col("failed").fill_null(False)).sort("tour", ~pl.col("outbound"), "trip_num")
    patch = left.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over("tour", "outbound"),
        trip_count=pl.len().over("tour", "outbound"),
    )
    ctx.world.update(TRIPS, patch.select(key, "trip_num", "trip_count", failed=pl.lit(False)))
    # the origin of every trip but the first out is where the trip before it in the tour ended
    tours = patch["tour"].unique()
    now = ctx.table(TRIPS, {"tour", "outbound", "trip_num"}).filter(pl.col("tour").is_in(tours.implode()))
    now = now.sort("tour", ~pl.col("outbound"), "trip_num").with_columns(prev=pl.col(dest.name).shift(1).over("tour"))
    move = now.filter(~(pl.col("outbound") & (pl.col("trip_num") == 1)) & pl.col("prev").is_not_null())
    if move.height:
        ctx.world.link(origin.id, move[key].cast(pl.Int64).to_numpy(), move["prev"].cast(pl.Int64).to_numpy())
