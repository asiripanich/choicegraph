"""The coefficients of a scenario that changes places with the project (`swapped`), number by number.

    # project.yaml                       # scenarios/2050.yaml         # project.yaml                       # scenarios/today.yaml
    coefficients:                        coefficients:                 coefficients:                        coefficients:
      tour_mode:                           tour_mode:                    tour_mode:                           tour_mode:
        b_cost: -0.3  # from the survey      b_cost: -0.25                 b_cost: -0.25  # from the survey     b_cost: -0.3
                                             asc[*/bus]: 0.4               asc[*/bus]: 0.4                      asc[*/bus]: 0.1

The project gets the scenario's lines and the rows of its CSVs, and loses its own that gave the same numbers. The scenario that is kept
gets the numbers that the project had: one line where a line stands for just these, a line each for a few others, and else the rows
of a CSV. A run's copy of the project has no such lines: its packages' CSVs hold the rows, as those of a new run do.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.choices.coefficient_changes import nearest, numbers_of
from ..core.editing.files import plain, read
from ..core.settings import coefficient_rows, extends
from ..core.settings.coefficient_rows import FILE, MANY, Cell, Given, Named, each_row, edited
from ..core.settings.project_settings import ProjectDecl
from ..engine import ANY, KEY_SEP, index_patterns, load_coefficients
from ..errors import SpecError
from . import scenario_sheet as sheet
from .scenario_merge import Place, _named, _number, _open, _places
from .scenario_sheet import COEFFICIENTS
from .settings import held, note_at, value_at, with_key, with_note, without_key

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl
    from .swap_with_project import Swap

PROJECT = extends.OWN


class Coefficients:
    """Those of one swap."""

    def __init__(self, swap: "Swap") -> None:
        self.swap = swap
        self.was, self.its = swap.was, swap.its

    def write(self) -> None:
        if self.swap.files.folder.resolve() == self.swap.root.resolve():
            self._lines()
            self._kept()
            return
        self._kept()  # first: it reads the numbers that the copy of a run has in its packages, where the new ones go
        for package in self.packages:
            for rel, file in package.changed.items():
                self.swap.files.write(f"packages/{package.name}/{rel.as_posix()}", file.read_bytes())

    # ------------------------------------------------------------------ in the project
    def _lines(self) -> None:
        """project.yaml with the scenario's lines, and without its own whose numbers these give. A line that both have keeps its
        place, and the comment that it has there."""
        said, text = self.swap.said, self.swap.text
        new = [line for line in self.theirs if any(self.below(place) != x for place, x in line.numbers.items())]
        gone = [
            (line, [part for part in line.parts if all(place in self.after for place in part)]) for line in self.own
        ]
        for line, parts in gone:
            if line.named.value is None and parts:
                rel, rows = (
                    self._rel(line),
                    {coefficient_rows.row(g.name, g.index) for g, its in line.rows if its in parts},
                )
                said[rel] = coefficient_rows.without(text(rel), rows) or ""
        for line in new:
            self._in(line)
        for line, parts in gone:
            if line.named.value is None:
                left = text(self._rel(line)).strip()
                said[PROJECT] = text(PROJECT) if left else _without_csv(text(PROJECT), line.model)
            elif parts and all(line.at != other.at for other in new):
                said[PROJECT] = without_key(text(PROJECT), line.at)

    def _in(self, line: "_Line") -> None:
        """A line of the scenario, or the rows of its CSV."""
        said, text = self.swap.said, self.swap.text
        if line.named.value is not None:
            raw, note = value_at(self.swap.scenario.raw, line.at), note_at(self.swap.scenario.text, line.at)
            now = with_key(_open(text(PROJECT), line.model), line.at, raw)
            said[PROJECT] = with_note(now, line.at, note) if note else now
            return
        given = value_at(held(text(PROJECT)), line.at[:2])
        rel = given.get(FILE) if isinstance(given, dict) else given
        if isinstance(rel, str) and text(rel).strip():
            said[rel] = edited(text(rel), {}, [(g.name, g.index, g.value) for g, _ in line.rows])
            return
        if not isinstance(rel, str):
            rel, k = f"{COEFFICIENTS}/{line.model}.csv", 1
            while text(rel).strip():  # another's
                rel, k = f"{COEFFICIENTS}/{line.model}_{k + 1}.csv", k + 1
            said[PROJECT] = _named(text(PROJECT), line.model, rel)
        said[rel] = plain(read(line.named.file))

    def _rel(self, line: "_Line") -> str:
        return line.named.file.relative_to(self.swap.files.folder.resolve()).as_posix()

    # ------------------------------------------------------------------ in the scenario that is kept
    def _kept(self) -> None:
        """The numbers that the project had, where the scenario's are others."""
        old: dict[str, dict[str, dict[Place, float]]] = {}  # model -> the name of a coefficient -> its numbers
        for line in self.theirs:
            for place, name in line.names.items():
                if (x := self.before(place)) != self.after[place]:
                    old.setdefault(line.model, {}).setdefault(name, {})[place] = x
        for model, names in old.items():
            lines: dict[str, float] = {}
            rows: list[tuple[str, tuple[str, ...], float]] = []
            for name, numbers in names.items():
                if what := self._one_line(model, name, numbers):
                    lines[what] = next(iter(numbers.values()))
                else:
                    rows += [(name, place[-1], x) for place, x in numbers.items()]
            if len(lines) + len(rows) <= MANY and not any(ANY in keys for _, keys, _ in rows):
                lines |= {sheet._keyed(name, KEY_SEP.join(keys) or None): x for name, keys, x in rows}
                rows = []
            for what, x in lines.items():
                self._keep((COEFFICIENTS, model, what), x)
            if rows:
                self.swap.csvs[model] = [(name, KEY_SEP.join(keys), x) for name, keys, x in rows]

    def _keep(self, at: tuple, x: float) -> None:
        """A line of the scenario that is kept, with the comment that project.yaml had beside it and has not any more."""
        kept, note = with_key(self.swap.kept, at, _number(x)), note_at(self.swap.files.text(PROJECT), at)
        gone = note and note != note_at(self.swap.text(PROJECT), at)
        self.swap.kept = with_note(kept, at, note) if gone else kept

    def _one_line(self, model: str, name: str, numbers: dict[Place, float]) -> str:
        """What stands for just these numbers in the project as it is from now on, such as asc[*/bus]; "" where nothing does, or
        they are not one number."""
        every = [place[-1] for place in numbers]
        if len(set(numbers.values())) > 1 or len(set(map(len, every))) > 1:
            return ""
        keys = [its[0] if len(set(its)) == 1 else ANY for its in zip(*every)]
        what = sheet._keyed(name, KEY_SEP.join(keys) or None)
        try:
            found = coefficient_rows._over(Named(model, Path(PROJECT), "", 0, (what, 0.0)), self._cells(model))
        except SpecError:  # a name alone that has several rows
            return ""
        its = {
            (c.package, c.file, c.name.rpartition(".")[2], keys)
            for c in found
            for index in c.rows
            for keys in index_patterns(index)
        }
        return what if its == numbers.keys() else ""

    def _cells(self, model: str) -> list[Cell]:
        """Every number of a model as the project has them from now on."""
        packages = (self.its.with_named(package) for package in self.packages)
        return [
            c for p in packages if any(s.label == model for s in p.models) for c in coefficient_rows.cells(p, model)
        ]

    # ------------------------------------------------------------------ the lines there are
    @cached_property
    def packages(self) -> list["PackageDecl"]:
        return [self.its.load_package(name) for name in self.its.packages]

    @cached_property
    def _by(self) -> dict[str, list["_Line"]]:
        lines: dict[Named, list[tuple[Given, list[Place]]]] = {}
        for package in self.packages:
            for g in each_row(self.its.coefficient_rows, self.its.with_named(package)):
                lines.setdefault(g.named, []).append((g, _places(package.name, g)))
        out: dict[str, list[_Line]] = {}
        for named, rows in lines.items():
            out.setdefault(named.by, []).append(_Line(named, rows))
        return out

    @property
    def top(self) -> str:
        """How the project's own lines are told from those of the projects that it extends (Named.by)."""
        return str(self.swap.files.folder / PROJECT)

    @property
    def own(self) -> list["_Line"]:
        """The lines of the project's own."""
        return self._by.get(self.top, [])

    @property
    def theirs(self) -> list["_Line"]:
        """The lines of the scenario."""
        return self._by.get(self.swap.scenario.rel, [])

    @cached_property
    def after(self) -> dict[Place, float]:
        """What the scenario makes of the numbers that it changes."""
        return {place: x for line in self.theirs for place, x in line.numbers.items()}

    @cached_property
    def before(self) -> "_Numbers":
        """What the project has for a number."""
        return _Numbers(self.was)

    @cached_property
    def below(self) -> "_Numbers":
        """What it would have without lines of its own."""
        return _Numbers(replace(self.was, changed_rows=[n for n in self.was.changed_rows if n.by != self.top]))


@dataclass(frozen=True)
class _Line:
    """A line of a `coefficients:`, a value or a CSV of changed rows, with the numbers that it gives."""

    named: Named
    rows: list[tuple[Given, list[Place]]]

    @property
    def model(self) -> str:
        return self.named.model

    @property
    def at(self) -> tuple:
        """Where it stands in the file."""
        return (COEFFICIENTS, self.model, FILE if self.named.value is None else self.named.value[0])

    @property
    def parts(self) -> list[list[Place]]:
        """The numbers that can only go together: all of a value's, those of each row of a CSV."""
        each = [places for _, places in self.rows]
        return each if self.named.value is None else [[place for places in each for place in places]]

    @cached_property
    def numbers(self) -> dict[Place, float]:
        return {place: g.value for g, places in self.rows for place in places}

    @cached_property
    def names(self) -> dict[Place, str]:
        """What a line for a number of its own calls the coefficient."""
        return {place: g.name for g, places in self.rows for place in places}


class _Numbers:
    """The coefficients of a project, asked for one by one."""

    def __init__(self, decl: ProjectDecl) -> None:
        self.decl = decl
        self.packages: dict[str, "PackageDecl"] = {}
        self.of: dict[tuple[str, Path], dict[str, dict[tuple[str, ...], float]]] = {}

    def __call__(self, place: Place) -> float:
        """A number, 0 where no row is for it."""
        name, file, coefficient, keys = place
        if (name, file) not in self.of:
            if name not in self.packages:
                self.packages[name] = self.decl.load_package(name)
            path = self.packages[name].changed.get(file) or self.packages[name].find(file)
            assert path is not None
            self.of[name, file] = numbers_of(load_coefficients(path))
        its = self.of[name, file].get(coefficient, {})
        return its[keys] if keys in its else nearest(its, keys) or 0.0


def _without_csv(text: str, model: str) -> str:
    """The text without the CSV of changed rows that it names for a model."""
    given = value_at(held(text), (COEFFICIENTS, model))
    return without_key(text, (COEFFICIENTS, model, FILE) if isinstance(given, dict) else (COEFFICIENTS, model))
