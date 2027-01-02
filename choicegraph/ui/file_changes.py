"""What differs between two texts of one file, as single changes a person can read and take back: a number of a
coefficients CSV, a term, an entry of a spec, a row.

`changes_between(base, now, ...)` compares what the files hold, not their lines, so a comment or a blank line is no
change. `without(base, now, changes)` gives `now` with some of the changes taken back: the lines of each go back to
what `base` has, a line that was gone goes back under the lines it stood under, and every other line stays. The
result is read back: it must hold exactly what was meant, else nothing is changed. `origins` says which of the
changes were made since a text in between, and which before it.

The terms of two texts are matched in order, the same term with the same term (of two that are the same, the one
written the same way), then a changed one with the one that has a coefficient of it, and what is left between two
matches in pairs: term 3 of one became term 3 of the other. The order of the terms does not change the utility, so one
that reads as a term of the other text in another place is that term, moved, and is no change. One that is gone, or new,
and that the other text has as a comment, was switched off, or on, and takes the comment's place when it goes back.

Of the steps that a package.yaml lists, each one's settings are a change of its own, and so are that it is there or not
and the order of them: one that goes back leaves the others as they are.
"""

from __future__ import annotations

import csv
import hashlib
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, NamedTuple

import yaml

from .._yaml import compose, load_yaml
from ..core.settings.coefficient_rows import csv_lines
from ..spec_expressions import one_line
from ..yaml_lines import key_lines
from .files import carried, header_at, plain
from .spec_edits import EditError, _written
from .spec_reader import NOTE, TERM_KEYS, _term_spans, off_items
from .step_edits import (
    TAKE_OUT,
    _steps_as_block,
    apart,
    flow,
    in_order,
    indented,
    joined,
    label_of,
    listed,
    read_steps,
    set_step_change,
    shifted,
    stages_of,
    steps_without,
    together,
    under,
    with_comments,
)

Path_ = tuple  # the keys to an entry: ("prepare", "derived", "tour_hour")
ORDER = ""  # in place of a step, the order of a list of them
OFF = "switched off"
Edit = tuple[int, int, list[str]]  # the lines from the first number to before the second become these


@dataclass
class Difference:
    kind: str  # number, text, row, term or entry; in a package.yaml setting, what a step says, or place
    name: str  # the coefficient, the entry's keys joined with dots, or "term 3"
    was: str | None  # as the file writes it; None: it was not there
    now: str | None  # None: it is gone
    at: tuple[str, ...] = ()  # a number's row index and column
    id: str = ""
    where: Any = field(default=None, repr=False)  # a row's key and a number's column, an entry's path, or a _Slot
    nothing: str = ""  # what is said where was or now is None: a term can be switched off


class _Slot(NamedTuple):
    """One term's places: in the text compared with, and now."""

    base: int | None
    now: int | None


class _Unlike(Exception):
    """The text does not hold what was meant."""


def _named(changes: list[Difference]) -> list[Difference]:
    """Each change with an id made of what it says, so that an id sent back names the same change or none. The number
    of a term is left out: it is another once a term above it goes."""
    seen: dict[str, int] = {}
    for c in changes:
        words = "\0".join(map(str, (c.kind, "" if c.kind == "term" else c.name, c.at, c.was, c.now)))
        n = seen[words] = seen.get(words, 0) + 1
        c.id = hashlib.sha1(f"{words}\0{n}".encode()).hexdigest()[:12]
    return changes


def changes_between(base: str, now: str, suffix: str, through: str | None = None) -> list[Difference]:
    """through: a text in between, such as the file when the app started; a term is then followed from one to the
    next."""
    if base == now:
        return []
    return _named(_csv_changes(base, now) if suffix == ".csv" else _yaml_changes(base, now, through))


def without(base: str, now: str, suffix: str, ids: Iterable[str], through: str | None = None) -> str:
    """`now` with the changes of these ids taken back; refused when one of them is not there or cannot be."""
    wanted = set(ids)
    back = [c for c in changes_between(base, now, suffix, through) if c.id in wanted]
    if len(back) != len(wanted):
        raise EditError("the change is not there any more; the list has been read again")
    try:
        return _csv_without(base, now, back) if suffix == ".csv" else _yaml_without(base, now, back, through)
    except (yaml.YAMLError, LookupError, ValueError, _Unlike):
        names = ", ".join(dict.fromkeys(c.name for c in back))
        raise EditError(f"{names} could not be put back as it was; put it right in the file by hand") from None


def origins(
    found: list[Difference], base: str, original: str, now: str, suffix: str
) -> dict[str, tuple[list[Difference], bool, str | None]]:
    """For each change from base to now (found through `original`): the changes from `original` to now that are part
    of it, whether `original` had it already, whatever its value then, and that value (None: it was not there)."""
    since, before = changes_between(original, now, suffix), changes_between(base, original, suffix)
    out = {}
    for c in found:
        if not isinstance(c.where, _Slot):
            part = [s for s in since if _same_place(s, c)]
            out[c.id] = (part, any(_same_place(s, c) for s in before), _held(original, c, suffix))
    slots = [c for c in found if isinstance(c.where, _Slot)]
    if slots:
        mine, theirs = ([s for s in side if isinstance(s.where, _Slot)] for side in (since, before))
        then = {s.base: s.now for s in _slots(base, original, None) if s.now is not None}
        came = {s.now: s.base for s in _slots(original, now, None) if s.base is not None}
        parts = {c.id: [s for s in mine if _part_of(s, c, then.get(c.where.base))] for c in slots}
        free = [s for s in mine if not any(s in part for part in parts.values())]
        for c in slots:
            h, i = c.where.base, came.get(c.where.now)
            old = any(h is not None and s.where.base == h or i is not None and s.where.now == i for s in theirs)
            part = parts[c.id]
            if not part and not old:  # of several that read the same, the two lists can name one each
                part = [s for s in free if s.was is not None and s.was == c.was or s.now is not None and s.now == c.now]
            out[c.id] = (part, old, next((s.was for s in part if s.was is not None), None))
    return out


def _part_of(s: Difference, c: Difference, stood: int | None) -> bool:
    """Whether a change of a term since a text in between is part of one from before it. stood: where the term that
    changed stood in that text."""
    if s.where.now is not None and s.where.now == c.where.now:
        return True
    return stood is not None and s.where.base == stood and (s.where.now is None or s.was == c.was)


def _held(text: str, c: Difference, suffix: str) -> str | None:
    """What a text holds in the place of a change that is no term's."""
    if suffix == ".csv":
        row = _csv_rows(text).rows.get(c.where[0])
        if row is None:
            return None if c.kind == "row" else "not there"
        return _said(row) if c.kind == "row" else row.cells.get(c.where[1], "")
    value: Any = _entries(text).raw
    for key in c.where:
        value = _by_name(value).get(key) if isinstance(value, dict) else None
    return None if value is None else _flow(_Entry(c.where, 0, 0, value))


def _same_place(a: Difference, b: Difference) -> bool:
    """Whether one of the changes is in the place of the other: a number and its row, an entry and one inside it."""
    if isinstance(a.where, _Slot) or isinstance(b.where, _Slot):
        return False
    n = min(len(a.where), len(b.where))
    return a.where[:n] == b.where[:n]


def same(base: str, now: str, suffix: str) -> bool:
    """Whether the files hold the same, comments, the order of the terms and all: then a copy of base is not needed."""
    if base == now:
        return True
    if changes_between(base, now, suffix) or _comments(base) != _comments(now):
        return False
    return suffix == ".csv" or [t.value for t in _entries(base).terms] == [t.value for t in _entries(now).terms]


def reordered(then: str, now: str) -> bool:
    """Whether some of the terms that both texts of a spec have stand in another order in one of them."""
    a, b = _entries(then).terms, _entries(now).terms
    common = Counter(t.value for t in a) & Counter(t.value for t in b)
    kept = [(i, j) for i, j in _matched(a, b) if i is not None and j is not None and a[i].value == b[j].value]
    return len(kept) < common.total()


def _comments(text: str) -> list[str]:
    return [s.split("#", 1)[1].strip() for s in text.splitlines() if "#" in s]


# ---------------------------------------------------------------------- lines
def _applied(lines: list[str], edits: list[Edit]) -> str:
    """The lines with the edits made, each edit given by the lines' numbers before any of them. Of several that put
    lines in at one place, the first comes first."""
    out = list(lines)
    if out and not out[-1].endswith("\n") and any(first == len(out) for first, _, _ in edits):
        out[-1] += "\n"
    for k in sorted(range(len(edits)), key=lambda k: (-edits[k][0], edits[k][1] == edits[k][0], -k)):
        first, last, new = edits[k]
        out[first:last] = [s if s.endswith("\n") else s + "\n" for s in new]
    return "".join(out)


# ---------------------------------------------------------------------- CSV
@dataclass
class _Row:
    line: int  # from 0
    text: str  # the line
    key: tuple[str, int]  # the row's key, and which one of that key
    index: str
    name: str
    cells: dict[str, str]
    raw: dict[str, str]


class _Csv(NamedTuple):
    top: int  # the header's line, from 0
    header: list[str]
    rows: dict[tuple[str, int], _Row]


@lru_cache(maxsize=32)
def _csv_rows(text: str) -> _Csv:
    lines = csv_lines(text)
    top = header_at(lines)
    header = next(csv.reader([lines[top]])) if top < len(lines) else []
    named = "name" in header
    count: dict[str, int] = {}
    rows = {}
    for n, line in enumerate(lines[top + 1 :], start=top + 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        values = [v.strip() for v in next(csv.reader([line.rstrip("\n")]))]
        cells = dict(zip(header, values + [""] * (len(header) - len(values))))
        name, index = cells.get("name", ""), cells.get("index", "")
        said = (f"{name}/{index}" if index else name) if named else ",".join(values)
        count[said] = count.get(said, 0) + 1
        key = (said, count[said])
        rows[key] = _Row(n, line, key, index, name, cells, dict(zip(header, _written(line, len(header)))))
    return _Csv(top, header, rows)


def _csv_changes(base: str, now: str) -> list[Difference]:
    _, head_a, a = _csv_rows(base)
    _, head_b, b = _csv_rows(now)
    out = []
    for r in b.values():
        old, at = a.get(r.key), (r.index,) if r.index else ()
        if old is None:
            out.append(Difference("row", r.name or r.key[0], None, _said(r), at, where=(r.key,)))
            continue
        for column in dict.fromkeys([*head_a, *head_b]):
            x, y = old.cells.get(column, ""), r.cells.get(column, "")
            if x != y and not (x and y and _equal(x, y)):
                kind = "text" if column == NOTE else "number"
                out.append(Difference(kind, r.name, x, y, (r.index, column), where=(r.key, column)))
    for r in a.values():
        if r.key not in b:
            at = (r.index,) if r.index else ()
            out.append(Difference("row", r.name or r.key[0], _said(r), None, at, where=(r.key,)))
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


def _csv_without(base: str, now: str, back: list[Difference]) -> str:
    lines, theirs = csv_lines(now), csv_lines(base)
    top_a, head_a, a = _csv_rows(base)
    top, header, b = _csv_rows(now)
    gone = {r.line for key, r in a.items() if key not in b}
    order = list(a)
    edits: list[Edit] = []
    cells: dict[tuple[str, int], dict[str, str]] = {}  # the rows with numbers to put back
    want = {key: dict(r.cells) for key, r in b.items()}
    for c in back:
        key = c.where[0]
        if c.kind in ("number", "text"):
            column = c.where[1]
            if column not in header:
                raise _Unlike
            cells.setdefault(key, dict(b[key].raw))[column] = a[key].raw.get(column, "")
            want[key][column] = a[key].cells.get(column, "")
        elif c.was is None:
            edits.append((b[key].line, b[key].line + 1, []))
            del want[key]
        else:
            row = a[key]
            above = next((k for k in reversed(order[: order.index(key)]) if k in b), None)
            at, start = (b[above].line + 1, a[above].line + 1) if above else (top + 1, top_a + 1)
            at = under(theirs, row.line, start, gone, lines, at)
            line = row.text if header == head_a else ",".join(row.raw.get(h, "") for h in header)
            edits.append((at, at, [line]))
            want[key] = row.cells
    for key, raw in cells.items():
        end = "\n" if b[key].text.endswith("\n") else ""
        edits.append((b[key].line, b[key].line + 1, [",".join(raw[h] for h in header) + end]))
    out = _applied(lines, edits)
    if _filled(r.cells for r in _csv_rows(out).rows.values()) != _filled(want.values()):
        raise _Unlike
    return out


def _filled(rows: Iterable[dict[str, str]]) -> list[list[tuple[str, str]]]:
    return sorted(sorted((c, v) for c, v in row.items() if v) for row in rows)


# ---------------------------------------------------------------------- YAML
@dataclass
class _Entry:
    path: Path_
    first: int  # its lines, from 0; last is the line after
    last: int
    value: Any
    lines: tuple[str, ...] = ()  # a term's, without the space around them
    inside: bool = False  # a mapping whose keys are entries of their own


class _Yaml(NamedTuple):
    raw: dict
    entries: dict[Path_, _Entry]  # with the mappings above them, and the list of terms as one
    terms: list[_Entry]
    off: list[_Entry]  # those that are switched off
    key: str | None  # the terms' key


@lru_cache(maxsize=32)
def _entries(text: str) -> _Yaml:
    """Every entry of a spec, and its terms, each with the lines it is written on. An entry is a key whose value is
    not a mapping over several lines; such a mapping's own keys are entries."""
    raw = load_yaml(text) or {}
    root = compose(text)
    if not isinstance(raw, dict) or not isinstance(root, yaml.MappingNode):
        return _Yaml({}, {}, [], [], None)
    lines = text.splitlines(keepends=True)
    terms_key = next((k for k in TERM_KEYS if isinstance(raw.get(k), list)), None)
    out: dict[Path_, _Entry] = {}

    def trimmed(first: int, last: int) -> int:
        while last - 1 > first and (not lines[last - 1].strip() or lines[last - 1].lstrip().startswith("#")):
            last -= 1
        return last

    def walk(node: yaml.MappingNode, value: dict, path: Path_, end: int) -> None:
        keys = [k.start_mark.line for k, _ in node.value]
        by_name = {str(a): b for a, b in value.items()}
        for n, (k, v) in enumerate(node.value):
            here = (*path, str(k.value))
            last = keys[n + 1] if n + 1 < len(keys) else end
            held = by_name.get(str(k.value))
            inside = isinstance(v, yaml.MappingNode) and not v.flow_style and isinstance(held, dict) and bool(held)
            out[here] = _Entry(here, keys[n], trimmed(keys[n], last), held, inside=inside)
            if inside:
                walk(v, held or {}, here, last)

    walk(root, raw, (), len(lines))
    terms, off = [], []
    if terms_key is not None:
        spans = _term_spans(text, terms_key, len(raw[terms_key]))
        for i, (item, (first, last)) in enumerate(zip(raw[terms_key], spans)):
            written = tuple(s.strip() for s in lines[first - 1 : last])
            terms.append(_Entry((terms_key, i), first - 1, last, one_line(item), written))
        items = off_items(text, terms_key, spans, raw)
        off = [_Entry((terms_key, OFF, i), x.lines[0] - 1, x.lines[1], x.text) for i, x in enumerate(items)]
    return _Yaml(raw, out, terms, off, terms_key)


def _leaves(mine: _Yaml, theirs: _Yaml) -> dict[Path_, _Entry]:
    """The entries of one text to compare with the other's, but for the terms. A mapping that the other writes as one
    entry (on one line, say) is one here too."""
    one = {p for p, e in theirs.entries.items() if not e.inside}
    return {
        p: e
        for p, e in mine.entries.items()
        if p != (mine.key,) and (not e.inside or p in one) and not any(p[:n] in one for n in range(1, len(p)))
    }


def _yaml_changes(base: str, now: str, through: str | None) -> list[Difference]:
    held_a, held_b = _entries(base), _entries(now)
    a, b = _leaves(held_a, held_b), _leaves(held_b, held_a)
    out = []
    stages: list[Any] = [side.raw.get("steps") for side in (held_a, held_b)]
    if all(isinstance(v, dict) and all(isinstance(x, list) for x in v.values()) for v in stages):
        if not in_same_stages(*(list(listed(v)) for v in stages)):  # one change: no stage goes back without the others
            said = _stages_said(stages[0], stages[1])
            out.append(Difference("place", "order of the steps", said[0], said[1], ("steps",), where=("steps",)))
            a, b = ({p: e for p, e in side.items() if p[0] != "steps"} for side in (a, b))
        for p in [p for p in {**a, **b} if p[0] == "steps" and (p not in a or p not in b)]:
            runs = f"runs {', '.join(map(label_of, (a.get(p) or b[p]).value))}"
            said = (runs, "taken out") if p in a else ("not there", runs)
            out.append(Difference("place", f"stage {p[1]}", said[0], said[1], p, where=p))
            a, b = ({q: e for q, e in side.items() if q != p} for side in (a, b))
    for path, e in b.items():
        old = a.get(path)
        if path[0] == "steps" and old is not None and isinstance(old.value, list) and isinstance(e.value, list):
            out += _step_changes(path, old.value, e.value)
        elif old is None or old.value != e.value:
            out.append(Difference("entry", _dotted(path), *_apart(old, e), path, where=path))
    out += [Difference("entry", _dotted(p), _flow(e), None, p, where=p) for p, e in a.items() if p not in b]
    terms_a, terms_b, slots = held_a.terms, held_b.terms, _slots(base, now, through)
    off = _switched(held_a, held_b, slots)
    for slot in slots:
        was = terms_a[slot.base] if slot.base is not None else None
        new = terms_b[slot.now] if slot.now is not None else None
        if was is None or new is None or was.value != new.value:
            n = (slot.now if slot.now is not None else slot.base or 0) + 1
            was_, now_ = was.value if was else None, new.value if new else None
            out.append(Difference("term", f"term {n}", was_, now_, where=slot, nothing=OFF if slot in off else ""))
    return out


def _stages_said(base: dict[str, list], now: dict[str, list]) -> tuple[str, str]:
    """The steps of each stage, in two lists by stage; of a step that says something else in the other, what it says."""
    then, since = ({label_of(x): x for its in side.values() for x in its} for side in (base, now))
    other = {x for x in then if x in since and then[x] != since[x]}

    def said(stages: dict[str, list]) -> str:
        words = {s: [flow(x) if label_of(x) in other else label_of(x) for x in its] for s, its in stages.items()}
        return "; ".join(f"{s}: {', '.join(its)}" for s, its in words.items())

    return said(base), said(now)


def _step_changes(path: Path_, base: list, now: list) -> list[Difference]:
    """What differs between two lists of steps of a package.yaml, of all or of one stage: what a step says, whether it is
    there, and the order of those that are in both. The id of each names the step (`listed`), the order's none. Where a step
    is in another stage, the stages are of the order: neither goes back without the other."""
    stage = path[1] if len(path) > 1 else None
    a, b = (listed(side if stage is None else {stage: side}) for side in (base, now))
    runs, out = f"runs in {stage}" if stage else "runs", []
    restaged = not in_same_stages(list(a), list(b))
    for x in [*a, *(x for x in b if x not in a)]:
        if restaged and x.endswith(":"):
            continue
        name = f"stage {x[:-1]}" if x.endswith(":") else x.removeprefix(f"{stage}: ")
        if x not in b or x not in a:
            was, is_ = (runs, "taken out") if x in a else ("not there", runs)
            out.append(Difference("place", name, was, is_, where=(*path, x)))
        elif a[x] != b[x]:
            out.append(Difference("setting", name, flow(a[x]), flow(b[x]), where=(*path, x)))
    was_, now_ = ([x for x in side if x in a and x in b or restaged and x.endswith(":")] for side in (a, b))
    if was_ != now_:
        said = [[x.removeprefix(f"{stage}: ") for x in side if not x.endswith(":")] for side in (was_, now_)]
        was, is_ = map(", ".join, said if said[0] != said[1] and not restaged else (was_, now_))
        out.append(Difference("place", f"order of {stage or 'the steps'}", was, is_, where=(*path, ORDER)))
    return out


def _slots(base: str, now: str, through: str | None) -> list[_Slot]:
    """The terms of base and now side by side, in the order they have with every one that is gone put back
    (`_terms_without`). One that reads the same in both is the same term, whatever it was in between; a changed one is
    followed from one to the other through the text between. What moved is followed last (`_follow_moved`)."""
    a, b = _entries(base).terms, _entries(now).terms
    between = a if through is None else _entries(through).terms
    of_through = {i: h for h, i in _matched(a, between) if h is not None and i is not None}
    of_now = {j: i for i, j in _matched(between, b) if i is not None and j is not None}
    of_base = {h: i for i, h in of_through.items()}
    followed = {(of_through[i], j) for j, i in of_now.items() if i in of_through}
    pairs = _matched(a, b, followed)
    links = {j: h for h, j in pairs if h is not None and j is not None and a[h].value == b[j].value}
    for h, j in sorted(followed):
        if all((h < h2) == (j < j2) and h != h2 and j != j2 for j2, h2 in links.items()):
            links[j] = h
    top, first = 0, 0
    for j, h in [*sorted(links.items()), (len(b), len(a))]:  # gone and new since the text between, in one place
        went = [k for k in range(top, h) if k in of_base]
        came = [k for k in range(first, j) if of_now.get(k) is None or of_now[k] in of_through]
        for x, y in _matched([a[k] for k in went], [b[k] for k in came]):
            if x is not None and y is not None:
                links[came[y]] = went[x]
        top, first = h + 1, j + 1
    _follow_moved(a, b, links)
    under: dict[int, list[_Slot]] = {}  # one that is gone stands right after the last one before it that is not
    of_b, last = {h: j for j, h in links.items()}, -1
    for h in range(len(a)):
        if h in of_b:
            last = of_b[h]
        else:
            under.setdefault(last, []).append(_Slot(h, None))
    out = under.get(-1, [])
    for j in range(len(b)):
        out += [_Slot(links.get(j), j), *under.get(j, [])]
    return out


def _switched(a: _Yaml, b: _Yaml, slots: list[_Slot]) -> dict[_Slot, _Entry]:
    """The terms that only one of two texts has, and that the other has switched off -> the comment there: one that reads
    the same, or else one with a coefficient of it."""
    out: dict[_Slot, _Entry] = {}
    for mine, other, only in (
        (a, b, [s for s in slots if s.now is None]),
        (b, a, [s for s in slots if s.base is None]),
    ):
        terms = {s: mine.terms[(s.now if s.base is None else s.base) or 0] for s in only}
        free = list(other.off)
        for x in mine.off:  # it is off in both
            same_ = next((y for y in free if y.value == x.value), None)
            if same_ is not None:
                free.remove(same_)
        for alike in (lambda x, y: x.value == y.value, lambda x, y: bool(_reads(x) & _reads(y))):
            for s, x in terms.items():
                found = None if s in out else next((y for y in free if alike(x, y)), None)
                if found is not None:
                    out[s] = found
                    free.remove(found)
    return out


def _reads(term: _Entry) -> set[str]:
    return set(re.findall(r"\bp\.\w+", term.value))


def _follow_moved(a: list[_Entry], b: list[_Entry], links: dict[int, int]) -> None:
    """Link each changed term of b to one of a that reads the same and is changed or gone, wherever it stands. The two
    that these were linked to are then one changed term."""
    while True:
        same = {j: h for j, h in links.items() if a[h].value == b[j].value}
        left = {a[h].value: h for h in reversed(range(len(a))) if h not in same.values()}
        moved = next((j for j in range(len(b)) if j not in same and b[j].value in left), None)
        if moved is None:
            return
        h = left[b[moved].value]
        was, now = links.pop(moved, None), next((j for j, k in links.items() if k == h), None)
        links[moved] = h
        if now is not None:
            del links[now]
            if was is not None:
                links[now] = was


SAME, KNOWN, WRITTEN, READS = 10**12, 10**9, 10**6, 10**3  # one more of a kind outweighs all of the next


def _matched(
    a: list[_Entry], b: list[_Entry], known: set[tuple[int, int]] | None = None
) -> list[tuple[int | None, int | None]]:
    """Pairs of the terms of two texts, in order: as many of the same as can be, of those as many as can be of the pairs
    that are known, then of those written the same way, then as many with a coefficient in common as can be, and as many
    others as can be: the first with the first, the second with the second."""
    reads_a, reads_b = ([_reads(e) for e in side] for side in (a, b))

    def alike(i: int, j: int) -> int:
        if a[i].value == b[j].value:
            return SAME + KNOWN * (known is None or (i, j) in known) + WRITTEN * (a[i].lines == b[j].lines)
        return READS if reads_a[i] & reads_b[j] else 1

    top, end, most = 0, 0, SAME + KNOWN + WRITTEN
    while top < min(len(a), len(b)) and alike(top, top) == most:
        top += 1
    while end < min(len(a), len(b)) - top and alike(len(a) - 1 - end, len(b) - 1 - end) == most:
        end += 1
    n, m = len(a) - end, len(b) - end
    best = [[0] * (m - top + 1) for _ in range(n - top + 1)]  # the most that terms i and j and those after give
    for i in range(n - top - 1, -1, -1):
        row, below = best[i], best[i + 1]
        for j in range(m - top - 1, -1, -1):
            pair = alike(top + i, top + j)
            row[j] = max(below[j], row[j + 1], below[j + 1] + pair)
    same = [(k, k) for k in range(top)]
    i, j = 0, 0
    while i < n - top and j < m - top:
        pair = alike(top + i, top + j)
        if best[i][j] == best[i + 1][j + 1] + pair:
            same.append((top + i, top + j))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    same += [(len(a) - k, len(b) - k) for k in range(end, 0, -1)]
    out: list[tuple[int | None, int | None]] = []
    i, j = 0, 0
    for x, y in [*same, (len(a), len(b))]:
        out += [*((k, None) for k in range(i, x)), *((None, k) for k in range(j, y)), (x, y)]
        i, j = x + 1, y + 1
    return out[:-1]


def _dotted(path: Path_) -> str:
    return ".".join(map(str, path))


def _flow(entry: _Entry | None) -> str | None:
    if entry is None:
        return None
    return one_line(entry.value) if isinstance(entry.value, str) else flow(entry.value)


def _apart(old: _Entry | None, new: _Entry) -> tuple[str | None, str | None]:
    """What an entry was and is. Of a list of rules only those that differ are said."""
    if old is None or not all(isinstance(e.value, list) and all(isinstance(x, dict) for x in e.value) for e in (old, new)):  # fmt: skip
        return _flow(old), _flow(new)
    gone, came = ([x for x in a if x not in b] for a, b in ((old.value, new.value), (new.value, old.value)))
    more = f"and {', '.join(map(flow, came))}" if came else f"{len(new.value)} of them"
    return ", ".join(map(flow, gone)) or f"{len(old.value)} of them", ", ".join(
        map(flow, came)
    ) if gone and came else more


def _yaml_without(base: str, now: str, back: list[Difference], through: str | None) -> str:
    theirs, mine = _entries(base), _entries(now)
    want = _by_name(mine.raw)
    terms, off = [t.value for t in mine.terms], {}
    text = now
    of_terms = {c.where for c in back if isinstance(c.where, _Slot)}
    if of_terms:
        slots = _slots(base, now, through)
        off = {s: x for s, x in _switched(theirs, mine, slots).items() if s in of_terms}
        text = _terms_without(base, now, slots, of_terms, off)
        at = {s: s.base if s in of_terms else s.now for s in slots}
        held = {s: theirs.terms if s in of_terms else mine.terms for s in slots}
        terms = [held[s][k].value for s, k in at.items() if k is not None]
    of_steps = [c for c in back if _of_list(c)]
    if of_steps:
        orders = [c.where[:-1] for c in of_steps if c.where[-1] == ORDER]
        things = [
            x
            for path in orders
            for x in listed(theirs.raw["steps"] if len(path) == 1 else {path[1]: theirs.raw["steps"][path[1]]})
        ]
        one_by_one = {c.where[-1] for c in of_steps} - {ORDER}
        there = list(listed(mine.raw["steps"])) if orders and isinstance(mine.raw["steps"], list) else things
        if not in_same_stages(things, there):
            one_by_one |= {x for x in (*things, *there) if x.endswith(":")}
        text = steps_without(base, text, one_by_one, things)
        if _of_steps(base, text) != [s for s in _of_steps(base, now) if s[0] not in {c.where for c in of_steps}]:
            raise _Unlike
        want = {**want, "steps": _by_name(load_yaml(text)["steps"])}
    for c in back:
        if not isinstance(c.where, _Slot) and c not in of_steps:
            text = _entry_without(base, text, c.where)
            was = theirs.entries.get(c.where)
            want = _with(want, c.where, was is not None, _by_name(was.value) if was is not None else None)
    got = _entries(text)
    found = [t.value for t in got.terms]
    if (sorted(found) != sorted(terms) if off else found != terms) or got.key != mine.key:
        raise _Unlike
    if {**_by_name(got.raw), str(got.key): None} != {**want, str(got.key): None}:
        raise _Unlike
    return text


def _of_steps(base: str, now: str) -> list[tuple]:
    """The changes of the steps a package.yaml lists: which each is of, and what a step says now."""
    found = _yaml_changes(base, now, None)
    return [(c.where, c.kind == "setting" and c.now) for c in found if _of_list(c)]


def _of_list(c: Difference) -> bool:
    """Whether it is a change of one list of steps (`_step_changes`), and not of which stages there are."""
    return c.kind in ("setting", "place") and not c.at


def _terms_without(base: str, now: str, slots: list[_Slot], back: set[_Slot], off: dict[_Slot, _Entry]) -> str:
    """The text with these terms as base has them: as it writes them, comments and all. off: the comments that some of
    them are in the text, or in base."""
    held_a, held_b = _entries(base), _entries(now)
    a, b = held_a.terms, held_b.terms
    if held_a.key is None or held_b.key is None or not b:
        raise _Unlike
    theirs, lines = base.splitlines(keepends=True), now.splitlines(keepends=True)
    here = {s.base: s.now for s in slots if s.base is not None and s.now is not None}
    gone = {n for h, e in enumerate(a) if h not in here for n in range(e.first, e.last)}
    edits: list[Edit] = []
    for s in slots:
        if s not in back:
            continue
        block = theirs[a[s.base].first : a[s.base].last] if s.base is not None else []
        if s in off:
            its = off[s]
            if s.now is None:
                edits.append((its.first, its.last, indented(block, lines[b[0].first])))
                continue
            block = theirs[its.first : its.last]
        if s.now is not None:
            edits.append((b[s.now].first, b[s.now].last, indented(block, lines[b[s.now].first])))
            continue
        assert s.base is not None
        above = next((h for h in range(s.base - 1, -1, -1) if h in here), None)
        if above is not None:
            at, start = b[here[above] or 0].last, a[above].last
        else:  # under the list's key
            at, start = key_lines(now)[(held_b.key,)], key_lines(base)[(held_a.key,)]
        at = under(theirs, a[s.base].first, start, gone, lines, at)
        edits.append((at, at, indented(block, lines[b[0].first])))
    return _applied(lines, edits)


def _entry_without(
    base: str, now: str, path: Path_, written: list[str] | None = None, late: set[str] | None = None
) -> str:
    """The text with the entry at path as base has it, or taken out when base has none, with the mappings above it
    that hold nothing else. written: the lines to put in for an entry that is not there, its comments and all. late:
    which of the entries beside it have moved, when that is known."""
    a, b = _entries(base).entries, _entries(now).entries
    theirs, lines = base.splitlines(keepends=True), now.splitlines(keepends=True)
    was, new = a.get(path), b.get(path)
    block = written or (theirs[was.first : was.last] if was is not None else [])
    if new is not None and was is not None and path == ("steps",):  # with the comments of the last one
        return _applied(lines, [(*_whole(now, new), theirs[slice(*_whole(base, was))])])
    if new is not None and was is not None:
        return _applied(lines, [(new.first, new.last, indented(block, lines[new.first]))])
    if new is not None:
        edits: list[Edit] = [(new.first, new.last, [])]
        while len(path) > 1 and _inside(b, path[:-1]) == [path]:
            path = path[:-1]
            edits.append((b[path].first, b[path].first + 1, []))
        return _applied(lines, edits)
    if was is None:
        raise _Unlike
    depth = len(path) - 1  # of the mapping above it that is there
    while depth and path[:depth] not in b:
        block = [theirs[a[path[:depth]].first], *block]
        depth -= 1
    parent, top = path[:depth], path[: depth + 1]
    beside = _inside(a, parent)
    mine = _inside(b, parent)
    gone_from = {p for p in beside if p[-1] in late} if late is not None else shifted(beside, mine)
    above = next((p for p in reversed(beside[: beside.index(top)]) if p in b and p not in gone_from), None)
    if above is not None:
        at, start = _whole(now, b[above])[1], _whole(base, a[above])[1]
    else:
        at, start = (b[parent].first + 1, a[parent].first + 1) if parent else (0, 0)
    gone = {n for p in beside if p not in b for n in range(a[p].first, a[p].last)}
    gone |= {n for p in gone_from for n in range(*_whole(base, a[p]))}
    first = _whole(base, was)[0] if written and top == path else a[top].first
    at = under(theirs, first, start, gone, lines, at)
    return _applied(lines, [(at, at, indented(block, lines[b[mine[0]].first]) if mine and not written else block)])


def _whole(text: str, entry: _Entry) -> tuple[int, int]:
    """The lines of an entry with the comments that go with it."""
    return with_comments(text, entry.first, entry.last)


def as_it_stood(base: str, now: str, path: Path_, other: str, late: set[str] | None = None, back: bool = False) -> str:
    """`now` with the entry at path as base writes it, comments and all, and where it stands there when now lacks it or
    it is to go back there; `other`, which has the entry too, when that does not come out saying the same."""
    try:
        written = base.splitlines(keepends=True)[slice(*_whole(base, _entries(base).entries[path]))]
        there = _entries(now).entries.get(path)
        if back or there is None:
            text = _in_place(base, now, path, late, written)
        else:
            text = _applied(now.splitlines(keepends=True), [(*_whole(now, there), written)])
        return text if load_yaml(text) == load_yaml(other) else other
    except (yaml.YAMLError, LookupError, ValueError, _Unlike):
        return other


def with_its_comments(text: str, name: str, key: str, fuller: str, left: str) -> tuple[str, str]:
    """(the entry's key, project.yaml's text) with the entry of steps: named so as `fuller` writes it under that key,
    comments and all, when the text has it as `left` does: as the edit left it that a comment was lost to."""
    now, then = (_steps_as_block(t) for t in (text, left))
    at, was = read_steps(now).at.get(name, (0, 0)), read_steps(then).at.get(key, (0, 0))
    if now.splitlines()[slice(*at)] != then.splitlines()[slice(*was)]:
        return name, text
    fuller = _steps_as_block(fuller)
    said = load_yaml(fuller)["steps"][key]
    there = set_step_change(text, key, TAKE_OUT if said is None else said)
    return key, as_it_stood(fuller, there, ("steps", key), there)


def where_it_stood(base: str, now: str, path: Path_, late: set[str] | None = None) -> str:
    """`now` with the entry at path, as it is written there, in the place that it has in base."""
    try:
        return _in_place(base, now, path, late)
    except (yaml.YAMLError, LookupError, ValueError, _Unlike):
        raise EditError(f"{path[-1]} could not be put back where it was; put it right in the file by hand") from None


def _in_place(base: str, now: str, path: Path_, late: set[str] | None, written: list[str] | None = None) -> str:
    there = _entries(now).entries.get(path)
    if there is not None:
        lines, (first, last) = now.splitlines(keepends=True), _whole(now, there)
        written, now = written or lines[first:last], _applied(lines, [(first, last, [])])
    return _entry_without(base, now, path, written, late)


def moved(then: list, now: list) -> set:
    """What the app has moved, of what is in both. It writes the entry of a step that it moves after the others, so
    those that have not moved come first, in the order they had, and the rest have moved."""
    place = {x: k for k, x in enumerate(then) if x in now}
    rest = [x for x in now if x in place]
    kept = next((k for k in range(1, len(rest)) if place[rest[k]] < place[rest[k - 1]]), len(rest))
    return set(rest[kept:])


def moved_since(then: list, mine: list, now: list) -> tuple[set, set]:
    """(what stands in another order now than then, which of it the app alone has moved), where `mine` is what the app
    alone would have left, and the rest was done by hand. What nobody moved is never of these: it kept its order."""
    apps = moved(then, mine) & set(now)
    by_hand = shifted(mine, now, apps) | {x for x in now if x in then and x not in mine}
    return (shifted(then, now, apps | by_hand) if by_hand else apps), apps - by_hand


def step_names(text: str) -> list[str]:
    """The names in steps: of a project.yaml, as written, in order."""
    return [str(name) for name in (load_yaml(text) or {}).get("steps") or {}]


def steps_carried(
    other: str, after: str, now: str, moves: Callable[[list, list, list], list] | None = None
) -> tuple[str, str]:
    """`files.carried` for a project.yaml or package.yaml: what each thing in steps: says is carried on its own, wherever
    it stands, and so is the order of them, so that one that moved is never half gone. The order that a person gave them
    is carried when the two texts have them in one order; else it stays in `now` alone, as does (aside) an entry of
    project.yaml that is new below one that moved, or while `other` has none, and a step that `other` has by another name.
    Once a person has put a step in another stage of a package.yaml, where the others then belong is a guess: its lines
    are carried as those of any file, so that what cannot be told apart is theirs, and a revert asks first.
    moves: the order of `other` when the app wrote `now`, from the orders of the three. Nothing is carried when what comes
    out does not read, or has not each thing in its place."""
    if other == after:
        return now, now
    ended = [t if not t or t.endswith("\n") else t + ("\r\n" if "\r\n" in t else "\n") for t in (other, after, now)]
    try:
        ended = [apart(t) for t in ended]
        lists = [read_steps(t) for t in ended]
    except (EditError, yaml.YAMLError):
        return carried(other, after, now, apart=True)
    had, was, new = (list(side.things) for side in lists)
    if moves is None and not in_same_stages(was, new):
        out, clear = carried(other, after, now, apart=True)
        return (out, clear) if _once_each(out, had, new) and _once_each(clear, was, new) else (other, after)
    if moves is not None:  # what the app takes out goes, whatever a person wrote in it
        late, aside = set(), {x for x in was if x not in new}
    else:
        late = (shifted if lists[2].in_place else moved)(had, was)
        first = next((k for k, x in enumerate(new) if x in late), len(new)) if had else 0
        aside = set(new[first:]).difference(was) if not had or not lists[2].in_place else set()
        gone = {_label(x) for x in had if x not in was}  # what the app took out, a person may put in by another name
        aside |= {x for x in new if x not in was and x not in had and _label(x) in gone}
    try:
        order = [x for x in joined(joined(new, had), was) if x not in aside]
        out, clear = _things_carried([in_order(t, order, aside) for t in ended], order)
        if moves is not None:
            out = in_order(out, moves(had, was, new))
        elif late:
            by_hand = shifted(was, new, late)
            out, clear = in_order(out, joined(had, new, late | by_hand)), in_order(clear, joined(was, new, by_hand))
        out, clear = together(out), together(clear)
    except (EditError, yaml.YAMLError):
        return other, after
    if not (other if after.endswith("\n") == now.endswith("\n") else now).endswith("\n"):
        out = out.rstrip("\r\n")
    return out, clear if now.endswith("\n") else clear.rstrip("\r\n")


def _label(thing: str) -> str:
    """A step's label in the name that `listed` gives it."""
    return re.split(r": |\.", thing)[-1]


def _once_each(text: str, had: list[str], new: list[str]) -> bool:
    """Whether a package.yaml that listed `had`, with what a person made `new` carried in, has no step twice, and each
    that both have."""

    def labels(order: Iterable[str]) -> list[str]:
        return [_label(x).rstrip("'") for x in order if not x.endswith(":")]

    try:
        there = labels(read_steps(apart(text)).things)
    except (EditError, yaml.YAMLError):
        return False
    before, now = labels(had), labels(new)
    return all(there.count(x) <= max(before.count(x), now.count(x)) for x in there) and {*before} & {*now} <= {*there}


def in_same_stages(was: list[str], new: list[str]) -> bool:
    """Whether each step that both orders have is in one stage in both."""
    then, now = stages_of(was), stages_of(new)
    return all(now.get(x, stage) == stage for x, stage in then.items())


def _things_carried(texts: list[str], order: list[str]) -> tuple[str, str]:
    """`files.carried` for three texts with what steps: holds in this order: the lines of each thing on their own, and then
    those around them, where one line stands for each thing, also in a text that lacks it."""
    spans, lines = [read_steps(t).at for t in texts], [t.splitlines(keepends=True) for t in texts]
    around = []
    for side, ls in zip(spans, lines):
        at = next(iter(side.values()), (0, 0))[0]
        body = ls[:at]
        for k in order if side else ():
            if k in side:
                body += ls[at : side[k][0]]
                at = side[k][1]
            body.append(f"\0{k}\0\n")
        around.append("".join([*body, *ls[at:]]))
    done = carried(around[0], around[1], around[2], apart=False)
    held: tuple[list, list] = ([], [])
    for k in order:
        said = ["".join(ls[slice(*side.get(k, (0, 0)))]) for side, ls in zip(spans, lines)]
        its = carried(said[0], said[1], said[2], apart=True)
        done = (done[0].replace(f"\0{k}\0\n", its[0]), done[1].replace(f"\0{k}\0\n", its[1]))
        for names, lines_ in zip(held, its):
            names += [k] if lines_ else []
    if any(list(read_steps(text).at) != names for text, names in zip(done, held)):
        raise EditError("something in steps: has lost its place")
    return done


def sent_last(had: list, was: list, new: list) -> list:
    """The order `had` once the app has made `new` of `was`: what it moves or adds it writes after the others."""
    late = moved(was, new) | set(new).difference(was)
    return [*(x for x in had if x not in late), *(x for x in new if x in late)]


def in_their_places(had: list, was: list, new: list) -> list:
    """The order `had` once the app, or a revert, has made `new` of `was` in a package.yaml: what moved or came stands
    after what it follows there."""
    late = shifted(was, new) | set(new).difference(was)
    return joined([x for x in had if x not in late], [x for x in new if x in late or x in had])


def sent_back(original: str, had: list, was: list, new: list) -> list:
    """The order `had` once a revert has made `new` of `was`: what went back stands where it stood in `original`."""
    then = step_names(plain(original))
    apps = moved(then, had)
    back = shifted(was, new, apps)
    return joined(
        joined([x for x in had if x not in back], [x for x in then if x in new and x not in apps - back]), new
    )


def _inside(entries: dict[Path_, _Entry], parent: Path_) -> list[Path_]:
    """The entries right inside a mapping, in order."""
    return [p for p in entries if len(p) == len(parent) + 1 and p[: len(parent)] == parent]


def _by_name(value: Any) -> Any:
    """A value with every key as text, as an entry's path names it."""
    return {str(k): _by_name(v) for k, v in value.items()} if isinstance(value, dict) else value


def _with(raw: dict, path: Path_, there: bool, value: Any) -> dict:
    """raw with the entry at path set to value, or taken out (not there) with the mappings that leaves empty."""
    out = dict(raw)
    if len(path) > 1:
        below = _with(out.get(path[0]) or {}, path[1:], there, value)
        out[path[0]] = below
        if not below:
            del out[path[0]]
    elif there:
        out[path[0]] = value
    else:
        out.pop(path[0], None)
    return out
