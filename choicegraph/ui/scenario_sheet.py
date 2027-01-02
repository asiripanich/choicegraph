"""The Scenarios sheet: a row for each thing that some scenario changes, a column for each scenario, and in a cell what the
scenario says of it. No cell means as the scenario has it that it starts from (`below`), or as the project has it. A scenario
stands before those that start from it (`depth`), so what they take from it is one band of cells. The studies stand after the
scenarios, and their cells are ranges (study_cells.py).

    sheet(ws)          the columns, the rows with their cells, and what no row has yet (`offers`)
    problems(ws)       the scenarios that a run would not start with, and why
    numbers(ws, model) the coefficients of a model that a new row can be of
    notes(ws)          what to know of the rows of a group: the steps that go on with everybody's number
    folder(ws, ...)    what a scenario made from a folder of the input files says (scenario_files.py)

Which of its saved runs an edit has put out of date is asked for one scenario at a time (scenario_runs.py).

A row's id is its part of the files and its name there:

    inputs/land_use (the file of a table)            skim files/skims
    skims/*_FAR (read times a number)                constants/costPerMile, constants/fares[bus]
    options/parking_cost                             coefficients/tour_mode/coef_cost
    steps/school_location (the method that finds its shadow prices; the method's settings are shown, and set in the file)

A skim or a constant that changes for one group of people alone has a row of its own under that for everybody, whose id ends in the
segment's name: skims/*_FAR@over_65, constants/costPerMile@over_65 (`groups:` of a scenario, core/settings/groups.py).

A coefficient with several numbers is one row, coefficients/tour_mode/coef_ivt, whatever the files name of it: `numbers` of the row holds
each of them, and what every scenario says of it (scenario_numbers.py, which has the edit set_numbers).

The edits (project_view.OPS) are set_cell, and new_scenario, describe_scenario, rename_scenario and delete_scenario, which take a
study's column too, start_scenario for what a scenario starts from, name_parts for the parts of one, and set_study for what a study says
besides its ranges. Each changes the lines that it is about, in `scenarios/NAME.yaml` or in the CSV beside it that has the coefficient, and
settings.write refuses what a run of the scenario would not read. A scenario of a project that this one extends is copied
into this project at its first edit.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import Change, EditError
from ..core.find import MARK as FOUND
from ..core.packages.declarations import HOUSEHOLDS, PERSONS
from ..core.packages.step_changes import PRICES, combine, label_of
from ..core.saved import runs
from ..core.settings import coefficient_rows, extends, groups, scenario_parts as apart, scenarios, segments
from ..core.settings.coefficient_rows import FILE
from ..core.settings.scenario_specs import KEY as SPECS
from ..core.world.skim_catalog import inputs_folder, stands_for
from ..errors import ChoicegraphError, SpecError
from ..yaml_lines import key_lines
from . import scenario_files, scenario_numbers, scenario_runs, settings, study_cells
from .settings import GONE, change_of, held, note_at, text_of, typed, value_at, with_key, without_key
from .step_settings import price_ways

if TYPE_CHECKING:
    from ..core.settings.project_settings import ProjectDecl
    from ..spec_expressions import ParamRead
    from .project_view import Workspace, _Loaded

FOLDER = scenarios.FOLDER
# in the order of the sheet: what makes a year first, and last the coefficients, which hold in most of them
PARTS = INPUTS, SKIM_FILES, SKIMS, CONSTANTS, OPTIONS, STEPS, COEFFICIENTS = (
    "inputs", "skim files", "skims", "constants", "options", "steps", "coefficients",
)  # fmt: skip
TIMES, EXTENDS, DESCRIPTION = "times", scenarios.EXTENDS, "description"
PROJECT_COLUMN = "project"  # the column of the project itself, as an edit names it
_KEYED = re.compile(r"(.+?)\[(.*)\]")
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class Cell:
    """What a scenario says of a row."""

    text: str
    path: tuple  # where it stands in `file`: the key, or the name and the index of a row of a CSV
    file: str
    note: str = ""  # the comment beside it


# ---------------------------------------------------------------------- one scenario
@dataclass(frozen=True)
class Column:
    """A scenario's file, and the CSVs of coefficients that it names."""

    name: str
    path: Path  # the file: the project's own, or that of one it extends
    text: str

    @property
    def rel(self) -> str:
        return f"{FOLDER}/{self.name}.yaml"

    @cached_property
    def raw(self) -> dict:
        try:
            return held(self.text)
        except EditError:  # being edited by hand
            return {}

    @property
    def extends(self) -> str:
        """The scenario that it starts from; "" for the project."""
        return str(self.raw.get(EXTENDS) or "")

    def csvs(self) -> dict[str, str]:
        """A model -> the CSV of its changed rows."""
        models = self.raw.get(COEFFICIENTS)
        out = {}
        for model, given in (models if isinstance(models, dict) else {}).items():
            file = given.get(FILE) if isinstance(given, dict) else given
            if isinstance(file, str):
                out[str(model)] = file
        return out

    @property
    def specs(self) -> str:
        """The folder of its own specs, beside it; "" without one."""
        return str(self.raw.get(SPECS) or "").strip("/ ")

    def specs_files(self) -> dict[str, Path]:
        """The files there, by their paths in that folder."""
        home = self.path.parent / self.specs
        found = sorted(home.rglob("*")) if self.specs else []
        return {p.relative_to(home).as_posix(): p for p in found if p.is_file() and p.suffix in (".yaml", ".csv")}

    def beside(self) -> list[str]:
        """The CSVs that it names and its own specs, by their paths from its folder."""
        return [*dict.fromkeys(self.csvs().values()), *(f"{self.specs}/{rel}" for rel in self.specs_files())]

    def cells(self) -> dict[str, Cell]:
        """What it says, by row."""
        return dict(self._cells())

    def _cells(self) -> Iterator[tuple[str, Cell]]:
        def at(*path: Any) -> Cell:
            value = value_at(self.raw, path)
            return Cell(text_of(value), path, self.rel, note_at(self.text, tuple(map(_as_text, path))))

        for name, value in _mapping(self.raw, CONSTANTS).items():
            keys = [(name, k) for k in value] if isinstance(value, dict) else [(name,)]
            for key in keys:
                yield f"{CONSTANTS}/{_keyed(*key)}", at(CONSTANTS, *key)
        csvs = self.csvs()
        for model, given in _mapping(self.raw, COEFFICIENTS).items():
            if str(model) in csvs:
                yield from self._of_csv(str(model), csvs[str(model)])
            for name in given if isinstance(given, dict) else ():
                if name != FILE:
                    yield f"{COEFFICIENTS}/{model}/{name}", at(COEFFICIENTS, model, name)
        skims = self.raw.get(SKIMS)
        where = _times_at(skims)
        for pattern in _mapping_of(value_at(self.raw, where)):
            yield f"{SKIMS}/{pattern}", at(*where, pattern)
        if files := _stores(skims):
            yield f"{SKIM_FILES}/skims", Cell(files, (SKIMS,), self.rel)
        for table, entry in _mapping(self.raw, INPUTS).items():
            path = (INPUTS, table, FILE) if isinstance(entry, dict) else (INPUTS, table)
            cell = at(*path)
            more = [k for k in entry if k != FILE] if isinstance(entry, dict) else []
            yield (
                f"{INPUTS}/{table}",
                Cell(cell.text, path, self.rel, cell.note or f"and {', '.join(more)}" * bool(more)),
            )
        for name in _mapping(self.raw, OPTIONS):
            yield f"{OPTIONS}/{name}", at(OPTIONS, name)
        for step, change in _mapping(self.raw, STEPS).items():
            if PRICES in _mapping_of(change):
                where = (STEPS, step, PRICES)
                yield (
                    f"{STEPS}/{label_of(str(step))}",
                    Cell(", ".join(filter(None, prices_said(change[PRICES]))), where, self.rel),
                )
        for group, body in _mapping(self.raw, groups.KEY).items():
            for part, where in ((CONSTANTS, (CONSTANTS,)), (SKIMS, (SKIMS, TIMES))):
                for name in _mapping_of(value_at(_mapping_of(body), where)):
                    yield f"{part}/{_for(name, group)}", at(groups.KEY, group, *where, name)

    def _of_csv(self, model: str, file: str) -> Iterator[tuple[str, Cell]]:
        path = self.path.parent / file
        try:
            rows = coefficient_rows.read(path, self.rel).iter_rows()
        except ChoicegraphError:
            return
        for name, index, value in rows:
            cell = Cell(text_of(value), (name, index), f"{FOLDER}/{file}")
            yield f"{COEFFICIENTS}/{model}/{_keyed(name, *([index] if index else []))}", cell


def _as_text(key: Any) -> Any:
    return key if isinstance(key, int) else str(key)


def _mapping(raw: dict, key: str) -> dict:
    return _mapping_of(raw.get(key))


def _mapping_of(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _path(part: str, model: str, name: str) -> tuple:
    """Where a new cell of a row goes in a scenario's file."""
    name, group = _whose(part, name)
    if group:
        return (groups.KEY, group, *((SKIMS, TIMES) if part == SKIMS else (part,)), name)
    if part == CONSTANTS:
        bare, key = _split(name)
        return (CONSTANTS, bare) if key is None else (CONSTANTS, bare, key)
    if part == COEFFICIENTS:
        return (COEFFICIENTS, model, name)
    if part == STEPS:
        return (STEPS, name, PRICES)
    return (SKIMS, TIMES, name) if part == SKIMS else (SKIMS,) if part == SKIM_FILES else (part, name)


NO_PRICES = "no shadow prices"  # what a cell holds, and says, of a model that is run without them


def prices_said(prices: object) -> tuple[str, str]:
    """How shadow prices are found, the method and its settings: "expected" and "max_iterations 100"."""
    its = _mapping_of(prices)
    more = ", ".join(f"{k} {text_of(v)}" for k, v in its.items() if k != "method" and v is not None)
    return str(its.get("method") or NO_PRICES * (not its)), more


def _for(name: object, group: object) -> str:
    """The name of a row that is for one group of people."""
    return f"{name}@{group}"


def _whose(part: str, name: str) -> tuple[str, str]:
    """What the name of a row says: the thing, and the group that it is for, "" for everybody."""
    thing, at, group = name.rpartition("@") if part in (SKIMS, CONSTANTS) else ("", "", "")
    return (thing, group) if at else (name, "")


def _keyed(name: object, key: object = None) -> str:
    return str(name) if key is None else f"{name}[{key}]"


def _split(name: str) -> tuple[str, str | None]:
    found = _KEYED.fullmatch(name)
    return (found[1], found[2]) if found else (name, None)


def _times_at(skims: object) -> tuple:
    """Where `times:` of a scenario's skims: stands, or would."""
    if not isinstance(skims, list):
        return (SKIMS, TIMES)
    return (SKIMS, next((i for i, x in enumerate(skims) if isinstance(x, dict) and TIMES in x), len(skims)), TIMES)


def _without_times(skims: object) -> list:
    """The stores that a scenario's skims: names."""
    entries = skims if isinstance(skims, list) else [skims]
    rest = [{k: v for k, v in x.items() if k != TIMES} if isinstance(x, dict) else x for x in entries]
    return [x for x in rest if x]


def _stores(skims: object) -> str:
    return ", ".join(text_of(x) for x in _without_times(skims))


def column_of(ws: "Workspace", name: str) -> Column:
    """A scenario by its name, the project's own or that of a project it extends."""
    path = extends.find(ws._loaded().decl.chain, f"{FOLDER}/{name}.yaml") if _NAME.fullmatch(name) else None
    if path is None:
        raise SpecError(f"the project has no {FOLDER}/{name}.yaml")
    return Column(name, path, plain(read(path)))


def _columns(ws: "Workspace") -> list[Column]:
    return [column_of(ws, name) for name in scenarios.names(ws._loaded().decl.chain)]


def in_tree(below: Mapping[str, str]) -> dict[str, int]:
    """Scenarios, each before those that start from it, and how deep each stands: 1 for one that starts from the project, or
    from what is no scenario, or that a circle leaves without a beginning. below: a scenario -> the one that it starts from."""
    out: dict[str, int] = {}

    def add(name: str, depth: int) -> None:
        if name not in out:
            out[name] = depth
            for child, its in below.items():
                if its == name:
                    add(child, depth + 1)

    for name in [*(n for n, its in below.items() if its not in below), *below]:
        add(name, 1)
    return out


def _as_a_tree(columns: list[Column]) -> list[tuple[Column, int]]:
    """The scenarios as `in_tree` has them, and how deep each stands."""
    of = {c.name: c for c in columns}
    return [(of[name], depth) for name, depth in in_tree({c.name: c.extends for c in columns}).items()]


def _starts_from(column: Column, columns: list[Column]) -> list[Column]:
    """The scenarios that one starts from, the nearest first, as far as there are such."""
    of, out = {c.name: c for c in columns}, [column]
    while (below := of.get(out[-1].extends)) is not None and below not in out:
        out.append(below)
    return out[1:]


def _children(name: str, columns: list[Column]) -> list[str]:
    """The names of the scenarios that start from the one of this name."""
    return [c.name for c in columns if c.extends == name]


# ---------------------------------------------------------------------- what the project has
class Project:
    """What the project itself says of a row."""

    def __init__(self, ws: "Workspace", loaded: "_Loaded") -> None:
        self.ws, self.loaded, self.decl = ws, loaded, loaded.decl
        self._constants: dict[str, dict] | None = None

    @property
    def constants(self) -> dict[str, dict]:
        """The constants of the page Constants and options, by the name of a row here.

        No cached_property: up to Python 3.11 that holds one lock for every Project while it works, and this waits for the
        workspace's. An edit takes the two the other way round, and both would wait for ever."""
        from .settings_pages import page

        if self._constants is None:
            groups = page(self.ws, "constants")["groups"]
            self._constants = {row["name"]: row for row in groups[0]["rows"]}
        return self._constants

    @cached_property
    def tables(self) -> dict[str, dict]:
        """A constant that is a table of numbers by code -> what its row says when all of them are meant."""
        its: dict[str, list[float]] = {}
        for name, value in self.decl.constants.values.items():
            if isinstance(value, dict) and value and all(isinstance(v, (int, float)) for v in value.values()):
                its[name] = list(value.values())
        return {n: {"there": True, "base": _span(v), "unit": f"{len(v)} numbers"} for n, v in its.items()}

    @cached_property
    def models(self) -> dict[str, tuple[str, str]]:
        """A model that coefficients: can name -> its package, and its step."""
        out: dict[str, tuple[str, str]] = {}
        for sid, (package, index) in self.loaded.ids.items():
            step = self.loaded.declarations.packages[package].steps[index]
            if any(s is step for s in self.loaded.declarations.packages[package].models):
                out.setdefault(step.label, (package, sid))
        return out

    def numbers(self, model: str) -> list[coefficient_rows.Cell]:
        """Every number of a model's coefficients, as the project has them."""
        if model not in self.models:
            return []
        if model not in self._numbers:
            try:
                package = self.loaded.declarations.packages[self.models[model][0]]
                self._numbers[model] = coefficient_rows.cells(package, model)
            except ChoicegraphError:
                self._numbers[model] = []
        return self._numbers[model]

    @cached_property
    def _numbers(self) -> dict[str, list[coefficient_rows.Cell]]:
        return {}

    def whole(self, model: str, name: str) -> scenario_numbers.Whole | None:
        """A coefficient of a model that has several numbers, which are one row of the sheet; None for another one."""
        if (model, name) not in self._wholes:
            its = [c for c in self.numbers(model) if c.name == name]
            several = len(its) > 1 and len({c.shown for c in its}) == len(its)
            self._wholes[model, name] = scenario_numbers.Whole(model, name, its) if several else None
        return self._wholes[model, name]

    @cached_property
    def _wholes(self) -> dict[tuple[str, str], scenario_numbers.Whole | None]:
        return {}

    def brought(self, model: str, column: Column, columns: list[Column]) -> str:
        """Why a scenario has no cell for a number of a model: it, or one that it starts from, has its own copy; "" otherwise."""
        if model not in self.models:
            return ""
        package, sid = self.models[model]
        pkg = self.loaded.declarations.packages[package]
        file = f"{package}/{pkg.relative(Path(pkg.steps[self.loaded.ids[sid][1]].target)).as_posix()}"
        its = {file, str(PurePosixPath(file).with_suffix(".csv"))}
        for one in (column, *_starts_from(column, columns)):
            if there := sorted(its & one.specs_files().keys()):
                return f"{one.name} has its own copy of this model: change the coefficient in {FOLDER}/{one.specs}/{there[0]}"
        return ""

    def reads(self, model: str) -> list[ParamRead]:
        """How the formulas of a model read its coefficients."""
        package = self.loaded.declarations.packages[self.models[model][0]]
        loaded = next(s for s in package.models if s.label == model).load()
        specs = loaded.specs() if hasattr(loaded, "specs") else [loaded]
        return [read for spec in specs for read in getattr(spec, "param_reads", ())]

    def row(self, row: str) -> dict:
        """What the page shows of a row besides its cells: its words, its box and what the project has."""
        part, model, name = parts_of(row)
        path = _path(part, model, name)
        name, group = _whose(part, name)
        out: dict = {"id": row, "part": part, "model": model, "name": name, "says": "", "base": "", "unit": ""}
        out |= {"path": path, "group": group}
        out["control"] = {"kind": "text"} if part in (OPTIONS, SKIM_FILES) else {"kind": "number"}
        out["there"] = True  # whether the project has it
        out["not"] = {"study": study_cells.cannot(row)}  # why a kind of column has no cell here
        if part == CONSTANTS:
            found = self.constants.get(name)
            out |= {"there": found is not None}
            if found:
                out |= {"base": found["text"], "says": found["note"] or found["about"] or ""}
                if isinstance(found["value"], list):
                    out["control"], out["not"]["study"] = {"kind": "text"}, "a study varies numbers, not a list"
            elif name in self.tables:
                out |= self.tables[name]
                out["not"]["scenario"] = (
                    "a scenario changes the numbers of a table one by one, each in a row of its own"
                )
        elif part == COEFFICIENTS:
            its = self._fitting(model, name)
            out |= {
                "there": bool(its),
                "base": _span([c.value for c in its]),
                "step": self.models.get(model, ("", ""))[1],
            }
            words = self.loaded.words
            bare = _split(name)[0]
            out["says"] = words.terms.get(f"{model}.{bare}") or words.terms.get(bare) or words.parts.get(bare) or ""
            if len(its) > 1:
                out["unit"] = f"{len(its)} numbers"
            if (whole := self.whole(model, name)) is not None:
                out["base"] = _span([whole.cells[k].value for k in whole.live])
                out["numbers"] = scenario_numbers.shown(whole, self)
        elif part == SKIMS:
            factors = self.decl.scaling.factors if self.decl.scaling is not None else {}
            factor = factors.get(name, next((f for p, f in factors.items() if stands_for([p], name)), None))
            out |= {"base": text_of(1.0 if factor is None else factor), "unit": "times"}
        elif part == SKIM_FILES:
            out |= {"name": "the skim files", "base": _stores(self._raw_skims())}
            out["holds"] = scenario_files.of_skims(self.decl, [])
        elif part == INPUTS:
            entry = self.decl.inputs.get(name)
            out |= {"there": entry is not None, "base": (entry.file or "") if entry else ""}
            out["control"] = {"kind": "file", "choices": self.files}
            out["holds"] = scenario_files.of_table(self.decl, name, out["base"]) if out["base"] else ""
        elif part == STEPS:
            base, more = prices_said(self.prices(name))
            out |= {"there": name in self.models, "base": base, "holds": more, "control": {"kind": "read"}}
            out["says"] = "How its shadow prices are found. To change it, write it under steps: in the scenario's file"
            if ways := self.ways(name):
                names = {m: w["name"] for m, w in ways.items()}
                names |= {base: names.get(base, base), NO_PRICES: "No shadow prices"}  # a method with no words too
                out |= {"base": names.get(base, base), "control": {"kind": "method", "choices": [*names.items()]}}
                out["says"] = "The shadow pricing method: how no zone gets more than it has room for"
        else:
            out |= {"there": name in self.decl.options, "base": text_of(self.decl.options.get(name))}
        if group:
            out["not"]["study"] = "a study varies a number for everybody; name the scenario under the study's scenarios"
        # whether it can be for one group of people: one number that is read for a person
        out["whose"] = part == SKIMS or part == CONSTANTS and _split(name)[1] is None and name not in self.tables
        return out

    def ways(self, model: str) -> dict[str, dict]:
        """The methods that a scenario can pick for a model's shadow prices (step_settings.price_ways)."""
        if model not in self.models:
            return {}
        package, sid = self.models[model]
        step = self.loaded.declarations.packages[package].steps[self.loaded.ids[sid][1]]
        return price_ways(self.ws, self.loaded, package, step)

    def prices(self, model: str) -> dict:
        """How the project finds the shadow prices of a model; empty where it finds none."""
        package, sid = self.models.get(model, ("", ""))
        steps = self.loaded.declarations.packages[package].steps if sid else []
        return steps[self.loaded.ids[sid][1]].options.get(PRICES) or {} if sid else {}

    @cached_property
    def groups(self) -> list[dict]:
        """The segments that a change can be for: {name, says, not: why it can't be, "" where it can}."""
        try:
            have = segments.read(self.decl.chain)
        except SpecError:  # segments.yaml is being edited by hand, and check says what is wrong with it
            return []
        out = []
        for name, segment in have.items():
            others = [t for t in segment.filters if t not in (PERSONS, HOUSEHOLDS)]
            why = f"it is a part of the {others[0]}, not of the people" if others else ""
            says = segment.description or " and ".join(segment.filters.values())
            out.append({"name": name, "says": says, "not": why})
        return out

    def _fitting(self, model: str, name: str) -> list[coefficient_rows.Cell]:
        if (model, name) not in self._found:
            try:
                self._found[model, name] = coefficient_rows.fitting(self.numbers(model), name, model, model)
            except SpecError:
                self._found[model, name] = []
        return self._found[model, name]

    @cached_property
    def _found(self) -> dict[tuple[str, str], list[coefficient_rows.Cell]]:
        return {}

    def below(self, column: Column, columns: list[Column]) -> dict[str, dict]:
        """What a scenario has from those that it starts from, by row, where it says nothing itself: {text, from}."""
        over: set[str] = set(column.cells())
        out: dict[str, dict] = {}
        for one in _starts_from(column, columns):
            its = one.cells()
            out |= {
                row: {"text": cell.text, "from": one.name} for row, cell in its.items() if not self._covered(row, over)
            }
            over |= its.keys()
        return out

    def _covered(self, row: str, over: set[str]) -> bool:
        """Whether the rows that lie over a row leave nothing of what it says."""
        part, model, name = parts_of(row)
        name, group = _whose(part, name)
        if row in over or part == SKIMS and not group and f"{SKIM_FILES}/skims" in over:  # they are read as they are
            return True
        its_part = [_whose(p, other) for p, m, other in map(parts_of, over) if (p, m) == (part, model)]
        above = [other for other, whose in its_part if whose == group]
        if part == SKIMS:
            return stands_for(above, name)
        if part != COEFFICIENTS or not above:
            return False
        its = {c.shown for c in self._fitting(model, name)}
        return bool(its) and its <= {c.shown for other in above for c in self._fitting(model, other)}

    def _raw_skims(self) -> object:
        for layer in self.decl.chain:
            path = layer.folder / "project.yaml"
            if path.is_file() and (skims := held(plain(read(path))).get(SKIMS)) and _without_times(skims):
                return skims
        return None

    def holds(self, row: str, text: str, by: Column) -> str:
        """What the files hold that a scenario names in a row, in a few words; "" for a row of another kind."""
        part, _, name = parts_of(row)
        if part == SKIM_FILES:
            return scenario_files.of_skims(self.decl, _without_times(by.raw.get(SKIMS)))
        return scenario_files.of_table(self.decl, name, text) if part == INPUTS and text else ""

    @cached_property
    def inputs(self) -> Path:
        """The folder of the input files."""
        return inputs_folder(self.ws.root, self.decl.options)

    @cached_property
    def files(self) -> list[str]:
        """The files that a table can be read from."""
        found = [p for p in self.inputs.rglob("*") if p.suffix in (".csv", ".parquet")] if self.inputs.is_dir() else []
        return sorted(p.relative_to(self.inputs).as_posix() for p in found)[:500]

    @cached_property
    def skims(self) -> list[str]:
        """The skims of the project's stores, without their period; none while the stores are not made."""
        from ..core.world.skim_catalog import held_skims, store_folders

        try:
            return sorted(held_skims(store_folders(self.decl.skims, self.ws.root, self.decl.options)))
        except (ChoicegraphError, OSError, ValueError, KeyError):
            return []

    def offers(self) -> dict:
        """What a new row can be of. The coefficients of a model come when it is picked (`numbers`)."""
        names = dict.fromkeys(
            n for name in self.constants for n in (_split(name)[0], name)
        )  # a table before its numbers
        constants = [self.row(f"{CONSTANTS}/{n}") for n in names if n in self.constants or n in self.tables]
        options = [self.row(f"{OPTIONS}/{n}") for n in self.decl.options if n not in _OF_THE_RUN]
        return {
            CONSTANTS: constants,
            COEFFICIENTS: [{"model": m, "step": sid} for m, (_, sid) in self.models.items()],
            SKIMS: self.skims,
            "scales": bool(self.decl.skims),
            INPUTS: [self.row(f"{INPUTS}/{t}") for t, d in self.decl.inputs.items() if d.file],
            SKIM_FILES: [self.row(f"{SKIM_FILES}/skims")] if self.decl.skims else [],
            OPTIONS: options,
            STEPS: [self.row(f"{STEPS}/{m}") for m in self.models if self.ways(m)],
            "groups": self.groups,
            "folders": scenario_files.folders(self.decl),
            "inputs in": runs.in_project(self.inputs, self.ws.root),
        }


_OF_THE_RUN = (
    "sample",
    "inputs_dir",
    "skims_dir",
)  # options that are how the run is made, which a scenario can't change


def _span(values: list[float]) -> str:
    if not values:
        return ""
    low, high = min(values), max(values)
    if low == high:
        return text_of(low)
    return f"{low:.4g} to {high:.4g}"


def parts_of(row: str) -> tuple[str, str, str]:
    """The part, the model and the name of a row's id."""
    part, _, name = row.partition("/")
    model = ""
    if part == COEFFICIENTS:
        model, _, name = name.partition("/")
    if part not in PARTS or not name or part == COEFFICIENTS and not model:
        raise EditError(f"no row {row!r}")
    return part, model, name


# ---------------------------------------------------------------------- the sheet
def sheet(ws: "Workspace") -> dict:
    """The sheet as the files are now."""
    loaded = ws._loaded()
    project = Project(ws, loaded)
    tree = _as_a_tree(_columns(ws))
    columns = [c for c, _ in tree]
    of = {c.name: c for c in columns}
    states = {c.name: scenario_numbers.said(project.whole, c.cells()) for c in columns}
    apart = {name: {e.row for s in its.values() for e in s.entries} for name, its in states.items()}
    found = {
        f"scenario/{c.name}": {
            row: {**_said(x), "holds": project.holds(row, x.text, c)}
            for row, x in c.cells().items()
            if row not in apart[c.name]
        }
        for c in columns
    }
    varied = [study_cells.column(ws, name) for name in study_cells.names(ws)]
    ranges: dict[str, dict[str, dict]] = {}  # of the coefficients with several numbers: a study -> a row -> its ranges
    for study in varied:
        its = {
            row: {**x, "file": study["file"], "path": list(study_cells.path_of(row))}
            for row, x in study.pop("cells").items()
        }
        found[study["id"]], ranges[study["id"]] = scenario_numbers.ranges(project.whole, its)
    prices = {c.name: _prices(project, c, columns) for c in columns}
    for c in columns:
        for row, how in prices[c.name].items():
            found[f"scenario/{c.name}"][row] |= dict(zip(("text", "holds"), prices_said(how)))
    there = runs.list_runs(ws.root)
    saved = scenario_runs.of_each(there)
    below = {
        f"scenario/{c.name}": {
            row: {**x, **dict(zip(("text", "holds"), prices_said(prices[x["from"]][row])))}
            if row in prices[x["from"]]
            else {**x, "holds": project.holds(row, x["text"], of[x["from"]])}
            for row, x in project.below(c, columns).items()
            if row not in apart[x["from"]]
        }
        for c in columns
    }
    numbers = {
        f"scenario/{c.name}": scenario_numbers.of_each(
            project.whole, states[c.name], [(b.name, states[b.name]) for b in _starts_from(c, columns)]
        )
        for c in columns
    } | ranges
    files = {f"scenario/{c.name}": c.rel for c in columns} | {s["id"]: s["file"] for s in varied}
    ids = dict.fromkeys(row for its in (*found.values(), *numbers.values()) for row in its)
    models, tables = list(project.models), list(loaded.decl.inputs)
    rows = []

    things: dict[tuple[str, str], int] = {}  # a row for a group stands under that for everybody

    def place(row: str) -> tuple[int, int, int, bool]:
        part, model, name = parts_of(row)
        its, all_ = (name, tables) if part == INPUTS else (model, models)
        thing, group = _whose(part, name)
        nth = things.setdefault((part, f"{model}/{thing}"), len(things))
        return PARTS.index(part), all_.index(its) if its in all_ else len(all_), nth, bool(group)

    for row in sorted(ids, key=place):
        cells = {column: its[row] for column, its in found.items() if row in its}
        theirs = {column: its[row] for column, its in below.items() if row in its}
        out = {**project.row(row), "cells": cells, "below": theirs}
        if out["part"] == COEFFICIENTS:
            whys = {f"scenario/{c.name}": project.brought(out["model"], c, columns) for c in columns}
            out["not"] |= {column: why for column, why in whys.items() if why}
        if "numbers" in out and (whole := project.whole(*parts_of(row)[1:])) is not None:
            its = {column: numbers[column][row] for column in numbers if row in numbers[column]}
            out["numbers"]["said"] = its
            for column, said in its.items():
                for part, cell in scenario_numbers.in_a_row(whole, said, files[column]).items():
                    out[part][column] = cell
        rows.append(out)
    offers = project.offers()
    return {
        "columns": [
            *({**_head(ws, loaded, c, columns, saved.get(c.name, [])), "depth": deep} for c, deep in tree),
            *varied,
        ],
        "rows": rows,
        "says": str(extends.resolve(ws.root).raw.get(DESCRIPTION) or ""),  # what the project itself is
        "offers": offers,
        "tells": ws.runner.several,  # whether to ask which runs are out of date: a browser tab answers one question at a time
        "finds": ws.runner.several
        and bool(offers["constants"] or offers["skims"])
        and _has_own_run(loaded.decl, there),
    }


def _prices(project: Project, column: Column, columns: list[Column]) -> dict[str, object]:
    """How a scenario finds the shadow prices that it says something of, by row: one that gives a setting alone has the method
    of what it starts from."""
    whole: dict = {step: {PRICES: project.prices(step)} for step in map(label_of, map(str, _steps_of(columns)))}
    for one in (*reversed(_starts_from(column, columns)), column):
        its = {label_of(str(step)): _mapping_of(change) for step, change in _mapping(one.raw, STEPS).items()}
        whole = combine(whole, its)
    mine = (
        label_of(str(step)) for step, change in _mapping(column.raw, STEPS).items() if PRICES in _mapping_of(change)
    )
    return {f"{STEPS}/{step}": whole[step].get(PRICES) for step in mine}


def _steps_of(columns: list[Column]) -> Iterator[object]:
    """The steps that these scenarios name."""
    for column in columns:
        yield from _mapping(column.raw, STEPS)


def _has_own_run(decl: ProjectDecl, there: list[dict]) -> bool:
    """Whether the project's own run has ended and kept its tables: a search for a value starts from it (ui/find.py)."""
    own: dict = next((run["meta"] for run in there if run["name"] == runs.default_name(decl)), {})
    return (own.get("outcome") or own.get("status")) == "finished" and own.get("saved_run", True)


def _said(cell: Cell) -> dict:
    return {"text": cell.text, "note": cell.note, "file": cell.file, "path": list(cell.path)}


def _head(ws: "Workspace", loaded: "_Loaded", column: Column, columns: list[Column], saved: list[str]) -> dict:
    """A scenario over its column."""
    said, made = column.raw.get("description"), _maker(column)
    if made is not None and not (ws.root / runs.RUNS / str(made["run"])).is_dir():
        made["run"] = None  # its report went with its run
    return {
        "id": f"scenario/{column.name}",
        "kind": "scenario",
        "name": column.name,
        "file": column.rel,
        "files": [column.rel, *(f"{FOLDER}/{f}" for f in _own_files(columns, column))],
        "specs": list(column.specs_files()),
        "owned": (ws.root / column.rel).is_file(),
        "says": str(said) if isinstance(said, (str, int)) else "",
        "extends": column.extends,
        "starts": []
        if made is not None
        else [c.name for c in columns if c is not column and column not in _starts_from(c, columns)],
        "children": _children(column.name, columns),
        "from": made,
        "runs": saved,
    }


def _maker(column: Column) -> dict | None:
    """The calibration, the estimation or the search that left the scenario: {kind, name, run}."""
    from ..core.estimation import estimate
    from ..core.settings import calibration
    from ..core.settings.fitted_values import written_by

    if written_by(column.path, calibration.MARK):
        return {"kind": "calibration", "name": column.name, "run": calibration.run_of(column.path)}
    if written_by(column.path, estimate.ESTIMATE_MARK):
        return {"kind": "estimation", "name": column.name.removesuffix("_estimated"), "run": None}
    from .find import made_by

    return made_by(column.path)


def folder(ws: "Workspace", name: str, below: str) -> dict:
    """What a scenario made from a folder of the input files says, over another one that it starts from, "" for the project:
    {folder, inputs, skims: as a cell has them, lacks: the tables that have no file there, and where the skims lie over
    others}."""
    said = scenario_files.matched(ws._loaded().decl, name, _stores_below(ws, below))
    return {**said, "skims": _stores(said["skims"]) if said["skims"] else ""}


def _stores_below(ws: "Workspace", below: str) -> list:
    """The entries of skims: that a scenario has which starts from this one, "" for the project, and says nothing of them."""
    columns = _columns(ws)
    its = [column_of(ws, below), *_starts_from(column_of(ws, below), columns)] if below else []
    named = next((s for c in its if (s := _without_times(c.raw.get(SKIMS)))), None)
    return named or _without_times(Project(ws, ws._loaded())._raw_skims())


def problems(ws: "Workspace") -> dict[str, str]:
    """A column whose run would not start -> why."""
    chain = ws._loaded().decl.chain
    found = {f"scenario/{c.name}": settings._why_not(ws, settings.READERS["scenario"], c.path) for c in _columns(ws)}
    for name in study_cells.names(ws):
        path = extends.find(chain, f"studies/{name}.yaml")
        found[f"study/{name}"] = settings._why_not(ws, settings.READERS["study"], path) if path else ""
    return {column: why for column, why in found.items() if why}


def notes(ws: "Workspace") -> dict[str, str]:
    """What to know of the rows of a group -> what check says of it: the steps that go on with everybody's number, or that no
    step reads it for a person."""
    from ..core.check.graph import describe
    from ..core.settings.project_settings import ProjectDecl

    out: dict[str, str] = {}
    for column in _columns(ws):
        if groups.KEY not in column.raw:
            continue
        try:
            decl = ProjectDecl.load(ws.root, flow=ws.flow, scenario=column.name)
            found = describe(ws.root, decl=decl).of_groups
        except (ChoicegraphError, OSError, ValueError, KeyError):  # `problems` says what is wrong with it
            continue
        for note in found:
            constant = note.what.removeprefix("c.")
            row = f"{SKIMS}/{note.what}" if constant == note.what else f"{CONSTANTS}/{constant}"
            for group in note.groups:
                out.setdefault(_for(row, group), note.said)
        first: dict[str, str] = {}  # a thing -> the group whose number counts for who is in another one too
        for one in decl.scenario.groups.values() if decl.scenario is not None else ():
            for row in (*(f"{CONSTANTS}/{n}" for n in one.constants), *(f"{SKIMS}/{p}" for p in one.patterns)):
                if (over := first.setdefault(row, one.name)) != one.name:
                    out.setdefault(_for(row, one.name), f"who is also in {over} has the number of {over}")
    return out


def numbers(ws: "Workspace", model: str) -> dict:
    """The coefficients of a model that a row can be of: each name with all its numbers, and each number by itself."""
    project = Project(ws, ws._loaded())
    cells = project.numbers(model)
    if not cells:
        raise SpecError(f"no model {model!r} with coefficients")
    by_name: dict[str, list[coefficient_rows.Cell]] = {}
    for c in cells:
        by_name.setdefault(c.name, []).append(c)
    out = []
    for name, its in by_name.items():
        keys = [k for k in (*its[0].index.split("/"), its[0].alt) if k]
        alike = len({c.value for c in its}) == 1
        every = name if alike or not keys else f"{name}[{'/'.join('*' * len(keys))}]"  # a name alone is of one value
        lengths = {len([k for k in (*c.index.split("/"), c.alt) if k]) for c in its}
        whole = (
            [{"name": every, "base": _span([c.value for c in its]), "n": len(its)}]
            if alike or len(lengths) == 1
            else []
        )
        each = [{"name": c.shown, "base": text_of(c.value), "n": 1} for c in its] if len(its) > 1 else []
        out.append({"name": name, "rows": [*whole, *each]})
    return {"model": model, "coefficients": out}


# ---------------------------------------------------------------------- writing
def set_cell(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What a scenario says of a row: {column, row, value, was}. "" takes it out, so that it is as the project has it.
    was: what the page showed in the cell; the edit is refused when the file says something else by now."""
    row, text = str(args.get("row") or ""), str(args.get("value") or "").strip()
    with ws._at_once():
        if study := _study(args.get("column")):
            return _done(ws, _ranged(ws, study, row, text, args))
        column = _column(ws, args.get("column"))
        if row.startswith(f"{STEPS}/"):
            return _done(ws, _priced(ws, column, row, text, args))
        now = column.cells().get(row)
        if "was" in args and (now.text if now else "") != str(args["was"] or ""):
            from ..core.editing.spec_edits import still_shown

            still_shown(row.rpartition("/")[2], now.text if now else "", str(args["was"] or ""), text)
        if not text and now is None:
            return {"changes": ws.changes(), "sheet": sheet(ws)}
        changes = _copied(ws, column)
        name = now.file if now is not None else column.rel
        path = ws.root / name
        base = _text_there(changes, path)
        if now is not None and name != column.rel:
            after: str | None = _csv_with(base, now, text)
            if after is None:  # with its last row the CSV goes, and the scenario names it no more
                model = parts_of(row)[1]
                changes = _put(ws, changes, column.rel, lambda t: _without_csv(t, model))
        else:
            loaded = ws.state().loaded
            part, _, name_of = parts_of(row)
            known = loaded.decl.constants.values if loaded is not None and part == CONSTANTS else {}
            holds = known.get(name_of, GONE)
            after = _with_cell(base, row, now, text, holds)
        changes = _put(ws, changes, name, lambda _: after)
        return _done(ws, changes)


def _priced(ws: "Workspace", column: Column, row: str, method: str, args: dict) -> list[Change]:
    """What picks the method of a model's shadow prices for a scenario. The method that it has from what it starts from comes
    with the settings that it has there; another one is written alone, so that it starts from its own defaults. "" takes
    out what the scenario says."""
    project, model = Project(ws, ws._loaded()), parts_of(row)[2]
    ways = project.ways(model)
    if not ways:
        raise EditError("how shadow prices are found is set in the scenario's file, under steps:, not here")
    now, columns = column.cells().get(row), _columns(ws)
    has = prices_said(_prices(project, column, columns)[row])[0] if now else ""
    if "was" in args and has != str(args["was"] or ""):
        from ..core.editing.spec_edits import still_shown

        still_shown(model, has, str(args["was"] or ""), method)
    if method == has:
        return []
    if not method:
        assert now is not None
        return _put(ws, _copied(ws, column), column.rel, lambda t: _something(without_key(t, now.path)))
    under = _effective(project, model, _starts_from(column, columns))
    if method == prices_said(under)[0]:
        value: dict | None = under or None
    elif method == NO_PRICES:
        value = None
    elif method in ways:
        value = {"method": method}
    else:
        raise EditError(f"{model} finds no shadow prices by {method!r}; pick one of: {', '.join(ways)}")
    path = now.path if now else (STEPS, model, PRICES)

    return _put(ws, _copied(ws, column), column.rel, lambda t: _something(with_key(t, path, value)))


def _effective(project: Project, model: str, below: list[Column]) -> dict:
    """How a model's shadow prices are found in the project with these scenarios on it, the nearest first."""
    whole: dict = {model: {PRICES: project.prices(model) or None}}
    for one in reversed(below):
        its = {label_of(str(step)): _mapping_of(change) for step, change in _mapping(one.raw, STEPS).items()}
        whole = combine(whole, {model: its[model]} if model in its else {})
    return dict(_mapping_of(whole[model].get(PRICES)))


def _ranged(ws: "Workspace", study: str, row: str, text: str, args: dict) -> list[Change]:
    """What gives a study a range. {new: true}: the study begins with it."""
    file = f"studies/{study}.yaml"
    if args.get("new"):
        study = _free_study(ws, study)
    now = {} if args.get("new") else study_cells.cells(ws, file)
    has = now[row]["text"] if row in now else ""
    if "was" in args and has != str(args["was"] or ""):
        from ..core.editing.spec_edits import still_shown

        still_shown(row.rpartition("/")[2], has, str(args["was"] or ""), text)
    return study_cells.set_cell(ws, file, row, text) if text or has else []


def _study(given: object) -> str:
    """The name of the study whose column this is; "" for another column."""
    kind, _, name = str(given or "").partition("/")
    if kind != "study":
        return ""
    if not _NAME.fullmatch(name):
        raise EditError(f"no column {given!r}")
    return name


def set_study(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What a study says besides its ranges: {column, path, value, was}. path: runs, scenarios, keep, or vary.estimations."""
    with ws._at_once():
        name = _study(args.get("column"))
        return _done(ws, study_cells.set_head(ws, f"studies/{name}.yaml", args))


def _column(ws: "Workspace", given: object) -> Column:
    kind, _, name = str(given or "").partition("/")
    if kind != "scenario":
        raise EditError(f"no column {given!r}")
    return column_of(ws, name)


def _done(ws: "Workspace", changes: list[Change], **more: object) -> dict:
    return {**settings.write(ws, changes), "sheet": sheet(ws), **more}


def _copied(ws: "Workspace", column: Column) -> list[Change]:
    """What copies a scenario of a project that this one extends into this project, with its CSVs and specs."""
    if (ws.root / column.rel).exists():
        return []
    files = {name: column.path.parent / name for name in (column.path.name, *column.beside())}
    return [
        Change(ws.root / FOLDER / name, None, read(f))
        for name, f in files.items()
        if f.is_file() and not (ws.root / FOLDER / name).exists()
    ]


def _text_there(changes: list[Change], path: Path) -> str:
    """The plain text that a file has once these changes are written."""
    new = next((c for c in changes if c.path == path), None)
    text = new.after if new is not None else read(path) if path.is_file() else ""
    return plain(text or "")


def _put(ws: "Workspace", changes: list[Change], rel: str, edit: Callable[[str], str | None]) -> list[Change]:
    """The changes, with one more edit of a file's plain text; None takes the file away."""
    path = settings.file_in(ws, rel)
    mine = next((c for c in changes if c.path == path), None)
    after = edit(_text_there(changes, path))
    before = mine.before if mine is not None else read(path) if path.is_file() else None
    end = None if after is None else as_was(before or (mine.after if mine and mine.after else ""), after)
    return [*(c for c in changes if c.path != path), Change(path, before, end)]


def _csv_with(text: str, cell: Cell, value: str) -> str | None:
    """The CSV with another number in a row, or without the row; None when no row is left."""
    name, index = cell.path
    at = coefficient_rows.row(name, index)
    if value:
        number = typed(value, {"type": "number"})
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise EditError(f"{_keyed(name, index or None)} is a number, not {value!r}")
        return coefficient_rows.edited(text, {(at, "value"): float(number)}, [])
    return coefficient_rows.without(text, {at})


def _without_csv(text: str, model: str) -> str:
    given = value_at(held(text), (COEFFICIENTS, model))
    path = (COEFFICIENTS, model, FILE) if isinstance(given, dict) else (COEFFICIENTS, model)
    return _something(without_key(text, path))


def _something(text: str) -> str:
    """A scenario's text that says something: an empty file is no scenario, so one that changes nothing has an empty
    `constants:`, which goes once it changes something else."""
    raw = held(text)
    if not raw:
        return with_key(text, (CONSTANTS,), {})
    others = set(raw) - {CONSTANTS, "description"}
    return without_key(text, (CONSTANTS,)) if raw.get(CONSTANTS) == {} and others else text


def _with_cell(text: str, row: str, now: Cell | None, value: str, holds: object = GONE) -> str:
    """A scenario's text with what was typed for a row."""
    part, model, name = parts_of(row)
    raw = held(text)
    if part == SKIM_FILES:
        return _with_stores(text, value)
    if not value:
        assert now is not None
        entry = value_at(raw, now.path[:-1])
        if part == INPUTS and now.path[-1] == FILE and isinstance(entry, dict) and len(entry) > 1:
            return without_key(text, now.path)  # its rename: and links: stay
        left = without_key(text, now.path)
        if part == SKIMS and value_at(held(left), (SKIMS,)) == []:
            left = without_key(left, (SKIMS,))
        return _something(left)
    path = now.path if now is not None else _path(part, model, name)
    thing, group = _whose(part, name)
    if now is None and part == SKIMS and not group:
        text, path = _with_times(text, name)
    elif part == COEFFICIENTS and isinstance(file := value_at(raw, path[:2]), str):  # beside the CSV that it names
        text = with_key(text, path[:2], {FILE: file}, block=False)
    if group and value.startswith("{"):
        raise EditError(f"{thing} is one number for a group, not {value!r}")
    items = settings.typed_list(value, holds) if part == CONSTANTS and holds is not GONE else None
    return _something(with_key(text, path, _value(part, thing, value) if items is None else items))


def _value(part: str, name: str, text: str) -> object:
    if part == INPUTS:
        return text
    if part == OPTIONS or part == CONSTANTS and text.startswith(("{", "[")):  # a whole table of numbers, or a list
        return typed(text, {})
    number = typed(text, {"type": "number"})
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        raise EditError(f"{name} is a number, not {text!r}")
    return number


def _with_times(text: str, pattern: str) -> tuple[str, tuple]:
    """The text with a place for a skim that is read times a number, and that place."""
    skims = value_at(held(text), (SKIMS,))
    if isinstance(skims, (str, dict)) and _without_times(skims) and TIMES not in skims:
        text = with_key(text, (SKIMS,), [skims, {TIMES: {pattern: 1}}])  # laid over the store
        skims = value_at(held(text), (SKIMS,))
    elif isinstance(skims, list) and _times_at(skims)[1] == len(skims):
        text = with_key(text, (SKIMS,), [*skims, {TIMES: {pattern: 1}}])
        skims = value_at(held(text), (SKIMS,))
    return text, (*_times_at(skims), pattern)


def _with_stores(text: str, value: str) -> str:
    """The text with other skim files, the numbers that skims are read times as they are."""
    skims = value_at(held(text), (SKIMS,))
    times = value_at(held(text), _times_at(skims))
    names: list = [typed(x.strip(), {"type": "string"}) for x in value.split(",") if x.strip()]
    if not names:
        return _something(
            with_key(text, (SKIMS,), {TIMES: times}) if isinstance(times, dict) else without_key(text, (SKIMS,))
        )
    whole = [*names, *([{TIMES: times}] if isinstance(times, dict) else [])]
    return with_key(text, (SKIMS,), whole[0] if len(whole) == 1 else whole)


# ---------------------------------------------------------------------- whole scenarios
def new_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """A new scenario {name}, which changes nothing yet in the project, or in the one that it starts from: {name, extends}. Or
    with the files of a folder: {name, folder}. Or as another one is: {name, like}, also over another one that it starts from
    then. As a study is: a study."""
    if like := _study(args.get("like")):
        with ws._at_once():
            name = _free_study(ws, args.get("name"))
            return _done(ws, [_study_as(ws, like, name)], name=name)
    name = _free(ws, args.get("name"))
    with ws._at_once():
        below = str(args.get("extends") or "")
        if below:
            column_of(ws, below)
        if not args.get("like"):
            text = _starting_from("constants: {}\n", below)
            if args.get("folder"):
                text = _with_folder(ws, text, str(args["folder"]), below)
            return _done(ws, [change_of(ws, f"{FOLDER}/{name}.yaml", lambda _: text)], name=name)
        file, *csvs = _as(ws, _column(ws, args["like"]), name)
        if "extends" in args:
            file = Change(file.path, None, _starting_from(file.after or "", below))
        return _done(ws, [file, *csvs], name=name)


def _with_folder(ws: "Workspace", text: str, folder: str, below: str) -> str:
    """A scenario's text with the files of a folder of the input files, where it starts from the one named below."""
    said = scenario_files.matched(ws._loaded().decl, folder, _stores_below(ws, below))
    if not said["inputs"] and not said["skims"]:
        raise EditError(f"no file of {folder} is called as one that the project reads")
    if said["inputs"]:
        text = with_key(text, (INPUTS,), said["inputs"])
    if stores := said["skims"]:
        text = with_key(text, (SKIMS,), stores[0] if len(stores) == 1 else stores)
    return _something(text)


def _starting_from(text: str, name: str) -> str:
    """A scenario's text that starts from the one of this name, "" for the project."""
    if not name:
        return _something(without_key(text, (EXTENDS,)))
    return _something(_on_top(text, EXTENDS, _as_value(name)))


def _as_value(name: str) -> object:
    """A name as a file has it: 2050, which YAML reads as a number, needs no quotes where a scenario is named."""
    return int(name) if name.isdecimal() and str(int(name)) == name else name


def start_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What a scenario starts from: {column, extends}, the name of another one, or "" for the project. What it changes
    itself stays."""
    name = str(args.get("extends") or "")
    with ws._at_once():
        column, columns = _column(ws, args.get("column")), _columns(ws)
        if made := _maker(column):
            raise EditError(f"{column.name} holds what the {made['kind']} {made['name']} found in the project; copy it")
        if name and (
            name == column.name or column.name in [c.name for c in _starts_from(column_of(ws, name), columns)]
        ):
            is_it = "this scenario itself" if name == column.name else f"a scenario that starts from {column.name}"
            raise EditError(f"{name} is {is_it}")
        return _done(ws, _put(ws, _copied(ws, column), column.rel, lambda text: _starting_from(text, name)))


def _as(ws: "Workspace", column: Column, name: str) -> list[Change]:
    """A scenario's files under another name: the CSVs and the folder that are called as it is, called as the new one."""
    text = column.text
    out: list[Change] = []
    for model, file in column.csvs().items():
        its, called = column.path.parent / file, _called(column, name, file)
        given = value_at(held(text), (COEFFICIENTS, model))
        text = with_key(text, (COEFFICIENTS, model, FILE) if isinstance(given, dict) else (COEFFICIENTS, model), called)
        if its.is_file() and all(c.path.name != called for c in out):
            out.append(Change(settings.file_in(ws, f"{FOLDER}/{called}"), None, read(its)))
    if specs := column.specs_files():
        called = _called(column, name, column.specs)
        text = with_key(text, (SPECS,), called)
        out += [Change(settings.file_in(ws, f"{FOLDER}/{called}/{rel}"), None, read(f)) for rel, f in specs.items()]
    return [Change(settings.file_in(ws, f"{FOLDER}/{name}.yaml"), None, "".join(_without_mark(text))), *out]


def _called(column: Column, name: str, file: str) -> str:
    """What a CSV of a scenario, or its folder of specs, is called for another one of this name."""
    bare = Path(file).name
    return f"{name}{bare.removeprefix(column.name)}" if bare.startswith(column.name) else f"{name}_{bare}"


def _study_as(ws: "Workspace", study: str, name: str) -> Change:
    """A study's file under another name."""
    text = read(study_cells.found_in(ws, f"studies/{study}.yaml"))
    return Change(settings.file_in(ws, f"studies/{name}.yaml"), None, text)


def _own_study(ws: "Workspace", name: str, what: str) -> Path:
    path = ws.root / "studies" / f"{name}.yaml"
    if not path.is_file():
        study_cells.found_in(ws, f"studies/{name}.yaml")
        raise EditError(f"{name} is of a project that this one extends: it can't be {what} here")
    return path


def _without_mark(text: str) -> list[str]:
    """The lines without the comment on top that says which calibration, estimation or search keeps the scenario: a copy is the
    person's own."""
    from ..core.estimation import estimate
    from ..core.settings import calibration

    lines = text.splitlines(keepends=True)
    if text.startswith((calibration.MARK, estimate.ESTIMATE_MARK, FOUND)):
        while lines and lines[0].startswith("#"):
            del lines[0]
    return lines


def describe_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What a scenario is, in a line, or a study, or the project itself: {column, value}."""
    words = " ".join(str(args.get("value") or "").split())
    with ws._at_once():
        if args.get("column") == PROJECT_COLUMN:
            return _done(ws, [change_of(ws, extends.OWN, lambda t: _project_is(t, words))])
        if study := _study(args.get("column")):
            what = (lambda t: _described(t, words)) if words else (lambda t: without_key(t, ("description",)))
            return _done(ws, [study_cells.change_in(ws, f"studies/{study}.yaml", what)])
        column = _column(ws, args.get("column"))

        def edit(text: str) -> str:
            if words:
                return _described(text, words)
            return _something(without_key(text, ("description",)))

        return _done(ws, _put(ws, _copied(ws, column), column.rel, edit))


def name_parts(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What the changes of a scenario are called where the Results screen says what did what, and which of them are one part:
    {column, parts}. parts: a name -> its changes, as core.settings.scenario_parts calls them; {}: each is a part by itself."""
    given = args.get("parts")
    parts = apart.parse(given, "parts") if given else {}
    with ws._at_once():
        column = _column(ws, args.get("column"))

        def edit(text: str) -> str:
            rest = without_key(text, (apart.KEY,)) if apart.KEY in held(text) else text
            if not parts:
                return rest
            said = {name: its[0] if len(its) == 1 else list(its) for name, its in parts.items()}
            return with_key(rest, (apart.KEY,), said)

        return _done(ws, _put(ws, _copied(ws, column), column.rel, edit))


def _described(text: str, words: str) -> str:
    return _on_top(text, DESCRIPTION, words)


def _project_is(text: str, words: str) -> str:
    """project.yaml's text with what the project is, under its name; "" for no such line."""
    raw = held(text)
    if not words:
        return without_key(text, (DESCRIPTION,)) if DESCRIPTION in raw else text
    if DESCRIPTION in raw or "name" not in raw:
        return _described(text, words)
    lines, after = text.splitlines(keepends=True), key_lines(text)["name",]
    lines[after - 1] = lines[after - 1].rstrip("\n") + "\n"
    return "".join([*lines[:after], with_key("", (DESCRIPTION,), words), *lines[after:]])


def _on_top(text: str, key: str, value: object) -> str:
    """The text with a key set to a value: what a scenario is and what it starts from go on top, where people look for them."""
    raw = held(text)
    if key in raw:
        return with_key(text, (key,), value)
    lines = text.splitlines(keepends=True)
    first = next((i for i, x in enumerate(lines) if x.strip() and not x.startswith("#")), len(lines))
    if key == EXTENDS and "description" in raw and (said := key_lines(text)["description",]) == first + 1:
        after = [line for (k, *more), line in key_lines(text).items() if not more and line > said]
        first = min(after, default=len(lines) + 1) - 1
        lines[-1] = lines[-1].rstrip("\n") + "\n"
    return "".join([*lines[:first], with_key("", (key,), value), *lines[first:]])


def rename_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """Another name for a scenario of the project's own: {column, name}. The scenarios that start from it, and the studies
    that run it, name it so too. Runs that are saved keep the name they have. A study's column: another name for the study."""
    if study := _study(args.get("column")):
        with ws._at_once():
            path, name = _own_study(ws, study, "renamed"), _free_study(ws, args.get("name"))
            return _done(ws, [_study_as(ws, study, name), Change(path, read(path), None)], name=name)
    name = _free(ws, args.get("name"))
    with ws._at_once():
        column = _column(ws, args.get("column"))
        _mine(ws, column, "renamed")
        others = [
            change_of(ws, rel, lambda text: _names_it(text, column.name, name))
            for rel in (f"studies/{p.name}" for p in sorted((ws.root / "studies").glob("*.yaml")))
        ]
        for child in scenarios.children(ws.root / FOLDER, column.name):
            rel = f"{FOLDER}/{child.name}"
            others.append(change_of(ws, rel, lambda text: with_key(text, (EXTENDS,), _as_value(name))))
        gone = [Change(p, read(p), None) for p in _files(ws, column)]
        return _done(ws, [*_as(ws, column, name), *gone, *(c for c in others if c.before != c.after)], name=name)


def _names_it(text: str, old: str, new: str) -> str:
    try:
        names = value_at(held(text), ("scenarios",))
    except EditError:
        return text
    if not isinstance(names, list) or old not in map(str, names):  # 2050 is a number to YAML
        return text
    return with_key(text, ("scenarios",), [_as_value(new) if str(n) == old else n for n in names])


def delete_scenario(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """Take a scenario of the project's own away, with the CSVs and specs that no other one names, or a study: {column}. others, for the
    scenarios that start from it: keep, and what it changes is written into each, so that their numbers stay; or too, and all of
    them go."""
    with ws._at_once():
        if study := _study(args.get("column")):
            path = _own_study(ws, study, "deleted")
            return _done(ws, [Change(path, read(path), None)])
        column, columns, changes = _column(ws, args.get("column")), _columns(ws), list[Change]()
        gone = [column]
        if children := _children(column.name, columns):
            if args.get("others") == "too":
                gone += [c for c in columns if column in _starts_from(c, columns)]
            elif args.get("others") == "keep":
                from .scenario_merge import with_the_changes_of

                for child in (c for c in columns if c.name in children):
                    changes = with_the_changes_of(ws, column, child, changes)
            else:
                raise EditError(f"{children[0]} starts from {column.name}: say whether it stays")
        for one in gone:
            if not (ws.root / one.rel).is_file():
                raise EditError(f"{one.name} is of a project that this one extends: it can't be deleted here")
            for path in sorted((ws.root / "studies").glob("*.yaml")):
                if _names_it(text := plain(read(path)), one.name, "") != text:
                    raise EditError(f"the study {path.stem} runs {one.name}; take it out there first")
        return _done(ws, [*changes, *(Change(p, read(p), None) for p in _files(ws, *gone))])


def _files(ws: "Workspace", *its: Column) -> list[Path]:
    """The files of these scenarios, with the CSVs and specs that no other one names."""
    more = [ws.root / FOLDER / f for f in _own_files(_columns(ws), *its)]
    return [*(ws.root / c.rel for c in its), *(p for p in more if p.is_file())]


def _own_files(columns: list[Column], *its: Column) -> list[str]:
    """The CSVs and specs that these scenarios name and no other one."""
    names = {c.name for c in its}
    others = {f for c in columns if c.name not in names for f in c.beside()}
    return [f for f in dict.fromkeys(f for c in its for f in c.beside()) if f not in others]


def _mine(ws: "Workspace", column: Column, what: str) -> None:
    made = _maker(column)
    if made is not None and made["kind"] != "search":  # which a scenario outlives
        raise EditError(
            f"{column.name} holds what the {made['kind']} {made['name']} found, so it can't be {what}; copy it"
        )
    if not (ws.root / column.rel).is_file():
        raise EditError(f"{column.name} is of a project that this one extends: it can't be {what} here; copy it")


def _free(ws: "Workspace", given: object) -> str:
    name = str(given or "").strip()
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        raise EditError("a scenario's name is made of letters, digits, '-', '_' and '.'")
    if name in scenarios.names(ws._loaded().decl.chain):
        raise EditError(f"the project has a scenario {name} already")
    return name


def _free_study(ws: "Workspace", given: object) -> str:
    """A name for a new study. Its runs go to runs/NAME, so a scenario of the same name would share the folder."""
    from ..core.saved import study_runs

    name = str(given or "").strip()
    if not _NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        raise EditError("a study's name is made of letters, digits, '-', '_' and '.'")
    if name in study_cells.names(ws):
        raise EditError(f"the project has a study {name} already")
    folder = runs.run_folder(ws.root, name)
    if name in scenarios.names(ws._loaded().decl.chain) or folder.exists() and not study_runs.is_study(folder):
        raise EditError(f"the study would keep its runs in runs/{name}, which is a scenario's or a run's: another name")
    return name
