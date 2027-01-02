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

`choicegraph estimate` reads the same columns from a survey, which knows the vehicle at one level only: that of the
number of people who were in it. Each filled cell is a choice, made at its column's level (`seen`).
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import METHOD, ChoiceResult, Kind, SpecError, combine, near, never

from . import settings

_OPTS = {"levels": None, "prefix": "vehicle_occup", "column": "occup", "keep": ()}
_OTHER = "non_hh_veh"


def options(model, given, decl) -> dict:
    says = "levels (the occupancy levels to run, e.g. [1, 2, 3.5]), prefix, column and keep"
    settings.takes(given, _OPTS, says, needs=("levels",))
    opts = {**_OPTS, **given}
    levels, keep = opts["levels"], opts["keep"]
    if (
        not levels
        or not isinstance(levels, list)
        or not all(isinstance(n, int | float) and not isinstance(n, bool) and n > 0 for n in levels)
    ):
        raise SpecError(f"with: levels: lists the occupancy levels to run, e.g. [1, 2, 3.5], not {levels!r}")
    for key in ("prefix", "column"):
        settings.name(f"with: {key}:", opts[key])
    if not isinstance(keep, list | tuple) or not all(isinstance(c, str) for c in keep):
        raise SpecError(f"with: keep: lists vehicles columns, e.g. [auto_operating_cost], not {keep!r}")
    made = [] if model.prepare is None else list(model.prepare.columns)
    if "column" in given and opts["column"] not in made:  # each level would then be a run of the first one
        raise SpecError(
            f"with: column: names the column of the spec's prepare: block that takes each level, and the block makes no "
            f"{opts['column']!r}{near(str(opts['column']), made)}"
        )
    return opts


def allocation(step, model, compiled):
    where = f"{model.name} (kind activitysim.allocation)"
    opts = step.options
    names = list(model.alternative_names)
    cars = [f"veh_num{k}" for k in range(1, len(names))]
    if names != cars + [_OTHER]:
        raise SpecError(f"{where}: the alternatives must be {cars + [_OTHER]}, in that order")

    tours = step.table(model.choosers, small=True)
    homes, vehicles = _homes(step, model, tours), _vehicles(step, len(cars), opts["keep"])
    levels = opts["levels"]
    # each chunk of tours is prepared once and bound once for each level, which is set in the column the spec's
    # prepare: block names (as a placeholder, which the level replaces)
    variants = logged(model, opts)
    draws = [step.streams.step(name) for name in variants]
    eet = METHOD.get() == "eet"  # an error per tour and vehicle, new at each level (its own stream)
    parts: list[list[ChoiceResult]] = [[] for _ in levels]
    # the kind asks for no term values (it keeps no reasons), so a model worth one may compute in a kernel
    for bound in step.model_chunks(compiled, model, variants=list(variants.values()), terms=False):
        ids = np.asarray(bound.ids).astype(np.int64)
        P, logsum = bound.probabilities_and_logsums()
        cum = np.cumsum(P, axis=1)
        if eet:
            chosen, margin = bound.pick_with_errors(draws[bound.variant])
        else:
            u = draws[bound.variant].uniform(ids)[:, 0]
            chosen = np.minimum((cum <= (u * cum[:, -1])[:, None]).sum(axis=1), len(names) - 1)
            margin = None
        prob, ones = P[np.arange(len(ids)), chosen], np.ones(len(ids))
        parts[bound.variant].append(
            ChoiceResult(model.name, model.choosers, ids, chosen, prob, logsum, ones, "micro", names, margin=margin)
        )
        del bound, P, cum
    for level, name, level_parts in zip(levels, variants, parts):
        result = combine(level_parts, model)
        step.record(result, name)
        _write(step, homes, vehicles, result, f"{opts['prefix']}_{_suffix(level)}", opts["keep"])


def _suffix(level) -> str:
    return f"{level:g}".replace(".", "_")


def logged(model, options) -> dict[str, dict[str, float]]:
    """The name the choice log has each level's choices by, with the level."""
    return {f"{model.name}_{_suffix(level)}": {options["column"]: float(level)} for level in options["levels"]}


def writes(model, options) -> list[str]:
    """The chosen vehicle's type and kept columns for each occupancy level, for check and the graph."""
    names = [f"{options['prefix']}_{_suffix(level)}" for level in options["levels"]]
    names += [f"{n}_{c}" for n in names for c in options["keep"]]
    return [f"{model.choosers}.{n}" for n in names]


def reads(model, options) -> list[str]:
    vehicles = ["household", "vehicle_num", "body_type", "age", "fuel_type", *options["keep"]]
    return [*(f"vehicles.{c}" for c in vehicles), f"{model.choosers}.person", "persons.household"]


def seen_in(model, options) -> list[str]:
    """The tours columns that hold the vehicle at each level."""
    return [f"{options['prefix']}_{_suffix(level)}" for level in options["levels"]]


def seen(step, model) -> pl.DataFrame:
    """The vehicle each tour of a survey took, a row for each level it is known at: `key`, `observed` (veh_num1, ...) and
    the level. A tour with none has one row, with nothing observed. A cell holds the vehicle's number, its type as a run
    writes it, or non_hh_veh. Of two vehicles of one type the first is taken: they have the same utility."""
    opts, key = step.options, step.key(model.choosers)
    tours = step.table(model.choosers, small=True)
    homes, vehicles = _homes(step, model, tours), _vehicles(step, len(model.alternative_names) - 1)
    first = vehicles.group_by("household", "type").agg(pl.col("vehicle_num").min())
    parts = [
        tours.select(pl.col(key).cast(pl.Int64), type=pl.col(column).cast(pl.String).str.strip_chars())
        .join(homes, on=key, how="left", maintain_order="left")
        .join(first, on=["household", "type"], how="left", maintain_order="left")
        .select(
            pl.col(key).alias("key"),
            observed=pl.coalesce(
                pl.format("veh_num{}", pl.col("vehicle_num")),
                pl.format("veh_num{}", pl.col("type").str.extract(r"^(\d+)$")),
                "type",
            ),
            **{opts["column"]: pl.lit(float(level))},
        )
        for level, column in zip(opts["levels"], seen_in(model, opts))
        if column in tours.columns
    ]
    known = pl.concat(parts).filter(pl.col("observed").is_not_null() & (pl.col("observed") != ""))
    none = parts[0].join(known, on="key", how="anti").with_columns(observed=pl.lit(None, dtype=pl.String))
    return pl.concat([known, none]).sort("key", maintain_order=True)


KIND = Kind(
    run=allocation,
    options=options,
    writes=writes,
    reads=reads,
    meets=never,
    seen=seen,
    seen_in=seen_in,
    logged=logged,
    micro="each tour takes one vehicle per level",
)


def _homes(step, model, tours: pl.DataFrame) -> pl.DataFrame:
    """The tours' key and household (their person's)."""
    entities = step.declarations.entities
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


def _write(step, homes, vehicles, result: ChoiceResult, column: str, keep=()) -> None:
    """Give the tours the type and the kept columns of the vehicle each chose."""
    entity = step.declarations.entities[result.chooser]
    picked = (
        pl.DataFrame({entity.key: result.keys, "vehicle_num": result.options + 1})
        .join(homes, on=entity.key, how="left")
        .join(vehicles, on=["household", "vehicle_num"], how="left")
    )
    assert result.labels is not None
    other = pl.col("vehicle_num") == len(result.labels)  # the last alternative: no vehicle of the household
    values = {column: pl.when(other).then(pl.lit(_OTHER)).otherwise("type")}
    values |= {f"{column}_{c}": pl.col(c) for c in keep}
    stored = [c for c in values if c in entity.attrs]
    out = picked.select(entity.key, **values)
    if stored:
        step.world.update(result.chooser, out.select(entity.key, *stored))
    if len(stored) < len(values):
        step.attach(result.chooser, out.drop(stored))
