"""How the app lays a spec out as one table: which columns it has, which row a term is in, and which cell of the
coefficients CSV each number is.

The spec decides the columns:

    alternatives  coefficients read by alternative (`p.asc[alt]`): a column for each, the modes of one inner nest
                  under one head
    keys          coefficients read by a key (`p.dist[tour_type]`) in a model that chooses among entities: a column
                  for each value of the key
    value         neither: one column
    hours         alternatives that are pairs of an hour to leave and an hour to be back: a part for each of leaving,
                  getting back and the time away, with a column for each hour (schedule_hours.py)
    shares        `probabilities:`: the keys of the table, then its shares, and where each key's value comes from
    together      a household's joint choice: what two, three or all of its members doing the same adds
    fixed         shares written in the spec by the chooser's type

Keys that are not columns are picked above the table (`picks`). A cell is a number: the row of `ModelView.rows` times
the count of its columns, plus the column. NO_CELL is a place the CSV gives nothing for; a blank cell that could be
filled is minus the cell less 2. Which row a key reads is the engine's rule: the most specific one.

A term that is switched off has a row of its own, `off`, with its numbers. It counts for which columns and picks there
are, so that the table stays as it is when a term is switched off.
"""

from __future__ import annotations

import ast
import csv
import io
import itertools
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.compare_results.row_kinds import begins_of
from ..core.editing.files import plain, read
from ..core.editing.spec_parts import ATTRIBUTES, PREPARE, sets_of
from ..core.editing.spec_reader import ModelView, Row, Term
from ..data import key_text
from ..engine import ANY, _covers, _wildness, index_patterns
from ..errors import ChoicegraphError, SpecError
from .coefficient_effect import Effect, effect_of, is_coefficient, untouched
from .plain_names import Words, plain_name
from .schedule_hours import BY, Lane, Value, by_hour_of, hours_of, lane, reads_of, shape_of

if TYPE_CHECKING:
    from ..core.editing.spec_parts import Names

NO_CELL = -1
ALL_ROWS = "all"  # the column of the coefficients that no key picks, when most of them are such
_ASKS = re.compile(r"chooser\.(\w+) == (\w+)")
_SHARE = re.compile(r"([\d.]+) \* \(chooser\.(\w+) == (\w+)\)")


@dataclass(frozen=True)
class Ref:
    """A coefficient as a term reads it: p.name[a, b, alt] has the keys a and b, and reads by alternative."""

    name: str
    keys: tuple[str, ...]  # each key as written; a quoted one as 'text'
    by_alt: bool


def refs_of(term: Term) -> list[Ref]:
    try:
        tree = ast.parse(term.text, mode="eval")
    except (SyntaxError, RecursionError):
        return [Ref(name, (), False) for name in term.coefficients]
    found: dict[Ref, None] = {}
    inside: set[ast.AST] = set()
    for node in ast.walk(tree):  # from the outside in, so p.x[k] comes before its p.x
        ref = None if node in inside else ref_at(node)
        if ref is not None:
            inside.update(ast.walk(node))
            found[ref] = None
    order = {n: i for i, n in enumerate(term.coefficients)}
    return sorted(found, key=lambda r: order.get(r.name, len(order)))


def ref_at(node: ast.AST) -> Ref | None:
    """The coefficient an expression is, as refs_of gives it; None for anything else."""
    if not is_coefficient(node):
        return None
    keys: list[ast.expr] = []
    if isinstance(node, ast.Subscript):
        keys = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        node = node.value
    assert isinstance(node, ast.Attribute)
    said = [ast.unparse(k) for k in keys]
    return Ref(node.attr, tuple(k for k in said if k != "alt"), "alt" in said)


class _Cells:
    """Which cell a coefficient reads at a key."""

    def __init__(self, view: ModelView) -> None:
        self.width = len(view.columns)
        self.exact: dict[tuple[str, tuple[str, ...]], int] = {}
        self.wild: dict[str, list[tuple[tuple[str, ...], int]]] = {}
        self.index: dict[str, list[tuple[tuple[str, ...], int]]] = {}  # name -> (a row's keys, the row)
        self.columns = view.columns
        for r, row in enumerate(view.rows):
            try:
                patterns = index_patterns(row.index)
            except SpecError:  # check says so
                continue
            for keys in patterns:
                self.index.setdefault(row.name, []).append((keys, r))
                for c, column in enumerate(view.columns):
                    if not row.values[column].strip():
                        continue
                    key = keys if column == "value" else (*keys, key_text(column))
                    cell = r * self.width + c
                    if ANY in key:
                        self.wild.setdefault(row.name, []).append((key, cell))
                    else:
                        self.exact.setdefault((row.name, key), cell)

    @staticmethod
    def _best(rows: list[tuple[tuple[str, ...], int]], key: tuple[str, ...]) -> int | None:
        fits = [(w, at) for p, at in rows if (w := _wildness(p, len(key))) is not None and _covers(p, key)]
        return min(fits)[1] if fits else None

    def at(self, name: str, key: tuple[str, ...], alternative: str | None) -> int:
        key = tuple(map(key_text, key))  # as a run looks a row up: 1.0 is the code 1
        full = key if alternative is None else (*key, key_text(alternative))
        cell = self.exact.get((name, full))
        if cell is None:
            cell = self._best(self.wild.get(name, []), full)
        if cell is None and alternative is not None:  # the row of a lone *, which is for any number of keys
            cell = self._best(self.wild.get(name, []), (ANY, key_text(alternative)))
        if cell is not None:
            return cell
        row = self._best(self.index.get(name, []), key)  # its blank cell, which an edit can fill
        column = alternative or "value"
        if row is None or column not in self.columns:
            return NO_CELL
        return -(row * self.width + self.columns.index(column)) - 2


def value_at(columns: list[str], rows: list[Row], name: str, index: str) -> str | None:
    """The value a coefficient has at an index, as the rows write it; None when they give none."""
    held = _Cells(ModelView("", "", None, [], None, None, columns, rows, []))
    cell = held.at(name, (index,), None)
    return rows[cell // held.width].values[columns[cell % held.width]].strip() if cell >= 0 else None


@dataclass
class _Key:
    """A key the coefficients are read by: the names it goes by in the terms, and its values."""

    names: list[str]
    values: list[str]
    uses: int = 0


def _keys_of(refs: list[Ref], cells: _Cells, words: Words, step: str, raw: dict) -> list[_Key]:
    """The keys, with those that share values (`purpose` and `chooser.primary_purpose`) as one. A key has the values
    that the spec lists (`values:`); without a list, those its rows name, and one more, `*`, when they may not name
    them all: a chooser of any other value, who reads the rows of `*`."""
    listed = _listed(raw)
    values: dict[str, dict[str, None]] = {}
    uses: Counter[str] = Counter()
    for ref in refs:
        for i, name in enumerate(ref.keys):
            if name[:1] in "'\"" or name.isdigit():
                continue
            uses[name] += 1
            mine = values.setdefault(name, {})
            for keys, _ in cells.index.get(ref.name, []):
                if len(keys) > i and keys[i] != ANY:
                    mine[keys[i]] = None
    out: list[_Key] = []
    for name, found in values.items():
        got = listed.get(name) or list(found)
        only = words.only.get(step, {}).get(name)
        if only:
            got = [v for v in got if v in only]
        same = next((k for k in out if set(k.values) & set(got) and not all(v.isdigit() for v in got)), None)
        if same is not None and not any({name, *same.names} <= set(r.keys) for r in refs):
            same.names.append(name)
            same.values += [v for v in got if v not in same.values]
            same.uses += uses[name]
        else:
            out.append(_Key([name], got, uses[name]))
    for key in out:
        places = {v: words.place(v, *key.names) for v in key.values}
        known = [p for p in places.values() if p is not None]
        if len(known) == len(key.values):
            key.values.sort(key=lambda v: places[v] or 0)
        elif all(v.isdigit() for v in key.values):
            key.values.sort(key=int)
        told = any(n in listed or n in words.only.get(step, {}) for n in key.names)
        if key.values and not told:
            if _has_others(refs, cells, key, words):
                key.values.append(ANY)
    return [k for k in out if k.values]


def _listed(raw: dict) -> dict[str, list[str]]:
    """Each key whose values the spec lists: `keys: {party: {from: chooser.party, values: [indiv, joint]}}`."""
    keys = raw.get("keys")
    return {
        str(name): [str(v) for v in said["values"]]
        for name, said in (keys.items() if isinstance(keys, dict) else ())
        if isinstance(said, dict) and isinstance(said.get("values"), list)
    }


def _has_others(refs: list[Ref], cells: _Cells, key: _Key, words: Words) -> bool:
    """Whether some row is for any value of the key, and neither the words nor a coefficient with a row for each value
    and none for the rest says that these are all of them."""
    if all(words.place(v, *key.names) is not None for v in key.values):
        return False
    rest = False
    for ref in refs:
        for i, name in enumerate(ref.keys):
            if name in key.names:
                mine = {keys[i] for keys, _ in cells.index.get(ref.name, []) if len(keys) > i}
                if mine >= set(key.values) and ANY not in mine:
                    return False
                rest = rest or ANY in mine
    return rest


def _option(value: str, key: _Key, words: Words) -> dict:
    if value == ANY:
        return {"id": ANY, "name": "Any other"}
    return {"id": value, "name": words.name(value, *key.names)}


def _alternatives(view: ModelView, refs: list[Ref]) -> list[str]:
    """The alternatives that get a column: the spec's, or those the CSV has when they are rows of a table. Of two, only
    the one with numbers, when the other has none."""
    if not any(r.by_alt for r in refs):
        return []
    used = {r.name for r in refs if r.by_alt}
    filled = [c for c in view.columns if c != "value" and any(r.values[c].strip() for r in view.rows if r.name in used)]
    alts = view.alternatives or filled
    return filled if len(alts) == 2 and len(filled) == 1 else alts


def _under_nests(view: ModelView, alternatives: list[str]) -> list[tuple[str | None, list[str]]]:
    """The alternatives under the inner nest that holds them, in order: a nest inside another nest, whose members are
    all alternatives. One that is in none stands alone (None)."""
    nest: dict[str, str] = {}

    def walk(node: dict, depth: int) -> None:
        if depth > 1 and len(node["children"]) > 1 and all(not c["children"] for c in node["children"]):
            nest.update({c["name"]: node["name"] for c in node["children"]})
        for child in node["children"]:
            walk(child, depth + 1)

    if view.nests:
        walk(view.nests, 0)
    return [(name, list(members)) for name, members in itertools.groupby(alternatives, key=nest.get)]


def _columns(view: ModelView, alternatives: list[str], words: Words) -> tuple[list[dict], list[dict]]:
    columns: list[dict] = []
    groups: list[dict] = []
    model = str(view.raw.get("model") or "")
    for nest, members in _under_nests(view, alternatives):
        lone = [members] if nest is not None else [[m] for m in members]
        for some in lone:
            name = words.name(nest) if nest is not None else words.name(some[0], model)
            groups.append({"name": name, "code": nest or some[0], "first": len(columns), "count": len(some)})
            for a in some:
                full = words.name(a, model)
                columns.append({"id": a, "name": full, "short": words.short.get(a, full) if len(some) > 1 else full})
    return columns, groups


def label_of(term: Term, refs: list[Ref], words: Words, model: str) -> str:
    """A term's name: its comment, the words for its (first) coefficient, or that coefficient's name, tidied."""
    if term.comment:
        return term.comment
    if not refs:
        return plain_name(term.text) if re.fullmatch(r"\w+", term.text) else term.text
    first = refs[0].name
    said = words.terms.get(f"{model}.{first}") or words.terms.get(first)
    if said:
        return said
    if len({r.name for r in refs}) > 1:
        return "Size, by kind" if term.text.startswith("log(") else "Several parts"
    return plain_name(first)


def lay_out(
    view: ModelView,
    words: Words,
    step: str,
    find: Callable[[str], Path | None],
    shown: Callable[[Path], str],
    names: "Names",
) -> dict | None:
    """The spec's table, or None for a spec that has none (its other parts still show). find gives a file the spec
    names, as a run finds it; names says what the names in the spec mean."""
    raw = view.raw
    if isinstance(raw.get("probabilities"), dict):
        return _shares(view, words, step, find, shown)
    if isinstance(raw.get("interactions"), list) or raw.get("member_alternatives"):
        types = names.member_codes(str(raw.get("member")), str(raw.get("member_type")))
        return _together(view, _with_codes(words, {str(raw.get("member_type")): types}))
    if not view.terms:
        return None
    asked = {f"chooser.{c}" for t in view.terms for c, _ in _ASKS.findall(t.text)}
    refs, off = [refs_of(t) for t in view.terms], [refs_of(t) for t in view.off]
    every = [r for some in refs + off for r in some]
    words = _with_codes(words, _codes_of(names, sorted(asked | {k for r in every for k in r.keys})))
    fixed = None if view.rows and any(t.coefficients for t in view.terms) else _fixed(view, words, names)
    if fixed is not None:
        return fixed
    model = str(raw.get("model") or step)
    cells = _Cells(view)
    keys = _keys_of(every, cells, words, step, raw)
    alternatives = _alternatives(view, every)
    pairs = _pairs(raw, find)
    hours = None if pairs is None or alternatives else _hours(view, refs, pairs, words, keys, names)
    out: dict = {"groups": []}
    down: _Key | None = None  # the key that is the columns
    if hours is not None:
        out.update(shape="hours", columns=[{"id": "value", "name": "Value", "short": "Value"}], hours=hours)
    elif alternatives:
        columns, groups = _columns(view, alternatives, words)
        out.update(shape="alternatives", columns=columns, groups=groups)
    elif keys:
        down = max(keys, key=lambda k: k.uses)
        columns = [{**_option(v, down, words)} for v in down.values]
        loose = [some[0] for some in refs + off if some and not any(k in down.names for k in some[0].keys)]
        if len(loose) * 2 > len(refs + off):
            columns.insert(0, {"id": ALL_ROWS, "name": "All"})
        out.update(shape="keys", columns=[{**c, "short": c["name"]} for c in columns], key=down.names[0])
    else:
        out.update(shape="value", columns=[{"id": "value", "name": "Value", "short": "Value"}])
    picks = [k for k in keys if k is not down]
    out["picks"] = [
        {"key": k.names[0], "name": words.key(k.names[0]),
         "options": [_option(v, k, words) for v in k.values]}
        for k in picks
    ]  # fmt: skip
    ids = [c["id"] for c in out["columns"]]
    of_all = alternatives if out["shape"] == "alternatives" else []

    def said(r: Ref) -> dict:
        return _ref_json(r, cells, ids, out["shape"], down, picks, words)

    out["refs"] = [
        [{**said(r), **_effect_json(t, r, view, of_all, names)} for r in some] for t, some in zip(view.terms, refs)
    ]
    out["labels"] = [label_of(t, some, words, model) for t, some in zip(view.terms, refs)]
    out["off"] = [
        {"label": label_of(t, some, words, model), "refs": [said(r) for r in some]} for t, some in zip(view.off, off)
    ]
    if hours is None:
        out["blocks"] = _blocks(view, words)
        out["rows"] = _rows(refs, out["labels"], out["blocks"]["of"] if out["blocks"] else None)
    read = {r.name for some in off for r in some}
    out["unused"] = [
        i for i, r in enumerate(view.rows) if not r.used_by and r.name not in read and not _nest_scale(view, r.name)
    ]
    return out


def _codes_of(names: "Names", columns: list[str]) -> dict[str, dict[str, str]]:
    """What the project's own `codes:` say of the values of these keys and columns."""
    return {c.rpartition(".")[2]: names.codes(c) for c in columns if not c.isdigit() and c[:1] not in "'\""}


def _with_codes(words: Words, said: dict[str, dict[str, str]]) -> Words:
    """The words, with the project's own codes: one code may mean another thing in another region, so the project's
    come before the extension's."""
    mine = {c: {v: t[:1].upper() + t[1:] for v, t in codes.items()} for c, codes in said.items() if codes}
    return replace(words, codes={**words.codes, **mine})


def _nest_scale(view: ModelView, name: str) -> bool:
    return name == "mu" and view.nests is not None


def _ref_json(
    ref: Ref, cells: _Cells, ids: list[str], shape: str, down: _Key | None, picks: list[_Key], words: Words
) -> dict:
    """The cells of one coefficient, for each choice of the picked keys it reads ("" when it reads none; else the
    places of the options, joined with a comma). span: `each` has a cell for each column, `first` one for the first
    (All), `wide` one for all of them."""
    across = down is not None and any(k in down.names for k in ref.keys)
    if shape == "alternatives" and ref.by_alt or across:
        span = "each"
    elif shape == "keys" and ids[0] == ALL_ROWS:
        span = "first"
    else:
        span = "wide"
    used = [i for i, p in enumerate(picks) if any(k in p.names for k in ref.keys)]
    out: dict[str, list[int]] = {}
    for some in itertools.product(*(range(len(picks[i].values)) for i in used)):
        chosen = {name: picks[i].values[o] for i, o in zip(used, some) for name in picks[i].names}
        found = []
        for column in ids if span == "each" else ids[:1]:
            if across and column == ALL_ROWS:
                found.append(NO_CELL)
                continue
            here = {**chosen, **(dict.fromkeys(down.names, column) if across and down is not None else {})}
            key = tuple(here.get(k, k.strip("'\"")) for k in ref.keys)
            found.append(cells.at(ref.name, key, column if ref.by_alt else None))
        out[",".join(map(str, some))] = found
    return {
        "name": ref.name,
        "label": words.parts.get(ref.name) or plain_name(re.sub(r"^size_", "", ref.name)),
        "span": span,
        "picks": used,
        "cells": out,
    }


def _effect_json(term: Term, ref: Ref, view: ModelView, alternatives: list[str], names: "Names") -> dict:
    """What the number does (coefficient_effect.py): sign, the amounts it is multiplied by, and the options it does not touch."""
    try:
        tree = ast.parse(term.text, mode="eval").body
    except (SyntaxError, RecursionError):
        return {"sign": 0, "amounts": [], "off": []}

    def sign_of(node: ast.AST) -> int:
        name = node.value if isinstance(node, ast.Subscript) else node
        rows = [r for r in view.rows if isinstance(name, ast.Attribute) and r.name == name.attr]
        signs = {(x > 0) - (x < 0) for r in rows for x in map(_number, r.values.values()) if x}
        return signs.pop() if len(signs) == 1 else 0

    parts = [p for p in view.parts if p.section == ATTRIBUTES]
    known = {p.name for p in parts}

    def define(name: str, alternative: str) -> str | None:
        if name not in known:
            return None
        mine = [p for p in parts if p.name == name]
        own = next((p for p in mine if alternative in p.alternatives), None)
        every = own or next((p for p in mine if not p.under), None)
        return every.text if every is not None else "0"

    def is_ref(node: ast.AST) -> bool:
        return ref_at(node) == ref

    effect: Effect = effect_of(tree, is_ref, sign_of, names.yes_no)
    return {**asdict(effect), "off": untouched(tree, is_ref, alternatives, define)}


def _rows(refs: list[list[Ref]], labels: list[str], blocks: list | None = None) -> list[list[int]]:
    """The terms of each row: those that read the same coefficients the same way share one, unless a comment gives one
    a name of its own. blocks: the block each term stands in; a row is in one block."""
    out: dict[object, list[int]] = {}
    for i, some in enumerate(refs):
        out.setdefault((blocks[i] if blocks else None, labels[i], tuple(some)) if some else i, []).append(i)
    return list(out.values())


def _asks_once(text: str) -> dict[str, str]:
    """The columns that a term asks one value of; `ptype == 4 or ptype == 5` stands under neither."""
    asked: dict[str, set[str]] = {}
    for column, value in _ASKS.findall(text):
        asked.setdefault(column, set()).add(value)
    return {c: next(iter(values)) for c, values in asked.items() if len(values) == 1}


def _blocks(view: ModelView, words: Words) -> dict | None:
    """A column of the chooser that every term asks one value of (`chooser.ptype == 3`): the terms then stand under that
    value, of: that of each, and off: that of each one that is switched off, which may ask nothing of it and is then with
    the one that it stands under. None when there is no such column."""
    asks = [_asks_once(t.text) for t in view.terms]
    for column in asks[0] if asks else ():
        values = [a.get(column) for a in asks]
        off = [_asks_once(t.text).get(column) or values[max(t.after, 0)] for t in view.off]
        if all(v is not None for v in values) and len({*values, *off}) > 2:
            order = sorted({*values, *off}, key=lambda v: (words.place(str(v), column) or 0, str(v)))
            return {
                "key": column,
                "name": words.key(column),
                "options": [{"id": v, "name": words.name(str(v), column)} for v in order],
                "of": values,
                "off": off,
            }
    return None


# ---------------------------------------------------------------------- schedules
def _table(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(plain(read(path)))))


def _pairs(raw: dict, find: Callable[[str], Path | None]) -> list[tuple[int, int]] | None:
    """The (start, end) of each alternative, when the alternatives are a table of them."""
    files, name = raw.get("files"), raw.get("alternatives_from")
    file = files.get(name) if isinstance(files, dict) else None
    path = find(file) if isinstance(file, str) else None
    if path is None:
        return None
    try:
        return [(int(r["start"]), int(r["end"])) for r in _table(path)] or None
    except (KeyError, TypeError, ValueError, OSError):
        return None


def _hours(
    view: ModelView, refs: list[list[Ref]], pairs: list[tuple[int, int]], words: Words, keys: list[_Key], names: "Names"
) -> dict | None:
    """The parts of a schedule's table, or None when no term is tied to an hour. The hours of some terms may differ by
    the picked keys (`late_start` of a shopping tour): `by_pick` has the parts for each choice of the keys in `picks`,
    by the places of the options joined with a comma, as the cells of a coefficient have (_ref_json)."""
    hours = hours_of(pairs)
    attributes = {p.name: p.text for p in view.parts if p.section == ATTRIBUTES and not p.under}
    texts = [t.text if len(some) == 1 else None for t, some in zip(view.terms, refs)]
    known: dict[str, bool] = {}  # an amount -> whether it is only a yes or no

    def tied(text: str, given: dict[str, Value] | None = None) -> Lane | None:
        la = lane(text, hours, attributes, given)
        for a in la.amounts if la is not None else ():
            if a not in known:
                known[a] = names.yes_no(ast.parse(a, mode="eval").body)
        return None if la is None else replace(la, amounts=[a for a in la.amounts if not known[a]])

    reads = [set() if text is None else reads_of(text, attributes) for text in texts]
    lanes = [None if text is None else tied(text) for text in texts]
    columns = [_columns_of(k, view.raw) for k in keys]
    picks = [i for i, mine in enumerate(columns) if any(mine & asked for asked in reads)]
    by_pick = {}
    for some in itertools.product(*(range(len(keys[i].values)) for i in picks)):
        values = [(i, keys[i].values[o]) for i, o in zip(picks, some)]
        given = {c: _constant(v) for i, v in values if v != ANY for c in columns[i]}
        mine = [tied(t, given) if t and given.keys() & asked else la for t, asked, la in zip(texts, reads, lanes)]
        by_pick[",".join(map(str, some))] = _hour_parts(view, mine, hours, attributes, words)
    if not any(table["parts"] for table in by_pick.values()):
        return None
    first = next(iter(by_pick.values()))
    clock, lasts = _clock(hours, names)
    return {
        "clock": clock,
        "lasts": lasts,
        "pairs": pairs,
        **first,
        "picks": picks,
        "by_pick": by_pick if picks else {},
    }


def _clock(hours: dict[str, list[int]], names: "Names") -> tuple[dict[int, float] | None, float | None]:
    """The hour at which each period of a schedule begins, and how many hours each one lasts; None for what is not known:
    where the project doesn't say when its periods are, or where they are not all as long."""
    try:
        begins = begins_of(names.declared)
    except ChoicegraphError:  # a clock that can't be read: the periods have their numbers
        return None, None
    periods = sorted({*hours["start"], *hours["end"]})
    if begins is None and hours["start"][-1] <= 24:
        begins = {p: float(p) for p in periods}
    if begins is None or not begins.keys() >= {*periods}:
        return None, None
    long = {(begins[b] - begins[a]) / (b - a) for a, b in itertools.pairwise(periods)}
    return {p: begins[p] for p in periods}, long.pop() if len(long) == 1 else None


def _columns_of(key: _Key, raw: dict) -> set[str]:
    """The columns of the chooser whose value a key is: `tour_type: {from: chooser.tour_type}`."""
    keys = raw.get("keys") if isinstance(raw.get("keys"), dict) else {}
    assert isinstance(keys, dict)
    said = [keys.get(name, name) for name in key.names]
    return {str(s.get("from") if isinstance(s, dict) else s).strip() for s in said}


def _constant(value: str) -> Value:
    """A key's value, text in the CSV, as a spec writes it."""
    if value in ("True", "False"):
        return value == "True"
    return int(value) if re.fullmatch(r"-?\d+", value) else value


def _hour_parts(
    view: ModelView, lanes: list[Lane | None], hours: dict[str, list[int]], attributes: dict[str, str], words: Words
) -> dict:
    """The rows of leaving, getting back and the time away. rest: the terms no single hour decides; off: those that are
    0 for the picked values; common: whom the terms that the chances are worked out from hold for."""
    # the terms that hold for everyone, or for most (every tour but escorting), whose numbers give the chances
    most = Counter(la.who for la in lanes if la is not None and la.first is not None and not la.amounts).most_common(1)
    common = {"", most[0][0]} if most else {""}
    parts = []
    for by in BY:
        rows: list[dict] = []
        for i, la in enumerate(lanes):
            if la is None or la.by != by or la.nothing:
                continue
            if la.factors:
                text = by_hour_of(view.terms[i].text, attributes)
                each = {
                    "factors": la.factors,
                    "shape": shape_of(hours[by], la.factors),
                    "text": text,
                    "amounts": la.amounts,
                }
                rows.append({"terms": [i], "who": la.who, "runs": [], "each": each})
                continue
            assert la.first is not None and la.last is not None
            run = {"term": i, "from": hours[by].index(la.first), "count": la.last - la.first + 1, "amounts": la.amounts}
            row = next((r for r in rows if r["who"] == la.who and r["runs"] and _free(r["runs"], run)), None)
            if row is None:
                rows.append({"terms": [i], "who": la.who, "runs": [run], "each": None})
            else:
                row["terms"].append(i)
                row["runs"] = sorted([*row["runs"], run], key=lambda x: x["from"])
        for row in rows:
            shared = len(row["terms"]) > 2
            row["label"] = (words.who.get(row["who"]) or ("" if row["who"] else "Everyone")) if shared else ""
            row["common"] = row["who"] in common
        rows.sort(key=lambda r: 2 if r["each"] else 0 if len(r["terms"]) > 2 else 1)
        if rows:
            parts.append({"by": by, "hours": hours[by], "rows": rows})
    rest = [i for i, la in enumerate(lanes) if la is None]
    off = [i for i, la in enumerate(lanes) if la is not None and la.nothing]
    held = most[0][0] if most else ""
    said = words.who.get(held, held).lower() if held else "everyone"
    return {"parts": parts, "rest": rest, "off": off, "common": said}


def _free(runs: list[dict], run: dict) -> bool:
    return all(r["from"] + r["count"] <= run["from"] or run["from"] + run["count"] <= r["from"] for r in runs)


# ---------------------------------------------------------------------- shares
def _shares(
    view: ModelView, words: Words, step: str, find: Callable[[str], Path | None], shown: Callable[[Path], str]
) -> dict | None:
    body = view.raw["probabilities"]
    match = [str(m) for m in body.get("match") or []]
    between = {str(k): [str(e) for e in v] for k, v in (body.get("between") or {}).items() if isinstance(v, list)}
    path = find(str(body.get("table")))
    if path is None:
        return None
    table = _table(path)
    ends = {e: (k, i) for k, pair in between.items() for i, e in enumerate(pair)}
    header = list(table[0]) if table else []
    given = [c for c in header if c not in match and c not in ends]
    table = [r for r in table if any((r[c] or "").strip() for c in given)]  # a line of commas is no row
    listed = view.alternatives
    columns = [c for c in header if c in (listed or header) and c not in match and c not in ends]
    keys = [c for c in header if c in match or c in ends]
    said = words.match.get(step, {})
    derived = {p.name: p for p in view.parts if p.section == PREPARE}
    items = []
    for name in keys:
        key, end = ends.get(name, (name, None))
        part = derived.get(key)
        mine = said.get(name) or {}
        values = list(dict.fromkeys(r[name] for r in table))
        items.append(
            {
                "name": name,
                "said": words.key(name),
                "key": key,
                "end": None if end is None else ("low", "high")[end],
                "source": part.text if part else key,
                "written": part is not None,
                "line": part.line if part else None,
                "part": part.index if part else None,
                "says": mine.get("says") or "",
                "options": mine.get("options") or [],
                "warn": mine.get("warn") or {},
                "values": values,
                "names": {v: words.name(v, name, key) for v in values if v and not v.isdigit()},
            }
        )
    hour = bool(columns) and all(re.fullmatch(r"HR\d+", c) for c in columns)
    return {
        "shape": "shares",
        "file": shown(path),
        "path": str(path),
        "keys": items,
        "clock": hour,
        "columns": [
            {"id": c, "hour": int(c[2:])} if hour else {"id": c, "name": words.name(c, str(view.raw.get("model")))}
            for c in columns
        ],
        "rows": [[*(r[k] for k in keys), *(_number(r[c]) for c in columns)] for r in table],
    }


def _number(text: str | None) -> float | None:
    try:
        return float(text) if text and text.strip() else None
    except ValueError:
        return None


# ---------------------------------------------------------------------- a household's joint choice
def _together(view: ModelView, words: Words) -> dict:
    raw = view.raw
    cells = _Cells(view)
    alternatives = [str(a) for a in raw.get("member_alternatives") or []]
    column = str(raw.get("member_type") or "")
    rules = [
        r for r in raw.get("interactions") or [] if isinstance(r, dict) and r.get("coef") and r.get("alt") is not None
    ]
    types: dict[str, None] = {}
    by_types: dict[tuple[str, ...], dict[str, int]] = {}
    everyone: dict[int, dict[str, int]] = {}
    for rule in rules:
        cell = cells.at(str(rule["coef"]), (), None)
        if isinstance(rule.get("types"), list):
            who = tuple(sorted(str(t) for t in rule["types"]))
            types.update(dict.fromkeys(who))
            by_types.setdefault(who, {})[str(rule["alt"])] = cell
        elif isinstance(rule.get("all_members"), int):
            everyone.setdefault(rule["all_members"], {})[str(rule["alt"])] = cell
    alternatives = alternatives or list(dict.fromkeys(str(r["alt"]) for r in rules))
    order = sorted(types, key=lambda t: (words.place(t, column) or 0, t))
    return {
        "shape": "together",
        "alternatives": [{"id": a, "name": words.name(a)} for a in alternatives],
        "types": [{"id": t, "name": words.name(t, column)} for t in order],
        "sets": [{"types": list(who), "cells": found} for who, found in by_types.items()],
        "everyone": [{"count": n, "cells": found} for n, found in sorted(everyone.items())],
        "most": raw.get("max_members"),
        "count": len(rules),
        "every_type": [{"id": t, "name": words.name(t, column)} for t in words.codes.get(column) or order],
        "at_once": int(raw.get("max_cardinality") or 3),
    }


def _fixed(view: ModelView, words: Words, names: "Names") -> dict | None:
    """Shares written in the spec by the chooser's type, `0.8 * (chooser.ptype == 1) + ...` for each alternative."""
    found: dict[str, dict[str, float]] = {}
    column = ""
    for p in view.parts:
        if p.section == ATTRIBUTES and p.under in view.alternatives:
            for share, column, value in _SHARE.findall(p.text):
                found.setdefault(p.under, {})[value] = float(share)
    if not found or len(view.terms) > 1:
        return None
    words = _with_codes(words, _codes_of(names, [f"chooser.{column}"]))
    types = dict.fromkeys(t for some in found.values() for t in some)
    order = sorted(types, key=lambda t: (words.place(t, column) or 0, t))
    return {
        "shape": "fixed",
        "alternatives": [{"id": a, "name": words.name(a)} for a in view.alternatives],
        "rows": [
            {"name": words.name(t, column), "shares": [found.get(a, {}).get(t) for a in view.alternatives]}
            for t in order
        ],
    }


def nests_of(view: ModelView, words: Words, model: str) -> dict | None:
    """The tree of nests with each one's scale: {name, code, cell, children}; an alternative has no cell."""
    if view.nests is None:
        return None
    cells = _Cells(view)
    sets = sets_of(view.raw)

    def grow(node: dict, top: bool = False) -> dict:
        code = node["name"]
        inner = bool(node["children"])
        name = "Every alternative" if top else words.name(code, model)
        if inner and not top and code in sets and code not in words.names:
            name = plain_name(code)
        return {
            "name": name,
            "code": "" if top else code,
            "cell": cells.at("mu", (code,), None) if inner and not top else None,
            "children": [grow(c) for c in node["children"]],
        }

    return grow(view.nests, top=True)
