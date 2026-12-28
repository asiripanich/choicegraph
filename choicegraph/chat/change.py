"""A new scenario from a list of changes: {id, value}, as an AI chat gives them.

    id     constants/costPerMile, constants/fares (every number of the table), constants/fares[bus],
           skims/*_FAR, a pattern of skim names, coefficients/MODEL/NAME, coefficients/MODEL/NAME[work] or [*]
    value  +50% or -20% of what the project has, or a number: what it is then, or what the skims are read times

All of the changes are written, as one new file of scenarios/, or none: a scenario that is there is never written over. The numbers
of a change are worked out here, and it is told back as what it was and what it is, so that the person can see what was meant.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypedDict

from .._near import closest
from ..core.settings import coefficient_rows, scenarios
from ..core.world.catalog import _fits
from ..ui import scenario_sheet, settings
from ..ui.edits import Change, EditError
from ..ui.files import read
from ..ui.scenario_sheet import COEFFICIENTS, CONSTANTS, SKIMS
from ..ui.settings import text_of
from ..ui.words import plain_name
from .about import made

if TYPE_CHECKING:
    from ..ui.workspace import Workspace

MOST = 40  # changes of one scenario
ROWS = 200  # numbers that they change
TOLD = 12  # of a change to several numbers, those that are told one by one
_SHARE = re.compile(r"([+-]\d+(?:\.\d+)?) ?%")


class Asked(TypedDict):
    """One change, as the chat gives it."""

    id: str
    value: str


@dataclass(frozen=True)
class Thing:
    """What a change is of."""

    says: str
    rows: dict[str, float] = field(
        default_factory=dict
    )  # the rows of the Scenarios sheet that it is -> their number now
    skims: tuple[str, ...] = ()


def write(ws: "Workspace", name: str, description: str, changes: Sequence[Asked]) -> list[str]:
    """Write scenarios/NAME.yaml, and say each change in words."""
    if not changes:
        raise EditError("the scenario changes nothing: give at least one change")
    if len(changes) > MOST:
        raise EditError(f"a scenario takes at most {MOST} changes here")
    with ws._at_once():
        name = scenario_sheet._free(ws, name)
        project = scenario_sheet.Project(ws, ws._loaded())
        text = settings.with_key("", ("description",), " ".join(description.split()) or plain_name(name))
        said, after = [], dict[str, float]()
        for one in changes:
            thing = _thing(ws, project, str(one["id"]).strip())
            amount = _amount(one["value"])
            its = {row: _short(amount(now)) for row, now in thing.rows.items()}
            _refuse(ws, str(one["id"]), str(one["value"]), thing, its, after)
            after |= its
            said.append(_told(one, thing, its))
        if len(after) > ROWS:
            raise EditError(f"these changes are of {len(after)} numbers, and a scenario takes at most {ROWS} here")
        for row, number in after.items():
            text = scenario_sheet._with_cell(text, project, row, None, text_of(number))
        path = settings.file_in(ws, f"{scenarios.FOLDER}/{name}.yaml")
        settings.write(ws, [Change(path, None, text)])
    return said


# ---------------------------------------------------------------------- what a change is of
def _thing(ws: "Workspace", project: scenario_sheet.Project, of: str) -> Thing:
    part, _, name = of.partition("/")
    if part == CONSTANTS and name:
        return _constant(project, name)
    if part == COEFFICIENTS and "/" in name:
        return _coefficient(project, *name.split("/", 1))
    if part == SKIMS and name:
        return _skims(ws, project, name)
    raise EditError(f"{of!r} is nothing to change: say constants/NAME, skims/NAME or coefficients/MODEL/NAME")


def _constant(project: scenario_sheet.Project, name: str) -> Thing:
    numbers = {
        n: float(row["value"])
        for n, row in project.constants.items()
        if isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
    }
    its = {n: x for n, x in numbers.items() if n == name or scenario_sheet._split(n)[0] == name}
    if not its:
        raise EditError(f"the project has no constant {name}{closest(name, numbers)}. It has {_among(numbers)}")
    row = project.constants[next(iter(its))]
    says = str(row["note"] or row["about"] or "")
    return Thing(plain_name(name) + (f", {says}" if says else ""), {f"{CONSTANTS}/{n}": x for n, x in its.items()})


def _coefficient(project: scenario_sheet.Project, model: str, name: str) -> Thing:
    cells = project.numbers(model)
    if not cells:
        raise EditError(f"no model {model} with coefficients{closest(model, project.models)}")
    its = coefficient_rows.fitting(cells, name, model, model)
    its = [c for c in its if abs(c.value) < coefficient_rows.OFF] or its  # those that switch an alternative off stay
    words, bare = project.loaded.words, its[0].name
    says = words.terms.get(f"{model}.{bare}") or words.terms.get(bare) or plain_name(bare)
    return Thing(f"{says}, in {model}", {f"{COEFFICIENTS}/{model}/{c.shown}": c.value for c in its})


def _skims(ws: "Workspace", project: scenario_sheet.Project, pattern: str) -> Thing:
    if not project.skims:
        raise EditError("the skims are not made yet: the first run makes them")
    fixed = made(ws)
    if found := _fits(pattern, fixed):
        raise EditError(f"{found[0]} is worked out by a step of the run, so a scenario can't change it")
    for part in pattern.split("|"):
        if not _fits(part, project.skims):
            raise EditError(f"no skim is named {part}{closest(part.replace('*', ''), project.skims)}")
    its = _fits(pattern, project.skims)
    scaling = project.decl.scaling
    now = {scaling.within(its).get(s, 1.0) for s in its} if scaling is not None else {1.0}
    if len(now) > 1:
        raise EditError(f"the project reads some of the skims {pattern} times a number already, and others not")
    return Thing(
        f"{len(its)} skims: {', '.join(its[:4])}{' ...' * (len(its) > 4)}",
        {f"{SKIMS}/{pattern}": now.pop()},
        tuple(its),
    )


def _among(numbers: dict[str, float]) -> str:
    names = list(dict.fromkeys(scenario_sheet._split(n)[0] for n in numbers))
    return ", ".join(names[:MOST]) + f" and {len(names) - MOST} more" * (len(names) > MOST) or "none"


# ---------------------------------------------------------------------- how much
def _amount(by: object) -> Callable[[float], float]:
    """What a number becomes: +50% of it, or another."""
    text = str(by).strip().replace("\u2212", "-")
    if found := _SHARE.fullmatch(text):
        share = 1 + float(found[1]) / 100
        if share < 0:
            raise EditError(f"{text} would leave less than nothing")
        return lambda now: now * share
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise EditError(f"value is a share with its sign, such as +50% or -20%, or a number, not {text!r}")
    return lambda now: number


def _refuse(ws: "Workspace", of: str, by: str, thing: Thing, its: dict[str, float], before: dict[str, float]) -> None:
    if twice := next((row for row in its if row in before), None):
        raise EditError(f"{twice} is changed twice")
    if all(its[row] == now for row, now in thing.rows.items()):
        why = ": a share of 0 is 0, so give a number" if "%" in by and not any(thing.rows.values()) else ""
        raise EditError(f"{by} leaves {of} as it is{why}")
    if thing.skims and any(x < 0 for x in its.values()):
        raise EditError("a time, a distance or a cost is not less than nothing")
    if thing.skims and not any(its.values()) and (why := _no_service(ws, thing.skims)):
        raise EditError(f"{why}: take a small share in place of 0, such as -95%")


def _no_service(ws: "Workspace", skims: Sequence[str]) -> str:
    """Where a formula takes one of these skims at 0 to mean that there is no way to go: `od.WLK_LOC_WLK_TOTIVT > 0`. A time of
    nothing would then take a mode away, and not make it quick."""
    asks = re.compile(rf"\.({'|'.join(map(re.escape, skims))})\b[^\n]*?> ?0(?![.\d])")
    for path in ws._loaded().files(ws):
        if path.suffix != ".yaml" or not path.is_file():
            continue
        for n, line in enumerate(read(path).splitlines(), 1):
            if not line.lstrip().startswith("#") and (found := asks.search(line)):
                return f"{found[1]} of 0 means that there is no service ({path.name}:{n})"
    return ""


def _short(x: float) -> float | int:
    """Six digits, and no .0"""
    x = float(f"{x:.6g}")
    return int(x) if x.is_integer() else x


def _told(one: Asked, thing: Thing, its: dict[str, float]) -> str:
    """A change as what it was and what it is."""
    if thing.skims:
        [(row, now)] = thing.rows.items()
        was = f", which the project reads times {text_of(_short(now))}" if now != 1 else ""
        return f"- {one['id']} is read times {text_of(its[row])} ({thing.says}{was})"
    pairs = [
        f"{row.rpartition('/')[2] + ' ' if len(its) > 1 else ''}from {text_of(_short(now))} to {text_of(its[row])}"
        for row, now in thing.rows.items()
    ]
    more = f", and {len(pairs) - TOLD} more alike" if len(pairs) > TOLD else ""
    return f"- {one['id']} goes {', '.join(pairs[:TOLD])}{more} ({thing.says})"
