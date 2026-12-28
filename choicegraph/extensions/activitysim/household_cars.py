"""`with: {cars: ...}` of the mode kind: a household's tours share its cars, and no car is in two places at once.

1. Every tour chooses its mode as if a car of the home were there for it.
2. A tour that chose one of `modes` has a car from its start to its end. A home whose tours have more cars out at once
   than it owns goes on to 3. All the others are done.
3. Each of those tours is worth so much with a car (its best mode, as it chose) and so much without (its best when
   `car_available` is 0). The cars go to the tours that make the household's total the largest it can be.
4. The tours without a car choose again without one, and keep their error terms.

The spec reads `car_available` in the availability of each of `modes`: 1 when a car is there for the tour, 0 when the
others have them all. The tours keep it, and `car`: which car they have, from 1, or 0 for none. `owned` names the
households' column that says how many cars there are.

    # models/tour_mode_choice.yaml
    with: {cars: {modes: [DRIVEALONE, SHARED2, SHARED3, PARK_RIDE]}}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import METHOD, ChoiceResult, SpecError, positions
from choicegraph.extensions.activitysim.location import merge_results

from . import settings
from .cars import share_cars

_CARS = {"modes": None, "owned": "auto_ownership"}
AVAILABLE, CAR = "car_available", "car"
NEEDED = 1e6  # what a car is worth to a tour that can't be made without one


def options(given, model) -> dict:
    given = given or {}
    if not isinstance(given, dict):
        raise SpecError(f"with: cars: maps modes to the modes that take a car of the home, not {given!r}")
    settings.takes(given, _CARS, "cars: modes, and it takes owned", needs=("modes",))
    opts = {**_CARS, **given}
    opts["modes"] = settings.names("with: cars: modes:", opts["modes"])
    for wrong in settings.not_among(
        "with: cars: modes:", opts["modes"], list(model.alternative_names), "one of the model's alternatives"
    ):
        raise SpecError(wrong)
    settings.name("with: cars: owned:", opts["owned"])
    return opts


def share(step, model, compiled, prepared, opts) -> ChoiceResult:
    if METHOD.get() != "eet":
        raise SpecError(
            f"{model.name}: with: cars: compares what a car is worth to each tour, its error terms included, which needs "
            f"method: eet in project.yaml"
        )
    key = step.key(model.choosers)
    homes = step.table("households", small=True).select(home=step.key("households"), owned=opts["owned"])
    persons = step.table("persons", small=True).select(person=step.key("persons"), home="household")
    of = (
        prepared.rows.select(key, "person", "start", "end")
        .join(persons, on="person", how="left", maintain_order="left")
        .join(homes, on="home", how="left", maintain_order="left")
    )
    ids, owned = of[key].to_numpy(), of["owned"].fill_null(0).cast(pl.Int64).to_numpy()
    there = (owned > 0).astype(np.int8)  # whether a car is available for the tour
    rows = prepared.rows.with_columns(pl.Series(AVAILABLE, there))
    first = prepared.with_rows(rows)
    final = first.run(compiled)

    at = positions(ids, final.keys[_drive(final, opts["modes"])])
    at = at[owned[at] > 0]
    at = at[np.argsort(of["home"].to_numpy()[at], kind="stable")]
    car = np.zeros(ids.size, np.int8)
    if at.size:
        homes_of = _Homes(of, owned, at)
        car[at] = homes_of.share(np.ones(at.size))  # every tour worth the same: whether there are cars for all
        at = at[homes_of.short(car[at])]
    if at.size:
        worth = _worth(step, model, compiled, first.with_rows(rows[at]), ids[at])
        car[at] = _Homes(of, owned, at).share(worth)
        lost = at[(car[at] == 0) & (worth < NEEDED)]  # one that can't be made without a car keeps its mode
        there[lost] = 0
        rows = rows.with_columns(pl.Series(AVAILABLE, there))
        again = prepared.with_rows(rows[lost]).run(compiled)
        if still := int(_drive(again, opts["modes"]).sum()):
            raise SpecError(
                f"{model.name}: with: cars: {still:,} tours took a car again after the others had them all. Write "
                f"{AVAILABLE} in the availability: of each of {', '.join(opts['modes'])}"
            )
        final = merge_results(final, again)
    step.attach(model.choosers, rows.select(key, AVAILABLE).with_columns(pl.Series(CAR, car)))
    return final


def _drive(chosen: ChoiceResult, modes: list[str]) -> np.ndarray:
    """Which tours chose one of the modes that take a car."""
    return np.isin(np.asarray(chosen.labels)[chosen.options], modes)


class _Homes:
    """Tours in the order of their homes, as share_cars reads them. at: the tours, those of a home together."""

    def __init__(self, of: pl.DataFrame, owned: np.ndarray, at: np.ndarray):
        home = of["home"].to_numpy()[at]
        self.first = np.append(np.flatnonzero(np.append(True, home[1:] != home[:-1])), home.size).astype(np.int64)
        self.cars = owned[at[self.first[:-1]]]
        self.leave, self.back = (of[c].to_numpy()[at].astype(np.float64) for c in ("start", "end"))

    def share(self, gain: np.ndarray) -> np.ndarray:
        return share_cars(self.first, self.cars, self.leave, self.back, gain[:, None])[0]

    def short(self, got: np.ndarray) -> np.ndarray:
        """Whether each tour is of a home where a tour got no car."""
        return np.repeat(np.minimum.reduceat(got, self.first[:-1]) == 0, np.diff(self.first))


def _worth(step, model, compiled, prepared, keys: np.ndarray) -> np.ndarray:
    """How much more each tour is worth with a car: its largest utility and error term with `car_available` 1,
    less that with 0."""
    best = np.full((keys.size, 2), -np.inf)
    stream = step.streams.step(model.name)
    for bound in prepared.model_chunks(compiled, variants=[{AVAILABLE: 1}, {AVAILABLE: 0}], terms=False):
        best[positions(keys, bound.ids), bound.variant] = (bound.utilities() + bound.errors(stream)).max(axis=1)
    return np.where(np.isfinite(best[:, 1]), best[:, 0] - best[:, 1], NEEDED)
