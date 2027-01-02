"""Which column of a table's file is which column of the table: what `rename:` and `links:` of an entry of inputs: say,
as the page Input tables shows it and as it writes it (data_page.py).

    head       the columns of a file and their first values, without reading the rest of it
    filled     each needed column and link -> the column of the file that fills it
    matched    an entry with other columns picked for some of them
    likely     which column of a file is probably meant for each that nothing fills

An entry over the one of a project below says only what differs, as everywhere in project.yaml. A rename for a column that
this file does not have stays while the models need what it gives, as it says what to look for, and goes once they don't:
the run would stop for it.
"""

from __future__ import annotations

import difflib
import functools
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..core.editing.spec_edits import EditError
from ..core.world.inputs import InputDecl, link_column, lost_renames

if TYPE_CHECKING:
    from ..core.packages.declarations import Declarations

ROWS = 200  # of a file, to say what its columns look like


# ---------------------------------------------------------------------- the file
def head(path: Path, comment: str | None = None) -> dict[str, list] | None:
    """The columns of a file with the values of its first rows; None for one that does not read."""
    try:
        seen = path.stat()
    except OSError:
        return None
    return _head(path, comment, seen.st_mtime_ns, seen.st_size)


@functools.lru_cache(maxsize=64)
def _head(path: Path, comment: str | None, _changed: int, _size: int) -> dict[str, list] | None:
    try:
        if path.suffix == ".parquet":
            first = pl.read_parquet(path, n_rows=ROWS)
        else:
            first = pl.read_csv(path, n_rows=ROWS, comment_prefix=comment, infer_schema=False)
    except (OSError, pl.exceptions.PolarsError):
        return None
    return {str(c): first[c].to_list() for c in first.columns}


def some(values: Iterable[object], most: int = 4) -> str:
    """The first few values of a column that differ."""
    said = dict.fromkeys(_short(v) for v in values if v is not None and str(v).strip())
    return ", ".join([*list(said)[:most], *(["..."] if len(said) > most else [])])


def _short(value: object) -> str:
    """A value as it stands, but for the digits that a program wrote: 284.01965 for 284.0196501."""
    said = str(value).strip()
    return f"{float(said):.7g}" if re.fullmatch(r"-?\d+\.\d{4,}", said) else said


# ---------------------------------------------------------------------- what fills what
def _names(d: InputDecl, columns: Collection[str]) -> dict[str, str]:
    """Each column of the file -> its name once it is read."""
    return {c: d.rename.get(c, c) for c in columns}


def filled(d: InputDecl, columns: Collection[str], needed: Iterable[str], links: Collection[str]) -> dict[str, str]:
    """Those of the needed columns and links that the file fills -> the column of the file that does."""
    names = _names(d, columns)
    of = {name: column for column, name in names.items()}
    called = {n: link_column(d, n, of) if n in links else n for n in needed}
    return {n: of[name] for n, name in called.items() if name in of}


def matched(
    table: str,
    own: dict,
    below: dict,
    columns: Collection[str],
    picks: Mapping[str, str | None],
    decl: "Declarations",
    needed: Collection[str],
) -> dict:
    """The entry `own` of a table, over that of the project below, with these columns of its file picked: {column or
    link: the file's column, null for none}. The entries are mappings, and columns are those of the file."""
    links = {link.name for link in decl.one_links(table)}
    at = _entry(table, own, below)
    names, link_from = _names(at, columns), filled(at, columns, links, links)
    for target, column in picks.items():
        if column is not None and column not in names:
            raise EditError(f"the file has no column {column!r}")
        if target in links:
            _pick_link(names, link_from, target, column)
        else:
            _pick_column(names, target, column)
    for name in names.values():
        if (both := [c for c, n in names.items() if n == name])[1:]:
            raise EditError(f"the file would have two columns for {name}: {both[0]} and {both[1]}. Match {name} again")
    said = {link: names[column] for link, column in link_from.items()}
    plain = InputDecl(table)
    said = {link: name for link, name in said.items() if link_column(plain, link, set(names.values())) != name}
    # those below, and of the file before, for a column that this one does not have
    absent = {c: name for c, name in at.rename.items() if c not in names}
    lost = lost_renames(InputDecl(table, rename={**absent, **names}, links=said), columns, decl)
    wanted = {*needed, *(f"{n}_id" for n in needed if n in links)}
    waiting = {c: name for c, name in lost.items() if name in wanted}  # says what to look for in the file
    under = below.get("rename") or {}
    rename = _renames_over(under, own.get("rename") or {}, {**names, **waiting})
    rename |= {c: None for c in lost if c not in waiting and c in under}
    under = below.get("links") or {}
    over = {k: v for k, v in said.items() if under.get(k) != v} | {k: None for k in under if k not in said}
    out: dict[str, Any] = {k: v for k, v in own.items() if k not in ("rename", "links")}
    return out | ({"rename": rename} if rename else {}) | ({"links": over} if over else {})


def _entry(table: str, own: Mapping, below: Mapping) -> InputDecl:
    """What two entries of a table say of its columns together, as core.world.inputs.changed merges them."""

    def both(key: str) -> dict[str, str]:
        found = {**(below.get(key) or {}), **(own.get(key) or {})}
        return {str(k): str(v) for k, v in found.items() if v is not None}

    return InputDecl(table, rename=both("rename"), links=both("links"))


def _pick_column(names: dict[str, str], target: str, column: str | None) -> None:
    for c, name in names.items():
        if name == target and c != column:
            if c == target:
                raise EditError(
                    f"the file has a column {target} of its own, which fills it. Give that one another name in the file "
                    f"to take {column or 'none'} instead"
                )
            names[c] = c
    if column is not None:
        names[column] = target


def _pick_link(names: dict[str, str], link_from: dict[str, str], link: str, column: str | None) -> None:
    link_from.pop(link, None)
    if column is not None:
        link_from[link] = column
        return
    for c, name in names.items():
        if name in (link, f"{link}_id"):
            if c == name:
                raise EditError(f"the file has a column {c} of its own, which fills it")
            names[c] = c


def _renames_over(below: Mapping, own: Mapping, names: Mapping[str, str]) -> dict[str, str | None]:
    """What rename: of an entry says over the one below, for the names that the file's columns get."""
    out: dict[str, str | None] = {}
    for c, name in names.items():
        if name != c and below.get(c) != name:
            out[c] = name
        elif name == c and below.get(c) not in (None, c):
            out[c] = None
    kept = [c for c in own if c in out]  # in the order that the entry has them
    return {c: out[c] for c in [*kept, *(c for c in out if c not in kept)]}


# ---------------------------------------------------------------------- what is probably meant
_WORDS = {  # as surveys and other models call things -> one word for each
    "hh": "household", "hhs": "household", "hhld": "household", "house": "household", "hhold": "household",
    "per": "person", "pers": "person", "persons": "person", "people": "person", "pp": "person", "members": "person",
    "taz": "zone", "maz": "zone", "tz": "zone", "zones": "zone", "zoneid": "zone",
    "num": "n", "no": "n", "nb": "n", "number": "n", "count": "n", "tot": "total",
    "veh": "vehicle", "vehs": "vehicle", "vehicles": "vehicle", "vehicl": "vehicle", "autos": "vehicle", "auto": "vehicle",
    "cars": "vehicle", "car": "vehicle", "workers": "worker", "wrkrs": "worker", "wkrs": "worker",
    "inc": "income", "gender": "sex", "residence": "home", "res": "home", "seq": "id", "key": "id",
    "emp": "employment", "employ": "employment", "stud": "student", "enroll": "enrolment", "enrollment": "enrolment",
}  # fmt: skip
_SMALL = frozenset({"n", "of", "the", "input", "id", "total"})  # words that change little


def _parts(name: str) -> list[str]:
    said = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    out = []
    for word in re.findall(r"[A-Za-z]+|\d+", said):
        word = word.lower()
        if word not in _WORDS and (found := re.fullmatch(r"(hh|per|taz|num)(id|size|inc|income|no|num|veh|n)", word)):
            out += [_WORDS[found[1]], _WORDS.get(found[2], found[2])]
        else:
            out.append(_WORDS.get(word, word))
    return out


def _bare(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _alike(target: str, column: str, table: str) -> float:
    """How alike two names are, 0 to 1."""
    if _bare(target) == _bare(column):
        return 1.0
    a, b = _parts(target), _parts(column)
    own = _WORDS.get(table, table.rstrip("s"))
    if a == b:
        return 0.97
    if a == [own, *b] or b == [own, *a]:  # id in households, for household_id
        return 0.95
    big = lambda parts: {w for w in parts if w not in _SMALL}
    if big(a) and big(a) == big(b):
        return 0.9
    close = difflib.SequenceMatcher(None, _bare(target), _bare(column)).ratio()
    return close if close >= 0.8 and min(len(target), len(column)) >= 4 else 0.0


def likely(
    table: str, wanted: Mapping[str, Sequence[str]], columns: Mapping[str, list], numbers: Collection[str]
) -> dict[str, str]:
    """Which of these columns is probably meant for each name that nothing fills. wanted: a name -> what else it is called, as the
    file of the project below has it. numbers: those that hold numbers, which a column of texts can't be. A name with
    two that are as likely gets none, and a column goes with one name."""
    found = []
    for target, others in wanted.items():
        scores = {
            c: max(_alike(name, c, table) for name in (target, *others))
            for c, values in columns.items()
            if target not in numbers or _of_numbers(values)
        }
        best = max(scores.values(), default=0.0)
        if best > 0:
            found.append((best, target, [c for c, s in scores.items() if s == best]))
    out: dict[str, str] = {}
    for _, target, best_ones in sorted(found, key=lambda f: -f[0]):
        if len(best_ones) == 1 and best_ones[0] not in out.values():
            out[target] = best_ones[0]
    return out


def _of_numbers(values: Iterable[object]) -> bool:
    for v in values:
        try:
            float(str(v).strip() or 0) if v is not None else 0
        except ValueError:
            return False
    return True


def as_entry(said: Any) -> dict:
    """An entry of inputs: as a mapping; a text is its file."""
    return {"file": said} if isinstance(said, str) else dict(said) if isinstance(said, dict) else {}


def written(entry: dict) -> object:
    """An entry as it is written: its file alone where that is all it says."""
    return entry["file"] if set(entry) == {"file"} and entry["file"] is not None else entry
