"""A scenario that starts from the project changes places with it: what it changes goes into the project's own files, and what the
project had there goes into a scenario that is kept.

    # constants.yaml     # scenarios/2050.yaml          # constants.yaml     # scenarios/today.yaml
    costPerMile: 18.29   constants: {costPerMile: 22}   costPerMile: 22      constants:
    seats: 4                                            seats: 4               costPerMile: 18.29

`promote` does this for each scenario on the way down to the one that it makes the project, and once more in the copy of the
project that a saved run keeps (config/). The lines that a swap is not about stay as they are, and a comment goes with its
number. The kept scenario says the least that gives the old values over the new ones. The coefficients are in `swapped_rows`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from ..core.editing.files import as_was, plain, read, write
from ..core.editing.spec_edits import EditError
from ..core.settings import coefficient_rows, extends, groups, scenarios
from ..core.settings.coefficient_rows import FILE, edited
from ..core.settings.project_settings import ProjectDecl
from ..core.tables import constants as constants_file
from ..core.world.inputs import change_to, changed
from ..core.world.skim_catalog import Scaling, by_name, may_meet
from ..machine.files import insist
from . import scenario_sheet as sheet
from .scenario_merge import HEAD, _named, _names, _number
from .scenario_sheet import COEFFICIENTS, CONSTANTS, DESCRIPTION, FOLDER, INPUTS, OPTIONS, SKIMS, STEPS, TIMES, Column
from .settings import GONE, held, note_at, value_at, with_key, with_note, without_key
from .swap_coefficients import Coefficients

PROJECT = extends.OWN


class Files:
    """The settings files under a folder, as they are written one after another, with what each held before."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.was: dict[Path, bytes | None] = {}  # None for a file that is new

    def text(self, rel: str) -> str:
        """A file's plain text; "" for one that is not there."""
        path = self.folder / rel
        return plain(read(path)) if path.is_file() else ""

    def first(self, rel: str) -> str:
        """The plain text that the file had before the first of these edits."""
        path = self.folder / rel
        return plain((self.was[path] or b"").decode("utf-8")) if path in self.was else self.text(rel)

    def put(self, rel: str, text: str | None) -> None:
        """Write a file's plain text, with its own line ends; None takes the file away."""
        path = self.folder / rel
        now = read(path) if path.is_file() else ""
        self.write(rel, None if text is None else as_was(now, text).encode("utf-8"))

    def write(self, rel: str, data: bytes | None) -> None:
        """Write a file as it is given, or take it away."""
        path = self.folder / rel
        now = path.read_bytes() if path.is_file() else None
        if data != now:
            self.was.setdefault(path, now)
            _store(path, data)

    def back(self) -> None:
        """Put every file back as it was."""
        for path, data in self.was.items():
            _store(path, data)
        self.was.clear()


def _store(path: Path, data: bytes | None) -> None:
    if data is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        write(path, data.decode("utf-8"))
    elif path.exists():
        insist(path.unlink, path.parent)
        if path.parent.name in (FOLDER, coefficient_rows.KEY) and not any(path.parent.iterdir()):
            path.parent.rmdir()


# ---------------------------------------------------------------------- one swap
def swap(files: Files, root: Path, name: str, keep: str = "", follow: Collection[str] = ()) -> None:
    """Make a scenario that starts from the project the project, in the files of a folder: the project's own, or the config/ of a
    run of the project at `root`. keep: the scenario that the project is from then on; "" and nothing of it is kept. follow:
    the scenarios that start from the project afterwards too, on top of its new values."""
    was, its = (ProjectDecl.load(root, files.folder, scenario=one) for one in (None, name))
    if why := outside(files.folder, was):
        raise EditError(why)
    columns = columns_of(files.folder)
    scenario = next(column for column in columns if column.name == name)
    if of := scenario.raw.get(groups.KEY):
        raise EditError(
            f"{name} changes things for a group of people alone ({', '.join(of)}), which only a scenario can: a project is the "
            "same for everybody"
        )
    if scenario.specs:
        models = ", ".join(rel for rel in scenario.specs_files() if rel.endswith(".yaml"))
        raise EditError(
            f"{name} has models of its own ({models}): put those files into the project's packages/ first, in place of the "
            f"ones there, and take specs: out of {scenario.rel}"
        )
    if of := scenario.raw.get(STEPS):
        raise EditError(
            f"{name} finds the shadow prices of {', '.join(map(str, of))} another way: put that under steps: of {PROJECT} first, "
            f"and take steps: out of {scenario.rel}"
        )
    Swap(files, root, scenario, keep, was, its).write()
    if _is_of(scenario, files.folder):
        for rel in (scenario.rel, *(f"{FOLDER}/{f}" for f in sheet._own_files(columns, scenario))):
            files.put(rel, None)
    for column in columns:
        if column.name in (name, keep):  # one of a project that this one extends may be called as the one that is kept
            continue
        below = "" if column.extends == name else column.extends or ("" if column.name in follow else keep)
        if below != column.extends:
            _bring(files, column)
            files.put(column.rel, sheet._starting_from(files.text(column.rel), below))


def columns_of(folder: Path) -> list[Column]:
    """The scenarios of the project in a folder, those of the projects that it extends too."""
    chain = extends.resolve(folder).chain
    found = {name: extends.find(chain, scenarios.shown(name)) for name in scenarios.names(chain)}
    return [Column(name, path, plain(read(path))) for name, path in found.items() if path is not None]


def _is_of(column: Column, folder: Path) -> bool:
    """Whether a scenario is of the project in this folder, and not of one that it extends."""
    return column.path.parent.parent.resolve() == folder.resolve()


def outside(folder: Path, decl: ProjectDecl) -> str:
    """That project.yaml names a CSV of changed rows that is no file of the project, which no scenario could then name; "" when
    it names none."""
    for named in decl.changed_rows:
        own = named.value is None and named.by == str(folder / PROJECT)
        if own and not named.file.is_relative_to(folder.resolve()):
            line = f"{PROJECT}{named.at.removeprefix(named.by)}"
            return f"{line}: {named.file.name} is not in the project's folder: copy it there first"
    return ""


def files_of(column: Column) -> dict[str, bytes]:
    """The file of a scenario with the CSVs and specs that it names, by their paths in a project."""
    names = (column.path.name, *column.beside())
    return {f"{FOLDER}/{n}": f.read_bytes() for n in names if (f := column.path.parent / n).is_file()}


def _bring(files: Files, column: Column) -> None:
    """Copy a scenario of a project that this one extends into this one, with its CSVs."""
    if not _is_of(column, files.folder):
        for rel, data in files_of(column).items():
            if not files.text(rel):
                files.write(rel, data)


@dataclass
class Swap:
    """What one swap writes: the project's new values, and the scenario that keeps the old ones."""

    files: Files
    root: Path
    scenario: Column
    keep: str
    was: ProjectDecl  # the project as it is
    its: ProjectDecl  # the project with the scenario
    said: dict[str, str] = field(default_factory=dict)  # a file -> its text as this leaves it
    kept: str = ""  # the text of the scenario that is kept
    csvs: dict[str, list[tuple[str, str, float]]] = field(default_factory=dict)  # its rows, by the model

    def write(self) -> None:
        self._inputs()
        self._skims()
        self._constants()
        self._options()
        if sheet._mapping(self.scenario.raw, COEFFICIENTS):
            Coefficients(self).write()
        self._descriptions()
        for rel, text in self.said.items():
            self.files.put(rel, text if text.strip() or rel == PROJECT else None)
        if self.keep:
            for model, rows in self.csvs.items():
                rel = f"{FOLDER}/{self.keep}.{model}.csv"
                self.files.put(rel, edited(HEAD, {}, rows))
                self.kept = _named(self.kept, model, Path(rel).name)
            self.files.put(f"{FOLDER}/{self.keep}.yaml", sheet._something(self.kept))

    def text(self, rel: str) -> str:
        return self.said.setdefault(rel, self.files.text(rel))

    def _move(self, rel: str, at: tuple, value: object, old: object, below: object, said: tuple = ()) -> None:
        """A value of the scenario goes to a place in a file of the project, and the one that stood there to the scenario that is
        kept. below: what the projects have that this one extends, which is not said again. said: where the scenarios have it,
        if that is another place. The comment beside a number in the scenario goes with it, and one of the project's own
        stays, as it is about the constant, unless the scenario's takes its place."""
        text, said = self.text(rel), said or at
        mine, theirs = note_at(text, at), note_at(self.scenario.text, said)
        note = theirs or note_at(self.files.first(rel), at)
        if value == below and not note:
            self.said[rel] = without_key(text, at) if value_at(held(text), at) is not GONE else text
        else:
            self.said[rel] = with_note(with_key(text, at, value), at, note)
        if old != value:
            self.kept = with_key(self.kept, said, old)
            self.kept = with_note(self.kept, said, mine) if mine and mine != note else self.kept

    # ------------------------------------------------------------------ all but the coefficients
    def _constants(self) -> None:
        above = self.was.chain[1:]
        parents = constants_file.load(above).values if above else {}
        for name, value in sheet._mapping(self.scenario.raw, CONSTANTS).items():
            now, its = self.was.constants.values[name], parents.get(name, GONE)
            each = value.items() if isinstance(value, dict) else [(None, value)]
            for key, number in each:
                at = (name,) if key is None else (name, key)
                old, below = (
                    x if key is None or not isinstance(x, dict) else x.get(str(key), GONE) for x in (now, its)
                )
                self._move(constants_file.FILE, at, number, old, below, (CONSTANTS, *at))

    def _options(self) -> None:
        for name, value in sheet._mapping(self.scenario.raw, OPTIONS).items():
            if self.keep and name not in self.was.options:
                raise EditError(f"the project has no option {name}, so it can't be kept without it: give it one first")
            below = sheet._mapping(self._parents, OPTIONS).get(name, GONE)
            self._move(PROJECT, (OPTIONS, name), value, self.was.options.get(name), below)

    def _inputs(self) -> None:
        its = sheet._mapping(self.scenario.raw, INPUTS)
        if not its:
            return
        now = self._resolved.get(INPUTS) or {}
        new, below = changed(now, its), self._parents.get(INPUTS) or {}
        own, back = change_to(below, new), change_to(new, now)
        for table in its:
            at, text = (INPUTS, table), self.text(PROJECT)
            if table not in own:
                self.said[PROJECT] = without_key(text, at)
            else:
                self.said[PROJECT] = _noted(with_key(text, at, _entry(own[table])), at, self.scenario.text)
            if table in back:
                self.kept = with_key(self.kept, at, _entry(back[table]))

    def _skims(self) -> None:
        its, now = self.scenario.raw.get(SKIMS), self._resolved.get(SKIMS)
        if its is None:
            return
        old: object = now
        if sheet._without_times(its):
            if self.keep and not sheet._without_times(now):
                raise EditError(
                    f"the project names no skims, so it can't be kept without those of {self.scenario.name}"
                )
            new = its
        else:
            times = times_of(self.its)
            if _names(self.its) is None and (two := met(times)):
                raise EditError(
                    f"the skims are not there yet, so nobody can say which of them are read times what {two[0][0]} says, and "
                    f"which what {two[0][1]} says: get the files first"
                )
            new = _read_times(now, times)
            old = {TIMES: before} if (before := self._times_before()) else now
        text = self.text(PROJECT)
        alike = new == self._parents.get(SKIMS)
        self.said[PROJECT] = without_key(text, (SKIMS,)) if alike else with_key(text, (SKIMS,), new)
        self.kept = with_key(self.kept, (SKIMS,), old)

    def _times_before(self) -> dict[str, float]:
        """What the project read the skims times that the scenario has another number for; {} where nobody can say that by
        their names yet."""
        patterns, was = [str(p) for p in _times(self.scenario.raw.get(SKIMS))], self.was.scaling
        if was is None:
            return dict.fromkeys(patterns, 1)
        if set(patterns) <= was.factors.keys():
            return {p: _number(was.factors[p]) for p in patterns}
        names = _names(self.was)
        if names is None:
            return {}
        given = was.given(names)
        out: dict[str, float] = {}
        for pattern in patterns:
            each = {n: given.get(n, 1.0) for n in Scaling({pattern: 1.0}, "").given(names)}
            out |= {pattern: next(iter(each.values()))} if len(set(each.values())) == 1 else by_name(each)
        return {pattern: _number(x) for pattern, x in out.items()}

    def _descriptions(self) -> None:
        """What the scenario is said to be is what the project is from now on, and the other way round."""
        mine = held(self.text(PROJECT)).get(DESCRIPTION)
        theirs = self.scenario.raw.get(DESCRIPTION) or self.scenario.name
        self.said[PROJECT] = sheet._project_is(self.text(PROJECT), str(theirs))
        if mine and str(mine) != self.keep:
            self.kept = sheet._described(self.kept, str(mine))

    @cached_property
    def _resolved(self) -> dict:
        """project.yaml over those of the projects that this one extends."""
        return extends.resolve(self.files.folder).raw

    @cached_property
    def _parents(self) -> dict:
        """What the projects say that this one extends."""
        chain = self.was.chain
        return extends.resolve(chain[1].folder).raw if len(chain) > 1 else {}


# ---------------------------------------------------------------------- small things
def _noted(text: str, at: tuple, other: str) -> str:
    """The text with the comment that another text has beside the same place, if it has one."""
    note = note_at(other, at)
    return with_note(text, at, note) if note else text


def _entry(entry: Any) -> Any:
    """An entry of inputs: as it is written: the file alone where it says nothing else."""
    return entry[FILE] if isinstance(entry, dict) and set(entry) == {FILE} else entry


def times_of(decl: ProjectDecl) -> dict[str, float]:
    """What the skims are read times, as the times: of one file, the nearest pattern last. A 1 changes nothing, but where it is laid
    over another pattern that a skim may fit too, while nobody can say yet which skims there are."""
    if decl.scaling is None:
        return {}
    times = decl.scaling.in_one(names := _names(decl))
    over = {q for _, q in met(times)} if names is None else set()
    return {pattern: x for pattern, x in times.items() if x != 1 or pattern in over}


def met(times: Mapping[str, float]) -> list[tuple[str, str]]:
    """The patterns of other numbers that one skim may fit, two by two, each with the one that is laid over it."""
    each = list(times.items())
    return [(p, q) for i, (q, y) in enumerate(each) for p, x in each[:i] if x != y and may_meet(p, q)]


def _times(skims: object) -> dict:
    return sheet._mapping_of(value_at({SKIMS: skims}, sheet._times_at(skims)))


def _read_times(skims: object, times: dict[str, float]) -> object:
    """skims: with these numbers that its stores are read times."""
    stores, said = sheet._without_times(skims), {pattern: _number(x) for pattern, x in times.items()}
    if isinstance(skims, dict):
        return {**stores[0], **({TIMES: said} if said else {})}
    whole = [*stores, *([{TIMES: said}] if said else [])]
    return whole[0] if len(whole) == 1 and not isinstance(skims, list) else whole
