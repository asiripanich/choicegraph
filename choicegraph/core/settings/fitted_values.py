"""Values that a calibration or an estimation found: the scenario that holds them until they are accepted (`Held`), and
their way into the project's own files (`Edits`), which `--accept` of both commands is.

A value is changed where it stands (`Edits.cells`): in project.yaml or the CSV of changed rows that it names, when its
`coefficients:` gives the value, else in the model's own CSV when that is in the project's folder, so that the numbers
beside a model are the ones it uses. A value of a project that this one extends, or of an extension, goes to a row of the
CSV that `coefficients:` names for the model, or of a new coefficients/<model>.csv that it names from then on; no file of
theirs is changed. The text of every file is made before the first is written, and when one can't be written, or the project does
not read as it should afterwards, all of them are put back.
"""

from __future__ import annotations

import codecs
import math
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl
import yaml

from ..._yaml import read_yaml
from ...engine import ALT_COLUMN, KEY_SEP, CompiledModel, index_patterns, load_coefficients
from ...errors import SpecError
from ...machine.files import insist
from . import coefficient_rows, scenarios
from .parameters import Cell

if TYPE_CHECKING:
    from ..packages.declarations import PackageDecl
    from ..steps.steps import ModelStep
    from .project_settings import ProjectDecl


# --------------------------------------------------------------------------- the scenario that holds them
ESTIMATE_MARK = "# written by choicegraph estimate"  # the first line of one that holds an estimation's result


def written_by(path: Path, mark: str) -> bool:
    """Whether a scenario file starts with the line that a command puts on top of its own."""
    return path.is_file() and path.read_text(encoding="utf-8").startswith(mark)


@dataclass(frozen=True)
class Held:
    """scenarios/<name>.yaml with a CSV of rows for each model."""

    path: Path
    mark: str  # how the first line of such a file starts
    taken: str  # what to say when a file of this name was not written by the command

    @property
    def there(self) -> bool:
        return written_by(self.path, self.mark)

    def free(self) -> None:
        """Raises when the project has a scenario of this name that somebody else wrote: the next one would replace it."""
        if self.path.exists() and not self.there:
            raise SpecError(self.taken)

    def files(self) -> dict[str, str]:
        """model -> the CSV of its rows, as the scenario names it."""
        return (read_yaml(self.path) or {}).get(coefficient_rows.KEY) or {}

    def clear(self) -> None:
        """Take the scenario away, with the CSVs it names of its own."""
        self.free()
        for file in self.made() if self.path.exists() else ():
            insist(partial(file.unlink, missing_ok=True), file.parent)

    def made(self) -> list[Path]:
        """The CSVs that the scenario names of its own, no other that starts like them, and itself."""
        named = [f for f in self.files().values() if isinstance(f, str)]
        own = [f for f in named if Path(f).name == f and f.startswith(f"{self.path.stem}_")]
        return [*(self.path.parent / f for f in own), self.path]

    def write(self, head: Sequence[str], description: str, rows: Mapping[str, pl.DataFrame]) -> Path | None:
        """These rows in place of those it held; None, and no file, when there are none. head: the comment on top, which
        starts with the mark. The scenario is there whole or not at all: a stop halfway (Ctrl-C) would leave a file without
        its mark, which `free` takes for somebody else's."""
        self.clear()
        if not rows:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        files = {model: f"{self.path.stem}_{model}.csv" for model in rows}
        for model, table in rows.items():
            table.with_columns(pl.col("index").replace("", None)).write_csv(self.path.parent / files[model])
        body = {"description": description, coefficient_rows.KEY: files}
        text = yaml.safe_dump(body, sort_keys=False, width=120, allow_unicode=True)
        new = self.path.with_name(f".{self.path.name}.tmp")
        try:
            new.write_text("\n".join([*head, text]), encoding="utf-8")
            insist(partial(os.replace, new, self.path), self.path.parent)
        except BaseException:
            new.unlink(missing_ok=True)
            raise
        return self.path

    def now(self, cells: pl.DataFrame, said: str, by: str) -> tuple[pl.DataFrame, list[str]]:
        """The cells (model, name, index, alt, before, after) with the values the scenario holds now: what
        `run --scenario` runs is what is accepted, a row changed or taken out of its CSVs by hand included. A row for
        none of the cells is refused. by: what found the values, a calibration or an estimation. Returns the cells and
        a line for each value that is not the one found."""
        have: dict[tuple[str, str, str], float] = {}
        for model, file in self.files().items():
            if not isinstance(file, str):
                raise SpecError(
                    f"{said}: scenarios/{self.path.name} gives values of {model} itself; --accept reads them from the CSV "
                    f"that the {by} wrote: put them there ({self.path.stem}_{model}.csv)"
                )
            path = self.path.parent / file
            if not path.is_file():
                raise SpecError(f"{said}: scenarios/{self.path.name} names {file}, which is not there")
            for name, index, value in coefficient_rows.read(path, self.path.name).iter_rows():
                have[(str(model), str(name), str(index))] = float(value)
        lines: list[str] = []
        after: list[float] = []
        used: set[tuple[str, str, str]] = set()
        for r in cells.iter_rows(named=True):
            # a row for several keys may be written by hand as one for each
            each = [joined(KEY_SEP.join(keys), r["alt"]) for keys in index_patterns(r["index"])]
            places = [(r["model"], r["name"], at) for at in dict.fromkeys([joined(r["index"], r["alt"]), *each])]
            used |= set(places)
            found = {have[k] for k in places if k in have}
            at = f"{r['model']}: {r['name']}[{joined(r['index'], r['alt'])}]"
            if len(found) > 1:
                raise SpecError(f"{said}: the scenario gives {at} more than one value; give each row of it the same")
            value = found.pop() if found else r["before"]
            if abs(value - r["after"]) > 1e-9 * max(1.0, abs(r["after"])):
                how = f"the scenario holds {value:g}" if have.keys() & set(places) else "the scenario leaves it out"
                lines.append(f"{at}: {how}, not the {by}'s {r['after']:g}; the scenario's value is the one written")
            after.append(value)
        extra = sorted(set(have) - used)
        if extra:
            shown = ", ".join(f"{m}: {n}[{i}]" for m, n, i in extra[:5]) + (" ..." if len(extra) > 5 else "")
            raise SpecError(
                f"{said}: the scenario has rows the {by} did not change ({shown}); --accept writes only the cells it "
                f"changed: take them out of the scenario, or change the coefficients file itself"
            )
        return cells.with_columns(pl.Series("after", after, dtype=pl.Float64)), lines


# --------------------------------------------------------------------------- the values a project has
def table_of(project: Any, compiled: Any) -> tuple[pl.DataFrame, Path] | None:
    """(the coefficients a model reads, the file they are in): a plain model's, or those of a kind's own model that
    says which cells it reads (CompiledJoint); None for a model with none."""
    if isinstance(compiled, CompiledModel):
        if not compiled.spec.coefficients:
            return None
        return compiled.coefficients, project._own_file(compiled.spec.coefficients)
    if getattr(compiled, "coefficients_path", None):
        return compiled.coefficient_table, project._own_file(compiled.coefficients_path)
    return None


def check(project: Any, packages: Mapping[str, str], cells: pl.DataFrame, column: str, wrong: str) -> None:
    """Raises unless the project gives each cell (model, name, index, alt) the value in `column`. packages: model -> its
    package; wrong: what to say of one that has another, with {cell}, {now} and {value} for the cell, the value it
    has and the one asked for."""
    tables: dict[str, dict] = {}
    for r in cells.iter_rows(named=True):
        model = r["model"]
        if model not in tables:
            found = table_of(project, project._compiled(project._step(f"{packages[model]}.{model}")[1])[1])
            each = [] if found is None else found[0].select("name", "index", ALT_COLUMN, "value").iter_rows()
            tables[model] = {(n, i or "", a or ""): v for n, i, a, v in each}
        value = tables[model].get((r["name"], r["index"], r["alt"]))
        if value is None or not math.isclose(value, r[column], rel_tol=1e-8, abs_tol=1e-9):
            shown = Cell(model, r["name"], r["index"], r["alt"], 0.0).shown
            now = "gone" if value is None else f"{value:.10g}"
            raise SpecError(wrong.format(cell=shown, now=now, value=f"{r[column]:.10g}"))


def given(project: Any) -> dict[Path, dict[coefficient_rows.Row, tuple[coefficient_rows.Named, str]]]:
    """The rows project.yaml's `coefficients:` changes, by the package's own coefficients file: what gives each, and the
    coefficient's name there."""
    out = {}
    for pkg in project.declarations.packages.values():
        for rel, rows in coefficient_rows.given(project.decl.changed_rows, project.decl.with_named(pkg)).items():
            found = pkg.find(rel)
            if found is not None:
                out[found.resolve()] = rows
    return out


def joined(index: str, alt: str) -> str:
    """A cell's place as a CSV of changed rows writes it: the index, with the alternative last."""
    return KEY_SEP.join(k for k in (index, alt) if k)


NOT_THERE = "{cell} did not take its new value; nothing was changed"  # for `check` of what `Edits` wrote


# --------------------------------------------------------------------------- and the new ones
@dataclass
class Edits:
    """New values for a project's own files, and a line for each file that says what was done."""

    decl: ProjectDecl
    texts: dict[Path, bytes] = field(default_factory=dict)  # every file's new text, made before any is written
    lines: list[str] = field(default_factory=list)

    def text(self, path: Path) -> bytes:
        return self.texts.get(path) or path.read_bytes()

    def shown(self, path: Path) -> str:
        """A file from the project's folder when it is inside it."""
        root = self.decl.config.resolve()
        return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)

    def cells(self, project: Any, new: pl.DataFrame, steps: Mapping[str, tuple[PackageDecl, ModelStep]]) -> None:
        """New values for the cells of `new` (model, name, index, alt, before, after) whose value changes, each where it
        stands. project: this one, not run; steps: model -> its package and its step."""
        own, taken = self.decl.config.resolve(), given(project)
        moved = new.filter((pl.col("after") - pl.col("before")).abs() > 0)
        for (name,), part in moved.group_by(["model"], maintain_order=True):
            pkg, step = steps[str(name)]
            _, path = table_of(project, project._compiled(step)[1])  # type: ignore[misc]  # it has the cells
            there = {coefficient_rows.row(*r) for r in load_coefficients(path).select("name", "index").iter_rows()}
            in_file: dict = {}
            in_rows = []
            for r in part.iter_rows(named=True):
                line, at = coefficient_rows.row(r["name"], r["index"]), joined(r["index"], r["alt"])
                # not a line of its own when a changed row takes `work` out of the file's `work|school`
                stands = line in there and coefficient_rows.row(r["name"], at) not in taken.get(path, {})
                if stands and path.is_relative_to(own):
                    in_file[line, r["alt"] or "value"] = r["after"]
                else:
                    in_rows.append((r["name"], at, r["after"]))
            if in_file:
                self.csv(path, in_file)
                self.lines.append(f"{self.shown(path)}: {len(in_file)} cells written")
            if in_rows:
                self.rows(self.decl.with_named(pkg), pkg.relative(path), str(name), in_rows)

    def rows(self, package: PackageDecl, file: Path, model: str, new: Iterable[tuple[str, str, float]]) -> None:
        """New values (name, index with the alternative last, value) for rows of a coefficients file (by its path in the
        package) that `model` reads, under the project's own `coefficients:`."""
        top = self.decl.config.resolve() / "project.yaml"
        own = [n for n in self.decl.changed_rows if Path(n.by).resolve() == top]
        places = coefficient_rows.given(self.decl.changed_rows, package).get(file, {})
        values: dict[Path, dict[tuple[coefficient_rows.Row, str], float]] = {}  # of the rows there are, by their file
        itself: dict[coefficient_rows.Named, dict[coefficient_rows.Row, float]] = {}  # of values in project.yaml itself
        more = []
        for name, index, value in new:
            row = coefficient_rows.row(name, index)
            by, there = places.get(row, (None, ""))
            if by is None or by not in own:
                more.append((name, index, value))
            elif by.value is not None:
                itself.setdefault(by, {})[row] = value
            else:
                values.setdefault(by.file, {})[(there, row[1]), "value"] = value
        if itself:
            self.values(top, itself, places)
        target = None
        if more:
            readers = {n.model for n in own if file in coefficient_rows.files(package, n.model)}
            target = next((n.file for n in reversed(own) if n.model in readers and n.value is None), None)
            if target is None:
                target = unused(top.parent / coefficient_rows.KEY, model)
                self.texts[target] = b"name,index,value\n"
                name = target.relative_to(top.parent).as_posix()
                self.texts[top] = coefficient_rows.named(self.text(top).decode("utf-8"), model, name).encode("utf-8")
                self.lines.append(f"project.yaml: {coefficient_rows.KEY}: names {name} for {model}")
            values.setdefault(target, {})
        for csv, changed in values.items():
            added = more if csv == target else []
            self.csv(csv, changed, added)
            said = [f"{len(changed)} rows changed"] * bool(changed) + [f"{len(added)} rows added"] * bool(added)
            others = [n.model for n in own if n.file == csv and file not in coefficient_rows.files(package, n.model)]
            also = f"; they are rows of {', '.join(others)} too, which gets these values" if others else ""
            self.lines.append(f"{self.shown(csv)}: {', '.join(said)}{also}")

    def values(self, top: Path, new: Mapping[coefficient_rows.Named, dict], places: Mapping) -> None:
        """New numbers for values that project.yaml gives itself. new: by the entry, the rows it stands for that change.
        places: every row that `coefficients:` changes in the file, and the entry that gives it."""
        numbers: dict[tuple[str, str], float] = {}
        for entry, changed in new.items():
            assert entry.value is not None
            what, now = entry.value
            each = {changed.get(row, now) for row, (by, _) in places.items() if by == entry}
            if len(each) > 1:
                raise SpecError(
                    f"{entry.where}: stands for {len([by for by, _ in places.values() if by == entry])} numbers, which "
                    f"are no longer the same: write a line for each, with the value it has now, and accept again"
                )
            numbers[entry.model, what] = each.pop()
        self.texts[top] = coefficient_rows.with_values(self.text(top).decode("utf-8"), numbers).encode("utf-8")
        self.lines.append(f"project.yaml: {coefficient_rows.KEY}: {', '.join(what for _, what in numbers)} changed")

    def csv(self, path: Path, values: dict, more: list[tuple[str, str, float]] | None = None) -> None:
        """A CSV with new values for some cells, and more rows (coefficient_rows.edited)."""
        have = self.text(path)
        mark = codecs.BOM_UTF8 if have.startswith(codecs.BOM_UTF8) else b""
        new = coefficient_rows.edited(have.decode("utf-8-sig"), values, more or [])
        self.texts[path] = mark + new.encode("utf-8")

    def let_go(self, held: Held) -> None:
        """Let the scenarios that start from the one that held the values, which goes, start from what that one started from:
        the project has the values now."""
        below = str((read_yaml(held.path) or {}).get(scenarios.EXTENDS) or "")
        for path in scenarios.children(held.path.parent, held.path.stem):
            self.texts[path] = scenarios.starting_from(self.text(path).decode("utf-8"), below).encode("utf-8")
            self.lines.append(f"{self.shown(path)}: starts from {below or 'the project'}, not from {held.path.stem}")

    def write(self, right: Callable[[], None]) -> None:
        """Write every file. right: raises when the project does not read as it should with them; they are then put back,
        as they are when one can't be written."""
        was = {p: p.read_bytes() if p.exists() else None for p in self.texts}
        folders = [f for f in {p.parent for p in self.texts} if not f.exists()]
        try:
            for path, data in self.texts.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            right()
        except BaseException:
            for path, before in was.items():
                path.unlink(missing_ok=True) if before is None else path.write_bytes(before)
            for folder in folders:
                if folder.exists() and not any(folder.iterdir()):
                    folder.rmdir()
            raise


@dataclass(frozen=True)
class Accepting:
    """What --accept would write: the new text of each file, and the scenario that then goes."""

    edits: Edits
    held: Held
    right: Callable[[], None]  # raises when the project does not have the new values
    after: str  # what is so once the scenario is taken away
    also: Mapping[Path, bytes | None] = field(default_factory=dict)  # files of its own beside them; None: one that goes

    @property
    def lines(self) -> list[str]:
        """What is done, a line each."""
        gone = self.held.path.relative_to(self.edits.decl.root).as_posix()
        return [*self.edits.lines, f"{gone} taken away: {self.after}"]

    def write(self) -> list[str]:
        """Do it. Returns what was done, a line each."""
        self.edits.write(self.right)
        self.held.clear()
        for path, data in self.also.items():
            insist(partial(path.unlink, missing_ok=True), path.parent)
            if data is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        return self.lines


def unused(folder: Path, model: str) -> Path:
    """A CSV for the changed rows of a model, that is not there yet."""
    out, k = folder / f"{model}.csv", 2
    while out.exists():
        out, k = folder / f"{model}_{k}.csv", k + 1
    return out
