"""The allocation kind: which of the household's vehicles each tour uses
(ActivitySim's vehicle_allocation).

The spec's alternatives are the household's vehicles by number, veh_num1 to veh_numN,
then non_hh_veh, a vehicle from outside the household. The spec runs once for each
occupancy level in `levels`, with the level in the choosers' `occup` column (the spec's
prepare: block names it, and the kind sets it for each level), so its terms can weigh a vehicle's size by how many people ride. Each level's choice is
logged as `<model>_<level>` and written to the tours column `<prefix>_<level>`
(a level's dot becomes an underscore: 3.5 makes vehicle_occup_3_5): the chosen
vehicle's type as ActivitySim names it, `<body_type>_<age>_<fuel_type>`, or
non_hh_veh. A tour's household is its person's; the vehicles table gives each
household's vehicles (household link, vehicle_num, body_type, age, fuel_type). A declared tours column is stored; any other
lasts for the run, for later steps to read. The step's with: names the options:

    with: {levels: [1, 2, 3.5]}

`keep` names vehicles columns that later models read of the vehicle chosen, such as what
a mile costs in it. Each level writes them to `<prefix>_<level>_<column>`, null for a
vehicle from outside the household:

    with: {levels: [1, 2, 3.5], keep: [auto_operating_cost]}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import METHOD, Kind, SpecError, never

from . import settings

_OPTS = {"levels": None, "prefix": "vehicle_occup", "column": "occup", "keep": ()}
_OTHER = "non_hh_veh"


def allocation(step, model, compiled):
    where = f"{model.name} (kind activitysim.allocation)"
    opts = {**_OPTS, **step.options}
    if step.mode != "micro":
        raise SpecError(f"{where}: each tour takes one vehicle per level, so it runs in micro mode only")
    names = list(model.alternative_names)
    cars = [f"veh_num{k}" for k in range(1, len(names))]
    if names != cars + [_OTHER]:
        raise SpecError(f"{where}: the alternatives must be {cars + [_OTHER]}, in that order")

    if not step.table(model.choosers).height:
        return None
    decl = step.project.declarations
    key = decl.entities[model.choosers].key
    types = _vehicle_types(step, len(cars), opts["keep"])
    levels = list(opts["levels"])
    # each chunk of tours is prepared once and bound once for each level, which is set in the column the spec's
    # prepare: block names (as a placeholder, which the level replaces)
    variants = [{opts["column"]: float(level)} for level in levels]
    draws = [step.project.streams.step(f"{model.name}_{_suffix(level)}") for level in levels]
    eet = METHOD.get() == "eet"  # an error per tour and vehicle, new at each level (its own stream)
    parts: list[list] = [[] for _ in levels]
    # the kind asks for no term values (it keeps no reasons), so a model worth one may compute in a kernel
    for bound in step.model_chunks(compiled, model, variants=variants, terms=False):
        ids = np.asarray(bound.ids).astype(np.int64)
        P = np.asarray(bound.probabilities(), dtype=np.float64)
        cum = np.cumsum(P, axis=1)
        if eet:
            chosen, margin = bound.pick_with_errors(draws[bound.variant])
        else:
            u = draws[bound.variant].uniform(ids)[:, 0]
            chosen = np.minimum((cum <= (u * cum[:, -1])[:, None]).sum(axis=1), len(names) - 1)
            margin = None
        parts[bound.variant].append(
            (ids, chosen, P[np.arange(len(ids)), chosen], np.log(np.maximum(cum[:, -1], 1e-300)), margin)
        )
        del bound, P, cum
    for level, level_parts in zip(levels, parts):
        suffix = _suffix(level)
        ids, chosen, prob, logsum = (np.concatenate([p[i] for p in level_parts]) for i in range(4))
        margin = np.concatenate([p[4] for p in level_parts]) if eet else None
        step.log.record(
            run=step.project.run_id,
            model=f"{model.name}_{suffix}",
            chooser=model.choosers,
            keys=ids,
            options=chosen,
            prob=prob,
            logsum=logsum,
            weight=np.ones(len(ids)),
            labels=names,
            margin=margin,
        )
        _write(step, model, key, ids, chosen, types, f"{opts['prefix']}_{suffix}", len(cars), opts["keep"])
    return None


def _suffix(level) -> str:
    return f"{level:g}".replace(".", "_")


def writes(model, options) -> list[str]:
    """The chosen vehicle's type and kept columns for each occupancy level, for lint and the graph."""
    names = [f"{options['prefix']}_{_suffix(level)}" for level in options["levels"]]
    names += [f"{n}_{c}" for n in names for c in options.get("keep", ())]
    return [f"{model.choosers}.{n}" for n in names]


def reads(model, options) -> list[str]:
    vehicles = ["household", "vehicle_num", "body_type", "age", "fuel_type", *options.get("keep", ())]
    return [*(f"vehicles.{c}" for c in vehicles), f"{model.choosers}.person", "persons.household"]


def check(model, options) -> None:
    """The step's with:, for lint and before the step runs."""
    says = "levels (the occupancy levels to run, e.g. [1, 2, 3.5]), prefix, column and keep"
    settings.takes(options, _OPTS, says, needs=("levels",))
    levels, keep = options["levels"], options.get("keep", ())
    if not isinstance(levels, list | tuple) or any(
        isinstance(x, bool) or not isinstance(x, int | float) for x in levels
    ):
        raise SpecError(f"with: levels: is a list of the occupancy levels to run, e.g. [1, 2, 3.5], not {levels!r}")
    if not isinstance(keep, list | tuple):
        raise SpecError(f"with: keep: is a list of vehicles columns, e.g. [auto_operating_cost], not {keep!r}")


KIND = Kind(run=allocation, writes=writes, reads=reads, meets=never, check=check)


def _vehicle_types(step, n: int, keep=()) -> pl.DataFrame:
    """household, then veh_num1..veh_numN: the type of each of its vehicles, by number, and
    veh_num1_<column>..: their kept columns."""
    v = step.table("vehicles").select(
        pl.col("household").cast(pl.Int64),
        "vehicle_num",
        pl.concat_str(
            [pl.col("body_type"), pl.col("age").cast(pl.Int64).cast(pl.String), pl.col("fuel_type")], separator="_"
        ).alias("type"),
        *keep,
    )
    wide = pl.DataFrame({"household": v["household"].unique().sort()})
    for k in range(1, n + 1):
        wide = wide.join(
            v.filter(pl.col("vehicle_num") == k).select(
                "household",
                pl.col("type").alias(f"veh_num{k}"),
                *(pl.col(c).alias(f"veh_num{k}_{c}") for c in keep),
            ),
            on="household",
            how="left",
        )
    return wide


def _write(step, model, key, ids, chosen, types, column, n, keep=()) -> None:
    persons = step.table("persons").select(
        pl.col("person_id").cast(pl.Int64).alias("person"), pl.col("household").cast(pl.Int64)
    )
    tours = (
        step.table(model.choosers)
        .select(pl.col(key).cast(pl.Int64), pl.col("person").cast(pl.Int64))
        .join(persons, on="person", how="left")
    )
    picked = (
        pl.DataFrame({key: ids, "_alt": chosen}).join(tours, on=key, how="left").join(types, on="household", how="left")
    )

    def of_chosen(none: pl.Expr, suffix: str = "") -> pl.Expr:
        value = none
        for k in range(n, 0, -1):
            value = pl.when(pl.col("_alt") == k - 1).then(pl.col(f"veh_num{k}{suffix}")).otherwise(value)
        return value

    values = {column: of_chosen(pl.lit(_OTHER, dtype=pl.String))}
    values |= {f"{column}_{c}": of_chosen(pl.lit(None), f"_{c}") for c in keep}
    declared = step.project.declarations.entities[model.choosers].attrs
    stored = [c for c in values if c in declared]
    out = picked.select(key, **values)
    if stored:
        step.world.update(model.choosers, out.select(key, *stored))
    if len(stored) < len(values):
        step.attach(model.choosers, out.drop(stored))
