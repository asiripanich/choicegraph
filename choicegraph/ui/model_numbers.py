"""A model's numbers as a run reads them, an edit of one, and what `coefficients:` changes in the list of changes.

Where a typed number goes:

    project.yaml gives it, itself or by a CSV of changed rows  ->  there (project_coefficients.py)
    the CSV beside the model is the project's own              ->  its cell of that CSV (spec_edits.py)
    that CSV is a starter's                                    ->  a changed row: its other numbers still come from it

Back at the starter's number the row goes. What a changed row cannot say is written in the CSV beside the model, or in
the project's copy of it: a cell made blank, or filled where it was blank, a coefficient that is new, a row taken out.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.editing.file_changes import Difference
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import (
    ROW_OPS,
    Change,
    EditError,
    _line,
    _number,
    _rows,
    _written,
    edit_cells,
    edit_rows,
    own_change,
    plan_edit,
    still_shown,
)
from ..core.editing.spec_reader import Row, read_rows, rows_in
from ..core.settings.coefficient_rows import KEY
from ..core.settings.fitted_values import joined, unused
from ..engine import ALT_COLUMN, KEY_SEP, index_patterns, load_coefficients
from ..errors import SpecError
from .project_coefficients import (
    PROJECT,
    At,
    Entry,
    Given,
    NotAsRows,
    Number,
    Wanted,
    as_said,
    csv_of,
    equal,
    given,
    given_then,
    homes,
    shown,
    starter_of,
    written,
)

if TYPE_CHECKING:
    import polars as pl

    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace, _Loaded


# ---------------------------------------------------------------------- a model's rows
def rows_of(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path) -> tuple[list[str], list[Row]]:
    """The value columns and the rows of a coefficients CSV of a package, with the numbers that `coefficients:` gives in
    place of the CSV's own."""
    columns, rows = read_rows(csv)
    table = _table_of(pkg, csv)
    changed = None if table is None else pkg.changed.get(table)
    if changed is None:
        return columns, rows
    texts = {n.at: e.text for n, e in given(ws, loaded).own.items() if n.of == (pkg.name, table)}
    return _laid_over(columns, rows, load_coefficients(changed), texts)


def _table_of(pkg: "PackageDecl", csv: Path) -> Path | None:
    """A coefficients CSV by its path in the package; None for one that is not in its folders."""
    try:
        return pkg.relative(csv)
    except SpecError:
        return None


def _laid_over(
    columns: list[str], rows: list[Row], table: "pl.DataFrame", texts: Mapping[At, str]
) -> tuple[list[str], list[Row]]:
    """The rows of a CSV with the numbers of the table that a run reads in its place, in the order of that table. One
    that the CSV does not have, or has as a part of a row for several keys, is on line 0. texts: changed numbers as they
    are written."""
    mine = {(r.name, r.index.strip()): r for r in rows}
    part = {(r.name, keys): r for r in reversed(rows) for keys in index_patterns(r.index.strip())}
    out: dict[tuple[str, str], Row] = {}
    for name, index, alt, value in table.select("name", "index", ALT_COLUMN, "value").iter_rows():
        same, column = mine.get((name, index)), alt or "value"
        if (name, index) not in out:
            like = same or part.get((name, index_patterns(index)[0]))
            key = same.key if same else f"{name}/{index}" if index else name
            place, line = (same.index, same.line) if same else (index, 0)
            out[name, index] = Row(key, name, place, line, {}, like.note if like else "", [])
        was = same.values.get(column, "").strip() if same else ""
        said = was if was and float(was) == value else texts.get((name, index_patterns(joined(index, alt))[0]))
        out[name, index].values[column] = said or shown(value)
    columns = list(dict.fromkeys([*columns, *(c for r in out.values() for c in r.values)]))
    for r in out.values():
        r.values = {c: r.values.get(c, "") for c in columns}
    return columns, list(out.values())


def _index_of(index: str, column: str) -> str:
    """The place of a cell as a changed row names it: its row's index, with the alternative last."""
    return joined(index.strip(), "" if column == "value" else column)


def _keys(index: str, column: str) -> list[tuple[str, ...]]:
    """The keys of the numbers that a cell stands for."""
    return index_patterns(_index_of(index, column))


def _cells(rows: Iterable[Row]) -> Iterator[tuple[At, Row, str]]:
    """Each number of the rows, with its row and column."""
    for r in rows:
        for column, text in r.values.items():
            if text.strip():
                for keys in _keys(r.index, column):
                    yield (r.name, keys), r, column


def _below(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path) -> dict[At, str]:
    """The numbers of a CSV as they are without `coefficients:` of this project."""
    of = (pkg.name, pkg.relative(csv))
    its = {at: r.values[column].strip() for at, r, column in _cells(read_rows(csv)[1])}
    return its | {n.at: entry.text for n, entry in given(ws, loaded).below.items() if n.of == of}


def _starters(ws: "Workspace", pkg: "PackageDecl", csv: Path) -> bool:
    """Whether the CSV is a starter's, or stands in for one of a starter's."""
    return starter_of(ws, pkg, csv) is not None


def _from_starter(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path) -> bool:
    """Whether the changes of its numbers are counted from a starter's CSV."""
    return ws.from_starter(loaded) and _starters(ws, pkg, csv)


def over(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path) -> list[dict]:
    """The files that give numbers of this CSV in its place, and how many each gives."""
    table = _table_of(pkg, csv)
    if table not in pkg.changed:
        return []
    now = given(ws, loaded)
    of = Counter(e.file for n, e in {**now.below, **now.own}.items() if n.of == (pkg.name, table))
    return [{"file": ws._shown(file), "rows": count} for file, count in of.items()]


def goes_to(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path, label: str) -> str | None:
    """Where a changed number of a starter's CSV goes; None when the CSV itself is copied. label: the step's."""
    table, said = _table_of(pkg, csv), given(ws, loaded).said
    model = next(homes(ws, loaded, said, (pkg.name, table), [label]), None) if table is not None else None
    return None if model is None else ws._shown(csv_of(ws, said.get(model)) or unused(ws.root / KEY, model))


# ---------------------------------------------------------------------- an edit
def plan(
    ws: "Workspace",
    loaded: "_Loaded",
    label: str,
    found: tuple["PackageDecl", Path, Path | None],
    op: str,
    args: dict,
) -> list[Change]:
    """The changes that one edit of a model's terms or numbers makes, not yet written. label: the step's; found: its
    package, the spec and the spec's coefficients CSV."""
    pkg, spec, csv = found
    table = _table_of(pkg, csv) if csv is not None and op in ROW_OPS else None
    if csv is None or table is None:
        return plan_edit(op, spec, csv, pkg, ws.root, args)
    now, rows = given(ws, loaded), rows_of(ws, loaded, pkg, csv)[1]
    if op == "add_rows":
        there = {r.key for r in rows if not r.line}  # added by changed rows
        for new in args.get("rows") or []:
            if (key := "/".join(str(new[k]).strip() for k in ("name", "index") if new.get(k))) in there:
                raise EditError(f"the project has a row {key} already")
        return plan_edit(op, spec, csv, pkg, ws.root, args)
    want: list[Wanted] = []
    cells: list[tuple[Row, str, str]] = []  # (row, column, text) for the CSV beside the model; column "": the whole row
    instead: list[tuple[Row, str, str]] = []  # what is wanted as such cells, for a number that no changed row can give

    def put(row: Row, column: str, text: str) -> None:
        """One cell set to a number, or made blank."""
        index, was = _index_of(row.index, column), row.values.get(column, "").strip()
        numbers = tuple(Number(pkg.name, table, row.name, keys) for keys in index_patterns(index))
        own, theirs = numbers[0] in now.own, now.below.get(numbers[0])
        if theirs and not text:
            raise EditError(
                f"{row.name}: {ws._shown(theirs.file)} gives this number too, by {KEY}:, and a blank cannot take its "
                f"place; give it 0"
            )
        if text and was and (own or theirs or not (row.line and ws.owned(csv))):
            if not equal(text, was):
                want.append(Wanted(numbers, index, text))
                instead.append((row, column, text))
            return
        want.extend([Wanted(numbers, index, None)] * own)
        cells.append((row, column, text))

    if op == "delete_row":
        row = _row(rows, args.get("line"), args.get("expect"))
        for column, text in row.values.items():
            if text.strip():
                put(row, column, "")
        cells = [(row, "", "")]
    for cell in args.get("cells") or [] if op == "set_cells" else []:
        row, column, text = _row(rows, cell.get("line"), cell.get("expect")), str(cell["column"]), str(cell["value"])
        still_shown(row.key, row.values.get(column, ""), cell.get("was"), text)
        put(row, column, _number(text))
    made = []
    if want:
        try:
            made = written(ws, loaded, _less(ws, loaded, pkg, csv, want), [label])
        except NotAsRows:
            if any(w.numbers[0] in some for w in want for some in (now.own, now.below)):
                raise
            cells += instead
    text = plain(read(csv))
    if _in_csv(text, cells) != text:  # no copy of a starter's for nothing
        made.append(own_change(csv, lambda text: _in_csv(text, cells), pkg, ws.root))
    return made


def _row(rows: list[Row], line: int | None, expect: str | None) -> Row:
    """The row that the page means: by its name and index, or by its line."""
    found = next((r for r in rows if (r.line == line if expect is None else r.key == expect)), None)
    if found is None:
        raise EditError("the CSV changed since the page read it; it has been read again")
    return found


def _less(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path, want: list[Wanted]) -> list[Wanted]:
    """The same, without those that are now what the project has without them, but for a number that a project with a CSV
    of its own gave before the app."""
    below = _below(ws, loaded, pkg, csv)
    then = {} if _from_starter(ws, loaded, pkg, csv) else given_then(ws, loaded, ws.session.original).own
    back = [w.text and all(equal(below.get(n.at), w.text) and n not in then for n in w.numbers) for w in want]
    return [replace(w, text=None) if same else w for w, same in zip(want, back)]


def _in_csv(text: str, cells: Sequence[tuple[Row, str, str]]) -> str:
    """The text of a model's own CSV with these cells set, or a row taken out (column "")."""
    for row, _, _ in cells:
        text, _ = _line_for(text, row)  # one row for each key from here on, where a row for several has one of them
    found = [(_line_for(text, row)[1], column, value) for row, column, value in cells]
    text = edit_cells(text, [{"line": n, "column": c, "value": v} for n, c, v in found if n and c])
    for line in sorted({n for n, column, _ in found if n and not column}, reverse=True):
        text = edit_rows(text, "delete_row", line, None, {})
    return text


@lru_cache(maxsize=4)
def _rows_by_name(text: str) -> dict[str, list[Row]]:
    """The rows of a CSV's text. An edit of many numbers asks for each of them."""
    by: dict[str, list[Row]] = {}
    for row in rows_in(text)[1]:
        by.setdefault(row.name, []).append(row)
    return by


def _line_for(text: str, row: Row) -> tuple[str, int]:
    """The text of a CSV and the line of a row in it, once a row for several keys that has it is written as one for each;
    0 when the CSV does not have it."""
    keys = set(index_patterns(row.index.strip()))
    for r in _rows_by_name(text).get(row.name, []):
        have = index_patterns(r.index.strip())
        if not keys & set(have):
            continue
        if keys == set(have):
            return text, r.line
        lines, _, header = _rows(text)
        cells, at = _written(lines[r.line - 1], len(header)), header.index("index")
        each = [[*cells[:at], _line([KEY_SEP.join(k)], ""), *cells[at + 1 :]] for k in have]
        lines[r.line - 1 : r.line] = [",".join(one) + "\n" for one in each]
        return "".join(lines), r.line + have.index(next(k for k in have if k in keys))
    return text, 0


# ---------------------------------------------------------------------- the list of changes, and back
@dataclass(frozen=True)
class Changed:
    """An entry of `coefficients:`, or a row of its CSVs, that changes numbers of one coefficients file."""

    csv: Path  # that file
    file: Path  # where the entry is
    numbers: tuple[Number, ...]
    cells: list[tuple[str, str, str | None, str]]  # the page's cells: name, index and column, and what each was
    index: str  # where in the coefficient's rows, the alternative apart
    column: str
    was: str | None
    now: str | None
    held: str | None  # what it was when the app started
    here: bool
    older: bool


def changed(ws: "Workspace", loaded: "_Loaded") -> Iterator[Changed]:
    """What `coefficients:` changes, next to the starter's numbers, or for a CSV that is no starter's next to what the
    project had before the app."""
    now = given(ws, loaded)
    then, apps = (given_then(ws, loaded, look) for look in (ws.session.original, ws.session.mine))
    for of in dict.fromkeys(n.of for n in (*now.own, *then.own)):
        pkg = loaded.declarations.packages[of[0]]
        csv = pkg.find(of[1])
        if csv is None or csv.resolve() not in loaded.files(ws):  # no step of the run reads it
            continue
        starters, below = _from_starter(ws, loaded, pkg, csv), _below(ws, loaded, pkg, csv)
        at = {number: (r, column) for number, r, column in _cells(rows_of(ws, loaded, pkg, csv)[1])}
        # what went with a cell of the CSV is that cell's change; what went by itself is one here
        away = () if starters else _cells_then(ws, csv) - below.keys()
        left = [] if starters else then.entries().items()
        gone = [(e, [n for n in its if n not in now.own and n.at not in away]) for e, its in left]
        for entry, its in [*now.entries().items(), *gone]:
            numbers = [n for n in its if n.of == of]
            began, alone, is_now = (_texts(some, below, numbers) for some in (then, apps, now))
            was = [below.get(n.at) for n in numbers] if starters else began
            if _alike(was, is_now):
                continue
            here = not _alike(began, is_now) and _alike(alone, is_now)
            older = not here or starters and any(n in then.own for n in numbers)
            cells: dict[tuple[str, str, str], str] = {}
            for n, text in zip(numbers, was):
                if n.at in at:
                    r, column = at[n.at]
                    cells[r.name, r.index, column] = text or ""
            index, column = KEY_SEP.join(numbers[0].keys) if len(numbers) == 1 else entry.index, ""
            if len(cells) == 1:
                index, column = next(iter(cells))[1:]
            yield Changed(
                csv, entry.file, tuple(numbers), [(*c, text) for c, text in cells.items()], index, column,
                _one(was), _one(is_now), _one(began) if here and older else None, here, older,
            )  # fmt: skip


def _cells_then(ws: "Workspace", csv: Path) -> set[At]:
    """The numbers that a CSV of the project had before the app."""
    text = ws.session.original(csv)
    return {at for at, _, _ in _cells(rows_in(plain(read(csv) if text is None else text))[1])}


def blanked(ws: "Workspace", loaded: "_Loaded", csv: Path) -> Callable[[Difference], str | None]:
    """What a cell of a CSV of the project was before it was made blank: the number that `coefficients:` gave, if any."""
    of = {(pkg.name, table) for pkg in loaded.declarations.packages.values() if (table := _table_of(pkg, csv))}
    given = {n.at: entry.text for n, entry in given_then(ws, loaded, ws.session.original).own.items() if n.of in of}

    def was(c: Difference) -> str | None:
        return c.was if c.now or c.kind != "number" else given.get((c.name, _keys(*c.at)[0]), c.was)

    return was


def _texts(some: Given, below: Mapping[At, str], numbers: Iterable[Number]) -> list[str | None]:
    """What these numbers are with `coefficients:` as it was then."""
    return [some.own[n].text if n in some.own else below.get(n.at) for n in numbers]


def _alike(a: list[str | None], b: list[str | None]) -> bool:
    return all(map(equal, a, b))


def _one(texts: list[str | None]) -> str | None:
    """The number they all are, or how many they are."""
    return texts[0] if all(equal(t, texts[0]) for t in texts) else f"{len(texts)} numbers"


def take_back(
    ws: "Workspace",
    loaded: "_Loaded",
    made: list[Change],
    some: Iterable[Number],
    step: str | None,
    every: bool,
    made_here: bool,
) -> list[Change]:
    """The changes of a revert (made: those of the other files) with `coefficients:` as it is then: these numbers as a
    project has them without it, or with made_here, and in a CSV that is no starter's, as they were before the app. The
    rest of it stays, also when the revert takes project.yaml back whole. step, every: with the numbers of that step, or
    of any, which are in no list while it is out of the run: they go back to what they were before the app."""
    now, then, some = given(ws, loaded), given_then(ws, loaded, ws.session.original), set(some)
    both = dict.fromkeys((*now.own, *then.own))  # in the order of their files
    to: dict[Number, Entry | None] = {}
    for of in dict.fromkeys(n.of for n in both):
        pkg = loaded.declarations.packages[of[0]]
        csv = pkg.find(of[1])
        assert csv is not None  # its numbers were read
        its = [n for n in both if n.of == of]
        if csv.resolve() in loaded.files(ws):
            back = made_here or not _from_starter(ws, loaded, pkg, csv)
            to |= {n: then.own.get(n) if back else None for n in its if n in some}
            if back:  # a changed row that went with a row of the CSV comes back with it
                again = _again(ws, pkg, csv, made)
                to |= {n: then.own[n] for n in its if n not in now.own and n.at in again}
        elif every or step in ws.session.steps_of.get(csv.resolve(), ()):
            to |= {n: then.own.get(n) for n in its}
    top = ws.root / PROJECT
    start = next((c.after for c in made if c.path == top), None)
    if not (to or start or every):
        return made
    ends: dict[Number, Entry | None] = {**now.own, **to}
    as_then = all(equal(_text(ends.get(n)), _text(then.own.get(n))) for n in both)
    files = [path for path in {top, *now.csvs, *then.csvs} if path.exists()]
    if as_then and all(ws.session.mine(path) in (None, read(path)) for path in files):  # nobody else wrote there
        mine = as_said(ws, loaded, then, start)
    else:
        want = [Wanted((n,), KEY_SEP.join(n.keys), _text(entry)) for n, entry in to.items()]
        mine = written(ws, loaded, want, [str(model) for model in then.said], made)
    return [*(c for c in made if c.path != top), *mine]


def _again(ws: "Workspace", pkg: "PackageDecl", csv: Path, made: list[Change]) -> set[At]:
    """The numbers of a model's own CSV that it has again after these changes."""
    c = next((c for c in made if c.path.resolve() == csv.resolve()), None)
    if c is None:
        return set()
    starter = starter_of(ws, pkg, csv) if c.after is None else None
    texts = [c.before or "", c.after or (read(starter) if starter is not None else "")]
    have, will = ({at for at, _, _ in _cells(rows_in(plain(text))[1])} for text in texts)
    return will - have


def _text(entry: Entry | None) -> str | None:
    return None if entry is None else entry.text
