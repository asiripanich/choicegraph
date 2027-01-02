"""The parts of a scenario: what it changes, taken apart so that a run can have some of the changes and not the others.

    # scenarios/pricing.yaml
    constants: {costPerMile: 27.4}
    skims:
      times: {"*_FAR": 0, "*_TOTIVT": 0.8}
    parts:                                 # optional: names for the changes, and which of them belong together
      dearer driving: costPerMile
      better transit: ["*_FAR", "*_TOTIVT"]

Each thing that the scenario's file gives is a line of its own: a constant, a value of a model's coefficients, its CSV of them, a
pattern of `skims: times:`, the skim files, the folder of its specs, the file of a table, an option, and each number of a group of people. A line is a part by itself, called as the file names it,
unless `parts:` puts it in one. There it is named by its last word, or in full where that is not enough: `constants.costPerMile`,
`coefficients.tour_mode_choice.coef_ivt[work]`, `skims.times.*_FAR`. What changes for a group alone is called `*_FAR for over_65`, or
in full `groups.over_65.skims.times.*_FAR`. How the shadow prices of a model are found is `shadow prices of school_location`. A heading, a model or a group stands for all under it.

`Parts.files` is the scenario file with some of the parts alone. With all of them it says what the scenario says, and with none of
them what the project does. A constant, an option or a factor that repeats the project's own number changes nothing, so it is no part,
and is in every file.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

import yaml

from ..._closest_name import closest
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..packages import step_changes
from ..packages.run_order import label_in, package_of
from . import scenario_specs

if TYPE_CHECKING:
    from .project_settings import ProjectDecl
    from .scenarios import Scenario

KEY = "parts"
WHOLE, TOGETHER = "all", "together"  # what the results call all of the parts, and what none of them did by itself
MOST = 6  # parts: with more, each has too little to say, and they take many runs
CONSTANTS, COEFFICIENTS, INPUTS, SKIMS, OPTIONS = "constants", "coefficients", "inputs", "skims", "options"
SPECS = scenario_specs.KEY
GROUPS = "groups"
STEPS, PRICES = step_changes.KEY, step_changes.PRICES
TIMES, FILE = "times", "file"

At = tuple[str, ...]  # where a line stands: its heading first


@dataclass(frozen=True)
class Line:
    """One thing that a scenario changes."""

    at: At
    says: str  # what it says of it, in short: 27.4, or times 0

    @property
    def name(self) -> str:
        """All of where it stands."""
        return ".".join(self.at)

    @property
    def short(self) -> str:
        """What it is called where nothing else is: the skim files have no name of their own, and a CSV has its model's."""
        if self.at == (SKIMS,):
            return "skim files"
        if self.at[0] == GROUPS:
            return f"{self.at[-1]} for {self.at[1]}"
        if self.at[0] == STEPS:
            return f"shadow prices of {step_changes.label_of(self.at[1])}"
        return self.at[1] if self.at[0] == COEFFICIENTS and self.at[-1] == FILE else self.at[-1]

    def under(self, name: str) -> bool:
        """Whether a heading, a model or a group stands for it with all else under it."""
        inner = self.at[1:2] if self.at[0] == GROUPS else self.at[1:-1]
        return self.name.startswith(f"{name}.") or name in inner


@dataclass(frozen=True)
class Part:
    """What is taken as one change."""

    name: str
    lines: tuple[Line, ...]

    @property
    def says(self) -> str:
        """What it changes, in one line."""
        return ", ".join(f"{line.short}: {line.says}" for line in self.lines)


def parse(raw: object, where: str) -> dict[str, tuple[str, ...]]:
    """`parts:` as a scenario's file has it: a part -> the names of its lines."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: {KEY}: maps the name of a part to what is in it, or to a list of these")
    out = {}
    for name, given in raw.items():
        names = given if isinstance(given, list) else [given]
        if str(name) in (WHOLE, TOGETHER):
            raise SpecError(f"{where}: {KEY}: {name}: the results have a column of that name; give the part another")
        if not names or not all(isinstance(n, str) for n in names):
            raise SpecError(f"{where}: {KEY}: {name}: names what is in it, such as a constant, or a list of these")
        out[str(name)] = tuple(names)
    return out


@dataclass(frozen=True)
class Parts:
    """The parts of one scenario in its project."""

    scenario: Scenario
    parts: tuple[Part, ...]

    @classmethod
    def of(cls, scenario: Scenario, base: ProjectDecl) -> Parts:
        """base: the project without the scenario."""
        return cls(scenario, _grouped(scenario, lines_of(scenario, base)))

    @property
    def wrong(self) -> str:
        """Why they can't be told apart: there is one alone, or more than MOST, or they are changes of another scenario. Empty where
        they can."""
        if self.scenario.extends is not None:
            return (
                f"{self.scenario.label}: starts from {self.scenario.extends}, and only what a scenario changes in the project itself "
                "can be told apart"
            )
        names = [p.name for p in self.parts]
        if len(names) < 2:
            what = f"one thing, {names[0]}" if names else "nothing that the project does not say already"
            return f"{self.scenario.label}: changes {what}, so there is nothing to tell apart"
        if len(names) > MOST:
            return (
                f"{self.scenario.label}: changes {len(names)} things ({', '.join(names[:MOST])}, ...), and at most {MOST} can "
                f"be told apart: put those that belong together in one part, under {KEY}: in the file"
            )
        return ""

    def files(self, name: str, those: Collection[str]) -> dict[str, str]:
        """A scenario file with these parts alone, NAME.yaml, and the coefficient CSVs and specs beside it, by file name."""
        out = {p for part in self.parts if part.name not in those for p in (line.at for line in part.lines)}
        raw = _raw(self.scenario)
        texts: dict[str, str] = {}
        said: dict = {}
        for heading in (CONSTANTS, INPUTS, OPTIONS):
            if kept := {k: v for k, v in (raw.get(heading) or {}).items() if (heading, str(k)) not in out}:
                said[heading] = kept
        for model, given in (raw.get(COEFFICIENTS) or {}).items():
            entry = dict(given) if isinstance(given, dict) else {FILE: given}
            kept = {k: v for k, v in entry.items() if (COEFFICIENTS, str(model), str(k)) not in out}
            if FILE in kept:
                csv = f"{name}.{model}.csv"
                texts[csv] = (self.scenario.file.parent / kept[FILE]).read_text(encoding="utf-8")
                kept[FILE] = csv
            if kept:
                said.setdefault(COEFFICIENTS, {})[model] = kept
        if SPECS in raw and (SPECS,) not in out:
            said[SPECS] = name
            its = scenario_specs.files_of(self.scenario)
            texts |= {f"{name}/{rel}": path.read_text(encoding="utf-8") for rel, path in its.items()}
        if (skims := self._skims(raw.get(SKIMS), out)) is not None:
            said[SKIMS] = skims
        for group, body in (raw.get(GROUPS) or {}).items():  # in their order: of two, the first counts
            constants = {
                k: v for k, v in (body.get(CONSTANTS) or {}).items() if (GROUPS, group, CONSTANTS, k) not in out
            }
            times = _apart(body.get(SKIMS))[1]
            times = {p: x for p, x in times.items() if (GROUPS, group, SKIMS, TIMES, p) not in out}
            if kept := ({CONSTANTS: constants} if constants else {}) | ({SKIMS: {TIMES: times}} if times else {}):
                said.setdefault(GROUPS, {})[group] = kept
        if kept := {k: v for k, v in (raw.get(STEPS) or {}).items() if (STEPS, str(k), PRICES) not in out}:
            said[STEPS] = kept
        listed = [p.name for p in self.parts if p.name in those]
        said = {"description": f"of {self.scenario.name}: {', '.join(listed) or 'nothing'}", **said}
        return {f"{name}.yaml": yaml.safe_dump(said, sort_keys=False, width=120, allow_unicode=True), **texts}

    def _skims(self, raw: object, out: Collection[At]) -> object:
        stores, times = _apart(raw)
        stores = [] if (SKIMS,) in out else stores
        kept = {p: x for p, x in times.items() if (SKIMS, TIMES, p) not in out}
        entry = {TIMES: kept} if kept else {}
        if len(stores) > 1:
            return [*stores, entry] if entry else stores
        if not stores:
            return entry or None
        first = stores[0]
        return first if not entry else [first, entry] if not isinstance(first, dict) else {**first, **entry}


def lines_of(scenario: Scenario, base: ProjectDecl) -> list[Line]:
    """What the scenario changes, in the order that its file has it, by heading."""
    raw, out = _raw(scenario), list[Line]()
    for name, value in (raw.get(CONSTANTS) or {}).items():
        own = base.constants.values.get(str(name))
        mine = scenario.constants.get(name)
        same = own == mine or isinstance(own, dict) and isinstance(mine, dict) and {**own, **_text(mine)} == own
        out += [] if same else [Line((CONSTANTS, str(name)), _short(value))]
    for model, given in (raw.get(COEFFICIENTS) or {}).items():
        for name, value in (given if isinstance(given, dict) else {FILE: given}).items():
            out.append(Line((COEFFICIENTS, str(model), str(name)), _short(value)))
    if SPECS in raw:
        out.append(Line((SPECS,), _short(raw[SPECS])))
    stores, times = _apart(raw.get(SKIMS))
    if stores:
        out.append(Line((SKIMS,), _short(stores)))
    before = base.scaling.factors if base.scaling is not None else {}
    for pattern, factor in times.items():
        if before.get(pattern, None if before else 1.0) != factor:  # a 1 may undo another pattern of the project
            out.append(Line((SKIMS, TIMES, pattern), f"times {factor:g}"))
    for table, given in (raw.get(INPUTS) or {}).items():
        out.append(Line((INPUTS, str(table)), _short(given)))
    for name, value in (raw.get(OPTIONS) or {}).items():
        if base.options.get(name) != value:
            out.append(Line((OPTIONS, str(name)), _short(value)))
    for name, change in (raw.get(STEPS) or {}).items():
        step = next(s for s in scenario.steps if str(name) in (s, step_changes.label_of(s)))
        package, label = package_of(step), label_in(step)
        its: dict = {step: base.step_changes.get(package, {}).get(label) or {}}
        if step_changes.combine(its, {step: change}) != its:
            out.append(Line((STEPS, str(name), PRICES), _short(change[PRICES]) if change[PRICES] else "none"))
    for group, body in (raw.get(GROUPS) or {}).items():
        for name, value in (body.get(CONSTANTS) or {}).items():
            out.append(Line((GROUPS, group, CONSTANTS, name), _short(value)))
        for pattern, factor in _apart(body.get(SKIMS))[1].items():
            out.append(Line((GROUPS, group, SKIMS, TIMES, pattern), f"times {factor:g}"))
    return out


def _grouped(scenario: Scenario, lines: list[Line]) -> tuple[Part, ...]:
    """The parts that the scenario puts lines in, and then each other line by itself."""
    places = key_lines(scenario.file.read_text(encoding="utf-8"))
    in_: dict[Line, str] = {}
    for part, names in scenario.parts.items():
        where = f"{scenario.label}:{places.get((KEY, part), 1)}: {KEY}: {part}"
        for line in (line for name in names for line in _named(name, lines, where)):
            if in_.setdefault(line, part) != part:
                raise SpecError(f"{where}: {line.name} is in the part {in_[line]!r} already")
    short = [*scenario.parts, *(line.short for line in lines)]
    out: dict[str, list[Line]] = {part: [] for part in scenario.parts}
    for line in lines:
        out.setdefault(in_.get(line) or (line.short if short.count(line.short) == 1 else line.name), []).append(line)
    return tuple(Part(name, tuple(its)) for name, its in out.items() if its)


def _named(name: str, lines: list[Line], where: str) -> list[Line]:
    """The lines that a name of `parts:` stands for."""
    if exact := [line for line in lines if line.name == name]:
        return exact
    under, short = [line for line in lines if line.under(name)], [line for line in lines if line.short == name]
    if not under and not short:
        have = f"; it changes {', '.join(line.short for line in lines)}"
        close = closest(name, [x for line in lines for x in (line.short, line.name)], have)
        raise SpecError(f"{where}: the scenario does not change {name!r}{close}")
    others = [line for line in short if line not in under]
    if len(others) + bool(under) > 1:
        some = " or ".join(line.name for line in [*under[:1], *others])
        raise SpecError(f"{where}: {name!r} may be {some}: write one of these")
    return under or short


def _raw(scenario: Scenario) -> dict:
    return read_yaml(scenario.file, kind="scenario")


def _apart(raw: object) -> tuple[list, dict[str, float]]:
    """`skims:` of a scenario as its stores, and what its times: says."""
    stores, times = [], dict[str, float]()
    for entry in raw if isinstance(raw, list) else [] if raw is None else [raw]:
        if isinstance(entry, dict) and TIMES in entry:
            times |= {str(p): float(x) for p, x in entry[TIMES].items()}
            entry = {k: v for k, v in entry.items() if k != TIMES}
        stores += [entry] if entry else []
    return stores, times


def _text(table: dict) -> dict:
    return {str(k): v for k, v in table.items()}


def _short(value: object) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k} {_short(v)}" for k, v in value.items())
    return (
        ", ".join(map(_short, value))
        if isinstance(value, list)
        else f"{value:g}"
        if isinstance(value, float)
        else str(value)
    )
