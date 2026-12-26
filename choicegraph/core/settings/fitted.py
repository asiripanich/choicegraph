"""Values that a calibration or an estimation found: the scenario that holds them until they are accepted (`Held`), and
their way into the project's own files (`Edits`), which `--accept` of both commands is.

A row that project.yaml's `coefficients:` gives already gets its new value where it stands; the others go to the CSV that
it names for the model, or to a new coefficients/<model>.csv that it names from then on. No file of a project that this
one extends is changed. The text of every file is made before the first is written, and when one can't be written, or the
project does not read as it should afterwards, all of them are put back.
"""

from __future__ import annotations

import codecs
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl
import yaml

from ..._yaml import read_yaml
from ...engine import ALT_COLUMN, CompiledModel
from ...errors import SpecError
from ...machine.files import insist
from . import coefficient_rows
from .parameters import Cell

if TYPE_CHECKING:
    from ..packages.decl import PackageDecl
    from .project_decl import ProjectDecl


# --------------------------------------------------------------------------- the scenario that holds them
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
        """Take the scenario away, with the CSVs it names of its own, and no other that starts like them."""
        self.free()
        if not self.path.exists():
            return
        folder = self.path.parent
        for file in self.files().values():
            if Path(file).name == file and file.startswith(f"{self.path.stem}_"):
                insist(partial((folder / file).unlink, missing_ok=True), folder)
        insist(self.path.unlink, folder)

    def write(self, head: Sequence[str], description: str, rows: Mapping[str, pl.DataFrame]) -> Path | None:
        """These rows in place of those it held; None, and no file, when there are none. head: the comment on top, which
        starts with the mark."""
        self.clear()
        if not rows:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        files = {model: f"{self.path.stem}_{model}.csv" for model in rows}
        for model, table in rows.items():
            table.with_columns(pl.col("index").replace("", None)).write_csv(self.path.parent / files[model])
        body = {"description": description, coefficient_rows.KEY: files}
        text = yaml.safe_dump(body, sort_keys=False, width=120, allow_unicode=True)
        self.path.write_text("\n".join([*head, text]), encoding="utf-8")
        return self.path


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

    def rows(self, package: PackageDecl, file: Path, model: str, new: Iterable[tuple[str, str, float]]) -> None:
        """New values (name, index with the alternative last, value) for rows of a coefficients file (by its path in the
        package) that `model` reads, under the project's own `coefficients:`."""
        top = self.decl.config.resolve() / "project.yaml"
        own = [n for n in self.decl.changed_rows if Path(n.by).resolve() == top]
        places = coefficient_rows.places(own, package, file)
        values: dict[Path, dict[tuple[coefficient_rows.Row, str], float]] = {}  # of the rows there are, by their file
        more = []
        for name, index, value in new:
            row = coefficient_rows.row(name, index)
            if row in places:
                csv, there = places[row]
                values.setdefault(csv, {})[(there, row[1]), "value"] = value
            else:
                more.append((name, index, value))
        target = None
        if more:
            readers = {n.model for n in own if file in coefficient_rows.files(package, n.model)}
            target = next((n.file for n in reversed(own) if n.model in readers), None)
            if target is None:
                target = _unused(top.parent / coefficient_rows.KEY, model)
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

    def csv(self, path: Path, values: dict, more: list[tuple[str, str, float]] | None = None) -> None:
        """A CSV with new values for some cells, and more rows (coefficient_rows.edited)."""
        have = self.text(path)
        mark = codecs.BOM_UTF8 if have.startswith(codecs.BOM_UTF8) else b""
        new = coefficient_rows.edited(have.decode("utf-8-sig"), values, more or [])
        self.texts[path] = mark + new.encode("utf-8")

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


def _unused(folder: Path, model: str) -> Path:
    """A CSV for the changed rows of a model, that is not there yet."""
    out, k = folder / f"{model}.csv", 2
    while out.exists():
        out, k = folder / f"{model}_{k}.csv", k + 1
    return out
