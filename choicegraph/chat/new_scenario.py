"""A new scenario from a list of changes: {id, value, group}, as an AI chat gives them.

    id     constants/costPerMile, constants/fares (every number of the table), constants/fares[bus],
           skims/*_FAR, a pattern of skim names, coefficients/MODEL/NAME, coefficients/MODEL/NAME[work] or [*]
    value  +50% or -20% of what the project has, or a number: what it is then, or what the skims are read times
    group  a segment of the people that it is for alone, "" for everybody: a constant or a pattern of skims

All of the changes are written, as one new file of scenarios/, or none: a scenario that is there is never written over. The numbers
of a change are worked out here, and it is told back as what it was and what it is, so that the person can see what was meant.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NotRequired, TypedDict

from .._closest_name import closest
from ..core.editing.files import read
from ..core.editing.spec_edits import Change, EditError
from ..core.packages.declarations import HOUSEHOLDS, PERSONS
from ..core.settings import coefficient_rows, groups, scenarios, segments
from ..core.world.skim_catalog import _fits
from ..ui import scenario_sheet, settings
from ..ui.plain_names import plain_name
from ..ui.scenario_sheet import COEFFICIENTS, CONSTANTS, SKIMS
from ..ui.settings import text_of
from . import privacy_limits
from .project_summary import made

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard
    from ..ui.project_view import Workspace

MOST = 40  # changes of one scenario
ROWS = 200  # numbers that they change
TOLD = 12  # of a change to several numbers, those that are told one by one
_SHARE = re.compile(r"([+-]\d+(?:\.\d+)?) ?%")


class Asked(TypedDict):
    """One change, as the chat gives it."""

    id: str
    value: str
    group: NotRequired[str]


@dataclass(frozen=True)
class Thing:
    """What a change is of."""

    says: str
    rows: dict[str, float] = field(
        default_factory=dict
    )  # the rows of the Scenarios sheet that it is -> their number now
    skims: tuple[str, ...] = ()


def write(dashboard: "Dashboard", name: str, description: str, changes: Sequence[Asked]) -> list[str]:
    """Write scenarios/NAME.yaml, and say each change in words."""
    if not changes:
        raise EditError("the scenario changes nothing: give at least one change")
    if len(changes) > MOST:
        raise EditError(f"a scenario takes at most {MOST} changes here")
    ws = dashboard.workspace
    with ws._at_once():
        name = scenario_sheet._free(ws, name)
        project = scenario_sheet.Project(ws, ws._loaded())
        text = settings.with_key("", ("description",), " ".join(description.split()) or plain_name(name))
        said, after = [], dict[str, float]()
        for_all = {str(one["id"]).strip() for one in changes if not one.get("group")}
        for one in changes:
            of = str(one["id"]).strip()
            thing = _thing(ws, project, of)
            if group := str(one.get("group") or "").strip():
                thing = _for_group(ws, project, thing, of, group)
            amount = _amount(one["value"])
            its = {row: _short(amount(now)) for row, now in thing.rows.items()}
            _refuse(ws, of, str(one["value"]), thing, its, after, same=bool(group) and of in for_all)
            after |= its
            said.append(_told(one, thing, its))
        if len(after) > ROWS:
            raise EditError(f"these changes are of {len(after)} numbers, and a scenario takes at most {ROWS} here")
        for row, number in after.items():
            text = scenario_sheet._with_cell(text, row, None, text_of(number))
        written = segments.read(project.decl.chain)
        for group in dict.fromkeys(str(one.get("group") or "").strip() for one in changes):
            if group:
                privacy_limits.group(dashboard, group, written[group])  # a few, or a place: refused
        path = settings.file_in(ws, f"{scenarios.FOLDER}/{name}.yaml")
        settings.write(ws, [Change(path, None, text)])
    return said


def name_group(dashboard: "Dashboard", name: str, description: str, persons: str, households: str) -> str:
    """Add a segment to segments.yaml that a change can be for: people, by what is known of them before a run."""
    filters = {table: text.strip() for table, text in ((PERSONS, persons), (HOUSEHOLDS, households)) if text.strip()}
    if not filters:
        raise EditError("say who is in it: give persons, households or both, such as persons: age >= 65")
    if name in {g["name"] for g in scenario_sheet.Project(dashboard.workspace, dashboard.workspace._loaded()).groups}:
        raise EditError(f"the project has a segment {name!r} already: use it, or give this one another name")
    segment = segments.parse(name, dict(filters))
    if why := _wrong(dashboard.workspace, segment):
        raise EditError(why)
    privacy_limits.group(dashboard, name, segment, strict=True)
    description = " ".join(description.split())
    seen = dashboard.segment(name, filters, description, dry=True)["seen"]
    dashboard.segment(name, filters, description, seen=seen)
    who = ", and ".join(f"{table} with {text}" for table, text in filters.items())
    return f"Added the group {name} to {segments.FILE}: {who}. It changes no result by itself. Give it as the group of a change, or as the segment of results."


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
    if not its and isinstance(project.constants.get(name, {}).get("value"), list):
        raise EditError(f"{name} is a list, and only numbers are changed here; write it in a scenario's file")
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


def _for_group(ws: "Workspace", project: scenario_sheet.Project, thing: Thing, of: str, group: str) -> Thing:
    """The same for one group of people alone."""
    have = {g["name"]: g["not"] for g in project.groups}
    if group not in have:
        raise EditError(f"no segment {group!r}{closest(group, have)}: name_group makes one")
    if why := have[group] or _wrong(ws, segments.read(project.decl.chain)[group]):
        raise EditError(f"{group} can't be the group of a change: {why}")
    part = of.partition("/")[0]
    if part not in (CONSTANTS, SKIMS):
        raise EditError(f"{of} can't change for a group alone: {groups.NOT_OF_A_GROUP[part]}")
    if len(thing.rows) > 1 or any(scenario_sheet._split(row)[1] for row in thing.rows):
        raise EditError(f"{of} is a table, and a group changes one number alone")
    rows = {scenario_sheet._for(row, group): now for row, now in thing.rows.items()}
    return Thing(thing.says, rows, thing.skims)


def _wrong(ws: "Workspace", segment: segments.Segment) -> str:
    """Why nobody knows before a run who is in a segment, "" where that is known."""
    loaded = ws._loaded()
    if wrong := segments.problems(segment, loaded.declarations):
        return wrong[0]
    made = groups.made_in_the_run(loaded.declarations, loaded.graph.touched, segment)
    before = "a group is of what is known before the run, as about_project lists it"
    return f"it reads {made[0][0]}, which a step of the run makes, and {before}" if made else ""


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


def _refuse(
    ws: "Workspace", of: str, by: str, thing: Thing, its: dict[str, float], before: dict[str, float], same: bool = False
) -> None:
    """same: whether it may be the project's own number: a group keeps it where everybody else gets another."""
    if twice := next((row for row in its if row in before), None):
        raise EditError(f"{twice} is changed twice")
    if not same and all(its[row] == now for row, now in thing.rows.items()):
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
    whom = f" for {one['group']} alone" if one.get("group") else ""
    if thing.skims:
        [(row, now)] = thing.rows.items()
        was = f", which the project reads times {text_of(_short(now))}" if now != 1 else ""
        return f"- {one['id']}{whom} is read times {text_of(its[row])} ({thing.says}{was})"
    pairs = [
        f"{row.rpartition('/')[2] + ' ' if len(its) > 1 else ''}from {text_of(_short(now))} to {text_of(its[row])}"
        for row, now in thing.rows.items()
    ]
    more = f", and {len(pairs) - TOLD} more alike" if len(pairs) > TOLD else ""
    return f"- {one['id']}{whom} goes {', '.join(pairs[:TOLD])}{more} ({thing.says})"
