"""`coefficients:` in project.yaml: the coefficient rows a project changes, without a copy of the whole CSV.

    extends: activitysim/mtc
    coefficients:
      tour_mode_choice: coefficients/tour_mode.csv   # only the changed rows: name, index, value

The file has the columns of a scenario's coefficient CSV (core.settings.scenarios): the index in full, the alternative
last when the coefficient differs by alternative. A name may start with `sample.` or `logsum.<name>.`, for the model
that draws the sample or gives the logsum. The rows change the model's coefficients file itself, so every step, logsum
and sample that reads the file gets them. Along `extends:` a parent's rows apply first and the child's over them;
`tour_mode_choice: null` drops the parent's. The rows of a scenario's `coefficients:` go over all of them.

The changed file is written whole to choicegraph's cache folder, named by its contents, and a package reads it in place
of its own (`PackageDecl.changed`). A saved run's config/ holds it as a package file, and no `coefficients:`.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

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
Rows = dict[str, list[tuple[Path, str]]]  # model -> (a CSV of changed rows, file:line that names it), a parent's first


# --------------------------------------------------------------------------- project.yaml
def combine(below: Rows, raw: object, layer: Layer) -> Rows:
    """`coefficients:` of one project of the chain, over the projects' below it."""
    file_ = layer.folder / "project.yaml"
    lines = key_lines(file_.read_text(encoding="utf-8"))
    where = f"{file_}:{lines.get((KEY,), 1)}: {KEY}:"
    if not isinstance(raw, dict):
        raise SpecError(f"{where} maps a model to a CSV of the rows to change, {{tour_mode_choice: my_rows.csv}}")
    out = dict(below)
    for model, file in raw.items():
        at = f"{file_}:{lines.get((KEY, str(model)), 1)}"
        where = f"{at}: {KEY}."
        if file is None:
            out.pop(str(model), None)
            continue
        if not isinstance(file, str):
            raise SpecError(f"{where}{model}: names a CSV of the rows to change, not {file!r}")
        path = layer.folder / file
        if not path.is_file():
            raise SpecError(f"{where}{model}: there is no file {file} in the project folder")
        out[str(model)] = [*out.get(str(model), []), (path.resolve(), at)]
    return out


# --------------------------------------------------------------------------- the changed files
def apply(rows: Rows, pkg: PackageDecl) -> dict[Path, Path]:
    """{a coefficients file of the package, by its path in it: the file with the rows changed}."""
    from ...engine import index_patterns, load_coefficients

    mine = [(s.label, s) for s in pkg.models if s.label in rows]
    tables: dict[Path, pl.DataFrame] = {}
    given: dict[tuple, str] = {}  # (file, the project.yaml that gives it, name, *keys) -> the model that gave the row
    for label, step in mine:
        model = step.load()
        for source, at in rows[label]:
            where = f"{at}: {KEY}.{label}"
            for prefix, changes in _by_prefix(_read(source, where)).items():
                for spec, path, part in _parts(model, step.target, prefix, changes, pkg, tables, where):
                    for name, index in part.select("name", "index").iter_rows():
                        me = f"{label}: {prefix}.{name}" if prefix else f"{label}: {name}"
                        keys = index_patterns(index, where)
                        first = given.setdefault((path, at.rpartition(":")[0], name, *keys), me)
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
    for step in pkg.models:
        for source, at in rows.get(step.label, ()):
            layer = Path(at.rpartition(":")[0]).parent.resolve()
            for prefix, changes in _by_prefix(_read(source, KEY)).items():
                for _, path, part in _parts(step.load(), step.target, prefix, changes, pkg, {}, KEY):
                    for name, index in part.select("name", "index").iter_rows():
                        full = f"{prefix}.{name}" if prefix else name
                        out.setdefault(path, {})[name, index] = Given(source, full, layer)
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


def unknown(rows: Rows, packages: dict[str, PackageDecl]) -> list[str]:
    """A problem for each model of `coefficients:` that no package has."""
    labels = [s.label for p in packages.values() for s in p.models]
    out = []
    for model in rows:
        if model not in labels:
            at = f"{rows[model][-1][1]}: {KEY}.{model}"
            out.append(f"{at}: the project has no model {model}{closest(model, labels)}")
    return out


def count(files: list[tuple[Path, str]]) -> int:
    """How many rows the files of one model change, a row that two of them give counted once."""
    return pl.concat([_read(path, KEY) for path, _ in files]).select("name", "index").n_unique()


def said(rows: Rows) -> list[str]:
    """One line for the changes, for a run's first lines."""
    parts = []
    for model, files in rows.items():
        n = count(files)
        parts.append(f"{n} row{'s' if n != 1 else ''} of {model} ({', '.join(path.name for path, _ in files)})")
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


def _parts(model, target, prefix: str, changes: pl.DataFrame, pkg: PackageDecl, tables: dict, where: str):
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
    names = {
        path: set((tables[path] if path in tables else load_coefficients(_found(pkg, path)))["name"]) for path in specs
    }
    for name in changes["name"].unique(maintain_order=True):
        path = next((p for p in specs if name in names[p]), None)
        if path is None:
            raise SpecError(f"{where}: no coefficient {name!r}{near(name, set().union(*names.values()))}")
        yield specs[path], path, changes.filter(pl.col("name") == name)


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
