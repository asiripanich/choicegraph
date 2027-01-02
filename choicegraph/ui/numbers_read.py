"""What a run of each scenario reads: the constants, the options, the files, what the skims are read times, and the coefficients. A
move of values from one settings file to another leaves all of it as it was.

    was = every(root, folder, ["2050"])                          # {a scenario, or "" for the project: what its run reads}
    ...                                                          # 2050 becomes the project, and the project is today
    settle(files, root, {"": was["2050"], "today": was[""]})

`settle` compares the two, and gives a scenario the rows of coefficients that it needs besides. It may need some where each value has
gone to its place:

    # the model's own CSV      # 2050 adds a row, which the project has then      # so today says it too
    asc,*/bus,-0.1             asc,low/bus,3                                      asc,low/bus,-0.1

A key reads the most specific row that fits it, and a scenario can't take a row away. A value that stands for every number of a name
(asc[*/bus]) stands for the new row as well, and where a file would then give a number twice, what it says of that model becomes the
rows of a CSV.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from ..core.choices.coefficient_changes import nearest, numbers_of
from ..core.editing.spec_edits import EditError
from ..core.settings import coefficient_rows, scenarios
from ..core.settings.coefficient_rows import FILE, edited
from ..core.settings.project_settings import ProjectDecl
from ..engine import ANY, KEY_SEP, _covers, load_coefficients
from ..errors import SpecError
from . import scenario_sheet as sheet
from .scenario_merge import HEAD, Place, _named, _names
from .scenario_sheet import COEFFICIENTS, CONSTANTS, FOLDER, INPUTS, OPTIONS, SKIMS
from .settings import held, value_at, without_key
from .swap_with_project import PROJECT, Files, columns_of, met, times_of

Keys = tuple[str, ...]
# the number of each key that a coefficients file has a row for, by the coefficient
Table = dict[str, dict[Keys, float]]
Spot = tuple[str, Path]  # a package, and a coefficients file by its path in it


@dataclass(frozen=True)
class Read:
    """What a run reads."""

    values: Mapping[str, object]  # all but the coefficients, by their heading in the file
    tables: dict[Spot, Table]  # each coefficients file that one of the scenarios changes, or the project


def every(root: Path, folder: Path, names: Iterable[str]) -> dict[str, Read]:
    """What a run of the project reads (""), and one of each of these scenarios, by the settings files in a folder."""
    loaded = {name: _Loaded(root, folder, name) for name in ("", *names)}
    spots = dict.fromkeys(spot for one in loaded.values() for spot in one.changed)
    return {name: one.read(spots) for name, one in loaded.items()}


def settle(files: Files, root: Path, wanted: Mapping[str, Read]) -> None:
    """Have these scenarios, and the project (""), read what they are to read, each before those that start from it. An error says
    which one would not."""
    for name in ("", *(column.name for column, _ in sheet._as_a_tree(columns_of(files.folder)))):
        if name in wanted:
            _Own(files, root, name).settle(wanted[name])


class _Loaded:
    """The project in a folder, as a run of a scenario loads it."""

    def __init__(self, root: Path, folder: Path, name: str) -> None:
        self.decl = ProjectDecl.load(root, folder, scenario=name or None)
        self.packages = {package: self.decl.load_package(package) for package in self.decl.packages}

    @property
    def changed(self) -> list[Spot]:
        return [(name, file) for name, package in self.packages.items() for file in package.changed]

    def read(self, spots: Iterable[Spot]) -> Read:
        decl, times = self.decl, (dict[str, float](), list[tuple[str, str]]())
        if decl.scaling is not None and (names := _names(decl)) is not None:
            times = decl.scaling.within(names), []
        elif decl.scaling is not None:  # by the patterns, and which of two holds
            times = (said := times_of(decl)), sorted(met(said))
        values = {
            CONSTANTS: decl.constants.values,
            OPTIONS: decl.options,
            INPUTS: decl.inputs,
            SKIMS: (decl.skims, times),
        }
        return Read(values, {spot: self._table(*spot) for spot in spots})

    def _table(self, package: str, file: Path) -> Table:
        path = self.packages[package].changed.get(file) or self.packages[package].find(file)
        return {} if path is None else numbers_of(load_coefficients(path))

    def called(self, package: str, file: Path) -> dict[str, tuple[str, str]]:
        """What `coefficients:` calls each coefficient of a file: the model that reads it, and its name there. That has logsum.NAME.
        in front, or sample., where the model reads the file for that alone."""
        pkg = self.decl.with_named(self.packages[package])
        models = list(dict.fromkeys(step.label for step in pkg.models))
        out: dict[str, tuple[str, str]] = {}
        for model in [m for m in models if file in coefficient_rows.files(pkg, m)] or models:
            for cell in coefficient_rows.cells(pkg, model):
                if cell.file == file:
                    out.setdefault(cell.name.rpartition(".")[2], (model, cell.name))
        return out


@dataclass(frozen=True)
class _Own:
    """The coefficients that a scenario's file says, or project.yaml (name "")."""

    files: Files
    root: Path
    name: str

    @property
    def rel(self) -> str:
        return scenarios.shown(self.name) if self.name else PROJECT

    def settle(self, wanted: Read) -> None:
        why = ""
        # as it is, with rows more, without the models that this leaves unreadable, with their rows, and to check
        for _ in range(5):
            try:
                loaded = _Loaded(self.root, self.files.folder, self.name)
            except SpecError as exc:
                why = str(exc)
                if not (models := self._unreadable()):
                    break
                self._take_out(models)
                continue
            now, why = loaded.read(wanted.tables), ""
            if other := next((what for what, value in wanted.values.items() if now.values[what] != value), ""):
                why = f"it would have other {other}"
                break
            more = {
                (*spot, name, keys): x
                for spot, table in wanted.tables.items()
                for (name, keys), x in rows_more(now.tables[spot], table).items()
            }
            if not more:
                return
            why = "it would have other coefficients"
            self._add(loaded, more)
        raise EditError(f"{self.name or 'the project'} can't keep its numbers: {why}")

    # ------------------------------------------------------------------ rows more
    def _add(self, loaded: _Loaded, more: dict[Place, float]) -> None:
        """The file with these rows in the CSV that it names for the model, or in a new one."""
        text = self.files.text(self.rel)
        rows: dict[str, list[tuple[str, str, float]]] = {}
        for (package, file, name, keys), x in more.items():
            model, called = loaded.called(package, file)[name]
            rows.setdefault(model, []).append((called, KEY_SEP.join(keys), x))
        for model, its in rows.items():
            old = self._csv(text, model)
            before = HEAD if old is None else self.files.text(old)
            if old is None or old in self._named_by_others():
                old = self._new_csv(model)
                text = _named(text, model, old)
            self.files.put(old, edited(before, {}, its))
        self.files.put(self.rel, sheet._something(text) if self.name else text)

    def _csv(self, text: str, model: str) -> str | None:
        """The CSV of changed rows that a text of the file names for a model, by its path from the project's folder."""
        given = value_at(held(text), (COEFFICIENTS, model))
        file = given.get(FILE) if isinstance(given, dict) else given
        return None if not isinstance(file, str) else f"{FOLDER}/{file}" if self.name else file

    def _named_by_others(self) -> set[str]:
        """The CSVs that another scenario names."""
        return {
            f"{FOLDER}/{f}" for c in columns_of(self.files.folder) if c.name != self.name for f in c.csvs().values()
        }

    def _new_csv(self, model: str) -> str:
        whole, k = f"{FOLDER}/{self.name}.{model}" if self.name else f"{COEFFICIENTS}/{model}", 1
        while (self.files.folder / (rel := f"{whole}{f'_{k}' if k > 1 else ''}.csv")).exists():
            k += 1
        return rel

    # ------------------------------------------------------------------ models anew
    def _unreadable(self) -> list[str]:
        """The models of which the file says what can't be read any more: each that can't by itself, or all where two of them give
        the same number. None where the fault is not here."""
        decl = ProjectDecl.load(self.root, self.files.folder, scenario=self.name or None)
        mine = self.rel if self.name else str(self.files.folder / PROJECT)
        models = list(dict.fromkeys(named.model for named in decl.coefficient_rows if named.by == mine))

        def can_be_read(those: Collection[str]) -> bool:
            def of(rows: coefficient_rows.Rows) -> coefficient_rows.Rows:
                return [named for named in rows if named.by != mine or named.model in those]

            scenario = None if decl.scenario is None else replace(decl.scenario, rows=of(decl.scenario.rows))
            less = replace(decl, changed_rows=of(decl.changed_rows), scenario=scenario)
            try:
                return bool([less.load_package(package) for package in less.packages])
            except SpecError:
                return False

        if not can_be_read(()):
            return []
        return [model for model in models if not can_be_read((model,))] or models

    def _take_out(self, models: Iterable[str]) -> None:
        """The file without what it says of these models, and without the CSVs that it alone named for them."""
        text = self.files.text(self.rel)
        csvs = [csv for model in models if (csv := self._csv(text, model)) is not None]
        for model in models:
            text = without_key(text, (COEFFICIENTS, model))
        self.files.put(self.rel, sheet._something(text) if self.name else text)
        left = self._named_by_others() | {self._csv(text, model) for model in sheet._mapping(held(text), COEFFICIENTS)}
        for csv in csvs:
            if csv not in left:
                self.files.put(csv, None)


# ---------------------------------------------------------------------- two tables of a coefficients file
def rows_more(now: Table, was: Table) -> dict[tuple[str, Keys], float]:
    """The rows that a coefficients file needs besides those that it has now, to give each key the number that it had. Where no row is
    for a key, the term is not there, which is what 0 makes of it."""
    out: dict[tuple[str, Keys], float] = {}
    for name in dict.fromkeys([*was, *now]):
        old, new = was.get(name, {}), dict(now.get(name, {}))
        if old == new:
            continue
        # those for most keys first
        for keys in sorted(_met({*old, *new}), key=lambda k: (k != (ANY,), -k.count(ANY), k)):
            x = _given(old, keys)
            if x is not None and x != _given(new, keys):
                new[keys] = out[name, keys] = x
    return out


def _given(rows: Mapping[Keys, float], keys: Keys) -> float | None:
    """The number that a key reads, 0 where no row is for it; None where two are as specific and differ, which check refuses."""
    if keys in rows:
        return rows[keys]
    return nearest(dict(rows), keys) if any(_covers(row, keys) for row in rows) else 0.0


def _met(rows: Collection[Keys]) -> set[Keys]:
    """The rows, and what two of them that have a * are both for (mid/bus for mid/* and */bus): the keys that may read another row
    each than the one beside it."""
    out, wild = set(rows), [row for row in rows if ANY in row]
    for one in wild:  # which grows
        for other in wild[: wild.index(one)]:
            if len(one) == len(other) and all(x == y or ANY in (x, y) for x, y in zip(one, other)):
                both = tuple(y if x == ANY else x for x, y in zip(one, other))
                if both not in out:
                    out.add(both)
                    wild += [both] if ANY in both else []
    return out
