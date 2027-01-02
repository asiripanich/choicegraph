"""What the entries of a study's `vary:` stand for in the project, or in one of its scenarios, and the scenario file of
each run.

A run of a study is a run of a scenario file: the project's scenario, when the runs are of one, with the numbers the run
drew written over it. So everything that reads a scenario reads a drawn run, and the file says what was different, in one
file also for a scenario that starts from another:

    # base_007.yaml
    description: draw 7 of the study fares_and_fuel
    constants: {costPerMile: 22.153}
    coefficients: {tour_mode_choice: base_007.tour_mode_choice.csv}
    skims:
      times: {'*_FAR': 0.914}

`Changes.of` finds what each entry varies in a project (`ProjectDecl`, with a scenario applied or not) and stops at what
can't vary: a name the project does not have, a percent of 0, two entries for one number, a plain number where the
scenario sets another. A number that a scenario sets to 0 or switches off stays as the scenario has it. `Changes.files`
is what the file of one run says.

The numbers of `estimations:` are entries of no line of their own: each is a cell that the estimation's covariance.csv
names, and a run gives them all at once (`Changes._estimated`).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl
import yaml

from ..._closest_name import closest
from ...engine import KEY_SEP, index_patterns
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..packages import step_changes
from ..packages.step_dependencies import ALL
from ..tables.constants import Constants
from ..world.skim_catalog import Scaling, by_name, parse_catalog
from . import coefficient_rows, groups, options, scenario_specs
from .coefficient_rows import OFF, Cell, Given, Named
from .covariance import Covariance
from .project_settings import ProjectDecl
from .studies import COEFFICIENTS, CONSTANTS, ESTIMATED, ESTIMATIONS, SKIMS, Study, Varied
from .uncertain_numbers import Range, Value

if TYPE_CHECKING:
    from ..check.graph import SystemGraph
    from ..packages.declarations import PackageDecl

Draws = Mapping[
    str, Value
]  # input -> what a run drew (core.settings.uncertain_numbers.Range.drawn); ESTIMATED -> its number
_BY_ERROR = Range("bell", (0.0, 1.0), around=True)  # of an estimated number: how far it goes is the covariance's to say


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
    places: dict[tuple[str, str], tuple[str, Path]] = field(default_factory=dict)  # model, coefficient -> package, file
    rows: list[tuple[str, Given]] = field(default_factory=list)  # the scenario's, in the order they apply, by package
    # of each estimation, its numbers that are among `numbers`: (the row of its covariance.csv, the number)
    fitted: list[tuple[Covariance, list[tuple[int, Number]]]] = field(default_factory=list)

    @classmethod
    def of(cls, study: Study, decl: ProjectDecl, skims: Collection[str] | None) -> Changes:
        """skims: the names of the skims in the store that the runs read, None while it is not made (skims: is then
        not checked)."""
        numbers: list[Number] = []
        packages = _packages(study, decl)
        cells = _cells(study, decl, packages)
        base = decl.without_scenario()
        before = (
            _cells(study, base, _packages(study, base)) if decl.scenario and decl.scenario.changes_models else cells
        )
        rows = decl.scenario_rows(packages)
        for entry in study.varied:
            if entry.heading == CONSTANTS:
                numbers += _constants(entry, decl)
            elif entry.heading == COEFFICIENTS:
                assert entry.model is not None
                numbers += _coefficients(entry, cells[entry.model], set(before[entry.model]), decl, rows)
            elif entry.heading != SKIMS:
                numbers.append(_option(entry, decl))
        fitted = [(of, _fitted(of, at, cells, before, decl)) for of, at in study.estimations]
        numbers += [n for _, mine in fitted for _, n in mine]
        _once(numbers)
        places = {(model, c.name): (c.package, c.file) for model, mine in cells.items() for c in mine}
        out = cls(study, decl, numbers, named=skims, places=places, rows=rows, fitted=fitted)
        entries = [e for e in study.varied if e.heading == SKIMS]
        if entries and not decl.skims:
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
        many times as large, for a percent); of the estimated coefficients, which draw it is."""
        if input_ == ESTIMATED:
            return drawn
        own = self.own(input_)
        range_ = self.study.inputs[input_]
        if own is not None or not range_.percent:
            return range_.value(0.0 if own is None else own, drawn)
        times = range_.value(1.0, drawn)
        skims_only = all(e.heading == SKIMS for e in self.study.varied if e.input == input_)
        return max(0.0, float(times)) if skims_only else times

    def said(self, input_: str) -> str:
        """What an input is in the project, in words: its own value, or how many numbers it stands for."""
        if input_ == ESTIMATED:
            n = sum(len(mine) for _, mine in self.fitted)
            return f"{n:,} number{'s' if n != 1 else ''} of {', '.join(of.name for of, _ in self.fitted)}"
        own = self.own(input_)
        if own is not None:
            return f"{own:g}" if isinstance(own, float) else str(own)
        parts = []
        for entry in (e for e in self.study.varied if e.input == input_):
            if entry.heading == SKIMS:
                n = next((len(names) for e, names in self.skims if e is entry), 0)
                parts.append(f"{n} skim{'s' if n != 1 else ''}" if self.named is not None else "skims")
            else:
                n = sum(number.entry is entry for number in self.numbers)
                parts.append(f"{n} number{'s' if n > 1 else ''} of {entry.model or entry.what.partition('[')[0]}")
        return ", ".join(parts)

    def notes(self, draws: Sequence[Draws]) -> list[str]:
        """What the study's author may not have meant. For the project: the draws that change a number's sign. For a
        scenario: the entries that vary nothing in it."""
        out = []
        scenario = self.decl.scenario
        if scenario is not None:
            moved = {n.entry for n in self.numbers} | {e for e, _ in self.skims}
            return [
                f"{e.what}: {scenario.name} has it at 0 or switched off, so it does not vary there"
                for e in self.study.varied
                if e not in moved
            ]
        for input_ in self.study.inputs:
            mine = [n for n in self.numbers if n.entry.input == input_ and _is_number(n.own) and n.own]
            turned = 0
            for draw in draws:
                turned += any(_sign(n.value(draw)) * _sign(n.own) < 0 for n in mine)
            if turned:
                out.append(f"{input_}: changes its sign in {turned} of {len(draws)} draws")
            below = sum(float(d[input_]) < -1 for d in draws) if any(e.input == input_ for e, _ in self.skims) else 0
            if below:
                out.append(f"{input_}: {below} of {len(draws)} draws go below 0, where a skim stays at 0")
        return out

    def against(self, graph: SystemGraph) -> list[str]:
        """Stop at a skim that a step of the run writes; a note for each entry that no step of the run reads. graph: the
        project's, without a problem."""
        run = graph.touched[: len(graph.plan.steps)]  # its first steps are those of the run
        steps = {graph.nodes[t.step].label for t in run}
        writes = {name: graph.nodes[t.step].label for t in run for where, name in t.writes if where == "skims"}
        reads = {name for t in run for where, name in t.reads if where == "skims"}
        out = []
        for entry in self.study.varied:
            if entry.heading == SKIMS:
                own = Scaling({entry.what: 1.0}, entry.at)
                written = next((n for n in sorted(writes) if own.written([n], writes[n])), None)
                if written is not None:
                    raise SpecError(
                        f"{entry.where}: fits {written}, which the step {writes[written]} writes: only a skim that no "
                        "step writes can vary"
                    )
                names = next(names for e, names in self.skims if e is entry)
                if names and ALL not in reads and not reads & set(names):
                    out.append(f"{entry.what}: no step of the run reads it, so no result moves with it")
            elif entry.heading == CONSTANTS and _split(entry)[0] not in graph.constants_read:
                out.append(f"{entry.what}: no step of the run reads it, so no result moves with it")
            elif entry.heading == COEFFICIENTS and entry.model not in steps:
                out.append(f"{entry.what}: {entry.model} is no step of the run, so only a logsum of it moves a result")
        return out

    def files(self, draws: Draws | None, name: str, description: str) -> tuple[dict[str, str], str]:
        """The scenario file of the run that drew `draws`, <name>.yaml, and the coefficient CSVs and specs beside it, by file name;
        and a digest of all they say but the description. None: nothing is drawn, so the file is the scenario's."""
        scenario = self.decl.scenario
        constants: dict = {n: _by_code(v) for n, v in scenario.constants.items()} if scenario is not None else {}
        rows = self._scenario_rows(drawn=draws is not None)
        given = dict(scenario.options) if scenario is not None else {}
        estimated = {} if draws is None else self._estimated(draws)
        for number in self.numbers if draws is not None else ():
            assert draws is not None
            value = estimated[id(number)] if number.entry.heading == ESTIMATIONS else number.value(draws)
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
        for model, changed in ((m, c) for m, c in rows.items() if c):
            texts[f"{name}.{model}.csv"] = pl.DataFrame(
                {
                    "name": [n for n, _ in changed],
                    "index": [index for _, index in changed],
                    "value": list(changed.values()),
                }
            ).write_csv()
            out.setdefault("coefficients", {})[model] = f"{name}.{model}.csv"
        if scenario is not None and (specs := scenario_specs.files_of(scenario)):
            out[scenario_specs.KEY] = name
            texts |= {f"{name}/{rel}": path.read_text(encoding="utf-8") for rel, path in specs.items()}
        out["inputs"] = dict(scenario.inputs) if scenario is not None else {}
        out["skims"] = self._skims(draws)
        out["options"] = given
        out[groups.KEY] = {} if scenario is None else groups.written(scenario.groups, self.named)
        out[step_changes.KEY] = {} if scenario is None else scenario.steps
        said = {k: v for k, v in out.items() if v and k != "description"}
        digest = hashlib.sha256("\0".join([*texts.values(), yaml.safe_dump(said)]).encode()).hexdigest()[:16]
        said = {"description": description, **said}
        return {f"{name}.yaml": yaml.safe_dump(said, sort_keys=False, width=120), **texts}, digest

    def _estimated(self, draws: Draws) -> dict[int, float]:
        """The value of every number of the study's estimations in a run, by the id of the number."""
        out: dict[int, float] = {}
        for of, mine in self.fitted:
            changes = of.changes(self.decl.seed, int(draws[ESTIMATED]))
            scale: dict[str, float] = {}  # the first cell of a row -> its lowest value, which bounds the nests in it
            for i, number in sorted(mine, key=lambda at: of.depth[at[0]]):  # a nest after the one around it
                row = of.rows[i]
                value = row.moved(float(number.own), float(changes[i]), scale.get(row.within, math.inf))
                scale[row.cells[0]] = min(value, scale.get(row.cells[0], math.inf))
                out[id(number)] = value
        return out

    def _scenario_rows(self, drawn: bool) -> dict[str, dict[tuple[str, str], float]]:
        """The rows that the scenario changes, model -> {(name, index): value}: each once, by the nearest file and the last
        model's name for it. drawn: without those that a run draws by another model's name for the same number."""
        by: dict[tuple, tuple] = {}  # a row of a file -> the model and the name that the study varies it by
        for number in self.numbers if drawn else ():
            if number.cell is not None:
                c, bare = number.cell, number.cell.name.rpartition(".")[2]
                by |= {(c.package, c.file, bare, index): (number.entry.model, c.name) for index in c.rows}
        last: dict[tuple, tuple[str, str, str, float]] = {}
        for package, given in self.rows:
            for keys in index_patterns(given.index):  # low|high/bus is two numbers, and a run may draw one of them
                one = KEY_SEP.join(keys)
                last[package, given.file, given.row[0], one] = (given.named.model, given.name, one, given.value)
        out: dict[str, dict[tuple[str, str], float]] = {}
        for place, (model, name, index, value) in last.items():
            if by.get(place, (model, name)) == (model, name):
                out.setdefault(model, {})[name, index] = value
        return out

    def _skims(self, draws: Draws | None) -> object:
        """skims: of a run: the scenario's own stores when it has any, and every skim that is read times a number."""
        scenario = self.decl.scenario
        stores: list[dict] = []
        if scenario is not None and scenario.skims is not None:
            for store, omx, small in parse_catalog(scenario.skims, scenario.label):
                stores.append({k: v for k, v in (("store", store), ("omx", omx), ("small_zones", small)) if v})
        own = scenario.scaling if scenario is not None else None
        if not self.skims or draws is None:
            said = {} if own is None else own.in_one(self.named)
        else:
            said = _times(self.skims, draws, own, self.decl.scaling, self.named)
        times = {"times": said} if said else {}
        if len(stores) > 1:
            return [*stores, times] if times else stores
        return {**(stores[0] if stores else {}), **times}


def _times(
    skims: list[tuple[Varied, list[str]]],
    draws: Draws,
    own: Scaling | None,
    scaling: Scaling | None,
    named: Collection[str] | None,
) -> dict[str, float]:
    """times: of a run, which goes over the project's. own: the scenario's; scaling: the same over the project's. A skim
    that one of them scales already is read times both numbers."""
    factors = {e.what: max(0.0, float(e.range.value(1.0, draws[e.input]))) for e, _ in skims}
    before = {} if scaling is None or named is None else scaling.given(named)
    varied = {n: factors[e.what] for e, names in skims for n in names}
    if not before.keys() & varied.keys():
        return {**({} if own is None else own.in_one(named)), **factors}
    assert named is not None  # else before is empty
    each = {} if own is None else own.given(named)
    each |= {n: before.get(n, 1.0) * factor for n, factor in varied.items()}
    written = {"|".join(names): e.what for e, names in skims}  # a pattern where it says the same, else the names
    return {written.get(names, names): factor for names, factor in by_name(each).items()}


# --------------------------------------------------------------------------- finding what an entry varies
def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _sign(value: Value) -> int:
    """-1, 0 or 1; 0 for what is no number, as an option may be."""
    x = float(value) if _is_number(value) else 0.0
    return (x > 0) - (x < 0)


def _by_code(constant: object) -> object:
    """A constant as a scenario gives it, a table keyed by text: 1 and '1' are one code."""
    return {str(k): v for k, v in constant.items()} if isinstance(constant, dict) else constant


def _split(entry: Varied) -> tuple[str, str | None]:
    """name[key/key] as its name and what is in the brackets."""
    return coefficient_rows.split(entry.what, entry.where)


def _checked(entry: Varied, found: list[Number], decl: ProjectDecl) -> list[Number]:
    """The numbers of an entry that its range changes: a percent of 0 is 0, which is an error in the project and is as
    meant in a scenario; and one plain number cannot be the value of numbers that differ."""
    if entry.range.percent:
        moving = [n for n in found if n.own != 0]
        if not moving and decl.scenario is None:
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
    if isinstance(value, list):
        raise SpecError(
            f"{entry.where}: {name} is a list, and a study varies numbers; compare scenarios that change it"
        )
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
    if scenario is not None and name in scenario.constants:
        given = scenario.constants[name]
        by_it = [n for n in found if not isinstance(given, dict) or n.key in {str(k) for k in given}]
        if by_it and not (entry.range.percent or entry.range.around):
            raise _set_by(entry, decl, ("constants", name, *([by_it[0].key] if by_it[0].key else [])), name)
        found = [n for n in found if n.own != 0 or n not in by_it]  # what a scenario sets to 0 stays 0
    return _checked(entry, found, decl)


def _set_by(entry: Varied, decl: ProjectDecl, key: tuple[str, ...], what: str, named: Named | None = None) -> SpecError:
    """The error for a plain value where the scenario, or one that it starts from, sets the number itself, under `key` of
    its file; named: what gives it, of a coefficient."""
    assert decl.scenario is not None
    name, at = decl.scenario.name, decl.scenario.label
    for layer in decl.scenario.layers:  # the last one that has it
        line = key_lines(layer.file.read_text(encoding="utf-8")).get(key)
        if layer.label == named.by if named is not None else line is not None:
            name, at = layer.name, named.at if named is not None else f"{layer.label}:{line}"
    how = "" if key[0] == "options" else ": vary it by a percent, which is taken from the scenario's own value"
    return SpecError(
        f"{entry.where}: the scenario {name} sets {what} itself ({at}), and a plain value would undo what the scenario "
        f"changes{how}"
    )


def _packages(study: Study, decl: ProjectDecl) -> list[PackageDecl]:
    """The project's packages, where the study or the scenario changes a coefficient."""
    varies = study.estimations or any(e.heading == COEFFICIENTS for e in study.varied)
    if varies or (decl.scenario is not None and decl.scenario.changes_models):
        return [decl.load_package(name) for name in decl.packages]
    return []


def _cells(study: Study, decl: ProjectDecl, packages: list[PackageDecl]) -> dict[str, list[Cell]]:
    """The coefficients of each model that the study varies, and of each that the scenario changes."""
    at: dict[str | None, str] = {e.model: e.where for e in study.varied if e.heading == COEFFICIENTS}
    for of, line in study.estimations:
        for cell in (c for row in of.rows for c in row.cells):
            at.setdefault(cell.partition(": ")[0], f"{line}: vary: {ESTIMATIONS}: {of.label}")
    if not at:
        return {}
    whose = {step.label: pkg for pkg in packages for step in pkg.models}
    out = {}
    changed = [named.model for named in decl.scenario.rows] if decl.scenario is not None else []
    for model in dict.fromkeys([*at, *changed]):
        if model in whose:
            out[model] = coefficient_rows.cells(whose[model], model)
        elif model in at:
            raise SpecError(f"{at[model]}: the project has no model {model}{closest(str(model), whose)}")
    return out


def _coefficients(
    entry: Varied, cells: list[Cell], before: set[Cell], decl: ProjectDecl, rows: list[tuple[str, Given]]
) -> list[Number]:
    """before: the cells without the scenario. rows: those that it changes."""
    found = coefficient_rows.fitting(cells, entry.what, str(entry.model), entry.where)
    if not (entry.range.percent or entry.range.around):
        given = next((c for c in found if c not in before), None)
        if given is not None:
            giver = _giver(given, rows)
            if giver is None:
                assert decl.scenario is not None
                raise SpecError(
                    f"{entry.where}: the scenario {decl.scenario.name} has specs of its own, with another number for "
                    f"{given.shown}, and a plain value would undo it: vary it by a percent"
                )
            raise _set_by(entry, decl, (COEFFICIENTS,), given.shown, giver)
    on = [
        Number(entry, c.name, c.value, cell=c)
        for c in found
        if abs(c.value) < OFF and (c.value != 0 or c in before)  # what a scenario sets to 0 stays 0
    ]
    if not on and decl.scenario is None:
        raise SpecError(f"{entry.where}: is at {found[0].value:g}, which switches an alternative off")
    return _checked(entry, on, decl)


def _giver(cell: Cell, rows: list[tuple[str, Given]]) -> Named | None:
    """What gives a number that the scenario changes: the last of the rows that is one of its. None: the CSV of its specs."""
    place = (cell.package, cell.file, cell.name.rpartition(".")[2])
    keys = {k for r in cell.rows for k in index_patterns(r)}
    mine = (g.named for pkg, g in reversed(rows) if (pkg, g.file, g.row[0]) == place and keys & g.row[1])
    return next(mine, None)


def _fitted(
    of: Covariance, at: str, cells: dict[str, list[Cell]], before: dict[str, list[Cell]], decl: ProjectDecl
) -> list[tuple[int, Number]]:
    """The numbers of an estimation, each with the row of covariance.csv it goes by. before: the cells without the
    scenario."""
    entries: dict[str, Varied] = {}
    there = {model: {c.shown: c for c in mine} for model, mine in cells.items()}
    was = {model: set(mine) for model, mine in before.items()}
    out = []
    for i, row in enumerate(of.rows):
        for said in row.cells:
            model, _, what = said.partition(": ")
            entry = entries.setdefault(model, Varied(ESTIMATIONS, model, of.name, _BY_ERROR, ESTIMATED, at))
            name, keys = coefficient_rows.split(what, of.label)
            for one in index_patterns(keys) if keys else [()]:  # work|school is two cells
                shown = f"{name}[{KEY_SEP.join(one)}]" if one else name
                cell = there[model].get(shown)
                if cell is None:
                    raise SpecError(
                        f"{at}: vary: {ESTIMATIONS}: {of.label} has {shown} of {model}, which the project has no longer: "
                        f"estimate {of.name} again, then --accept"
                    )
                off = abs(cell.value) >= OFF or (cell.value == 0 and cell not in was[model])  # by a scenario
                if not off:
                    out.append((i, Number(entry, cell.name, cell.value, cell=cell)))
    return out


def _option(entry: Varied, decl: ProjectDecl) -> Number:
    if entry.what in options.RUN_OPTIONS:
        raise SpecError(f"{entry.where}: says how a run is made, which is the same for every run of a study")
    options.check([entry.what], decl, f"{entry.where}: option")
    if decl.scenario is not None and entry.what in decl.scenario.options:
        raise _set_by(entry, decl, ("options", entry.what), entry.what)
    return Number(entry, entry.what, decl.options.get(entry.what, "not set"))


def _skims(entry: Varied, names: Collection[str]) -> list[str]:
    """The skims an entry fits, each part of a|b at least one."""
    one = Scaling({entry.what: 1.0}, entry.at)
    one.of(names)  # which says so of a part that fits none
    return sorted(one.given(names))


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
        what = (
            (n.entry.heading, n.name, n.key)
            if c is None
            else (c.package, c.file, c.name.rpartition(".")[2], c.index, c.alt)
        )
        first = taken.setdefault(what, n)
        if first.entry is not n.entry or first is not n:
            raise SpecError(
                f"{n.entry.where}: {n.shown} varies already, by {first.entry.what} "
                f"({first.entry.at}): a number varies by one entry"
            )
