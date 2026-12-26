"""`coefficients:` in project.yaml: the coefficient rows a project changes, without a copy of the whole CSV.

    extends: activitysim/mtc
    coefficients:
      tour_mode_choice: coefficients/tour_mode.csv   # only the changed rows: name, index, value

The file has the columns of a scenario's coefficient CSV (core.settings.scenarios): the index in full, the alternative
last when the coefficient differs by alternative. A name may start with `sample.` or `logsum.<name>.`, for the model
that draws the sample or gives the logsum. The rows change the model's coefficients file itself, so every step, logsum
and sample that reads the file gets them. Along `extends:` a parent's rows apply first and the child's over them,
whichever of the models that read the file each of them names; `tour_mode_choice: null` drops the parent's rows of that
name. The rows of a scenario's `coefficients:` go over all of them.

The changed file is written whole to choicegraph's cache folder, named by its contents, and a package reads it in place
of its own (`PackageDecl.changed`). A saved run's config/ holds it as a package file, and no `coefficients:`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import polars as pl
import yaml

from ..._near import closest, near
from ..._yaml import load_yaml
from ...errors import SpecError
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec
from ...yaml_lines import key_lines
from ..choices.models import ExtensionModel, specs_of
from ..packages.decl import PackageDecl

if TYPE_CHECKING:
    from ...coef_edit import Reads
    from .extends import Layer

KEY = "coefficients"
KEPT = 30 * 86400  # seconds a changed file nothing has read since stays in the cache folder


class Named(NamedTuple):
    """A CSV of changed rows that one `coefficients:` names."""

    model: str
    file: Path
    by: str  # the project.yaml or the scenario that names it
    line: int

    @property
    def at(self) -> str:
        return f"{self.by}:{self.line}"


Rows = list[Named]  # in the order they apply: the root parent's first, a scenario's last


# --------------------------------------------------------------------------- project.yaml
def combine(below: Rows, raw: object, layer: Layer) -> Rows:
    """`coefficients:` of one project of the chain, over the projects' below it."""
    file_ = layer.folder / "project.yaml"
    lines = key_lines(file_.read_text(encoding="utf-8"))
    where = f"{file_}:{lines.get((KEY,), 1)}: {KEY}:"
    if not isinstance(raw, dict):
        raise SpecError(f"{where} maps a model to a CSV of the rows to change, {{tour_mode_choice: my_rows.csv}}")
    out = list(below)
    for model, file in raw.items():
        line = lines.get((KEY, str(model)), 1)
        where = f"{file_}:{line}: {KEY}."
        if file is None:
            out = [named for named in out if named.model != str(model)]
            continue
        if not isinstance(file, str):
            raise SpecError(f"{where}{model}: names a CSV of the rows to change, not {file!r}")
        path = layer.folder / file
        if not path.is_file():
            raise SpecError(f"{where}{model}: there is no file {file} in the project folder")
        out.append(Named(str(model), path.resolve(), str(file_), line))
    return out


def by_model(rows: Rows) -> dict[str, list[Path]]:
    """The CSVs of each model that `coefficients:` names, in the order they apply."""
    out: dict[str, list[Path]] = {}
    for named in rows:
        out.setdefault(named.model, []).append(named.file)
    return out


# --------------------------------------------------------------------------- the changed files
def apply(rows: Rows, pkg: PackageDecl) -> dict[Path, Path]:
    """{a coefficients file of the package, by its path in it: the file with the rows changed}."""
    from ...engine import index_patterns, load_coefficients

    tables: dict[Path, pl.DataFrame] = {}
    given: dict[tuple, str] = {}  # (file, the project.yaml that changes it, name, key) -> the model that gave the row
    for named, prefix, spec, path, part in _each(rows, pkg):
        where = f"{named.at}: {KEY}.{named.model}"
        for name, index in part.select("name", "index").iter_rows():
            me = f"{named.model}: {_there(prefix, name)}"
            for keys in index_patterns(index, where):
                first = given.setdefault((path, named.by, name, keys), me)
                if first != me:
                    raise SpecError(
                        f"{where}: a row of {path.name} is given twice, by {first} and by {me}: "
                        "every model that reads the file gets the row, so give it once"
                    )
        base = tables.get(path)
        if base is None:
            base = load_coefficients(_found(pkg, path))
        tables[path] = _changed(spec, base, part, where)
    return {path: _write(table, path, pkg.name) for path, table in tables.items()}


def _each(rows: Rows, pkg: PackageDecl) -> Iterator[tuple[Named, str, ChoiceModel, Path, pl.DataFrame]]:
    """The rows by the coefficients file they change, in the order they apply: (what names their CSV, the prefix of
    their names there, the spec that reads the file, the file by its path in the package, the rows)."""
    for named, step in ((n, s) for n in rows for s in pkg.models if s.label == n.model):
        where = f"{named.at}: {KEY}.{named.model}"
        model = step.load()
        for prefix, changes in _by_prefix(_read(named.file, where)).items():
            for spec, path, part in _parts(model, step.target, prefix, changes, pkg, where):
                yield named, prefix, spec, path, part


def _there(prefix: str, name: str) -> str:
    """A coefficient's name as the CSV of changed rows has it."""
    return f"{prefix}.{name}" if prefix else name


# --------------------------------------------------------------------------- new values in a project's own CSVs
Row = tuple[
    str, frozenset[tuple[str, ...]]
]  # a coefficient's name, and the keys of its index with the alternative last


def row(name: str, index: str) -> Row:
    """A row of a CSV of changed rows, however its index is spaced."""
    from ...engine import index_patterns

    return name, frozenset(index_patterns(index))


def places(rows: Rows, pkg: PackageDecl, file: Path) -> dict[Row, tuple[Path, str]]:
    """Each row that changes this coefficients file, whichever model it is given under: its CSV and its name there."""
    return {
        row(name, index): (named.file, _there(prefix, name))
        for named, prefix, _, path, part in _each(rows, pkg)
        if path == file
        for name, index in part.select("name", "index").iter_rows()
    }


def csv_lines(text: str) -> list[str]:
    """The lines of a CSV with their ends, a row of several (a line break in a quoted cell) as one: a run reads it so."""
    lines, out = list(io.StringIO(text)), []
    at = 0
    while at < len(lines):
        size = 1
        if '"' in lines[at] and not lines[at].lstrip().startswith("#"):
            reader = csv.reader(lines[n] for n in range(at, len(lines)))
            next(reader)
            size = reader.line_num
        out.append("".join(lines[at : at + size]))
        at += size
    return out


def edited(text: str, values: dict[tuple[Row, str], float], more: list[tuple[str, str, float]]) -> str:
    """The text of a CSV of coefficients with new values for some cells, by their row and the column they are in (`value`,
    or an alternative), and more rows (name, index, value) at its end. Every other line stays as it is."""

    def line(cells: list) -> str:
        out = io.StringIO()
        csv.writer(out, lineterminator="").writerow(cells)
        return out.getvalue() + end

    end = "\r\n" if "\r\n" in text else "\n"
    lines = csv_lines(text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += end
    head, *body = [i for i, x in enumerate(lines) if x.strip() and not x.lstrip().startswith("#")]
    columns = [c.strip() for c in next(csv.reader([lines[head]]))]
    if "index" not in columns and any(index for _, index, _ in more):
        columns.append("index")
        for i in (head, *body):
            lines[i] = lines[i].rstrip("\r\n") + (",index" if i == head else ",") + end
    of: dict[Row, dict[str, float]] = {}
    for (at, column), value in values.items():
        of.setdefault(at, {})[column] = value
    for i in body:
        cells = next(csv.reader([lines[i]]))
        have = dict(zip(columns, cells))
        new = of.get(row(have["name"].strip(), have.get("index", "").strip()))
        if new:
            cells += [""] * (len(columns) - len(cells))
            for column, value in new.items():
                cells[columns.index(column)] = format(value, ".10g")
            lines[i] = line(cells)
    for name, index, value in more:
        have = {"name": name, "index": index, "value": format(value, ".10g")}
        lines.append(line([have.get(c, "") for c in columns]))
    return "".join(lines)


@dataclass(frozen=True)
class Given:
    """A row of `coefficients:`: the CSV that gives it, the name it has there and the project whose project.yaml
    names the CSV."""

    source: Path
    written: str
    layer: Path


def given(rows: Rows, pkg: PackageDecl) -> dict[Path, dict[tuple[str, str], Given]]:
    """The rows as `apply` puts them in place: {a coefficients file of the package, by its path in it:
    {(name, index): where the row is given}}, the last to give it."""
    out: dict[Path, dict[tuple[str, str], Given]] = {}
    for one, prefix, _, path, part in _each(rows, pkg):
        for name, index in part.select("name", "index").iter_rows():
            out.setdefault(path, {})[name, index] = Given(one.file, _there(prefix, name), Path(one.by).parent.resolve())
    return out


def named(text: str, model: str, file: str) -> str:
    """project.yaml's text with `coefficients:` naming a CSV of changed rows for a model it names none for, and every
    other line as it is."""
    have = load_yaml(text) or {}
    want = {**(have.get(KEY) or {}), model: file}
    lines, at = text.splitlines(), key_lines(text)
    if not have.get(KEY):
        if KEY in have:  # coefficients: with nothing under it
            lines[at[(KEY,)] - 1] = f"{KEY}:"
            lines.insert(at[(KEY,)], f"  {model}: {file}")
        else:
            lines += ["", f"{KEY}:", f"  {model}: {file}"]
    else:
        first = at[(KEY, str(next(iter(have[KEY]))))] - 1
        if first == at[(KEY,)] - 1:  # {model: file} on one line
            lines[first] = lines[first].replace("{", f"{{{model}: {file}, ", 1)
        else:
            margin = lines[first][: len(lines[first]) - len(lines[first].lstrip())]
            lines.insert(first, f"{margin}{model}: {file}")
    out = "\n".join(lines) + "\n"
    try:
        read = load_yaml(out)
    except yaml.YAMLError:
        read = None
    if not isinstance(read, dict) or read != {**have, KEY: want} or (have.get(KEY) or {}).get(model, file) is None:
        raise SpecError(f"project.yaml: name the changed rows yourself, under {KEY}:, as `{model}: {file}`")
    return out


# --------------------------------------------------------------------------- what is said of the changes
def unknown(rows: Rows, packages: dict[str, PackageDecl], others: Callable[[], list[str]] = list) -> list[str]:
    """A problem for each model of `coefficients:` that no package has. others: more names it may stand for."""
    labels = [s.label for p in packages.values() for s in p.models]
    out = []
    for model, named in {n.model: n for n in rows}.items():
        if model not in labels:
            at = f"{named.at}: {KEY}.{model}"
            out.append(f"{at}: the project has no model {model}{closest(model, sorted({*labels, *others()}))}")
    return out


def new_keys(rows: Rows, pkg: PackageDecl) -> list[str]:
    """A note for each changed row with a key that no row of its coefficient has, which may be misspelt: it is added,
    and a row that nothing reads changes nothing."""
    from ...coef_edit import new_keys as added
    from ...engine import load_coefficients

    out = []
    for named, _, spec, path, part in _each(rows, pkg):
        where = f"{named.at}: {KEY}.{named.model}"
        base = load_coefficients(_found(pkg, path))
        out += [f"{where}: {named.file.name}: {text}" for text in added(base, _changed(spec, base, part, where))]
    return list(dict.fromkeys(out))


def count(files: list[Path]) -> int:
    """How many rows the files of one model change, a row that two of them give counted once, also when one of them
    writes its key as 1 and the other as 1.0."""
    return len({row(*r) for path in files for r in _read(path, KEY).select("name", "index").iter_rows()})


def said(rows: Rows) -> list[str]:
    """One line for the changes, for a run's first lines."""
    parts = []
    for model, files in by_model(rows).items():
        n = count(files)
        parts.append(f"{n} row{'s' if n != 1 else ''} of {model} ({', '.join(path.name for path in files)})")
    return [f"{KEY}: changes {', '.join(parts)}"] if parts else []


def _read(path: Path, where: str) -> pl.DataFrame:
    from .scenarios import read_coefficients

    return read_coefficients(path, where)


def _by_prefix(changes: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """The rows of the model itself (""), of its sample ("sample") and of each logsum ("logsum.<name>")."""
    out: dict[str, list[dict]] = {}
    for row in changes.iter_rows(named=True):
        head, _, rest = row["name"].rpartition(".")
        out.setdefault(head, []).append({**row, "name": rest})
    return {k: pl.DataFrame(v, schema=changes.schema) for k, v in out.items()}


def _parts(model, target, prefix: str, changes: pl.DataFrame, pkg: PackageDecl, where: str):
    """(spec, its coefficients file in the package, its rows) for the rows given under one prefix. An extension's own
    kind of model may read several files: a row goes to the one that has its name."""
    from ...engine import load_coefficients

    if prefix:
        yield (*_sub(model, prefix, pkg, where), changes)
        return
    if not isinstance(model, ExtensionModel):
        (spec,) = specs_of(model)
        if not spec.coefficients:
            raise SpecError(f"{where}: the model has no coefficients file to change")
        yield spec, _place(pkg, target, spec), changes
        return
    specs = _files(model, target, pkg)
    names = {path: set(load_coefficients(_found(pkg, path))["name"]) for path in specs}
    for name in changes["name"].unique(maintain_order=True):
        path = next((p for p in specs if name in names[p]), None)
        if path is None:
            raise SpecError(f"{where}: no coefficient {name!r}{near(name, set().union(*names.values()))}")
        yield specs[path], path, changes.filter(pl.col("name") == name)


def files(pkg: PackageDecl, model: str) -> set[Path]:
    """The coefficients files, by their paths in the package, that its models of this name read themselves."""
    named = [(s.target, spec) for s in pkg.models if s.label == model for spec in specs_of(s.load())]
    return {_place(pkg, target, spec) for target, spec in named if getattr(spec, "coefficients", None)}


def _files(model: ExtensionModel, target, pkg: PackageDecl) -> dict[Path, ChoiceModel]:
    """The coefficients files of an extension's own kind of model, each with a spec that reads it, in the order that a
    name is looked up in them."""
    return {_place(pkg, target, s): s for s in reversed(model.specs()) if getattr(s, "coefficients", None)}


# --------------------------------------------------------------------------- the coefficients there are
@dataclass(frozen=True)
class Cell:
    """One number of a coefficients file, as the project has it: a row that lists work|school is two, as a changed row
    names one."""

    name: str  # as a CSV of changed rows gives it: with sample. or logsum.<name>. before it for the model's sub-models
    index: str  # work, work/low, *
    alt: str  # the alternative of a coefficient that differs by alternative
    value: float
    package: str
    file: Path  # by its path in the package
    rows: tuple[str, ...]  # the index of each row that a CSV of changed rows needs to change it

    @property
    def shown(self) -> str:
        keys = "/".join(k for k in (self.index, self.alt) if k)
        return f"{self.name}[{keys}]" if keys else self.name


def cells(pkg: PackageDecl, model: str) -> list[Cell]:
    """Every number of the coefficients of one of the package's models, of its sample and of its logsums, with the rows
    that the project and the scenario change in place."""
    from ...engine import ALT_COLUMN, ANY, KEY_SEP, index_patterns, load_coefficients

    step = next(s for s in pkg.models if s.label == model)
    loaded = step.load()
    parts: list[tuple[str, ChoiceModel, Path]] = []
    if isinstance(loaded, ExtensionModel):
        parts += [("", s, path) for path, s in _files(loaded, step.target, pkg).items()]
    else:
        parts += [("", s, _place(pkg, step.target, s)) for s in specs_of(loaded) if s.coefficients]
    if isinstance(loaded, ChoiceModel):
        subs = ["sample"] if loaded.sample is not None else []
        for prefix in [*subs, *(f"logsum.{n}" for n in loaded.logsums)]:
            spec = (
                load_sample_spec(loaded) if prefix == "sample" else load_logsum_spec(loaded, prefix[len("logsum.") :])
            )
            if spec.coefficients:
                parts.append((f"{prefix}.", *_sub(loaded, prefix, pkg, model)))
    out: list[Cell] = []
    of: dict[str, Path] = {}  # name -> the file a changed row of that name goes to: the first that has it (`_parts`)
    for prefix, spec, path in parts:
        table = load_coefficients(pkg.changed.get(path) or _found(pkg, path))
        reads = _reads(spec, table)
        each = table.select("name", "index", ALT_COLUMN, "value").rows()
        given = {
            (name, (*keys, alt) if alt else keys) for name, index, alt, _ in each for keys in index_patterns(index)
        }
        for name, index, alt, value in each:
            if of.setdefault(prefix + name, path) != path:
                continue
            for keys in index_patterns(index):
                rows = [(*keys, alt) if alt else keys]
                if rows == [(ANY,)] and reads[name][1]:  # any number of keys: a changed row has a * for each
                    each_length = [(ANY,) * n for n in sorted(reads[name][1])]
                    rows = [k for k in each_length if len(k) == 1 or (name, k) not in given]
                shown = tuple(KEY_SEP.join(k) for k in rows)
                out.append(Cell(prefix + name, KEY_SEP.join(keys), alt, float(value), pkg.name, path, shown))
    return list(dict.fromkeys(out))


def _sub(model, prefix: str, pkg: PackageDecl, where: str) -> tuple[ChoiceModel, Path]:
    """The spec `sample` or `logsum.<name>` names, and its coefficients file."""
    if isinstance(model, ChoiceModel) and prefix == "sample" and model.sample is not None:
        spec, path = load_sample_spec(model), model.sample.spec
    elif isinstance(model, ChoiceModel) and prefix.removeprefix("logsum.") in model.logsums:
        name = prefix.removeprefix("logsum.")
        path = model.logsums[name]
        spec = load_logsum_spec(model, name)
    else:
        have = [f"logsum.{n}" for n in model.logsums] if isinstance(model, ChoiceModel) else []
        have += ["sample"] if isinstance(model, ChoiceModel) and model.sample is not None else []
        raise SpecError(
            f"{where}: no model {prefix!r} that it reads"
            + (f"; it reads {', '.join(have)}" if have else "; a row starts with a coefficient's own name")
        )
    if not spec.coefficients:
        raise SpecError(f"{where}: {prefix} has no coefficients file to change")
    return spec, _place(pkg, path, spec)


def _place(pkg: PackageDecl, spec_path: str | Path, spec) -> Path:
    """A spec's coefficients file, by its path in the package."""
    return pkg.relative(spec_path).parent / Path(spec.coefficients).name


def _found(pkg: PackageDecl, path: Path) -> Path:
    found = pkg.find(path)
    if found is None:
        raise SpecError(f"package {pkg.name}: there is no coefficients file {path}")
    return found


def _changed(spec, table: pl.DataFrame, changes: pl.DataFrame, where: str) -> pl.DataFrame:
    from ...coef_edit import override_table
    from ...engine import ALT_COLUMN

    alternatives = [a for a in table[ALT_COLUMN].unique(maintain_order=True) if a]
    if isinstance(spec, ChoiceModel):
        alternatives = list(dict.fromkeys([*spec.alternative_names, *alternatives]))
    try:
        return override_table(spec.name, table, _reads(spec, table), alternatives, changes)
    except SpecError as exc:
        raise SpecError(f"{where}: {exc}") from None


def _reads(spec, table: pl.DataFrame) -> Reads:
    """How a spec reads each coefficient of its file: as the file's own rows give it, but a named-alternative spec says
    it itself."""
    from ...coef_edit import reads_of
    from ...engine import ALT_COLUMN, KEY_SEP

    out: Reads = {}
    for name, index, alt in table.select("name", "index", ALT_COLUMN).iter_rows():
        by_alt, lengths = out.get(name, (False, set()))
        keys = (len(index.split(KEY_SEP)) if index else 0) + bool(alt)
        out[name] = (by_alt or bool(alt), lengths if index == "*" else lengths | {keys})
    return out | reads_of(spec) if isinstance(spec, ChoiceModel) else out


# --------------------------------------------------------------------------- the cache folder
def _write(table: pl.DataFrame, path: Path, package: str) -> Path:
    """The table as a coefficients CSV in the cache folder, in a folder named by its contents."""
    from ...coef_edit import csv_layout
    from ...engine import ALT_COLUMN
    from ...kernels.cache import folder

    alternatives = [a for a in table[ALT_COLUMN].unique(maintain_order=True) if a]
    text = (
        f"# {package}/{path.as_posix()} with the rows that {KEY}: in project.yaml changes\n"
        + csv_layout(table, alternatives).write_csv()
    )
    home = folder() / KEY
    here = home / hashlib.sha256(text.encode()).hexdigest()[:20]
    out = here / path.name
    if out.exists():
        os.utime(out)
        return out
    _prune(home)
    here.mkdir(parents=True, exist_ok=True)
    partial = here / f".{path.name}.{os.getpid()}"
    partial.write_text(text, encoding="utf-8")
    partial.replace(out)
    return out


def _prune(home: Path) -> None:
    """Remove the files no project has read for a while."""
    old = time.time() - KEPT
    for file in home.glob("*/*.csv"):
        try:
            if file.stat().st_mtime < old:
                file.unlink()
                file.parent.rmdir()
        except OSError:
            continue  # another process did, or reads it
