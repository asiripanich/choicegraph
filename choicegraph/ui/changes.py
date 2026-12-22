"""What differs between two texts of one file, as single changes a person can read and take back: a number of a
coefficients CSV, a term, an entry of a spec, a row.

`changes_between(base, now, ...)` compares what the files hold, not their lines, so a comment or a blank line is no
change. `without(base, now, changes)` gives `now` with some of the changes taken back: the lines of each go back to
what `base` has and every other line stays. The result is read back: it must hold exactly what was meant, else
nothing is changed.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import yaml

from .._yaml import load_yaml
from .edits import EditError, _line, _written
from .model import NOTE, TERM_KEYS, _term_spans

Path_ = tuple  # the keys to an entry: ("prepare", "derived", "tour_hour")


@dataclass
class Difference:
    kind: str  # number, text, row, term or entry
    name: str  # the coefficient, the entry's keys joined with dots, or "term 3"
    was: str | None  # as the file writes it; None: it was not there
    now: str | None  # None: it is gone
    at: tuple[str, ...] = ()  # a number's row index and column
    id: str = ""
    where: Any = field(default=None, repr=False)  # how to take it back


def _named(changes: list[Difference]) -> list[Difference]:
    """Each change with an id made of what it says, so that an id sent back names the same change or none."""
    seen: dict[str, int] = {}
    for c in changes:
        words = "\0".join(map(str, (c.kind, c.name, c.at, c.was, c.now)))
        n = seen[words] = seen.get(words, 0) + 1
        c.id = hashlib.sha1(f"{words}\0{n}".encode()).hexdigest()[:12]
    return changes


def changes_between(base: str, now: str, suffix: str) -> list[Difference]:
    if base == now:
        return []
    return _named(_csv_changes(base, now) if suffix == ".csv" else _yaml_changes(base, now))


def without(base: str, now: str, suffix: str, ids: Iterable[str]) -> str:
    """`now` with the changes of these ids taken back."""
    wanted = set(ids)
    text = now
    while True:  # one at a time: each moves the lines of the others
        left = [c for c in changes_between(base, text, suffix) if c.id in wanted]
        if not left:
            return text
        c = left[-1]
        got = _csv_without(base, text, c) if suffix == ".csv" else _yaml_without(base, text, c)
        after = changes_between(base, got, suffix)
        if len(after) != len(changes_between(base, text, suffix)) - 1:
            raise EditError(f"{c.name} could not be put back as it was; put it right in the file by hand")
        text = got


def same(base: str, now: str, suffix: str) -> bool:
    """Whether the files hold the same, comments and all: then a copy of base is not needed."""
    if base == now:
        return True
    return not changes_between(base, now, suffix) and _comments(base) == _comments(now)


def _comments(text: str) -> list[str]:
    return [s.split("#", 1)[1].strip() for s in text.splitlines() if "#" in s]


# ---------------------------------------------------------------------- CSV
@dataclass
class _Row:
    line: int  # from 0
    key: tuple[str, int]  # the row's key, and which one of that key
    index: str
    name: str
    cells: dict[str, str]
    raw: dict[str, str]


def _csv_rows(text: str) -> tuple[list[str], list[_Row]]:
    lines = text.splitlines(keepends=True)
    header = next(csv.reader([lines[0]])) if lines else []
    named = "name" in header
    count: dict[str, int] = {}
    rows = []
    for n, line in enumerate(lines[1:], start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        values = [v.strip() for v in next(csv.reader([line.rstrip("\n")]))]
        cells = dict(zip(header, values + [""] * (len(header) - len(values))))
        name, index = cells.get("name", ""), cells.get("index", "")
        key = (f"{name}/{index}" if index else name) if named else ",".join(values)
        count[key] = count.get(key, 0) + 1
        rows.append(_Row(n, (key, count[key]), index, name, cells, dict(zip(header, _written(line, len(header))))))
    return header, rows


def _csv_changes(base: str, now: str) -> list[Difference]:
    head_a, a = _csv_rows(base)
    head_b, b = _csv_rows(now)
    of_a, of_b = {r.key: r for r in a}, {r.key: r for r in b}
    out = []
    for r in b:
        old = of_a.get(r.key)
        if old is None:
            out.append(Difference("row", r.name or r.key[0], None, _said(r), (r.index,) if r.index else (), where=r))
            continue
        for column in dict.fromkeys([*head_a, *head_b]):
            x, y = old.cells.get(column, ""), r.cells.get(column, "")
            if x != y and not (x and y and _equal(x, y)):
                kind = "text" if column == NOTE else "number"
                out.append(
                    Difference(kind, r.name, x, y, (r.index, column), where=(r, column, old.raw.get(column, "")))
                )
    for r in a:
        if r.key not in of_b:
            out.append(Difference("row", r.name or r.key[0], _said(r), None, (r.index,) if r.index else (), where=r))
    return out


def _said(row: _Row) -> str:
    if not row.name:
        return row.key[0]
    return ", ".join(v for c, v in row.cells.items() if v and c not in ("name", "index", NOTE)) or "blank"


def _equal(x: str, y: str) -> bool:
    try:
        return float(x) == float(y)
    except ValueError:
        return False


def _csv_without(base: str, now: str, c: Difference) -> str:
    lines = now.splitlines(keepends=True)
    if c.kind in ("number", "text"):
        row, column, raw = c.where
        line = lines[row.line]
        header = next(csv.reader([lines[0]]))
        cells = _written(line, len(header))
        cells[header.index(column)] = raw
        lines[row.line] = ",".join(cells) + ("\n" if line.endswith("\n") else "")
    elif c.was is None:
        del lines[c.where.line]
    else:  # after the row that stood before it
        header = next(csv.reader([lines[0]]))
        _, mine = _csv_rows(now)
        here = {r.key: r.line for r in mine}
        before = [r.key for r in _csv_rows(base)[1]]
        above = [here[k] for k in before[: before.index(c.where.key)] if k in here]
        at = (above[-1] if above else 0) + 1
        if not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines.insert(at, _line([c.where.cells.get(h, "") for h in header], "\n"))
    return "".join(lines)


# ---------------------------------------------------------------------- YAML
@dataclass
class _Entry:
    path: Path_
    first: int  # its lines, from 0; last is the line after
    last: int
    value: Any


def _entries(text: str) -> tuple[list[_Entry], list[_Entry]]:
    """(every entry but the terms, the terms), each with the lines it is written on. An entry is a key whose value
    is not a mapping over several lines; such a mapping's own keys are entries."""
    raw = load_yaml(text) or {}
    root = yaml.compose(text)
    if not isinstance(raw, dict) or not isinstance(root, yaml.MappingNode):
        return [], []
    lines = text.splitlines(keepends=True)
    terms_key = next((k for k in TERM_KEYS if isinstance(raw.get(k), list)), None)
    out: list[_Entry] = []

    def trimmed(first: int, last: int) -> int:
        while last - 1 > first and (not lines[last - 1].strip() or lines[last - 1].lstrip().startswith("#")):
            last -= 1
        return last

    def walk(node: yaml.MappingNode, value: dict, path: Path_, end: int) -> None:
        keys = [k.start_mark.line for k, _ in node.value]
        for n, (k, v) in enumerate(node.value):
            here = (*path, str(k.value))
            last = keys[n + 1] if n + 1 < len(keys) else end
            held = {str(a): b for a, b in value.items()}[str(k.value)]
            if not path and k.value == terms_key:
                continue
            if isinstance(v, yaml.MappingNode) and not v.flow_style and isinstance(held, dict):
                walk(v, held, here, last)
            else:
                out.append(_Entry(here, keys[n], trimmed(keys[n], last), held))

    walk(root, raw, (), len(lines))
    terms = []
    if terms_key is not None:
        spans = _term_spans(text, terms_key, len(raw[terms_key]))
        terms = [
            _Entry((terms_key, i), first - 1, last, " ".join(str(item).split()))
            for i, (item, (first, last)) in enumerate(zip(raw[terms_key], spans))
        ]
    return out, terms


def _yaml_changes(base: str, now: str) -> list[Difference]:
    (a, terms_a), (b, terms_b) = _entries(base), _entries(now)
    of_a, of_b = {e.path: e for e in a}, {e.path: e for e in b}
    out = []
    for e in b:
        old = of_a.get(e.path)
        if old is None or old.value != e.value:
            out.append(Difference("entry", _dotted(e.path), _flow(old), _flow(e), e.path, where=(old, e)))
    out += [
        Difference("entry", _dotted(e.path), _flow(e), None, e.path, where=(e, None)) for e in a if e.path not in of_b
    ]
    matcher = difflib.SequenceMatcher(a=[t.value for t in terms_a], b=[t.value for t in terms_b], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            was = terms_a[i1 + k] if i1 + k < i2 else None
            new = terms_b[j1 + k] if j1 + k < j2 else None
            place = min(j1 + k, len(terms_b))  # where a term that is gone goes back
            n = (new.path[1] if new is not None else was.path[1] if was is not None else 0) + 1
            out.append(
                Difference(
                    "term",
                    f"term {n}",
                    was.value if was else None,
                    new.value if new else None,
                    where=(was, new, place, terms_b),
                )
            )
    return out


def _dotted(path: Path_) -> str:
    return ".".join(map(str, path))


def _flow(entry: _Entry | None) -> str | None:
    from .step_edits import flow

    if entry is None:
        return None
    return " ".join(entry.value.split()) if isinstance(entry.value, str) else flow(entry.value)


def _yaml_without(base: str, now: str, c: Difference) -> str:
    lines = now.splitlines(keepends=True)
    theirs = base.splitlines(keepends=True)
    was, new = c.where[0], c.where[1]
    back = [s if s.endswith("\n") else s + "\n" for s in theirs[was.first : was.last]] if was is not None else []
    if new is not None:
        if back and c.kind == "term":  # terms may stand at another indent
            back = _indented(back, lines[new.first])
        lines[new.first : new.last] = back
        if not back and c.kind == "entry":
            lines = _no_empty_parent(lines, now, new)
        return "".join(lines)
    if c.kind == "term":
        _, _, place, mine = c.where
        at = mine[place - 1].last if place else mine[0].first
        if not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = _indented(back, lines[mine[0].first])
        return "".join(lines)
    return _put_in(lines, base, now, was, back)


def _indented(block: list[str], like: str) -> list[str]:
    had = len(block[0]) - len(block[0].lstrip())
    want = len(like) - len(like.lstrip())
    return [" " * want + s[had:] if s.strip() else s for s in block]


def _no_empty_parent(lines: list[str], text: str, gone: _Entry) -> list[str]:
    """Without the keys above an entry taken out, when it was their only one."""
    entries, _ = _entries(text)
    at = gone.first
    for depth in range(len(gone.path) - 1, 0, -1):
        above = gone.path[:depth]
        if any(e.path[:depth] == above and e.path != gone.path for e in entries):
            break
        at -= 1
        while at > 0 and lines[at].strip().split("#")[0].strip() != f"{above[-1]}:":
            at -= 1
        del lines[at]
    return lines


def _put_in(lines: list[str], base: str, now: str, was: _Entry, back: list[str]) -> str:
    """An entry that is gone, put back after the one that stood before it, or at the end of its mapping."""
    order = [e.path for e in _entries(base)[0]]
    here = {e.path: e for e in _entries(now)[0]}
    parent = was.path[:-1]
    beside = [e for e in here.values() if e.path[: len(parent)] == parent]
    if parent and not beside:
        raise EditError(f"{'.'.join(parent)}: is gone from the file; put {_dotted(was.path)} back by hand")
    above = [here[p] for p in order[: order.index(was.path)] if p in here and p[: len(parent)] == parent]
    at = above[-1].last if above else beside[0].first if beside else len(lines)
    if at and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    lines[at:at] = back
    return "".join(lines)
