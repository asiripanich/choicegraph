"""What the entries of a study's `vary:` stand for in the project, or in one of its scenarios, and the scenario file of
each run.

A run of a study is a run of a scenario file: the project's scenario, when the runs are of one, with the numbers the run
drew written over it. So everything that reads a scenario reads a drawn run, and the file says what was different:

    # base_007.yaml
    description: draw 7 of the study fares_and_fuel
    constants: {costPerMile: 22.153}
    coefficients: {tour_mode_choice: base_007.tour_mode_choice.csv}
    skims:
      times: {'*_FAR': 0.914}

`Changes.of` finds what each entry varies in a project (`ProjectDecl`, with a scenario applied or not) and stops at what
can't vary: a name the project does not have, a percent of 0, two entries for one number, a plain number where the
scenario sets another. `Changes.files` is what the file of one run says.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

import polars as pl
import yaml

from ..._near import closest
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..tables.constants import Constants
from ..world.catalog import Scaling, parse_catalog
from . import coefficient_rows, options
from .coefficient_rows import Cell
from .project_decl import ProjectDecl
from .ranges import Value
from .studies import COEFFICIENTS, CONSTANTS, SKIMS, Study, Varied

OFF = 999.0  # a coefficient at -999 or 999, or beyond, switches an alternative off: it never varies
_KEYED = re.compile(r"\s*([^\[\]\s]+)\s*(?:\[(.*)\])?\s*")

Draws = Mapping[str, Value]  # input -> what a run drew (core.settings.ranges.Range.drawn)


@dataclass(frozen=True)
class Number:
    """One number, or one option, that an entry varies."""

    entry: Varied
    name: str
    own: Value  # the project's value, or the scenario's
    key: str | None = None  # of a constant's table
    cell: Cell | None = None  # of a coefficient

    @property
    def shown(self) -> str:
        if self.cell is not None:
            return f"{self.entry.model}: {self.cell.shown}"
        return self.name if self.key is None else f"{self.name}[{self.key}]"

    def value(self, draws: Draws) -> Value:
        return self.entry.range.value(self.own, draws[self.entry.input])


@dataclass
class Changes:
    """What the entries of a study vary in a project, with a scenario applied or without."""

    study: Study
    decl: ProjectDecl
    numbers: list[Number]  # constants, coefficients and options
    skims: list[tuple[Varied, list[str]]] = field(default_factory=list)  # each entry, and the skims it fits
    named: Collection[str] | None = None  # the skims of the project's store; None: it is not made yet

    @classmethod
    def of(cls, study: Study, decl: ProjectDecl, skims: Collection[str] | None) -> Changes:
        """skims: the names of the skims in the store that the runs read, None while it is not made (skims: is then
        not checked)."""
        numbers: list[Number] = []
        packages = {name: decl.load_package(name) for name in decl.packages}
        cells: dict[str, list[Cell]] = {}
        for entry in study.varied:
            if entry.heading == CONSTANTS:
                numbers += _constants(entry, decl)
            elif entry.heading == COEFFICIENTS:
                assert entry.model is not None
                if entry.model not in cells:
                    pkg = next((p for p in packages.values() if entry.model in [s.label for s in p.models]), None)
                    if pkg is None:
                        have = [s.label for p in packages.values() for s in p.models]
                        raise SpecError(
                            f"{entry.where}: the project has no model {entry.model}{closest(entry.model, have)}"
                        )
                    cells[entry.model] = coefficient_rows.cells(pkg, entry.model)
                numbers += _coefficients(entry, cells[entry.model])
            elif entry.heading != SKIMS:
                numbers.append(_option(entry, decl))
        _once(numbers)
        out = cls(study, decl, numbers, named=skims)
        entries = [e for e in study.varied if e.heading == SKIMS]
        if entries and decl.skims is None:
            raise SpecError(f"{entries[0].where}: project.yaml names no skims:")
        out.skims = [(e, _skims(e, skims)) for e in entries] if skims is not None else [(e, []) for e in entries]
        _one_factor(out.skims)
        return out

    # ------------------------------------------------------------------ what a run changes
    def own(self, input_: str) -> Value | None:
        """The project's own value of an input that stands for one number or one option; None for several."""
        mine = [n for n in self.numbers if n.entry.input == input_]
        return mine[0].own if len(mine) == 1 and not any(e.input == input_ for e, _ in self.skims) else None

    def seen(self, input_: str, drawn: Value) -> Value:
        """What the results show for a draw of an input: its value where it is one number, else the change itself (how
        many times as large, for a percent)."""
        own = self.own(input_)
        range_ = self.study.inputs[input_]
        if own is not None or not range_.percent:
            return range_.value(0.0 if own is None else own, drawn)
        return range_.value(1.0, drawn)

    def said(self, input_: str) -> str:
        """What an input is in the project, in words: its own value, or how many numbers it stands for."""
        own = self.own(input_)
        if own is not None:
            return f"{own:g}" if isinstance(own, float) else str(own)
        parts = []
        for entry in (e for e in self.study.varied if e.input == input_):
            if entry.heading == SKIMS:
                n = next((len(names) for e, names in self.skims if e is entry), 0)
                parts.append(f"{n} skims" if self.named is not None else "skims")
            else:
                n = sum(number.entry is entry for number in self.numbers)
                parts.append(f"{n} number{'s' if n > 1 else ''} of {entry.model or entry.what.partition('[')[0]}")
        return ", ".join(parts)

    def notes(self, draws: Sequence[Draws]) -> list[str]:
        """What the draws do that the study's author may not have meant: a number that changes its sign."""
        out = []
        for input_ in self.study.inputs:
            mine = [n for n in self.numbers if n.entry.input == input_ and _is_number(n.own) and n.own]
            turned = 0
            for draw in draws:
                turned += any(float(n.value(draw)) * float(n.own) < 0 for n in mine)
            if turned:
                out.append(f"{input_}: changes its sign in {turned} of {len(draws)} draws")
            below = sum(float(d[input_]) < -1 for d in draws) if any(e.input == input_ for e, _ in self.skims) else 0
            if below:
                out.append(f"{input_}: {below} of {len(draws)} draws go below 0, where a skim stays at 0")
        return out

    def files(self, draws: Draws | None, name: str, description: str) -> tuple[dict[str, str], str]:
        """The scenario file of the run that drew `draws`, <name>.yaml, and the coefficient CSVs beside it, by file name;
        and a digest of all they say but the description. None: nothing is drawn, so the file is the scenario's."""
        scenario = self.decl.scenario
        constants: dict = dict(scenario.constants) if scenario is not None else {}
        rows: dict[str, dict[tuple[str, str], float]] = {}  # model -> {(name, index): value}
        given = dict(scenario.options) if scenario is not None else {}
        for model in scenario.coefficients if scenario is not None else ():
            assert scenario is not None
            table = scenario.coefficient_changes(model)
            rows[model] = {(name, index): value for name, index, value in table.iter_rows()}
        for number in self.numbers if draws is not None else ():
            assert draws is not None
            value = number.value(draws)
            if number.cell is not None:
                assert number.entry.model is not None
                mine = rows.setdefault(number.entry.model, {})
                mine |= {(number.cell.name, index): float(value) for index in number.cell.rows}
            elif number.entry.heading == CONSTANTS and number.key is not None:
                constants[number.name] = {**(constants.get(number.name) or {}), number.key: value}
            elif number.entry.heading == CONSTANTS:
                constants[number.name] = value
            else:
                given[number.name] = value
        out: dict = {"constants": constants}
        texts: dict[str, str] = {}
        for model, changed in rows.items():
            texts[f"{name}.{model}.csv"] = pl.DataFrame(
                {
                    "name": [n for n, _ in changed],
                    "index": [index for _, index in changed],
                    "value": list(changed.values()),
                }
            ).write_csv()
            out.setdefault("coefficients", {})[model] = f"{name}.{model}.csv"
        out["inputs"] = dict(scenario.inputs) if scenario is not None else {}
        out["skims"] = self._skims(draws)
        out["options"] = given
        said = {k: v for k, v in out.items() if v and k != "description"}
        digest = hashlib.sha256("\0".join([*texts.values(), yaml.safe_dump(said)]).encode()).hexdigest()[:16]
        said = {"description": description, **said}
        return {f"{name}.yaml": yaml.safe_dump(said, sort_keys=False, width=120), **texts}, digest

    def _skims(self, draws: Draws | None) -> object:
        """skims: of a run: the scenario's own store when it has one, and every skim that is read times a number."""
        scenario = self.decl.scenario
        out: dict = {}
        if scenario is not None and scenario.skims is not None:
            store, omx, small = parse_catalog(scenario.skims, scenario.label) or ("", [], None)
            out = {k: v for k, v in (("store", store), ("omx", omx), ("small_zones", small)) if v}
        scaling = self.decl.scaling  # the scenario's, or the project's, which times: of a scenario replaces whole
        if not self.skims or draws is None:
            own = scenario.scaling if scenario is not None else None
            return out if own is None else {**out, "times": own.factors}
        out["times"] = _times(self.skims, draws, scaling, self.named)
        return out


def _times(
    skims: list[tuple[Varied, list[str]]], draws: Draws, scaling: Scaling | None, named: Collection[str] | None
) -> dict[str, float]:
    """times: of a run. A skim that the project or the scenario scales already is read times both numbers."""
    factors = {e.what: max(0.0, float(e.range.value(1.0, draws[e.input]))) for e, _ in skims}
    if scaling is None or named is None:
        return factors
    before = scaling.of(named)
    varied = {n: factors[e.what] for e, names in skims for n in names}
    if not before.keys() & varied.keys():
        return {**scaling.factors, **factors}
    each = {n: before.get(n, 1.0) * varied.get(n, 1.0) for n in sorted({*before, *varied})}
    together: dict[float, list[str]] = {}
    for name, factor in each.items():
        together.setdefault(factor, []).append(name)
    written = {tuple(names): e.what for e, names in skims}  # a pattern where it says the same, else the names
    return {written.get(tuple(names), "|".join(names)): factor for factor, names in together.items()}


# --------------------------------------------------------------------------- finding what an entry varies
def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _split(entry: Varied) -> tuple[str, str | None]:
    """name[key/key] as its name and what is in the brackets."""
    found = _KEYED.fullmatch(entry.what)
    if found is None:
        raise SpecError(f"{entry.where}: is a name, or name[key]")
    return found[1], found[2]


def _checked(entry: Varied, found: list[Number]) -> list[Number]:
    """The numbers of an entry, once its range can change them: a percent of 0 is 0, and one plain number cannot be the
    value of numbers that differ."""
    if entry.range.percent:
        moving = [n for n in found if n.own != 0]
        if not moving:
            what = "is 0" if len(found) == 1 else f"has {len(found)} numbers, all 0"
            raise SpecError(f"{entry.where}: {what}, and a percent of 0 is 0: give the values themselves")
        return moving
    values = {n.own for n in found}
    if len(values) > 1:
        some = ", ".join(f"{n.shown} {n.own:g}" for n in found[:3])
        raise SpecError(
            f"{entry.where}: stands for {len(found)} numbers that differ ({some} ...): vary them by a percent, or name one"
        )
    return found


def _constants(entry: Varied, decl: ProjectDecl) -> list[Number]:
    name, key = _split(entry)
    have: Constants = decl.constants
    if name not in have:
        raise SpecError(f"{entry.where}: the project has no constant {name}{have.near(name)}")
    value = have.values[name]
    if isinstance(value, dict):
        if key is not None and key not in value:
            others = f"; it has {', '.join(value)}"
            raise SpecError(f"{entry.where}: {name} has no key {key}{closest(key, value, others)}")
        found = [Number(entry, name, v, k) for k, v in value.items() if key in (None, k)]
    elif key is not None:
        raise SpecError(f"{entry.where}: {name} is one number, without keys")
    else:
        found = [Number(entry, name, value)]
    scenario = decl.scenario
    if scenario is not None and not (entry.range.percent or entry.range.around) and name in scenario.constants:
        given = scenario.constants[name]
        if not isinstance(given, dict) or {n.key for n in found} & {str(k) for k in given}:
            raise _set_by(entry, decl, ("constants", name))
    return _checked(entry, found)


def _set_by(entry: Varied, decl: ProjectDecl, key: tuple[str, str]) -> SpecError:
    scenario = decl.scenario
    assert scenario is not None
    line = key_lines(scenario.file.read_text()).get(key, 1)
    how = "" if key[0] == "options" else ": vary it by a percent, which is taken from the scenario's own value"
    return SpecError(
        f"{entry.where}: the scenario {scenario.name} sets {key[1]} itself ({scenario.label}:{line}), and a plain "
        f"value would undo what the scenario changes{how}"
    )


def _coefficients(entry: Varied, cells: list[Cell]) -> list[Number]:
    name, keys = _split(entry)
    mine = [c for c in cells if _fits(name, c.name)]
    if not mine:
        have = sorted({c.name for c in cells})
        raise SpecError(f"{entry.where}: {entry.model} has no coefficient {name}{closest(name, have)}")
    found = [c for c in mine if keys is None or _keys_fit(keys, c)]
    if not found:
        some = ", ".join(c.shown for c in mine[:4])
        raise SpecError(f"{entry.where}: no row fits [{keys}]; {name} has {some}{' ...' if len(mine) > 4 else ''}")
    on = [Number(entry, c.name, c.value, cell=c) for c in found if abs(c.value) < OFF]
    if not on:
        raise SpecError(f"{entry.where}: is at {found[0].value:g}, which switches an alternative off")
    return _checked(entry, on)


def _fits(pattern: str, value: str) -> bool:
    """Whether a part of a pattern takes a value: * any text, a|b either; a key that lists several, by any of them."""
    values = {value, *(v.strip() for v in value.split("|"))}
    return any(fnmatch.fnmatchcase(v, p.strip()) for p in pattern.split("|") for v in values)


def _keys_fit(pattern: str, cell: Cell) -> bool:
    """Whether [key/key], the last one the alternative of a coefficient that differs by alternative, takes a cell."""
    keys = [k for k in (*cell.index.split("/"), cell.alt) if k]
    parts = [p.strip() for p in pattern.split("/")]
    return len(parts) == len(keys) and all(_fits(p, k) for p, k in zip(parts, keys))


def _option(entry: Varied, decl: ProjectDecl) -> Number:
    options.check([entry.what], decl, f"{entry.where}: option")
    if decl.scenario is not None and entry.what in decl.scenario.options:
        raise _set_by(entry, decl, ("options", entry.what))
    return Number(entry, entry.what, decl.options.get(entry.what, "not set"))


def _skims(entry: Varied, names: Collection[str]) -> list[str]:
    """The skims an entry fits, each part of a|b at least one."""
    one = Scaling({entry.what: 1.0}, entry.at)
    return sorted(one.of(names))


def _one_factor(skims: list[tuple[Varied, list[str]]]) -> None:
    taken: dict[str, Varied] = {}
    for entry, names in skims:
        both = next((n for n in names if n in taken), None)
        if both is not None:
            raise SpecError(f"{entry.where}: fits {both}, and so does {taken[both].what!r}: a skim varies by one entry")
        taken |= dict.fromkeys(names, entry)


def _once(numbers: list[Number]) -> None:
    """Each number varies by one entry."""
    taken: dict[tuple, Number] = {}
    for n in numbers:
        c = n.cell
        what = (n.entry.heading, n.name, n.key) if c is None else (c.file, c.name.rpartition(".")[2], c.index, c.alt)
        first = taken.setdefault(what, n)
        if first.entry is not n.entry or first is not n:
            raise SpecError(
                f"{n.entry.where}: {n.shown} varies already, by {first.entry.what} "
                f"({first.entry.at}): a number varies by one entry"
            )
