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

_OPTS = {"levels": None, "prefix": "vehicle_occup", "column": "occup", "keep": ()}
_OTHER = "non_hh_veh"


def allocation(step, model, compiled):
    where = f"{model.name} (kind activitysim.allocation)"
    opts = {**_OPTS, **step.options}
    if set(opts) - set(_OPTS) or not opts["levels"]:
        raise SpecError(f"{where}: with: takes levels (the occupancy levels to run, e.g. [1, 2, 3.5]), prefix and keep")
    if step.mode != "micro":
        raise SpecError(f"{where}: each tour takes one vehicle per level, so it runs in micro mode only")
    names = list(model.alternative_names)
    cars = [f"veh_num{k}" for k in range(1, len(names))]
    if names != cars + [_OTHER]:
        raise SpecError(f"{where}: the alternatives must be {cars + [_OTHER]}, in that order")

    tours = step.table(model.choosers, small=True)
    if not tours.height:
        return None
    homes, vehicles = _homes(step, model, tours), _vehicles(step, len(cars), opts["keep"])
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
        P, logsum = bound.probabilities_and_logsums()
        cum = np.cumsum(P, axis=1)
        if eet:
            chosen, margin = bound.pick_with_errors(draws[bound.variant])
        else:
            u = draws[bound.variant].uniform(ids)[:, 0]
            chosen = np.minimum((cum <= (u * cum[:, -1])[:, None]).sum(axis=1), len(names) - 1)
            margin = None
        parts[bound.variant].append((ids, chosen, P[np.arange(len(ids)), chosen], logsum, margin))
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
        _write(step, model, homes, vehicles, ids, chosen, f"{opts['prefix']}_{suffix}", len(cars), opts["keep"])
    return None


def _suffix(level) -> str:
    return f"{level:g}".replace(".", "_")


def writes(model, options) -> list[str]:
    """The chosen vehicle's type and kept columns for each occupancy level, for lint and the graph."""
    prefix = options.get("prefix", _OPTS["prefix"])
    names = [f"{prefix}_{_suffix(level)}" for level in options["levels"]]
    names += [f"{n}_{c}" for n in names for c in options.get("keep", ())]
    return [f"{model.choosers}.{n}" for n in names]


def reads(model, options) -> list[str]:
    vehicles = ["household", "vehicle_num", "body_type", "age", "fuel_type", *options.get("keep", ())]
    return [*(f"vehicles.{c}" for c in vehicles), f"{model.choosers}.person", "persons.household"]


KIND = Kind(run=allocation, writes=writes, reads=reads, meets=never)


def _homes(step, model, tours: pl.DataFrame) -> pl.DataFrame:
    """The tours' key and household (their person's)."""
    entities = step.project.declarations.entities
    persons = step.table("persons", small=True).select(
        pl.col(entities["persons"].key).cast(pl.Int64).alias("person"), pl.col("household").cast(pl.Int64)
    )
    tours = tours.select(pl.col(entities[model.choosers].key, "person").cast(pl.Int64))
    return tours.join(persons, on="person", how="left").drop("person")


def _vehicles(step, n: int, keep=()) -> pl.DataFrame:
    """household, vehicle_num (1 to n), then the type of the vehicle and its kept columns."""
    return (
        step.table("vehicles")
        .select(
            pl.col("household", "vehicle_num").cast(pl.Int64),
            pl.concat_str(
                [pl.col("body_type"), pl.col("age").cast(pl.Int64).cast(pl.String), pl.col("fuel_type")], separator="_"
            ).alias("type"),
            *keep,
        )
        .filter(pl.col("vehicle_num").is_between(1, n))
    )


def _write(step, model, homes, vehicles, ids, chosen, column: str, n: int, keep=()) -> None:
    """Give the tours `ids` the type and the kept columns of the vehicle each chose: 0 to n - 1 is the household's
    vehicle of the next number, n one from outside the household."""
    entity = step.project.declarations.entities[model.choosers]
    picked = (
        pl.DataFrame({entity.key: ids, "vehicle_num": chosen + 1})
        .join(homes, on=entity.key, how="left")
        .join(vehicles, on=["household", "vehicle_num"], how="left")
    )
    values = {column: pl.when(pl.col("vehicle_num") > n).then(pl.lit(_OTHER)).otherwise("type")}
    values |= {f"{column}_{c}": pl.col(c) for c in keep}
    stored = [c for c in values if c in entity.attrs]
    out = picked.select(entity.key, **values)
    if stored:
        step.world.update(model.choosers, out.select(entity.key, *stored))
    if len(stored) < len(values):
        step.attach(model.choosers, out.drop(stored))
