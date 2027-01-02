"""A scenario that goes, while those that start from it stay with the numbers that they have: what it changes is written into
the file of each of them, which then starts from where that one did.

    # scenarios/2050.yaml, which goes          # scenarios/2050_dearer_driving.yaml, before      # and after
    inputs: {zones: 2050/land_use}             extends: 2050                                     constants: {costPerMile: 30}
    constants: {costPerMile: 22}               constants: {costPerMile: 30}                      inputs: {zones: 2050/land_use}

The lines of a scenario that stays are left as they are, and what it says itself is not written again. A line that stands for
several numbers, of which it changes some, is written as the numbers that are left. The rows of a CSV of coefficients go to
the scenario's own CSV, or to a copy that is called as the scenario is. Where the two would not give the same coefficients in
one file, as a pattern of one stands for other numbers without the other, all of them are written as the rows of a CSV.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing.files import plain, read
from ..core.packages.step_changes import combine, label_of
from ..core.settings import extends, groups
from ..core.settings.coefficient_rows import FILE, Given, Named, each_row, edited, parse
from ..core.settings.project_settings import ProjectDecl
from ..core.world.inputs import change_to, changed
from ..core.world.skim_catalog import Scaling, held_skims, store_folders
from ..engine import KEY_SEP, index_patterns
from ..errors import SpecError
from . import scenario_files, scenario_sheet as sheet
from .scenario_sheet import COEFFICIENTS, CONSTANTS, FOLDER, INPUTS, OPTIONS, SKIMS, STEPS, TIMES, Column
from .settings import GONE, held, note_at, value_at, with_key, with_note, without_key

if TYPE_CHECKING:
    from ..core.editing.spec_edits import Change
    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace

Place = tuple[str, Path, str, tuple[str, ...]]  # one number: a package, its file, the name there and the keys of a row
HEAD = "name,index,value\n"


def with_the_changes_of(ws: "Workspace", gone: Column, child: Column, changes: "list[Change]") -> "list[Change]":
    """These changes, and those that write what a scenario changes into one that starts from it."""
    changes = [*changes, *(c for c in sheet._copied(ws, child) if all(c.path != d.path for d in changes))]
    decl = ProjectDecl.load(ws.root, flow=ws.flow, scenario=child.name)
    text = sheet._text_there(changes, ws.root / child.rel)
    text = sheet._starting_from(text, gone.extends)
    text = _values(text, gone)
    text = _tables(ws, text, gone, decl)
    text = _skims(text, gone, child, decl)
    text = _groups(text, gone, decl)
    text = _steps(text, gone, child)
    text, changes = _specs(ws, text, gone, child, changes)
    csvs = {f"{FOLDER}/{f}": sheet._text_there(changes, ws.root / FOLDER / f) for f in child.csvs().values()}
    text = _coefficients(ws, text, gone, child, decl, csvs)
    for rel, said in {**csvs, child.rel: sheet._something(text)}.items():
        changes = sheet._put(ws, changes, rel, lambda _, said=said: said)  # type: ignore[misc]
    return changes


def _say(text: str, gone: Column, path: tuple, value: Any) -> str:
    """The text with a value that the other scenario has at the same place, and the comment beside it there."""
    text = with_key(text, path, value)
    note = note_at(gone.text, path)
    return with_note(text, path, note) if note else text


def _values(text: str, gone: Column) -> str:
    """The constants and the options, a table of numbers by its keys."""
    for part in (CONSTANTS, OPTIONS):
        for name, value in sheet._mapping(gone.raw, part).items():
            mine = value_at(held(text), (part, name))
            if not isinstance(value, dict) or mine is not GONE and not isinstance(mine, dict):
                text = _say(text, gone, (part, name), value) if mine is GONE else text
                continue
            have = {str(key) for key in sheet._mapping_of(mine)}
            for key, number in value.items():
                text = text if str(key) in have else with_key(text, (part, name, key), number)
    return text


def _tables(ws: "Workspace", text: str, gone: Column, decl: ProjectDecl) -> str:
    """The files of the tables, and what else the entries say."""
    if not (its := sheet._mapping(gone.raw, INPUTS)):
        return text
    raw = extends.resolve(ws.root).raw.get("inputs") or {}
    before = ProjectDecl.load(ws.root, flow=ws.flow, scenario=gone.extends).scenario if gone.extends else None
    below = changed(raw, before.inputs) if before is not None else raw
    assert decl.scenario is not None
    wanted = change_to(below, changed(raw, decl.scenario.inputs))
    for table in its:
        if table in wanted:
            entry = wanted[table]
            only = isinstance(entry, dict) and set(entry) == {FILE}
            if value_at(held(text), (INPUTS, table)) is GONE:
                text = _say(text, gone, (INPUTS, table), entry[FILE] if only else entry)
            else:
                text = with_key(text, (INPUTS, table), entry[FILE] if only else entry)
    return text


def _skims(text: str, gone: Column, child: Column, decl: ProjectDecl) -> str:
    """The skim files, unless the scenario names its own, and what they are read times."""
    theirs, mine = gone.raw.get(SKIMS), child.raw.get(SKIMS)
    if theirs is None or sheet._without_times(mine):  # the numbers go with the files that they were for
        return text
    stores = sheet._without_times(theirs)
    times = Scaling(_times(mine), child.rel, Scaling(_times(theirs), gone.rel)).in_one(_names(decl))
    whole = [*stores, *([{TIMES: times}] if times else [])]
    return with_key(text, (SKIMS,), whole[0] if len(whole) == 1 else whole)


def _specs(
    ws: "Workspace", text: str, gone: Column, child: Column, changes: "list[Change]"
) -> "tuple[str, list[Change]]":
    """The models of its own, beside those that the other scenario has itself."""
    mine = child.specs_files()
    more = {rel: file for rel, file in gone.specs_files().items() if rel not in mine}
    if not more:
        return text, changes
    folder = child.specs or sheet._called(gone, child.name, gone.specs)
    for rel, file in more.items():
        changes = sheet._put(ws, changes, f"{FOLDER}/{folder}/{rel}", lambda _, file=file: plain(read(file)))  # type: ignore[misc]
    return with_key(text, (sheet.SPECS,), folder), changes


def _groups(text: str, gone: Column, decl: ProjectDecl) -> str:
    """What changes for a group of people, with what the scenario itself says of the group over it."""
    assert decl.scenario is not None
    both = groups.written(decl.scenario.groups, _names(decl))
    for name in sheet._mapping(gone.raw, groups.KEY):
        text = with_key(text, (groups.KEY, name), both[name])
    return text


def _steps(text: str, gone: Column, child: Column) -> str:
    """How shadow prices are found, with what the scenario itself says of it over that."""
    mine = {label_of(str(step)): step for step in sheet._mapping(child.raw, STEPS)}
    for step, change in sheet._mapping(gone.raw, STEPS).items():
        name = mine.get(label_of(str(step)), step)
        own = {name: child.raw[STEPS][name]} if name in sheet._mapping(child.raw, STEPS) else {}
        text = with_key(text, (STEPS, name), combine({name: change}, own)[name])
    return text


def _times(skims: object) -> dict[str, float]:
    return {str(k): v for k, v in sheet._mapping_of(value_at({SKIMS: skims}, sheet._times_at(skims))).items()}


def _names(decl: ProjectDecl) -> set[str] | None:
    """The skims that a run reads; None where nobody can say, as before their files are there."""
    try:
        return held_skims(store_folders(decl.skims, decl.root, decl.options))
    except (SpecError, OSError, ValueError, KeyError):  # no run has made the stores yet
        its = None if any(small for *_, small in decl.skims) else scenario_files.matrices(decl, decl.skims)
        return None if its is None else {skim for skim, _ in its}


# ---------------------------------------------------------------------- the coefficients
@dataclass
class _Both:
    """The coefficients of a scenario that goes and of one that starts from it, as a run of the second reads them."""

    ws: "Workspace"
    gone: Column
    child: Column
    decl: ProjectDecl  # the project with the second
    csvs: dict[str, str]  # the CSVs that this writes: {file: its text}

    @cached_property
    def packages(self) -> list["PackageDecl"]:
        return [self.decl.load_package(name) for name in self.decl.packages]

    @cached_property
    def rows(self) -> list[tuple[Place, Given]]:
        """What the two say, in the order it applies, number by number."""
        each = self.decl.scenario_rows(self.packages)
        by = {self.gone.rel, self.child.rel}
        return [(place, g) for package, g in each if g.named.by in by for place in _places(package, g)]

    def text(self, rel: str) -> str:
        """The text of a CSV as this leaves it, or as it is."""
        return self.csvs[rel] if rel in self.csvs else plain(read(self.ws.root / rel))

    # ------------------------------------------------------------------ entry by entry
    def beside_its_own(self, text: str) -> str:
        """The text with the entries of the one that goes, as they are written there, but for the numbers that the other has
        itself."""
        mine = {place for place, g in self.rows if g.named.by == self.child.rel}
        each: dict[Named, dict[tuple[str, str], list[tuple[Place, Given]]]] = {}
        for place, g in self.rows:
            if g.named.by == self.gone.rel:
                each.setdefault(g.named, {}).setdefault((g.name, g.index), []).append((place, g))
        for named, its in each.items():
            left: dict[tuple[str, str], float] = {}  # a row of low|high/bus stays one, unless one of the two goes
            for (name, index), places in its.items():
                free = [(place, g.value) for place, g in places if place not in mine]
                whole = len(free) == len(places)
                left |= {(name, index if whole else KEY_SEP.join(keys)): value for (*_, keys), value in free}
            all_ = left.keys() == its.keys()
            if left and named.value is None:
                text = self._with_rows(text, named.model, left, plain(read(named.file)) if all_ else "")
            elif left:
                at = (COEFFICIENTS, named.model)
                text = _open(text, named.model)
                if all_ and named.value is not None:
                    name = named.value[0]
                    text = _say(text, self.gone, (*at, name), value_at(self.gone.raw, (*at, name)))
                    continue
                for (name, index), value in left.items():
                    text = with_key(text, (*at, sheet._keyed(name, index or None)), _number(value))
        return text

    def _with_rows(self, text: str, model: str, left: dict[tuple[str, str], float], whole: str) -> str:
        """The text with rows of a CSV: in the scenario's own of this model, or in a new one, which is `whole` if that is
        given."""
        own = self.child.csvs().get(model)
        rel = f"{FOLDER}/{own or sheet._called(self.gone, self.child.name, self.gone.csvs()[model])}"
        if own is None and whole and rel not in self.csvs:
            self.csvs[rel] = whole
        else:
            before = self.text(rel) if own or rel in self.csvs else HEAD
            self.csvs[rel] = edited(before, {}, [(name, index, value) for (name, index), value in left.items()])
        return text if own else _named(text, model, rel)

    # ------------------------------------------------------------------ number by number
    def as_rows(self, text: str) -> str:
        """The text with a CSV for each model, of every number that the two change."""
        last: dict[Place, Given] = dict(self.rows)
        self.csvs.clear()
        text = without_key(text, (COEFFICIENTS,))
        rows: dict[str, list[tuple[str, str, float]]] = {}
        for (*_, keys), g in last.items():
            rows.setdefault(g.named.model, []).append((g.name, KEY_SEP.join(keys), g.value))
        for model, its in rows.items():
            rel = f"{FOLDER}/{self.child.csvs().get(model) or f'{self.child.name}.{model}.csv'}"
            self.csvs[rel] = edited(self.csvs.get(rel, HEAD), {}, its)
            text = _named(text, model, rel)
        return text

    def as_it_was(self, text: str) -> bool:
        """Whether the text gives every number that the two gave: a value that stands for several, such as asc[*], stands for
        those that the rows below it have, which may be others now."""
        root, own = self.ws.root, self.child.rel
        below = [n for n in self.decl.coefficient_rows if n.by not in (self.gone.rel, own)]
        new = parse(held(text).get(COEFFICIENTS) or {}, root / own, own, lambda _, file: root / FOLDER / file, text)
        said = {root / rel: its for rel, its in self.csvs.items()}
        out: dict[Place, float] = {}
        try:
            for pkg in self.packages:
                for g in each_row([*below, *new], self.decl.with_named(pkg), said):
                    places = _places(pkg.name, g) if g.named.by == own else []
                    if any(place in out for place in places):
                        return False
                    out |= dict.fromkeys(places, g.value)
        except SpecError:
            return False
        return out == {place: g.value for place, g in self.rows}


def _coefficients(
    ws: "Workspace", text: str, gone: Column, child: Column, decl: ProjectDecl, csvs: dict[str, str]
) -> str:
    """The text with the coefficients. csvs: those that the scenario names and this project does not have yet, and then those
    that this writes."""
    if not sheet._mapping(gone.raw, COEFFICIENTS):
        return text
    both = _Both(ws, gone, child, decl, csvs)
    after = both.beside_its_own(text)
    return after if both.as_it_was(after) else both.as_rows(text)


def _places(package: str, g: Given) -> list[Place]:
    """The numbers that a row gives: low|high/bus gives two."""
    return [(package, g.file, g.row[0], keys) for keys in index_patterns(g.index)]


def _number(value: float) -> float | int:
    return int(value) if value.is_integer() else value


def _named(text: str, model: str, rel: str) -> str:
    """The text with a CSV of changed rows for a model, beside the values that it gives the model."""
    at, file = (COEFFICIENTS, model), rel.removeprefix(f"{FOLDER}/")
    there = isinstance(value_at(held(text), at), dict)
    return with_key(text, (*at, FILE), file) if there else with_key(text, at, file)


def _open(text: str, model: str) -> str:
    """The text with a place for a value beside the CSV that it may name for the model."""
    file = value_at(held(text), (COEFFICIENTS, model))
    return with_key(text, (COEFFICIENTS, model), {FILE: file}, block=False) if isinstance(file, str) else text
