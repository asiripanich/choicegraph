"""`coefficients:` in project.yaml or a scenario: the coefficients it changes, without a copy of the whole CSV.

    extends: activitysim/mtc
    coefficients:
      tour_mode_choice:                               # a few values, for numbers that the model's CSV has
        coef_ivt[work]: -0.02
        walk_light_rail_ASC[*/WALK_LRF]: 1.2          # * is any key and a|b either; the alternative is the last
      workplace_location: coefficients/workplace.csv  # many: a CSV of only the changed rows (name, index, value)

A value stands for the numbers that a study would name so (`fitting`). Where the same file gives a model `coef_ivt[*]` and
`coef_ivt[work]`, the more exact one counts for work, in whatever order they stand (`_more_exactly`). A CSV may add a row as well; it names each by the
index in full, the alternative last when the coefficient differs by alternative. `file:` among a model's values names a
CSV beside them, as in `inputs:`. In both a name may start with `sample.` or `logsum.<name>.`, for the other spec that
draws the sample or gives the logsum. The changes are of the model's coefficients file itself, so every step, logsum and
sample that reads the file gets them. Along `extends:` a parent's apply first and the child's over them, whichever of the models
that read the file each of them names; `tour_mode_choice: null` drops the parent's of that name. A scenario's go over all
of them.

The changed file is written whole to choicegraph's cache folder, named by its contents, and a package reads it in place
of its own (`PackageDecl.changed`). A saved run's config/ holds it as a package file, and no `coefficients:`.
"""

from __future__ import annotations

import csv
import fnmatch
import hashlib
import io
import os
import re
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import polars as pl
import yaml

from ..._closest_name import closest, near
from ..._yaml import compose, load_yaml
from ...data import key_text
from ...errors import SpecError
from ...machine.files import insist
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec
from ...yaml_lines import at_file, key_lines
from ..choices.models import ExtensionModel, own_file, specs_of
from ..packages.declarations import PackageDecl

if TYPE_CHECKING:
    from ..choices.coefficient_changes import Reads
    from .extends import Layer

KEY = "coefficients"
FILE = "file"  # names a CSV among the values of a model, as file: does in an entry of inputs:
OFF = 999.0  # a coefficient at -999 or 999, or beyond, switches an alternative off
MANY = 10  # values of one model in one settings file: check says of more that a CSV holds them better
KEPT = 30 * 86400  # seconds a changed file nothing has read since stays in the cache folder


class Named(NamedTuple):
    """What one line of a `coefficients:` changes of a model: the rows of a CSV it names, or a value written there."""

    model: str
    file: Path  # the CSV; for a value, the project.yaml or the scenario itself
    by: str  # the project.yaml or the scenario, as messages name it
    line: int
    value: tuple[str, float] | None = None  # name or name[key/alternative], and its value

    @property
    def at(self) -> str:
        return f"{self.by}:{self.line}"

    @property
    def where(self) -> str:
        """How a message about it starts."""
        return f"{self.at}: {KEY}.{self.model}" + (f".{self.value[0]}" if self.value else "")


Rows = list[Named]  # in the order they apply: the root parent's first, a scenario's last


# --------------------------------------------------------------------------- the files that change them
def parse(raw: Mapping, file: Path, by: str, csv: Callable[[str, str], Path], said: str | None = None) -> Rows:
    """What `coefficients:` of one settings file changes. by: the file as messages name it. csv: the CSV of a model that
    a name stands for. said: the file's text, when it is not the one on the disk."""
    lines = key_lines(file.read_text(encoding="utf-8") if said is None else said)
    out: Rows = []
    for model, given in raw.items():
        entry = given if isinstance(given, dict) else {FILE: given}
        if FILE in entry:  # its rows first: a value may stand for one that the CSV adds
            line = lines.get((KEY, str(model), FILE), lines.get((KEY, str(model)), 1))
            out.append(Named(str(model), csv(str(model), entry[FILE]), by, line))
        for what, value in entry.items():
            if what != FILE:
                line = lines.get((KEY, str(model), str(what)), 1)
                out.append(Named(str(model), file, by, line, (str(what), float(value))))
    return out


def combine(below: Rows, raw: object, layer: Layer) -> Rows:
    """`coefficients:` of one project of the chain, over the projects' below it."""
    file_ = layer.folder / "project.yaml"

    def csv(model: str, name: str) -> Path:
        path = layer.folder / name
        if not path.is_file():
            raise SpecError(f"{KEY}.{model}: there is no file {name} in the project folder")
        return path.resolve()

    with at_file(file_):
        if not isinstance(raw, dict):
            raise SpecError(f"{KEY}: maps a model to a few values, or to a CSV of the rows to change")
        dropped, there = {str(model) for model, given in raw.items() if given is None}, {named.model for named in below}
        for model in sorted(dropped - there):  # it is misspelt, or does nothing
            have = f"; they change {', '.join(sorted(there))}" if there else ""
            raise SpecError(
                f"{KEY}.{model}: is empty (null), which drops the changes of the projects that this one extends, and "
                f"none of them changes {model}{near(model, there, have)}"
            )
        own = parse({m: given for m, given in raw.items() if given is not None}, file_, str(file_), csv)
    return [*(named for named in below if named.model not in dropped), *own]


def by_model(rows: Rows) -> dict[str, Rows]:
    """The changes of each model, in the order they apply."""
    out: dict[str, Rows] = {}
    for named in rows:
        out.setdefault(named.model, []).append(named)
    return out


def read(path: Path, where: str, said: str | None = None) -> pl.DataFrame:
    """A CSV of changed rows, in the columns name, index (optional) and value. said: its text, when it is not the one on
    the disk."""
    source = path if said is None else io.BytesIO(said.encode("utf-8"))
    try:
        text = {"name": pl.String, "index": pl.String}
        table = pl.read_csv(source, schema_overrides=text, comment_prefix="#", infer_schema_length=None)
    except (pl.exceptions.PolarsError, OSError) as exc:
        raise SpecError(f"{where}: cannot read {path.name}: {exc}") from None
    missing = [c for c in ("name", "value") if c not in table.columns]
    extra = sorted(set(table.columns) - {"name", "index", "value"})
    if missing or extra:
        raise SpecError(
            f"{where}: {path.name} has the columns name, index and value (the changed rows only); got {table.columns}"
        )
    if table.is_empty():
        raise SpecError(f"{where}: {path.name} has no rows; leave the model out of {KEY}:")
    try:
        table = table.with_columns(pl.col("value").cast(pl.Float64, strict=True))
    except pl.exceptions.PolarsError:
        raise SpecError(f"{where}: {path.name}: value is a number on every row") from None
    if "index" not in table.columns:
        table = table.with_columns(index=pl.lit(""))
    return table.select("name", pl.col("index").fill_null("").str.strip_chars(), "value")


# --------------------------------------------------------------------------- the changed files
class _Part(NamedTuple):
    """What an entry of `coefficients:` changes in one coefficients file."""

    named: Named
    prefix: str  # of the names in the entry: sample, logsum.<name>, or none
    spec: ChoiceModel  # it reads the file
    path: Path  # the file, by its path in the package
    rows: pl.DataFrame  # name, index and value
    was: list[Cell]  # for a value: the numbers it goes over, as they were

    def there(self, name: str) -> str:
        """A coefficient's name as the entry has it."""
        return f"{self.prefix}.{name}" if self.prefix else name


def _each(
    rows: Rows,
    pkg: PackageDecl,
    tables: dict[Path, pl.DataFrame],
    said: Mapping[Path, str] = {},
    only_rows: bool = False,
    left: Rows | None = None,
) -> Iterator[_Part]:
    """The changes of the package's coefficients files in the order they apply. tables: the files changed so far, by
    their paths in the package; a change is made in them once what asks for it has seen it. said: the texts of CSVs of
    changed rows that are not as they are on the disk. only_rows: nothing reads the tables after this, so a change is
    made only when a value comes after it, which goes over the numbers there are. left: gets the changes that are not made, or
    not all of them, as a scenario brings the coefficients file whole (`PackageDecl.whole`)."""
    from ...engine import load_coefficients

    each = [(n, s) for n in rows for s in pkg.models if s.label == n.model]
    last = max((i for i, (n, _) in enumerate(each) if n.value is not None), default=0) if only_rows else len(each)
    for i, (named, step) in enumerate(each):
        model = step.load()
        gone = {path for path, by in pkg.whole.items() if named.by not in by}
        if named.value is None:
            was, changes = [], read(named.file, named.where, said.get(named.file))
        else:
            have = cells(pkg, named.model, tables)
            mine = [c for c in have if c.file not in gone]
            try:
                was = _over(named, mine, _more_exactly(named, rows, mine, said))
            except SpecError:
                if len(mine) == len(have):
                    raise
                was = []  # it was one of the file that a scenario's stands for
                if left is not None:
                    left.append(named)
            changes = _as_rows(was, named.value[1])
        for prefix, some in _by_prefix(changes).items():
            for spec, path, part in _parts(model, prefix, some, pkg, named.where, gone):
                if path in gone:
                    if left is not None:
                        left.append(named)
                    continue
                yield _Part(named, prefix, spec, path, part, was)
                if i < last:
                    base = tables.get(path)
                    base = load_coefficients(_found(pkg, path)) if base is None else base
                    tables[path] = _changed(spec, base, part, named.where)


def apply(rows: Rows, pkg: PackageDecl) -> dict[Path, Path]:
    """{a coefficients file of the package, by its path in it: the file with the rows changed}."""
    from ...engine import index_patterns

    tables: dict[Path, pl.DataFrame] = {}
    given: dict[
        tuple, tuple[Named, str]
    ] = {}  # (file, the project.yaml that changes it, name, key) -> what gave the row
    for part in _each(rows, pkg, tables):
        named = part.named
        for name, index in part.rows.select("name", "index").iter_rows():
            me = f"{named.model}: {named.value[0] if named.value else part.there(name)}"
            for keys in index_patterns(index, named.where):
                other, first = given.setdefault((part.path, named.by, name, keys), (named, me))
                twice = other.value is None and named.value is not None  # by the CSV and by a value beside it
                if first != me or twice:
                    first += f" ({other.file.name})" if first == me else ""
                    raise SpecError(
                        f"{named.where}: a row of {part.path.name} is given twice, by {first} and by {me}: "
                        "every model that reads the file gets the row, so give it once"
                    )
    return {path: _write(table, path, pkg.name) for path, table in tables.items()}


# --------------------------------------------------------------------------- a value written in a settings file
_KEYED = re.compile(r"\s*([^\[\]\s]+)(?:\s*\[(.*)\])?\s*")


def split(what: str, where: str) -> tuple[str, str | None]:
    """name[key/key] as its name and what is in the brackets."""
    found = _KEYED.fullmatch(what)
    if found is None:
        raise SpecError(f"{where}: is a name, or name[key]")
    return found[1], found[2]


def fitting(cells: list[Cell], what: str, model: str, where: str, otherwise: str = "") -> list[Cell]:
    """The numbers of a model that `name` or `name[key/alternative]` stands for, here and in a study: a name alone is all
    its rows, * is any text and a|b either, and the last key is the alternative of a coefficient that differs by
    alternative. otherwise: what else to do where no row fits, for the message."""
    name, keys = split(what, where)
    mine = [c for c in cells if _fits(name, c.name)]
    if not mine:
        raise SpecError(f"{where}: {model} has no coefficient {name}{closest(name, sorted({c.name for c in cells}))}")
    found = [c for c in mine if keys is None or _keys_fit(keys, c)]
    if not found:
        some = ", ".join(c.shown for c in mine[:4])
        more = " ..." if len(mine) > 4 else ""
        raise SpecError(f"{where}: no row fits [{keys}]; {name} has {some}{more}{otherwise}")
    return found


def _fits(pattern: str, value: str) -> bool:
    """Whether a part of a pattern takes a value: * any text, a|b either."""
    return any(fnmatch.fnmatchcase(value, key_text(p.strip())) for p in pattern.split("|"))


def _keys_fit(pattern: str, cell: Cell) -> bool:
    """Whether [key/key], the last one the alternative of a coefficient that differs by alternative, takes a cell."""
    keys = [k for k in (*cell.index.split("/"), cell.alt) if k]
    parts = [p.strip() for p in pattern.split("/")]
    return len(parts) == len(keys) and all(_fits(p, k) for p, k in zip(parts, keys))


def _over(named: Named, cells: list[Cell], others: Collection[Cell] = ()) -> list[Cell]:
    """The numbers that a value goes over. One that stands for several leaves those that switch an alternative off, and
    others: those that the same file gives more exactly."""
    assert named.value is not None
    what = named.value[0]
    found = _stands_for(named, cells)
    if others:
        found = [c for c in found if c not in others and abs(c.value) < OFF]
    if split(what, named.where)[1] is None and len({c.value for c in found}) > 1:
        some = ", ".join(f"{c.shown} {c.value:g}" for c in found[:3]) + " ..." * (len(found) > 3)
        every = {"/".join("*" for k in (*c.index.split("/"), c.alt) if k) for c in found}
        whole = f", or {what}[{every.pop()}] for all of them" if len(every) == 1 and "" not in every else ""
        raise SpecError(f"{named.where}: has {len(found)} values ({some}): name one{whole}")
    return [c for c in found if abs(c.value) < OFF] or found


def _stands_for(named: Named, cells: list[Cell]) -> list[Cell]:
    assert named.value is not None
    otherwise = "; to add a row, name a CSV of changed rows"
    return fitting(cells, named.value[0], named.model, named.where, otherwise)


def _more_exactly(named: Named, rows: Rows, cells: list[Cell], said: Mapping[Path, str]) -> set[Cell]:
    """Of the numbers that a value stands for, those that the same file gives the model more exactly: by a value that
    stands for some of them only, or by a row of the CSV beside it."""
    beside = [n for n in rows if (n.by, n.model) == (named.by, named.model) and n != named]
    mine = set(_stands_for(named, cells)) if beside else set()
    out: set[Cell] = set()
    if len(mine) < 2:
        return out
    for other in beside:
        if other.value is not None:
            try:
                theirs = set(_stands_for(other, cells))
            except SpecError:  # said when it is that one's turn
                continue
            out |= theirs if theirs < mine else set()
        else:
            table = read(other.file, other.where, said.get(other.file))
            given = {
                (name, keys)
                for name, index in table.select("name", "index").iter_rows()
                for keys in row(name, index)[1]
            }
            out |= {
                c for c in mine if any((c.name, keys) in given for index in c.rows for keys in row(c.name, index)[1])
            }
    return out


def _as_rows(cells: list[Cell], value: float) -> pl.DataFrame:
    """The rows of a CSV of changed rows that give each of these numbers the value."""
    rows = list(dict.fromkeys((c.name, index) for c in cells for index in c.rows))
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64}
    return pl.DataFrame([(name, index, value) for name, index in rows], schema=schema, orient="row")


# --------------------------------------------------------------------------- new values in a project's own CSVs
Row = tuple[
    str, frozenset[tuple[str, ...]]
]  # a coefficient's name, and the keys of its index with the alternative last


def row(name: str, index: str) -> Row:
    """A row of a CSV of changed rows, however its index is spaced."""
    from ...engine import index_patterns

    return name, frozenset(index_patterns(index))


@dataclass(frozen=True)
class Given:
    """A row of a coefficients file that `coefficients:` changes."""

    named: Named  # the entry that gives it
    file: Path  # the coefficients file, by its path in the package
    row: Row
    name: str  # the coefficient's name as the entry has it, with sample. or logsum.<name>. before it
    index: str
    value: float


def each_row(
    rows: Rows, pkg: PackageDecl, said: Mapping[Path, str] = {}, beside: Mapping[Path, pl.DataFrame] = {}
) -> Iterator[Given]:
    """The rows in the order that `apply` puts them in place; the last that gives a row holds. For files that are not as
    they are on the disk: said, the texts of CSVs of changed rows, and beside, the package's own coefficients files, by
    their paths in it."""
    for part in _each(rows, pkg, dict(beside), said, only_rows=True):
        for name, index, value in part.rows.select("name", "index", "value").iter_rows():
            yield Given(part.named, part.path, row(name, index), part.there(name), index, value)


def given(rows: Rows, pkg: PackageDecl) -> dict[Path, dict[Row, tuple[Named, str]]]:
    """The rows as `apply` puts them in place: {a coefficients file of the package, by its path in it: {the row, however
    its index is spaced: (the last entry to give it, whichever model it is under; the coefficient's name there)}}."""
    out: dict[Path, dict[Row, tuple[Named, str]]] = {}
    for g in each_row(rows, pkg):
        out.setdefault(g.file, {})[g.row] = (g.named, g.name)
    return out


def tables(rows: Rows, pkg: PackageDecl) -> dict[Path, pl.DataFrame]:
    """{a coefficients file of the package, by its path in it: its table with the rows changed}."""
    out: dict[Path, pl.DataFrame] = {}
    for _ in _each(rows, pkg, out):
        pass
    return out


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


def without(text: str, rows: Collection[Row]) -> str | None:
    """The text of a CSV of changed rows without some of them; None when no row is left."""
    lines = csv_lines(text)
    head, *body = [i for i, x in enumerate(lines) if x.strip() and not x.lstrip().startswith("#")]
    columns = [c.strip() for c in next(csv.reader([lines[head]]))]
    gone = set()
    for i in body:
        have = dict(zip(columns, next(csv.reader([lines[i]]))))
        if row(have.get("name", "").strip(), have.get("index", "").strip()) in rows:
            gone.add(i)
    return None if gone == set(body) else "".join(x for i, x in enumerate(lines) if i not in gone)


def named(text: str, model: str, file: str) -> str:
    """project.yaml's text with `coefficients:` naming a CSV of changed rows for a model it names none for, beside the
    values it gives the model itself if any, and every other line as it is."""
    have = load_yaml(text) or {}
    now = (have.get(KEY) or {}).get(model, {})  # its values, a CSV that is named already, or null
    values = now if isinstance(now, dict) else {}
    lines, at = text.splitlines(), key_lines(text)
    if not have.get(KEY):
        if KEY in have:  # coefficients: with nothing under it
            lines[at[(KEY,)] - 1] = f"{KEY}:"
            lines.insert(at[(KEY,)], f"  {model}: {file}")
        else:
            lines += ["", f"{KEY}:", f"  {model}: {file}"]
    else:
        inside, said = ((KEY, model), f"{FILE}: {file}") if values else ((KEY,), f"{model}: {file}")
        first = at[(*inside, str(next(iter(values or have[KEY]))))] - 1
        if first == at[inside] - 1:  # {model: file} on one line
            start = lines[first].index("{", lines[first].index(inside[-1]))
            lines[first] = f"{lines[first][:start]}{{{said}, {lines[first][start + 1 :]}"
        else:
            margin = lines[first][: len(lines[first]) - len(lines[first].lstrip())]
            lines.insert(first, f"{margin}{said}")
    want = {**(have.get(KEY) or {}), model: {FILE: file, **values} if values else file}
    entry = f"{model}: {{{FILE}: {file}, ...}}" if values else f"{model}: {file}"
    free = isinstance(now, dict) and FILE not in now
    said = f"name the changed rows yourself, under {KEY}:, as `{entry}`"
    return _reads_as(lines if free else [], {**have, KEY: want}, said)


def with_values(text: str, values: Mapping[tuple[str, str], float]) -> str:
    """project.yaml's text with other numbers for values that it gives itself, by (model, name[key/alternative]), and
    every other line as it is."""
    have = load_yaml(text) or {}
    want = {model: dict(given) if isinstance(given, dict) else given for model, given in have[KEY].items()}
    lines, at = text.splitlines(), key_lines(text)
    for (model, what), value in values.items():
        i, number = at[(KEY, model, what)] - 1, format(value, ".10g")
        want[model][what] = float(number)
        start = lines[i].index(model) if at[(KEY, model)] - 1 == i else 0  # {m: {b: 1}, n: {b: 1}} on one line
        old = re.compile(rf"(?<![\w.]){re.escape(what)}['\"]?\s*:\s*([-+.\w]+)").search(lines[i], start)
        if old is not None:
            lines[i] = lines[i][: old.start(1)] + number + lines[i][old.end(1) :]
    shown = ", ".join(f"{model}: {what} {value:g}" for (model, what), value in values.items())
    return _reads_as(lines, {**have, KEY: want}, f"write the new values yourself, under {KEY}: ({shown})")


def let_go(text: str, models: Collection[str], null: Collection[str] = ()) -> str:
    """project.yaml's text without what `coefficients:` says of these models, and every other line as it is. null: those
    of them that get a null, which drops what the projects that this one extends change."""
    have = load_yaml(text) or {}
    given = have.get(KEY) or {}
    want = {m: v for m, v in given.items() if m not in models} | dict.fromkeys(null)
    body = {k: v for k, v in have.items() if k != KEY}
    root = compose(text)
    at = next((v for k, v in root.value if k.value == KEY), None) if isinstance(root, yaml.MappingNode) else None
    lines = text.splitlines()
    if given and isinstance(at, yaml.MappingNode) and not at.flow_style:
        keys = key_lines(text)
        first = keys[(KEY,)]  # the line after the key's own, from 0
        margin = " " * at.start_mark.column
        entries = [(k.value, k.start_mark.line, v.end_mark.line) for k, v in at.value]
        for i, (model, start, _) in reversed(list(enumerate(entries))):
            if model in models:
                end = entries[i + 1][1] if i + 1 < len(entries) else _last(lines, start, at.start_mark.column) + 1
                while end - 1 > start and not lines[end - 1].strip():
                    end -= 1
                del lines[start:end]
        lines[first:first] = [f"{margin}{m}: null" for m in sorted(null)]
        if not want:
            del lines[first - 1]
    elif null and KEY not in have:
        lines += ["", f"{KEY}:", *(f"  {m}: null" for m in sorted(null))]
    shown = ", ".join(sorted(models))
    return _reads_as(lines, {**body, **({KEY: want} if want else {})}, f"take {shown} out under {KEY}: yourself")


def _last(lines: list[str], start: int, margin: int) -> int:
    """The last line of an entry that starts at `start` and is indented by `margin`."""
    end = start
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= margin:
            break
        if lines[i].strip():
            end = i
    return end


def _reads_as(lines: list[str], want: dict, otherwise: str) -> str:
    """The lines as a text, when it reads as it should."""
    out = "\n".join(lines) + "\n"
    try:
        have = load_yaml(out)
    except yaml.YAMLError:
        have = None
    if have != want:
        raise SpecError(f"project.yaml: {otherwise}")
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
    """A note for each row of a CSV of changed rows with a key that no row of its coefficient has, which may be
    misspelt: it is added, and a row that nothing reads changes nothing. A value is only for numbers that are there."""
    from ...engine import load_coefficients
    from ..choices.coefficient_changes import new_keys as added

    out = []
    for part in _each([named for named in rows if named.value is None], pkg, {}):
        base, where = load_coefficients(_found(pkg, part.path)), part.named.where
        changed = _changed(part.spec, base, part.rows, where)
        out += [f"{where}: {part.named.file.name}: {text}" for text in added(base, changed)]
    return list(dict.fromkeys(out))


def of_csvs(changes: Rows) -> tuple[str, str] | None:
    """(`3 rows`, the CSVs they are in) of one model's changes; None without a CSV. A row that two CSVs give is counted
    once, also when one of them writes its key as 1 and the other as 1.0."""
    files = [named.file for named in changes if named.value is None]
    if not files:
        return None
    given = pl.concat([read(path, KEY) for path in files]).select("name", "index").unique()
    n = given.height if len(files) == 1 else len({row(*r) for r in given.iter_rows()})
    return _many(n, "row"), ", ".join(path.name for path in files)


def said(rows: Rows) -> list[str]:
    """One line for the changes, for a run's first lines."""
    parts = []
    for model, changes in by_model(rows).items():
        found = of_csvs(changes)
        if found is not None:
            parts.append(f"{found[0]} of {model} ({found[1]})")
        values = {named.value[0] for named in changes if named.value is not None}
        if values:
            parts.append(f"{_many(len(values), 'value')} of {model} (project.yaml)")
    return [f"{KEY}: changes {', '.join(parts)}"] if parts else []


def notes(rows: Rows, pkg: PackageDecl) -> list[str]:
    """A note for what `coefficients:` gives the package's models where the CSV beside a model shows other numbers: the
    values of each model, what each was and is, and that so many are better in a CSV; and which models have changed rows
    in a CSV, where the project has the model's own CSV too."""
    values: dict[tuple[str, str], dict[Named, _Part]] = {}
    csvs: dict[Path, dict[Named, int]] = {}  # of each project folder: the rows that a CSV of it changes
    for part in _each(rows, pkg, {}):
        named, folder = part.named, Path(part.named.by).resolve().parent
        if named.value is not None:
            values.setdefault((named.by, named.model), {})[named] = part
        elif _found(pkg, part.path).resolve().is_relative_to(folder):
            of = csvs.setdefault(folder, {})
            of[named] = of.get(named, 0) + part.rows.height
    out = []
    for parts in values.values():
        first, n = next(iter(parts)), len(parts)
        files = ", ".join(dict.fromkeys(part.path.name for part in parts.values()))
        many = f"; so many are easier to find in {files} itself, or in a CSV of changed rows" if n > MANY else ""
        what = _five([_went_over(part) for part in parts.values()])
        out.append(f"{first.at}: {KEY}.{first.model}: {_many(n, 'value')} over {files}: {what}{many}")
    for folder, of in csvs.items():
        what = _five([f"{named.model} ({_many(n, 'row')} of {_in(folder, named.file)})" for named, n in of.items()])
        out.append(f"{next(iter(of)).at}: {KEY}: changed rows go over the CSV beside the model: {what}")
    return out


def left_out(rows: Rows, pkg: PackageDecl) -> list[str]:
    """A note for the changes of each model that a scenario leaves out, as it brings the coefficients file whole."""
    left: Rows = []
    for _ in _each(rows, pkg, {}, left=left) if pkg.whole else ():
        pass
    out: dict[tuple[str, str], Rows] = {}
    for named in dict.fromkeys(left):
        out.setdefault((named.by, named.model), []).append(named)
    return [
        f"{mine[0].at}: {KEY}.{model}: does not go over the coefficients that the scenario brings for {model} (specs:), which "
        "are read as they are"
        for (_, model), mine in out.items()
    ]


def _in(folder: Path, file: Path) -> str:
    """A file as project.yaml names it."""
    return file.relative_to(folder).as_posix() if file.is_relative_to(folder) else file.name


def _five(shown: list[str]) -> str:
    return ", ".join(shown[:5] + [f"{len(shown) - 5} more"] * (len(shown) > 5))


def _went_over(part: _Part) -> str:
    """`coef_ivt[work] -0.0134 -> -0.02`."""
    assert part.named.value is not None
    what, value = part.named.value
    if all(cell.value == value for cell in part.was):
        return f"{what} {value:g}, as it is without"
    return f"{what} {f'{part.was[0].value:g}' if len(part.was) == 1 else f'{len(part.was)} numbers'} -> {value:g}"


def _many(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _by_prefix(changes: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """The rows of the model itself (""), of its sample ("sample") and of each logsum ("logsum.<name>")."""
    out: dict[str, list[dict]] = {}
    for row in changes.iter_rows(named=True):
        head, _, rest = row["name"].rpartition(".")
        out.setdefault(head, []).append({**row, "name": rest})
    return {k: pl.DataFrame(v, schema=changes.schema) for k, v in out.items()}


def _parts(model, prefix: str, changes: pl.DataFrame, pkg: PackageDecl, where: str, gone: Collection[Path] = ()):
    """(spec, its coefficients file in the package, its rows) for the rows given under one prefix. An extension's own
    kind of model may read several files: a row goes to the one that has its name. gone: the files that a scenario brings and
    these rows are not for; one whose name is in none goes with them."""
    from ...engine import load_coefficients

    if prefix:
        yield (*_sub(model, prefix, pkg, where), changes)
        return
    if not isinstance(model, ExtensionModel):
        (spec,) = specs_of(model)
        if not spec.coefficients:
            raise SpecError(f"{where}: the model has no coefficients file to change")
        yield spec, _place(pkg, spec), changes
        return
    specs = _files(model, pkg)
    names = {path: set(load_coefficients(_found(pkg, path))["name"]) for path in specs}
    for name in changes["name"].unique(maintain_order=True):
        path = next((p for p in specs if name in names[p]), next((p for p in specs if p in gone), None))
        if path is None:
            raise SpecError(f"{where}: no coefficient {name!r}{near(name, set().union(*names.values()))}")
        yield specs[path], path, changes.filter(pl.col("name") == name)


def files(pkg: PackageDecl, model: str) -> set[Path]:
    """The coefficients files, by their paths in the package, that its models of this name read themselves."""
    named = [spec for s in pkg.models if s.label == model for spec in specs_of(s.load())]
    return {_place(pkg, spec) for spec in named if getattr(spec, "coefficients", None)}


def _files(model: ExtensionModel, pkg: PackageDecl) -> dict[Path, ChoiceModel]:
    """The coefficients files of an extension's own kind of model, each with a spec that reads it, in the order that a
    name is looked up in them."""
    return {_place(pkg, s): s for s in reversed(model.specs()) if getattr(s, "coefficients", None)}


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


def cells(pkg: PackageDecl, model: str, tables: Mapping[Path, pl.DataFrame] | None = None) -> list[Cell]:
    """Every number of the coefficients of one of the package's models, of its sample and of its logsums, with the rows
    that the project and the scenario change in place. tables: while those changes are made, the files changed so far, by
    their paths in the package; every other file is then as the package has it."""
    from ...engine import ALT_COLUMN, ANY, KEY_SEP, index_patterns, load_coefficients

    step = next(s for s in pkg.models if s.label == model)
    loaded = step.load()
    parts: list[tuple[str, ChoiceModel, Path]] = []
    if isinstance(loaded, ExtensionModel):
        parts += [("", s, path) for path, s in _files(loaded, pkg).items()]
    else:
        parts += [("", s, _place(pkg, s)) for s in specs_of(loaded) if s.coefficients]
    if isinstance(loaded, ChoiceModel):
        subs = ["sample"] if loaded.sample is not None and loaded.sample.spec else []  # else the rows are its own
        for prefix in [*subs, *(f"logsum.{n}" for n in loaded.logsums)]:
            spec = (
                load_sample_spec(loaded) if prefix == "sample" else load_logsum_spec(loaded, prefix[len("logsum.") :])
            )
            if spec.coefficients and any(own_file(spec).is_relative_to(root.resolve()) for root in pkg.roots):
                parts.append((f"{prefix}.", *_sub(loaded, prefix, pkg, model)))  # another package's go by its own model
    out: list[Cell] = []
    of: dict[str, Path] = {}  # name -> the file a changed row of that name goes to: the first that has it (`_parts`)
    for prefix, spec, path in parts:
        table = None if tables is None else tables.get(path)
        if table is None:
            changed = pkg.changed.get(path) if tables is None else None
            table = load_coefficients(changed or _found(pkg, path))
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
        if model.sample.spec is None:
            raise SpecError(f"{where}: {model.name} draws its sample by its own coefficients: leave sample. out")
        spec = load_sample_spec(model)
    elif isinstance(model, ChoiceModel) and prefix.removeprefix("logsum.") in model.logsums:
        spec = load_logsum_spec(model, prefix.removeprefix("logsum."))
    else:
        have = [f"logsum.{n}" for n in model.logsums] if isinstance(model, ChoiceModel) else []
        have += ["sample"] if isinstance(model, ChoiceModel) and model.sample is not None and model.sample.spec else []
        raise SpecError(
            f"{where}: no model {prefix!r} that it reads"
            + (f"; it reads {', '.join(have)}" if have else "; a row starts with a coefficient's own name")
        )
    if not spec.coefficients:
        raise SpecError(f"{where}: {prefix} has no coefficients file to change")
    return spec, _place(pkg, spec)


def _place(pkg: PackageDecl, spec) -> Path:
    """A spec's coefficients file, by its path in the package."""
    return pkg.relative(own_file(spec))


def _found(pkg: PackageDecl, path: Path) -> Path:
    found = pkg.find(path)
    if found is None:
        raise SpecError(f"package {pkg.name}: there is no coefficients file {path}")
    return found


def _changed(spec, table: pl.DataFrame, changes: pl.DataFrame, where: str) -> pl.DataFrame:
    from ...engine import ALT_COLUMN
    from ..choices.coefficient_changes import override_table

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
    from ...engine import ALT_COLUMN, KEY_SEP
    from ..choices.coefficient_changes import reads_of

    out: Reads = {}
    for name, index, alt in table.select("name", "index", ALT_COLUMN).iter_rows():
        by_alt, lengths = out.get(name, (False, set()))
        keys = (len(index.split(KEY_SEP)) if index else 0) + bool(alt)
        out[name] = (by_alt or bool(alt), lengths if index == "*" else lengths | {keys})
    return out | reads_of(spec) if isinstance(spec, ChoiceModel) else out


# --------------------------------------------------------------------------- the cache folder
def _write(table: pl.DataFrame, path: Path, package: str) -> Path:
    """The table as a coefficients CSV in the cache folder, in a folder named by its contents."""
    from ...engine import ALT_COLUMN
    from ...kernels.cache import folder
    from ..choices.coefficient_changes import csv_layout

    alternatives = [a for a in table[ALT_COLUMN].unique(maintain_order=True) if a]
    text = (
        f"# {package}/{path.as_posix()} with the rows that {KEY}: of the project or the scenario changes\n"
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
                insist(file.unlink, file.parent)
                file.parent.rmdir()
        except OSError:
            continue  # another process did, or reads it
