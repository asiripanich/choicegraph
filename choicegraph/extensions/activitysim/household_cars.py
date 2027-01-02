"""A household shares its cars, in the mode kind (`with: {cars: ...}`): none is in two places at once.

1. Every tour chooses its mode as if a car of the home were there for it.
2. A tour that chose one of `modes` takes a car from its start to its end. A home that has a car for each of them is done.
3. In the other homes a car is worth to each of these tours the utility of its choice, less that of the best it can do
   without one, both with their error terms. The cars go to the tours that make the home's total the largest (tour_cars.py).
4. The tours that got none choose again without one. They keep their error terms, so each takes the best that is left.

The spec says which modes need a car that is there. It reads the tours' `car_available`, which is false where the home has no
car or the others have them all, in the availability of each of `modes`. The tours keep it, and `car`: which car of the
home the tour takes, from 1, and 0 for none. `owned` is the households' column with how many cars there are.

    # models/tour_mode_choice.yaml
    with: {cars: {modes: [DRIVEALONE, PARK_RIDE]}}
    availability:
      DRIVEALONE: chooser.car_available and chooser.licence
"""

from __future__ import annotations

import re
import warnings

import numpy as np
import polars as pl

from choicegraph.extend import ChoiceResult, DataError, SpecError, compile_model, positions

from . import settings
from .school_and_work_location import merge_results
from .tour_cars import number_cars, share_cars

_CARS = {"modes": None, "owned": "auto_ownership"}
AVAILABLE, CAR = "car_available", "car"
NEEDED = 1e6  # what a car is worth to a tour that can't be made without one: it goes before the others


def options(model, given, decl) -> dict:
    says = "cars: {modes: [the modes that take a car of the home], owned: a households column, how many it has}"
    if not isinstance(given, dict):
        raise SpecError(f"with: takes {says}, not cars: {given!r}")
    settings.takes(given, _CARS, says, needs=("modes",))
    cars = {**_CARS, **given}
    cars["modes"] = settings.names("with: cars: modes:", cars["modes"])
    have = list(model.alternative_names)
    for wrong in settings.not_among("with: cars: modes:", cars["modes"], have, "one of the model's alternatives"):
        raise SpecError(wrong)
    settings.name("with: cars: owned:", cars["owned"])
    if decl.method != "eet":
        raise SpecError(
            "with: cars: compares what a car is worth to each tour, its error terms included, which needs method: eet in "
            "project.yaml"
        )
    if not _reads_it(model):
        raise SpecError(
            f"with: cars: the model never reads chooser.{AVAILABLE}; write it in the availability: of each of its modes, "
            f"or a tour whose home has no car left drives all the same"
        )
    return cars


def _reads_it(model) -> bool:
    prepare = model.prepare
    if prepare is not None and AVAILABLE in prepare.columns:  # hides the tours' own
        return False
    formulas = [] if prepare is None else prepare.derived.values()
    return any(ref.ns == "chooser" and ref.name == AVAILABLE for ref in model.requires()) or any(
        re.search(rf"\b{AVAILABLE}\b", str(formula)) for formula in formulas
    )


def writes(model, cars) -> list[str]:
    return [f"{model.choosers}.{column}" for column in (AVAILABLE, CAR)]


def reads(model, cars) -> list[str]:
    tours = [f"{model.choosers}.{column}" for column in ("person", "start", "end")]
    return [*tours, "persons.household", f"households.{cars['owned']}"]


def run(step, model, compiled, prepared, cars) -> ChoiceResult:
    key, modes, rows = step.key(model.choosers), cars["modes"], prepared.rows
    tours = _tours(step, rows.select(key, "person", "start", "end"), cars["owned"]).with_row_index("row")
    if n := tours.filter(pl.any_horizontal(pl.col("start", "end").is_null())).height:
        raise DataError(
            f"{model.name}: with: cars: {n:,} tours have no start or no end, so when they take a car is not known"
        )
    there = (tours["cars"] > 0).to_numpy().copy()  # whether a car is there for each tour
    final = _with(prepared, rows, there).run(compiled)

    chose = positions(tours[key].to_numpy(), final.keys)
    out = tours[chose[_drives(final, modes)]].filter(pl.col("cars") > 0).sort("home", "start", "end")
    car = np.zeros(rows.height, np.int64)  # which one it has
    car[out["row"]] = number_cars(*_shared(out))
    short = out.filter(pl.col("home").is_in(out.filter(car[out["row"]] == 0)["home"].implode()))
    if short.height:  # tours of homes with too few
        at = short["row"].to_numpy()
        best = lambda there: _best(step, model, compiled, _with(prepared, rows[at], there))
        worth = best(True) - best(False)
        got = share_cars(*_shared(short), np.minimum(worth, NEEDED))
        car[at] = 0
        car[at[got]] = number_cars(*_shared(short.filter(got)))
        lost = at[~got & (worth < NEEDED)]
        there[lost] = False
        again = _with(prepared, rows[lost], False).run(compiled)
        if (still := _drives(again, modes)).any():
            by = ", ".join(sorted({again.labels[k] for k in again.options[still]}))
            raise SpecError(
                f"{model.name}: with: cars: {still.sum():,} tours by {by} took a car after the others had them all; write "
                f"{AVAILABLE} in the availability: of each mode that takes one"
            )
        final = merge_results(final, again)
        if n := int((~got & (worth >= NEEDED)).sum()):
            warnings.warn(
                f"{model.name}: with: cars: {n:,} tours can't be made without a car, and find none at home; they keep their "
                f"mode, with {CAR} 0",
                stacklevel=2,
            )
    step.attach(model.choosers, pl.DataFrame({key: final.keys, AVAILABLE: there[chose], CAR: car[chose]}))
    return final


def before(step, model, cars) -> list[str]:
    """What a call finds where the step has not run: a car is there for each tour whose home has one, as when it chooses first."""
    if model.name in step.log.models:
        return []
    key = step.key(model.choosers)
    tours = _tours(step, step.table(model.choosers, small=True).select(key, "person"), cars["owned"])
    step.attach(model.choosers, tours.select(key, (pl.col("cars") > 0).alias(AVAILABLE)))
    return [f"{model.choosers}.{AVAILABLE}"]


def on_survey(step, model, cars, observed) -> None:
    """A survey says which tours took a car, and when, and not whether one was left for the others. For each of those, see
    whether the home has a car for it beside the tours that were out with one meanwhile. What the survey does say stays."""
    table, key = model.choosers, step.key(model.choosers)
    stored = step.snapshot.raw(table)
    # the column that the run writes has the mode of every tour; an estimation may name one with fewer, those to fit
    modes = [pl.col(c).cast(pl.String) for c in (step.step.options["as"], *observed) if c in stored.columns]
    said = pl.col(AVAILABLE) if AVAILABLE in stored.columns else pl.lit(None)
    seen = stored.select(key, took=pl.coalesce(modes).is_in(cars["modes"]), said=said.cast(pl.Boolean))
    rows, data = step.prepare(model).ready()
    who = rows.filter(compile_model(model).keeps(data, rows)).select(key, "person", "start", "end")
    tours = _tours(step, who, cars["owned"]).join(seen, on=key, how="left", maintain_order="left")
    known = tours.drop_nulls(["start", "end"]).select(key, "home", "cars", "start", "end", "took")
    others = known.join(known.filter("took"), on="home", suffix="_other").filter(
        pl.col(key) != pl.col(f"{key}_other"),
        pl.col("start_other") < pl.col("end"),
        pl.col("end_other") > pl.col("start"),
    )
    beside = pl.concat(
        [
            known.select(home=key, cars="cars", start="start", end="end"),
            others.select(home=key, cars="cars", start="start_other", end="end_other"),
        ]
    ).sort("home", "start", "end")  # each tour with those that were out with a car meanwhile, as if they were a home
    left = beside.with_columns(car=number_cars(*_shared(beside))).group_by("home").agg(left=(pl.col("car") > 0).all())
    there = pl.when(pl.col("cars") == 0).then(False).when("took").then(True).otherwise("left")
    out = tours.join(left, left_on=key, right_on="home", how="left")
    step.attach(table, out.select(key, pl.coalesce("said", there).alias(AVAILABLE)))


def _tours(step, tours: pl.DataFrame, owned: str) -> pl.DataFrame:
    """These tours with their home and how many cars it has (`cars`)."""
    homes, persons = step.table("households", small=True), step.table("persons", small=True)
    if owned not in homes.columns or not homes[owned].dtype.is_numeric():
        raise SpecError(f"with: cars: owned: {owned!r} is not a households column with how many cars a home has")
    homes = homes.select(home=step.key("households"), cars=owned)
    persons = persons.select(person=step.key("persons"), home="household")
    return (
        tours.join(persons, on="person", how="left", maintain_order="left")
        .join(homes, on="home", how="left", maintain_order="left")
        .with_columns(pl.col("cars").fill_null(0))
    )


def _shared(tours: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """These columns of tours in the order that tour_cars.py takes them in: by home, start and end."""
    home, cars, start, end = (tours[column].to_numpy() for column in ("home", "cars", "start", "end"))
    return home, cars, start, end


def _with(prepared, rows: pl.DataFrame, there):
    """The model on these tours, a car being there for them or not."""
    return prepared.with_rows(rows.with_columns(pl.Series(AVAILABLE, np.broadcast_to(there, rows.height))))


def _drives(chosen: ChoiceResult, modes: list[str]) -> np.ndarray:
    """Which choices are a mode that takes a car."""
    return np.isin(np.asarray(chosen.labels), modes)[chosen.options]


def _best(step, model, compiled, prepared) -> np.ndarray:
    """The largest utility and error term that each tour can have; -inf where it has no mode."""
    keys, stream = prepared.rows[step.key(model.choosers)].to_numpy(), step.streams.step(model.name)
    best = np.empty(keys.size)
    for bound in prepared.model_chunks(compiled, terms=False, skip_stranded=True):  # some have no way but by car
        best[positions(keys, bound.ids)] = (bound.utilities() + bound.errors(stream)).max(axis=1)
    return best
