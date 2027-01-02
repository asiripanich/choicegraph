"""What `coefficients:` of the project's project.yaml gives: read, and written with other numbers.

    project.yaml                                coefficients/tour_mode.csv
      coefficients:                               name,index,value
        tour_mode: coefficients/tour_mode.csv     b_cost,,-0.7

A row of such a CSV stands for one number, or for several (work|school), and so does a value that project.yaml gives
itself (core/settings/coefficient_rows.py). A number changes where it stands. One that nothing gives yet gets a row, as
`choicegraph calibrate --accept` writes it (core/settings/fitted_values.py): in the CSV that project.yaml names for the model,
or in a new one. With its last row a CSV goes, and with the last entry `coefficients:`. Every other line stays as it is.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import polars as pl

from .._yaml import load_yaml
from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import Change, EditError, _line, _rows, _with_column, edit_rows
from ..core.editing.spec_reader import rows_in
from ..core.editing.step_edits import _check, _children, _rewritten, flow
from ..core.packages.run_order import label_in
from ..core.settings import coefficient_rows
from ..core.settings.coefficient_rows import FILE, KEY, Named
from ..core.settings.fitted_values import unused
from ..engine import KEY_SEP, as_coef_table
from ..errors import SpecError

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace, _Loaded

PROJECT = "project.yaml"
HEAD = "name,index,value\n"  # of a new CSV of changed rows

Table = tuple[str, Path]  # a coefficients file: its package, and its path in the package
At = tuple[str, tuple[str, ...]]  # a number in it: the coefficient, and its index with the alternative last
Tables = Mapping[Path, pl.DataFrame]  # a package's own coefficients files that are not as they are on the disk


class Number(NamedTuple):
    """One number of a coefficients file."""

    package: str
    table: Path
    name: str
    keys: tuple[str, ...]

    @property
    def of(self) -> Table:
        return self[:2]

    @property
    def at(self) -> At:
        return self[2:]


@dataclass(frozen=True)
class Entry:
    """What gives some numbers: a row of a CSV of changed rows, or a value that project.yaml gives itself."""

    file: Path
    at: tuple  # the row (coefficient_rows.row); or the model, and name[key/alternative]
    index: str  # which numbers of the coefficient, as it says it, the alternative last
    text: str  # the number, as it is written


@dataclass
class Given:
    """What `coefficients:` says at one time."""

    said: dict[str, Any]  # as project.yaml has it: a model -> a CSV, or a few values
    csvs: dict[Path, str] = field(default_factory=dict)  # those it names -> their texts
    own: dict[Number, Entry] = field(default_factory=dict)
    below: dict[Number, Entry] = field(default_factory=dict)  # given by the projects that this one extends

    def entries(self) -> dict[Entry, list[Number]]:
        out: dict[Entry, list[Number]] = {}
        for number, entry in self.own.items():
            out.setdefault(entry, []).append(number)
        return out


@dataclass(frozen=True)
class Wanted:
    """What some numbers are to be; None: `coefficients:` is to say nothing of them."""

    numbers: tuple[Number, ...]
    index: str  # of a row for them, the alternative last
    text: str | None


class NotAsRows(EditError):
    """A number that `coefficients:` cannot give."""


# ---------------------------------------------------------------------- reading
def given(ws: "Workspace", loaded: "_Loaded") -> Given:
    """What it says now."""
    if loaded.given is None:
        loaded.given = _read(ws, loaded, _said_in(_on_disk(ws.root / PROJECT)), _on_disk)
    return loaded.given


def given_then(ws: "Workspace", loaded: "_Loaded", look: Callable[[Path], str | None]) -> Given:
    """What it said before the app (look: Session.original), or would say as the app alone left the files
    (Session.mine)."""
    texts: dict[Path, str] = {}

    def text_of(path: Path) -> str | None:
        held = look(path)
        return texts.get(path) or (_on_disk(path) if held is None else plain(held))

    now, said = given(ws, loaded), _said_in(text_of(ws.root / PROJECT))
    named = {csv_of(ws, entry) for entry in said.values()}
    for model, entry in now.said.items():
        path = csv_of(ws, entry)
        if path in now.csvs and path not in named:  # the app named it: rows that someone else wrote in it were there
            text = HEAD + (text_of(path) or "")
            if rows_in(text)[1]:
                said[model], texts[path] = _with_csv(said.get(model), path.relative_to(ws.root).as_posix()), text
    csvs = [path for path in ws.session.files if path.suffix == ".csv"]
    same = all(text_of(path) == text for path, text in now.csvs.items())
    if said == now.said and same and all(text_of(path) == _on_disk(path) for path in csvs):
        return now
    return _read(ws, loaded, said, text_of, csvs)


def _with_csv(entry: Any, name: str) -> Any:
    """A model's entry of `coefficients:` that names this CSV too, beside the values it gives itself."""
    return {FILE: name, **entry} if entry else name


def _on_disk(path: Path) -> str | None:
    return plain(read(path)) if path.exists() else None


def _said_in(text: str | None) -> dict[str, Any]:
    raw = load_yaml(text or "")
    said = raw.get(KEY) if isinstance(raw, dict) else None
    return said if isinstance(said, dict) else {}


def csv_of(ws: "Workspace", entry: Any) -> Path | None:
    """The CSV that a model's entry of `coefficients:` names."""
    name = entry.get(FILE) if isinstance(entry, dict) else entry
    return (ws.root / name).resolve() if isinstance(name, str) else None


def parents_rows(ws: "Workspace", loaded: "_Loaded") -> list[Named]:
    """What the projects that this one extends change."""
    return [n for n in loaded.decl.changed_rows if Path(n.by).resolve() != ws.root / PROJECT]


def _read(
    ws: "Workspace",
    loaded: "_Loaded",
    said: dict[str, Any],
    text_of: Callable[[Path], str | None],
    beside: Collection[Path] = (),
) -> Given:
    """said: what project.yaml has under `coefficients:`. text_of: the texts of the CSVs, and beside, those of the models
    that may have another text there than on the disk."""
    top = ws.root / PROJECT
    out, mine = Given(said), []
    for model, entry in said.items():
        path = csv_of(ws, entry)
        if path is not None and (text := text_of(path)) is not None:
            out.csvs[path] = text
            mine.append(Named(str(model), path, str(top), 0))
        for what, value in entry.items() if isinstance(entry, dict) else ():
            if what != FILE:
                with suppress(TypeError, ValueError):  # no number, at another time
                    mine.append(Named(str(model), top, str(top), 0, (str(what), float(value))))
    theirs = parents_rows(ws, loaded)
    if not (theirs or mine):
        return out
    decl = replace(loaded.decl, changed_rows=[*theirs, *mine])
    texts = {path: _numbers_of(text) for path, text in out.csvs.items()}
    for pkg in loaded.declarations.packages.values():
        tables = dict(_tables(ws, pkg, text_of, beside))
        for line in _lines(theirs, mine, decl.with_named(pkg), out.csvs, tables):
            named, at = line.named, coefficient_rows.row(line.name, line.index)
            entry = Entry(named.file, at, line.index, texts.get(named.file, {}).get(at) or shown(line.value))
            if named.value is not None:
                what = named.value[0]
                index = coefficient_rows.split(what, KEY)[1] or ""
                entry = Entry(named.file, (named.model, what), index, shown(line.value))
            to = out.own if named.by == str(top) else out.below
            to |= {Number(pkg.name, line.file, line.row[0], keys): entry for keys in line.row[1]}
    return out


def _tables(
    ws: "Workspace", pkg: "PackageDecl", text_of: Callable[[Path], str | None], beside: Collection[Path]
) -> Iterator[tuple[Path, pl.DataFrame]]:
    """Those of these files that are of the package, by their paths in it. A copy that goes leaves the starter's."""
    for path in beside:
        with suppress(SpecError):  # not in its folders
            table, text, below = pkg.relative(path), text_of(path), starter_of(ws, pkg, path)
            text = _on_disk(below) if text is None and below is not None else text
            if text:
                rows = pl.read_csv(io.BytesIO(text.encode()), comment_prefix="#", infer_schema_length=0)
                yield table, as_coef_table(rows, path.stem)


def starter_of(ws: "Workspace", pkg: "PackageDecl", path: Path) -> Path | None:
    """The starter's file that the project's own copy at `path` stands in for."""
    try:
        rel = pkg.relative(path)
    except SpecError:
        return None
    below = (r / rel for r in pkg.roots if not ws.owned(r))
    return next((p for p in below if p.exists()), None)


def _lines(
    theirs: list[Named],
    mine: list[Named],
    pkg: "PackageDecl",
    csvs: Mapping[Path, str],
    tables: Tables,
) -> Iterator[coefficient_rows.Given]:
    try:
        yield from list(coefficient_rows.each_row([*theirs, *mine], pkg, csvs, tables))
        return
    except SpecError:  # at another time, something for a number that is not there now: the rest is as it was
        yield from coefficient_rows.each_row(theirs, pkg, {}, tables)
    for n in mine:
        with suppress(SpecError, StopIteration):
            there = {c.name for c in coefficient_rows.cells(pkg, n.model, tables)}
            some = {} if n.value is not None else {n.file: _only(csvs[n.file], there)}
            yield from [g for g in coefficient_rows.each_row([*theirs, n], pkg, some, tables) if g.named is n]


def _only(text: str, names: Collection[str]) -> str:
    """A CSV of changed rows without those of other coefficients."""
    out = {r.line for r in rows_in(text)[1] if r.name not in names}
    return "".join(line for n, line in enumerate(_rows(text)[0], 1) if n not in out)


def _numbers_of(text: str) -> dict[tuple, str]:
    """The numbers of a CSV of changed rows, as they are written."""
    return {coefficient_rows.row(r.name, r.index.strip()): r.values.get("value", "").strip() for r in rows_in(text)[1]}


def shown(value: float) -> str:
    text = f"{value:.15g}"
    return text if float(text) == value else repr(value)


def equal(a: str | None, b: str | None) -> bool:
    """Whether two texts are one number."""
    return a == b or bool(a and b) and float(a) == float(b)  # type: ignore[arg-type]


# ---------------------------------------------------------------------- writing
def written(
    ws: "Workspace",
    loaded: "_Loaded",
    want: Sequence[Wanted],
    models: Collection[str],
    others: Sequence[Change] = (),
) -> list[Change]:
    """The changes of project.yaml and of the CSVs it names that give these numbers. models: more of them to name for a
    row (homes). others: the changes of files that are written with these; one of project.yaml is where these start."""
    top = ws.root / PROJECT
    after = {c.path: None if c.after is None else plain(c.after) for c in others if c.path != top}
    beside = [path for path in after if path.suffix == ".csv"]

    def text_of(path: Path) -> str | None:
        return after[path] if path in after else _on_disk(path)

    tables = {p.name: dict(_tables(ws, p, text_of, beside)) for p in loaded.declarations.packages.values()}
    then, gives = _with(ws, loaded, want, models, tables)
    made = as_said(ws, loaded, then, next((c.after for c in others if c.path == top), None))
    after |= {c.path: None if c.after is None else plain(c.after) for c in made}
    got = _read(ws, loaded, _said_in(text_of(top)), text_of, beside).own
    if got.keys() != gives.keys() or not all(equal(got[n].text, text) for n, text in gives.items()):
        raise NotAsRows(f"{KEY}: in project.yaml cannot give this number to one model alone; change it in the files")
    return made


def as_said(ws: "Workspace", loaded: "_Loaded", what: Given, start: str | None = None) -> list[Change]:
    """The changes that make project.yaml and the CSVs it names say this; one with no row left goes."""
    top, out = ws.root / PROJECT, []
    texts = {**dict.fromkeys(given(ws, loaded).csvs), **{path: text or None for path, text in what.csvs.items()}}
    texts[top] = _project_with(plain(read(top) if start is None else start), what.said)
    for path, text in texts.items():
        before = read(path) if path.exists() else None
        after = None if text is None else as_was(before or "", text)
        if after != before:
            out.append(Change(path, before, after))
    return out


def _with(
    ws: "Workspace", loaded: "_Loaded", want: Sequence[Wanted], models: Collection[str], tables: Mapping[str, Tables]
) -> tuple[Given, dict[Number, str]]:
    """What `coefficients:` says with these numbers as wanted, and what each number then is. What stands for several
    that are no longer the same becomes a row for each. tables: of each package (_tables)."""
    now = given(ws, loaded)
    said = {model: dict(entry) if isinstance(entry, dict) else entry for model, entry in now.said.items()}
    csvs, gives = dict(now.csvs), {n: e.text for n, e in now.own.items()}
    asked = {n: w.text for w in want for n in w.numbers}
    more = [(w.numbers, w.index, w.text) for w in want if w.text and not any(n in now.own for n in w.numbers)]
    rows: dict[Path, dict[tuple, str | None]] = {}
    for entry, numbers in now.entries().items():
        mine = {n.at: asked[n] for n in numbers if n in asked}
        if not mine:
            continue
        new = {n: mine.get(n.at, entry.text) for n in numbers}  # a row that two files read changes for both
        text = next(iter(new.values())) if len(set(new.values())) == 1 else None
        if text is None:
            more += [((n,), KEY_SEP.join(n.keys), one) for n, one in new.items() if one]
        gives = {n: one for n, one in {**gives, **new}.items() if one}
        if entry.file != ws.root / PROJECT:
            rows.setdefault(entry.file, {})[entry.at] = text
        elif text is None:
            del said[entry.at[0]][entry.at[1]]
        else:
            said[entry.at[0]][entry.at[1]] = int(text) if text.lstrip("+-").isdigit() else float(text)
    added: dict[Path, list[tuple[str, str, str]]] = {}
    for of in dict.fromkeys(numbers[0].of for numbers, _, _ in more):
        some = [m for m in more if m[0][0].of == of]
        wanted = {numbers[0].name for numbers, _, _ in some}
        model, names = _home(ws, loaded, said, of, wanted, models, tables[of[0]])
        path = csv_of(ws, said.get(model))
        if path is None:
            path = unused(ws.root / KEY, model).resolve()
            said[model] = _with_csv(said.get(model), path.relative_to(ws.root).as_posix())
            csvs[path] = HEAD
        added.setdefault(path, []).extend((names[numbers[0].name], index, text) for numbers, index, text in some)
        gives |= {n: text for numbers, _, text in some for n in numbers}
    for path in {**rows, **added}:
        csvs[path] = _csv_with(csvs[path], rows.get(path, {}), added.get(path, []))
    for model, its in list(said.items()):
        path = csv_of(ws, its)
        if path is not None and csvs.get(path) == "":
            its = {k: v for k, v in its.items() if k != FILE} if isinstance(its, dict) else {}
        elif its == now.said.get(model):
            continue
        said[model] = its[FILE] if isinstance(its, dict) and its.keys() == {FILE} else its
        if its == {}:
            del said[model]
    return Given(said, csvs), gives


def homes(
    ws: "Workspace", loaded: "_Loaded", said: Mapping[str, Any], of: Table, more: Collection[str]
) -> Iterator[str]:
    """The models under which `coefficients:` can name changed rows of a coefficients file, the best first: one that
    names a CSV already, a step that reads the file, the one named like it first, and these: they may read it for a
    sample or a logsum."""
    pkg = loaded.decl.with_named(loaded.declarations.packages[of[0]])
    csv, there = pkg.find(of[1]), {s.label for s in pkg.models}
    steps = loaded.files(ws).get(csv.resolve(), []) if csv is not None else []
    named = [model for model in reversed(list(said)) if csv_of(ws, said[model]) is not None]
    for model in dict.fromkeys([*named, *(label_in(s) for s in steps if s.startswith(f"{of[0]}.")), *more]):
        # null: it drops what a project below changes, which a CSV would bring back
        if model in there and said.get(model, "") is not None:
            with suppress(SpecError):  # its spec does not read
                if of[1] in coefficient_rows.files(pkg, model) or model in more:
                    yield model


def _home(
    ws: "Workspace",
    loaded: "_Loaded",
    said: Mapping[str, Any],
    of: Table,
    wanted: set[str],
    more: Collection[str],
    tables: Tables,
) -> tuple[str, dict[str, str]]:
    """The first of them that has these coefficients of the file, and each one's name in a CSV of changed rows."""
    pkg = loaded.decl.with_named(loaded.declarations.packages[of[0]])
    for model in homes(ws, loaded, said, of, more):
        its = [c.name for c in coefficient_rows.cells(pkg, model, tables) if c.file == of[1]]
        names = {name.rpartition(".")[2]: name for name in reversed(its)}  # its own before its sample's
        if wanted <= names.keys():
            return model, names
    raise NotAsRows(f"{KEY}: in project.yaml has no model to name for a changed row of {of[1].name}")


def _csv_with(text: str, new: Mapping[tuple, str | None], more: Sequence[tuple[str, str, str]]) -> str:
    """The text of a CSV of changed rows with other numbers for some rows (None: without the row), and more rows (name,
    index, number) at its end; "" when none is left."""
    rows = [(coefficient_rows.row(r.name, r.index.strip()), r.line) for r in rows_in(text)[1]]
    if not more and all(at in new and new[at] is None for at, _ in rows):
        return ""
    for at, line in reversed(rows):
        if at in new:
            to = new[at]
            text = edit_rows(text, "delete_row" if to is None else "set_cells", line, None, {"value": to or ""})
    lines, top, header = _rows(text)
    if "index" not in header and any(index for _, index, _ in more):
        lines, header = _with_column(lines, top, header, "index")
    if more and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    for name, index, value in more:
        has = {"name": name, "index": index, "value": value}
        lines.append(_line([has.get(h, "") for h in header], "\n"))
    return "".join(lines)


def _project_with(text: str, said: dict[str, Any]) -> str:
    """project.yaml's text with this under `coefficients:`."""
    raw = load_yaml(text) or {}
    if (raw.get(KEY) or {}) == said:
        return text
    if raw.get(KEY) and said:
        return _check(_rewritten(text, (), raw, {**raw, KEY: said}), raw, KEY, said)
    lines = (text if text.endswith("\n") or not text else text + "\n").splitlines(keepends=True)
    block = [f"{KEY}:\n", *(f"  {model}: {flow(entry)}\n" for model, entry in said.items())] if said else []
    if KEY not in raw:
        lines += ["\n", *block]
    else:
        first, last = _children(text, ())[KEY]
        lines[first - 1 : last] = block
        above = first - 2  # the blank line above a block that goes, unless it parts what is left
        if not said and above >= 0 and not lines[above].strip() and not "".join(lines[above + 1 : above + 2]).strip():
            del lines[above]
    return _check("".join(lines), raw, KEY, said or None)
