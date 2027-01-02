"""The numbers of a model as a table, for the page of an estimation: a row for each number in words, a column for each segment
or option by its name, and of each whether it is fitted or keeps its value.

    Naming    what the coefficients of a model are called: the term in words, a key's value by its name
    tables    the table of each coefficients file that the models of an estimation read
    put       some numbers of one are fitted from now on, or keep their value: an edit of `fixed:`, and of `parameters:`
              for a number that nothing names

A term is named by `terms:` of a words.yaml, or by the comment at its end in the spec, and shows as the file writes it where
nobody has said. The values of a key are named by `codes:` in entities.yaml, and else by those of a words.yaml.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing.files import plain, read
from ..core.editing.step_edits import set_value
from ..core.packages.run_order import label_in
from ..errors import SpecError
from . import parameter_notes
from .calibration_setup import _models, tables_of
from .list_entries import with_entry, without_entry
from .model_table import _codes_of, _with_codes, refs_of
from .parameter_notes import items
from .plain_names import Words, plain_name
from .settings_folders import Texts, main_file, raw

if TYPE_CHECKING:
    from ..core.project import Project
    from ..core.settings.parameters import Cell, Cells
    from .project_view import Workspace, _Loaded

OPTION = "alt"  # the kind of a key that is the alternative
MOST = 24  # the columns that a table may have
_ANY = "*"


# ---------------------------------------------------------------------------- the names
@dataclass
class Naming:
    """What the coefficients of one model are called."""

    model: str
    words: Words
    kinds: dict[str, list[str]] = field(
        default_factory=dict
    )  # a coefficient -> what each of its keys is, as the spec reads it
    member: str = ""  # what the keys are that the spec doesn't say, in a choice that a group's members make together
    options: list[str] = field(default_factory=list)  # the alternatives, in the order of the spec
    comments: dict[str, str] = field(default_factory=dict)  # a coefficient -> what the spec says at the end of its term

    def term(self, name: str) -> str | None:
        """A coefficient in words, None where nobody has said any."""
        said = self.words
        of = said.terms.get(f"{self.model}.{name}") or said.terms.get(name) or said.parts.get(name)
        of = of or said.terms.get(name.removeprefix("coef_") if name.startswith("coef_") else f"coef_{name}")
        return of or self.comments.get(name) or ("Constant" if name.lower() == "asc" else None)

    def kind(self, name: str, at: int) -> str:
        kinds = self.kinds.get(name) or []
        return kinds[at] if at < len(kinds) else self.member or f"key {at + 1}"

    def value(self, kind: str, value: str) -> str:
        """A key's value, or an alternative."""
        said = [self.words.name(v.strip(), kind, self.model) for v in value.split("|")]
        return " or ".join(v[:1].upper() + v[1:] for v in said)

    def cell(self, cell: "Cell") -> str:
        """A number in words: its term, then its keys and its alternative."""
        return " · ".join(
            [self.term(cell.name) or plain_name(cell.name), *(self.value(k, v) for k, v in _keys(self, cell))]
        )

    def written(self, name: str) -> str:
        """The same of a number as the files write it: asc[low/bus]."""
        at, _, keys = name.removesuffix("]").partition("[")
        parts, kinds = [k for k in keys.split("/") if k], self.kinds.get(at) or []
        of = [OPTION if k + 1 == len(parts) > len(kinds) else self.kind(at, k) for k in range(len(parts))]
        said = [self.value(k, v) for k, v in zip(of, parts, strict=True) if v != _ANY]
        return " · ".join([self.term(at) or plain_name(at), *said])


def _index(cell: "Cell") -> list[str]:
    return [k.strip() for k in cell.index.split("/") if k.strip()]


def _keys(naming: Naming, cell: "Cell") -> list[tuple[str, str]]:
    """(what it is, its value) for each key of a cell, and its alternative; the CSV's `*` is none."""
    out = [(naming.kind(cell.name, k), v) for k, v in enumerate(_index(cell)) if v != _ANY]
    return [*out, (OPTION, cell.alt)] if cell.alt else out


def naming(ws: "Workspace", loaded: "_Loaded", model: str) -> Naming:
    """The names of a model's numbers, worked out once for the project as it was read."""
    if model not in loaded.named:
        loaded.named[model] = _naming(ws, loaded, model)
    return loaded.named[model]


def _naming(ws: "Workspace", loaded: "_Loaded", model: str) -> Naming:
    from ..spec_expressions import Ref

    out = Naming(model, loaded.words)
    found = _models(loaded.project()).get(model)
    if found is None:
        return out
    for one in getattr(found[0], "param_reads", ()):
        keys = one.index[:-1] if one.by_alt else one.index
        out.kinds.setdefault(one.name, [str(k) if isinstance(k, Ref) else one.name for k in keys])
    step = next((sid for sid in loaded.ids if label_in(sid) == model), "")
    opened = ws.opened(loaded, step, None) if step else None
    if opened is None:
        return out
    out.options = [*opened.view.alternatives]
    said: dict[str, set[str]] = {}
    for term in opened.view.terms:
        refs = refs_of(term)
        for ref in refs:
            said.setdefault(ref.name, set()).add(term.comment if len(refs) == 1 else "")
            out.kinds.setdefault(ref.name, list(ref.keys))
    out.comments = {name: next(iter(its)) for name, its in said.items() if len(its) == 1 and its != {""}}
    codes = _codes_of(opened.names, sorted({k for kinds in out.kinds.values() for k in kinds}))
    top = opened.own.raw
    if top.get("member_type"):
        out.member = str(top["member_type"])
        codes[out.member] = opened.names.member_codes(str(top.get("member")), str(top["member_type"]))
    out.words = _with_codes(out.words, codes)
    if out.member:
        out.comments |= _together(out, top)
    return out


def _together(names: Naming, top: Mapping[str, Any]) -> dict[str, str]:
    """What a number of a group's joint choice is for: the types of the members who choose the same."""
    said: dict[str, dict[str, None]] = {}
    for one in items(top.get("interactions")):
        if isinstance(one, dict) and isinstance(one.get("types"), list) and one.get("coef"):
            who = " with ".join(names.value(names.member, str(t)) for t in one["types"])
            said.setdefault(str(one["coef"]), {})[f"{names.value(OPTION, str(one.get('alt')))}: {who}"] = None
    return {
        coef: next(iter(its)) + (f", and {len(its) - 1} like it" if len(its) > 1 else "") for coef, its in said.items()
    }


# ---------------------------------------------------------------------------- what is fitted, and what stays
@dataclass
class Lot:
    """The numbers of one coefficients file, which the models of `names` read, and what the estimation says of each."""

    names: list[str]  # the first of them is what an edit calls the file
    cells: "Cells"
    groups: dict["Cell", int] = field(default_factory=dict)  # a cell that `parameters:` names -> which number it is of
    held: list[tuple[str, Any, set["Cell"]]] = field(
        default_factory=list
    )  # (the model it is said of, a pattern of fixed:, its cells)
    beside: list[tuple[Any, set["Cell"]]] = field(
        default_factory=list
    )  # the patterns that the file beside the model holds
    file: str | None = None  # the parameters file beside the model, where it says what is fitted
    error: str | None = None

    @property
    def live(self) -> list["Cell"]:
        """The numbers there are to fit: the others switch an alternative off."""
        from ..core.settings.parameters import UNAVAILABLE

        return [c for c in self.cells.all if abs(c.value) < UNAVAILABLE]

    @property
    def stay(self) -> set["Cell"]:
        return set().union(*(its for _, _, its in self.held), *(its for _, its in self.beside))

    @property
    def fitted(self) -> set["Cell"]:
        return self.groups.keys() - self.stay


def lots(ws: "Workspace", project: "Project", held: Mapping[str, Any]) -> list[Lot]:
    """What an estimation as its file says it (`held`) does with each number of its models."""
    from ..core.estimation.estimate import _file_of

    labels = [str(m).rpartition(".")[2] for m in held.get("models") or ()]
    files: dict[object, list[str]] = {}
    for package in project.packages:
        pkg = project.declarations.packages[package]
        for step in pkg.models:
            if step.label in labels:
                files.setdefault((package, _file_of(pkg, step) or step.label), []).append(step.label)
    named = parameter_notes.told(held.get("parameters")) | {str(m) for m in held.get("fixed") or ()}
    out, seen = [], set()
    for names in files.values():
        names = sorted(
            (n for n in dict.fromkeys(names) if n not in seen), key=lambda n: (n not in named, labels.index(n))
        )
        seen |= {*names}
        if names and (found := tables_of(project, names[:1])):
            out.append(_lot(ws, project, held, names, found[names[0]]))
    return sorted(out, key=lambda lot: min(labels.index(n) for n in lot.names))


def _lot(ws: "Workspace", project: "Project", held: Mapping[str, Any], names: list[str], table: Any) -> Lot:
    from ..core.settings import parameters

    lot = Lot(names, parameters.Cells(names[0], table))
    entries = items(held.get("parameters"))
    try:
        for name, its in (held.get("fixed") or {}).items():
            if str(name).rpartition(".")[2] in names:
                lot.held += [(str(name), p, _picks(lot.cells, p)) for p in items(its)]
        if not parameter_notes.told(entries) & {*names}:
            found = next((f for n in names if (f := parameter_notes.find(project, n)) is not None), None)
            if found is None:
                return lot
            lot.file = ws._shown(found[1])
            said = parameter_notes._read(plain(read(found[1])), found[1])
            entries = items(said.get("parameters"))
            lot.beside = [(p, _picks(lot.cells, p)) for p in parameter_notes._fixed(said)]
            names = [*names, *(str(m) for e in entries for m in e["rows"])]  # it may call the model by its spec's name
        for entry in entries:
            _group(lot, entry, names)
    except (SpecError, KeyError, TypeError, ValueError) as exc:
        lot.error = str(exc.args[0] if exc.args else exc)
    return lot


def _group(lot: Lot, entry: Mapping[str, Any], names: Collection[str]) -> None:
    """Which number of an entry of `parameters:` each cell is of."""
    from ..core.settings.parameters import GROUP, UNAVAILABLE

    given = entry.get("group", "one")
    by = GROUP if given == "each" else () if given == "one" else tuple(items(given))
    seen: dict[tuple, int] = {}
    first = max(lot.groups.values(), default=-1) + 1
    for model, patterns in entry["rows"].items():
        for pattern in items(patterns) if model in names else ():
            for cell in _picks(lot.cells, pattern, ordered=True):
                if abs(cell.value) < UNAVAILABLE:
                    key = tuple(getattr(cell, part) for part in by)
                    lot.groups.setdefault(cell, seen.setdefault(key, first + len(seen)))


def _picks(cells: "Cells", pattern: Any, ordered: bool = False) -> Any:
    from ..core.settings import parameters

    ((one,),) = parameters.row_patterns({cells.model: pattern}, "fixed").values()
    found = cells.pick(one, cells.model)
    return found if ordered else set(found)


# ---------------------------------------------------------------------------- the tables
def tables(ws: "Workspace", loaded: "_Loaded", held: Mapping[str, Any]) -> list[dict]:
    """The numbers of each coefficients file that the models of an estimation read."""
    return [_table(naming(ws, loaded, lot.names[0]), lot) for lot in lots(ws, loaded.project(), held)]


def _table(names: Naming, lot: Lot) -> dict:
    cells, fitted = lot.live, lot.fitted
    keys = {c: _keys(names, c) for c in cells}
    kind, values = _column(cells, keys)
    if kind == OPTION:
        values.sort(key=lambda v: names.options.index(v) if v in names.options else len(names.options))
    elif all(v.isdigit() for v in values):
        values.sort(key=int)
    at = {v: i for i, v in enumerate(values)}
    lone = {
        k for k, its in _values(keys.values()).items() if len(its) == 1 and k == OPTION
    }  # one option: nothing to say
    by_key = {(c.name, k) for c in cells for k, v in enumerate(_index(c)) if v != _ANY}
    rows: dict[tuple, dict] = {}
    shared = Counter(lot.groups[c] for c in fitted)
    for i, cell in enumerate(cells):
        here = next((v for k, v in keys[cell] if k == kind), None)
        rest = [(k, v) for k, v in keys[cell] if k != kind and k not in lone]
        others = [  # the CSV's `*`, where other rows are for a value of that key
            "Every other"
            for k, v in enumerate(_index(cell))
            if v == _ANY and (cell.name, k) in by_key and names.kind(cell.name, k) != kind
        ]
        row = rows.setdefault(
            (cell.name, *rest, *others),
            {
                "name": cell.name + (f"[{'/'.join(v for _, v in rest)}]" if rest else ""),
                "said": names.term(cell.name),
                "of": [*others, *(names.value(k, v) for k, v in rest)],
                "cells": [],
            },
        )
        group = lot.groups.get(cell) if cell in fitted else None
        row["cells"].append(
            {
                "i": i,
                "at": None if here is None else [at[v] for v in _parts(here)],
                "id": cell.written,
                "value": cell.value,
                "group": group
                if group is not None and shared[group] > 1
                else None,  # those of one group take one number
            }
        )
    return {
        "model": lot.names[0],
        "said": plain_name(lot.names[0]),
        "also": [plain_name(n) for n in lot.names[1:]],
        "by": None if kind is None else "alternative" if kind == OPTION else _kind_said(names.words, kind),
        "columns": [names.value(kind or "", v) for v in values],
        "rows": [*rows.values()],
        "for_all": not names.member,  # whether a number without a key is for every column
        "fit": [c in fitted for c in cells],
        "file": lot.file,
        "error": lot.error,
    }


def _kind_said(words: Words, kind: str) -> str:
    last = kind.rpartition(".")[2]
    said = words.names.get(last) or words.key(last)
    return said[:1].lower() + said[1:]


def _parts(value: str) -> list[str]:
    return [v for part in value.split("|") if (v := part.strip())]


def _values(keys: Iterable[list[tuple[str, str]]]) -> dict[str, dict[str, None]]:
    out: dict[str, dict[str, None]] = {}
    for its in keys:
        for kind, value in its:
            out.setdefault(kind, {}).update(dict.fromkeys(_parts(value)))
    return out


def _column(cells: list["Cell"], keys: Mapping["Cell", list[tuple[str, str]]]) -> tuple[str | None, list[str]]:
    """What the columns of a table are, and their values: the key that makes the table shortest, of those that a third of the
    numbers or more have. The alternatives come first of two."""
    count: Counter[str] = Counter()
    for cell in cells:
        for kind, _ in keys[cell]:
            count[kind] += 1
    values = _values(keys.values())
    fits = [k for k in count if 1 < len(values[k]) <= MOST and count[k] * 3 >= len(cells)]
    if not fits:
        return None, []

    def rows(kind: str) -> int:
        return len({(c.name, *(key for key in keys[c] if key[0] != kind)) for c in cells})

    best = min(fits, key=lambda k: (rows(k), k != OPTION))
    return best, [*values[best]]


# ---------------------------------------------------------------------------- an edit
def put(ws: "Workspace", project: "Project", texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    """Numbers of a model (`cells`, as the files write them) that are fitted from now on, or keep their value (`fit`)."""
    model, ids = str(body.get("model") or ""), {str(c) for c in body.get("cells") or ()}

    def now() -> tuple[Lot, set["Cell"]]:
        lot = next((x for x in lots(ws, project, raw(texts, folder)) if model in x.names), None)
        if lot is None:
            raise SpecError(f"the estimation has no coefficients of {model}")
        if lot.error:
            raise SpecError(lot.error)
        these = {c for c in lot.live if c.written in ids}
        if not these:
            raise SpecError(f"{model} has none of these coefficients")
        return lot, these

    lot, these = now()
    if not body.get("fit"):
        _hold(texts, folder, lot, lot.fitted & these)
        return
    _hold(texts, folder, lot, these, free=True)
    if let_go := [pattern for pattern, its in lot.beside if its & these]:
        reader = next(n for n in lot.names if parameter_notes.find(project, n) is not None)
        parameter_notes.free(ws, project, texts, reader, let_go)
    left = these - lot.groups.keys() - set().union(*(its for _, its in lot.beside))
    if not left:
        return
    if lot.file is not None:  # what the file beside the model says goes along, as it is not read any more
        parameter_notes.here(
            project, texts, folder, [n for n in lot.names if parameter_notes.find(project, n) is not None][:1]
        )
        lot, these = now()
        _hold(texts, folder, lot, these, free=True)
        left = these - lot.groups.keys()
    if left:
        _name(texts, folder, lot, left)


def _hold(texts: Texts, folder: Path, lot: Lot, these: set["Cell"], free: bool = False) -> None:
    """`fixed:` with these numbers in it too, or without them. A pattern that says no more than it should stays as it is."""
    was = set().union(*(its for _, _, its in lot.held)) & {*lot.live}
    want, live = was - these if free else was | these, {*lot.live}
    if want == was:
        return
    kept = [(m, p, its & live) for m, p, its in lot.held if its & live <= want]
    more = _patterns(lot, want - set().union(*(its for _, _, its in kept)), want)
    whole = [_picks(lot.cells, p) & live for p in more]
    kept = [k for k in kept if not any(k[2] <= its for its in whole)]
    model = next((m for m, _, _ in lot.held), lot.names[0])
    said: dict[str, list] = {m: [] for m, _, _ in lot.held}
    for m, p, _ in kept:
        said[m].append(p)
    said.setdefault(model, []).extend(more)
    held = raw(texts, folder).get("fixed") or {}
    file = main_file(folder)
    if not any(said.values()) and not held.keys() - said.keys():
        texts.edit(file, lambda text: set_value(text, ("fixed",), None))
        return
    for name, its in said.items():
        value = None if not its else its[0] if len(its) == 1 and not isinstance(held.get(name), list) else its
        texts.edit(file, lambda text, n=name, v=value: set_value(text, ("fixed", n), v))  # type: ignore[misc]


def _name(texts: Texts, folder: Path, lot: Lot, these: set["Cell"]) -> None:
    """`parameters:` with these numbers in it, each by itself: with those of an entry that says no more than that."""
    more, file = _patterns(lot, these, these), main_file(folder)
    entries = items(raw(texts, folder).get("parameters"))
    for i, entry in enumerate(entries):
        if entry.keys() == {"rows", "group"} and entry["group"] == "each" and len(entry["rows"]) == 1:
            ((model, its),) = entry["rows"].items()
            if model in lot.names:
                new = {**entry, "rows": {model: [*items(its), *more]}}

                def put(text: str, at: int = i, new: dict = new) -> str:
                    return without_entry(with_entry(text, ("parameters",), new, at), ("parameters",), at + 1)

                texts.edit(file, put)
                return
    entry = {"rows": {lot.names[0]: more[0] if len(more) == 1 else more}, "group": "each"}
    texts.edit(file, lambda text: with_entry(text, ("parameters",), entry))


def _patterns(lot: Lot, these: set["Cell"], may: set["Cell"]) -> list:
    """The patterns that pick these cells, and no others but those of `may`: as few as say it plainly."""
    live = lot.live
    left, out = [c for c in live if c in these], []
    inside = {*live}

    def only(pattern: Any) -> bool:
        return _picks(lot.cells, pattern) & inside <= may

    if left and inside <= may:
        return [_ANY]
    while left:
        cell = left[0]
        keys = [*_index(cell), *([cell.alt] if cell.alt else [])]
        some = [
            f"{cell.name}[{'/'.join(k if j == n else _ANY for j, k in enumerate(keys))}]"
            for n in reversed(range(len(keys)))
        ]
        tries = [cell.name, *(some if len(keys) > 1 else []), cell.written]
        exact = {"re": f"^{re.escape(cell.written)}$"}  # such as the CSV's own `*` row, which as a pattern is every row
        pattern: Any = next((p for p in tries if _picked(lot, p, cell) and only(p)), exact)
        out.append(pattern)
        its = _picks(lot.cells, pattern)
        left = [c for c in left if c not in its]
    return out


def _picked(lot: Lot, pattern: str, cell: "Cell") -> bool:
    try:
        return cell in _picks(lot.cells, pattern)
    except SpecError:
        return False
