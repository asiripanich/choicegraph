"""The mode kind: tour mode choice, and what the step's `with:` adds to it.

Without `with:` it is a plain choice, run as any model step runs. With it, tours that want the same thing share it:

    with: {pnr: {...}}    park and ride lots that fill up (park_and_ride.py)
    with: {cars: {...}}   the household's cars, of which none is in two places at once (household_cars.py)
"""

from __future__ import annotations

from typing import Any

from choicegraph.extend import Kind, SpecError

from . import household_cars, park_and_ride, settings

_SHARED: dict[str, Any] = {"pnr": park_and_ride, "cars": household_cars}  # what a setting asks for is run by its module


def options(model, given, decl) -> dict:
    settings.takes(given, _SHARED, "pnr: (park and ride lots that fill up) or cars: (a household shares its cars)")
    if len(given) > 1:
        raise SpecError("with: pnr: and cars: do not work together yet; give one of them")
    return {name: _SHARED[name].options(model, asked or {}, decl) for name, asked in given.items()}


def mode(step, model, compiled):
    prepared = step.prepare(model)
    for name, asked in step.options.items():
        return _SHARED[name].run(step, model, compiled, prepared, asked)
    return prepared.run(compiled)


def writes(model, options) -> list[str]:
    return [column for name, asked in options.items() for column in _SHARED[name].writes(model, asked)]


def reads(model, options) -> list[str]:
    return [column for name, asked in options.items() for column in _SHARED[name].reads(model, asked)]


def call_inputs(call, shadow) -> dict:
    """A call computes utilities for the tours' mode choice on the tables as they stand: the lots the tables
    hold (a finished run's are the last ones), and not the rounds of lot capacity."""
    if "pnr" in (call.step.options.get("with") or {}):
        call.note(
            f"{call.spec.name} has park and ride lot capacity; the call computes utilities for the mode choice "
            f"with each tour's lot as the tables hold it, not the rounds that moved tours off full lots"
        )
    return {}


def before(step, model, compiled) -> list[str]:
    asked = step.options.get("cars")
    return [] if asked is None else household_cars.before(step, model, asked)


def on_survey(step, model, observed) -> None:
    if (asked := step.options.get("cars")) is not None:
        household_cars.on_survey(step, model, asked, observed)


def fills(model, options) -> list[str]:
    return [f"{model.choosers}.{household_cars.AVAILABLE}"] if "cars" in options else []


def meets(model, options: dict) -> str | None:
    """Households meet at a park and ride lot's capacity."""
    return "park and ride lot capacity" if "pnr" in options else None


def chooses_again(model, options) -> str | None:
    """Which tours the run has choose again: what they chose first is gone."""
    if "cars" in options:
        return "the tours that find no car at home"
    return "the tours that find a full park and ride lot" if "pnr" in options else None


def micro(model, options) -> str:
    if "cars" in options:
        return "a tour has a car or has none"
    return "lot capacity counts each tour at one lot" if "pnr" in options else ""


KIND = Kind(
    run=mode,
    options=options,
    writes=writes,
    reads=reads,
    plain=True,
    call_inputs=call_inputs,
    before=before,
    on_survey=on_survey,
    fills=fills,
    meets=meets,
    micro=micro,
    chooses_again=chooses_again,
)
