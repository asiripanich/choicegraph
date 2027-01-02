"""What `choicegraph find` is asked, read against the project: the number to change, the result to watch and the goal.

choicegraph find costPerMile --between 18.29 73.16 --until "trip_mode_choice[DRIVE*|SHARED*]" --is -5%

Knob      costPerMile, fare_factor[bus]: a constant, or one number of a table. *_FAR: skims by name, read times the number.
          constants/NAME and skims/NAME say which where both have the name, as the Scenarios sheet of the app does.
Watched   a table of the Results screen, by its name: a summary of the project, or what a model chose. In brackets which of its
          rows, added up: * any text, a|b either, a key for each column that names the rows, and the name of a nest for all
          alternatives in it. A table of one row takes no brackets.
Wanted    -5% or +5%: a change from the base. -2000 or +0.02: a change by so much. 330000, or 12% of a share: the value itself.
"""

from __future__ import annotations

import fnmatch
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from .._closest_name import closest
from ..data import key_text
from ..errors import SpecError
from .result_tables.tables_shown import Panel
from .saved.results import value_shown
from .settings import coefficient_rows
from .settings.project_settings import ProjectDecl
from .tables.constants import FILE as CONSTANTS_FILE

CONSTANTS, SKIMS = "constants", "skims"  # headings of a scenario file, and the parts of the Scenarios sheet
TIMES = "times"
COUNT, SHARE = "count", "share"
ADDED = (COUNT, SHARE, "sum")  # the values whose rows can be added up
_NUMBER = re.compile(r"([+-]?)(\d+(?:[\d,]*\d)?(?:\.\d*)?|\.\d+)\s*(%?)")


def number(text: str, where: str) -> tuple[str, float, bool]:
    """A number as a person types it: (its sign, "" for none; the number, with it; whether it is a percent, as a share of one)."""
    found = _NUMBER.fullmatch(text.strip().replace("−", "-"))
    if found is None:
        raise SpecError(f"{where}: a number such as 25, or a percent such as -5%, not {text!r}")
    value = float(found[1] + found[2].replace(",", ""))
    return found[1], value / 100 if found[3] else value, bool(found[3])


# --------------------------------------------------------------------------- the number to change
@dataclass(frozen=True)
class Knob:
    """The one number of the project that the runs differ by."""

    part: str  # CONSTANTS or SKIMS
    name: str  # as it was asked for: costPerMile, fare_factor[bus], *_FAR
    own: float  # what it is in the project: of skims, what they are read times

    @property
    def id(self) -> str:
        """Its row on the Scenarios sheet."""
        return f"{self.part}/{self.name}"

    def changes(self, x: float) -> dict:
        """What a scenario says that gives it the value x."""
        if self.part == SKIMS:
            return {SKIMS: {TIMES: {self.name: x}}}
        name, key = coefficient_rows.split(self.name, self.name)
        return {CONSTANTS: {name: x if key is None else {key: x}}}

    def value(self, text: str, where: str) -> float:
        """A value for it: the number itself, or a percent that it changes by."""
        sign, given, percent = number(text, where)
        if percent:
            if not sign:
                raise SpecError(f"{where}: {text} of {self.name}: say +{text} or -{text}, a change from {self.own:g}")
            if not self.own:
                raise SpecError(
                    f"{where}: {self.name} is 0 in the project, and a percent of 0 is 0: give the value itself"
                )
            given = self.own * (1 + given)
        if self.part == SKIMS and given < 0:
            raise SpecError(f"{where}: a skim is read times 0 or more, not {given:g}")
        return given


def knob(decl: ProjectDecl, asked: str, skims: Sequence[str]) -> Knob:
    """The number that `asked` names. skims: the names in the project's store, none while it is not made."""
    part, _, name = asked.partition("/")
    if part not in (CONSTANTS, SKIMS) or not name:
        part, name = "", asked
    constants = decl.constants.values
    bare = name.partition("[")[0]
    if part == CONSTANTS or (not part and bare in constants):
        return _constant(constants, name)
    if part == SKIMS or any(c in name for c in "*|") or name in skims:
        if not decl.skims:
            raise SpecError(f"{name}: the project has no skims")
        return Knob(SKIMS, name, _read_times(decl, name, skims))
    have = [*constants, *skims]
    raise SpecError(f"{name}: the project has no constant and no skim of this name{closest(name, have)}")


def _read_times(decl: ProjectDecl, name: str, skims: Sequence[str]) -> float:
    """What the project reads the skims of this name times."""
    mine = [s for s in skims if _fits(name, s)]
    if skims and not mine:
        raise SpecError(f"{name}: the project has no such skim{closest(name.replace('*', ''), sorted(skims))}")
    if decl.scaling is None:
        return 1.0
    if not mine:  # its store is not made yet
        return float(decl.scaling.patterns.get(name, 1.0))
    given = decl.scaling.given(mine)
    by = {float(given.get(s, 1.0)): s for s in reversed(mine)}
    if len(by) > 1:
        some = " and ".join(f"{s} times {factor:g}" for factor, s in sorted(by.items(), key=lambda x: x[1])[:2])
        raise SpecError(f"{name}: the project reads {some}: name skims that it reads times one number")
    return next(iter(by))


def _constant(constants: dict, name: str) -> Knob:
    bare, key = coefficient_rows.split(name, name)
    if bare not in constants:
        raise SpecError(f"{CONSTANTS_FILE} has no {bare}{closest(bare, list(constants))}")
    own = constants[bare]
    if isinstance(own, list):
        raise SpecError(f"{bare} is a list, and find looks for a number")
    if isinstance(own, dict):
        if key not in own:
            what = f"{bare} has no {key}" if key is not None else f"{bare} is a table: name one number of it"
            raise SpecError(f"{what}, as {bare}[{next(iter(own))}]; it has {', '.join(own)}")
        own = own[key]
    elif key is not None:
        raise SpecError(f"{bare} is one number, without keys")
    return Knob(CONSTANTS, name, float(own))


def _fits(pattern: str, value: str) -> bool:
    """* is any text and a|b either."""
    return any(fnmatch.fnmatchcase(value, p.strip()) for p in pattern.split("|"))


# --------------------------------------------------------------------------- the result to watch
@dataclass(frozen=True)
class Watched:
    """One number of a run: some rows of one table, added up."""

    panel: str
    rows: str  # the pattern, "" for a table of one row
    keys: tuple[tuple, ...]  # the rows that it fits in the base
    value: str  # count, share, sum, mean ...

    @property
    def said(self) -> str:
        return f"{self.panel}[{self.rows}]" if self.rows else self.panel


def split_watched(asked: str) -> tuple[str, str]:
    """trip_mode_choice[WALK] as the table and what is in the brackets."""
    found = re.fullmatch(r"([^\[\]]+)(?:\[(.+)\])?", asked.strip())
    if found is None:
        raise SpecError(
            f"--until {asked}: is a table of the Results screen, or some rows of it, as trip_mode_choice[WALK]"
        )
    return found[1], found[2] or ""


def usual_value(panel: Panel, numbers: Sequence[str]) -> str:
    """The value that a table is watched by when nobody says which: of shares how many there are, which add up over groups of
    another size, else what the Results screen shows."""
    return COUNT if COUNT in numbers and SHARE in numbers else value_shown(list(numbers), panel.summary.stat)


def watched(panel: Panel, frame: pl.DataFrame, keys: Sequence[str], rows: str, value: str | None) -> Watched:
    """The rows of a table that the pattern fits, and the value to watch. frame: the table in the base; keys: the columns that
    name its rows; value: None for the usual one, the count where a table has it."""
    numbers = [c for c in frame.columns if c not in keys and frame[c].dtype.is_numeric()]
    if not numbers:
        raise SpecError(f"{panel.name} has no number to watch")
    chosen = value or usual_value(panel, numbers)
    if chosen not in numbers:
        raise SpecError(f"{panel.name} has no {chosen}; it has {', '.join(numbers)}")
    there = [tuple(row) for row in frame.select(keys).iter_rows()] if keys else [()] * frame.height
    if not rows:
        if len(there) != 1:
            some = ", ".join(_text(k) for k in there[:4])
            raise SpecError(
                f"{panel.name} has {len(there)} rows: say which in brackets, as {panel.name}[{_text(there[0])}] ({some} ...)"
            )
        return Watched(panel.name, "", (there[0],), chosen)
    parts = [p.strip() for p in rows.split("/")]
    if len(parts) != len(keys):
        raise SpecError(
            f"{panel.name}[{rows}]: its rows are named by {'/'.join(keys) or 'nothing'}, so give {len(keys)}"
        )
    found = [k for k in there if all(_fits(p, key_text(x)) for p, x in zip(parts, k, strict=True))]
    if not found and panel.groups:  # a nest of the model
        found = [
            k
            for k in there
            if all(_fits(p, key_text(x)) for p, x in zip(parts[:-1], k[:-1], strict=True))
            and _fits(parts[-1], str(panel.groups.get(k[-1], "")))
        ]
    if not found:
        have = list(dict.fromkeys(_text(k) for k in there))
        some = ", ".join([*sorted({str(g) for g in panel.groups.values()}), *have][:12])
        raise SpecError(f"{panel.name} has no row {rows}{closest(rows, have, f'; it has {some}')}")
    if len(found) > 1 and chosen not in ADDED:
        raise SpecError(f"{panel.name}[{rows}] fits {len(found)} rows, and their {chosen}s can't be added up: name one")
    return Watched(panel.name, rows, tuple(found), chosen)


def _text(key: Sequence[object]) -> str:
    return "/".join(map(key_text, key))


# --------------------------------------------------------------------------- the goal
@dataclass(frozen=True)
class Wanted:
    """What the watched result is to be."""

    text: str  # as it was asked for
    kind: str  # "percent", "change" or "value"
    amount: float

    def of(self, base: float) -> float:
        """The result that is looked for, when it is `base` in the base."""
        if self.kind == "value":
            return self.amount
        return base * (1 + self.amount) if self.kind == "percent" else base + self.amount

    def within(self, text: str | None, base: float, usual: float) -> float:
        """How near is near enough, in the unit of the result. text: a percent is one of the base; None: `usual` as a share of the
        way there."""
        if text is None:
            return usual * abs(self.of(base) - base)
        sign, given, percent = number(text, "--within")
        if sign or not given:
            raise SpecError(f"--within {text}: how near is near enough, a number above 0 such as 0.1%")
        return given * abs(base) if percent and self.kind == "percent" else given


def wanted(text: str, value: str) -> Wanted:
    """The goal that a person typed. value: what is watched, as a percent with no sign is the value of a share."""
    sign, amount, percent = number(text, "--is")
    if percent and not sign:
        if value != SHARE:
            raise SpecError(
                f"--is {text}: say +{text} or -{text}, a change from the base; or watch the share, with --value share"
            )
        return Wanted(text, "value", amount)
    if not sign:
        return Wanted(text, "value", amount)
    if percent and amount <= -1:
        raise SpecError(f"--is {text}: nothing falls by 100% or more")
    if not amount:
        raise SpecError(f"--is {text}: that is the base itself")
    return Wanted(text, "percent" if percent else "change", amount)


def show_change(y: float, base: float, wanted_: Wanted, value: str) -> str:
    """How far a result is from the base, as the goal says it."""
    if wanted_.kind == "percent" and base:
        return f"{100 * (y / base - 1):+.2f}%"
    return show(y - base, value, signed=True)


def show(y: float, value: str, signed: bool = False) -> str:
    """A result as a person reads it."""
    sign = "+" if signed else ""
    if value == SHARE:
        return f"{100 * y:{sign}.2f}{' points' if signed else '%'}"
    return f"{y:{sign},.0f}" if abs(y) >= 1000 or (value == COUNT and math.isclose(y, round(y))) else f"{y:{sign}.4g}"
