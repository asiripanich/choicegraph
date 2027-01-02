"""A coefficient that has several numbers, as one row of the Scenarios sheet: `coef_ivt` by purpose, or a constant for each
purpose and mode. `shown` is what the page needs of such a row: the values of its keys in words, and the project's numbers.
`said` reads what a scenario says of them, whichever way its file has it: `coef_ivt[*]` for all, `coef_ivt[work]`, or
rows of a CSV.

`set_numbers` writes one value for all of them, or any number of them each with its own, in one edit: all or none. In the
file `[*]` is for all, and what differs stands beside it, where the more exact value counts. Many go to a CSV of changed rows
(core/settings/coefficient_rows.py).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from typing import TYPE_CHECKING

from ..core.editing.spec_edits import Change, EditError, still_shown
from ..core.settings import coefficient_rows
from ..core.settings.coefficient_rows import FILE, KEY as COEFFICIENTS, MANY, OFF
from ..errors import ChoicegraphError
from .settings import held, text_of, typed, value_at, with_key

if TYPE_CHECKING:
    from .plain_names import Words
    from .project_view import Workspace
    from .scenario_sheet import Cell as Said, Column, Project

ANY = "*"
_EMPTY = "name,index,value\n"


@dataclass(frozen=True)
class Entry:
    """What a scenario's file says of some of the numbers: a value of the file itself, or a row of its CSV."""

    row: str  # its id in the sheet
    said: "Said"
    of: frozenset[int]  # the numbers that it stands for

    @property
    def in_file(self) -> bool:
        """Whether it is a value of the scenario's file itself."""
        return self.said.path[0] == COEFFICIENTS and len(self.said.path) == 3

    @property
    def line(self) -> coefficient_rows.Row:
        """Its row, where it is one of a CSV."""
        return coefficient_rows.row(*self.said.path)


@dataclass
class State:
    """What one scenario says of each number."""

    entries: list[Entry] = field(default_factory=list)

    @cached_property
    def owner(self) -> dict[int, Entry]:
        """A number -> the entry that gives it: the most exact one."""
        out: dict[int, Entry] = {}
        for entry in sorted(self.entries, key=lambda e: -len(e.of)):
            out |= dict.fromkeys(entry.of, entry)
        return out

    @property
    def own(self) -> dict[int, str]:
        return {k: self.owner[k].said.text for k in sorted(self.owner)}


class Whole:
    """A coefficient of the project with more than one number."""

    def __init__(self, model: str, name: str, cells: list[coefficient_rows.Cell]) -> None:
        self.model, self.name, self.cells = model, name, cells
        self.off = frozenset(k for k, c in enumerate(cells) if abs(c.value) >= OFF)
        self.live = frozenset(range(len(cells))) - self.off or self.off  # those that a value for all goes over
        self.at = {c.shown: k for k, c in enumerate(cells)}
        self._nth = {c: k for k, c in enumerate(cells)}
        self.keys = [tuple(k for k in (*c.index.split("/"), c.alt) if k) for c in cells]

    @property
    def row(self) -> str:
        return f"{COEFFICIENTS}/{self.model}/{self.name}"

    @cached_property
    def every(self) -> str:
        """The name of all of them in a file, `coef[*]`; "" where they have no name in common."""
        lengths = {len(k) for k in self.keys}
        return f"{self.name}[{'/'.join(ANY * lengths.pop())}]" if len(lengths) == 1 else ""

    @cached_property
    def _rows(self) -> dict[tuple[str, tuple[str, ...]], int]:
        """A row of a CSV of changed rows -> the number that it changes."""
        rows = ((c.name, index, k) for k, c in enumerate(self.cells) for index in c.rows)
        return {(name, keys): k for name, index, k in rows for keys in coefficient_rows.row(name, index)[1]}

    def stands_for(self, said: "Said", name: str) -> frozenset[int]:
        """The numbers that an entry of a scenario goes over; none where it fits no number here."""
        if len(said.path) == 2:  # a row of a CSV, which names each number in full
            row, index = said.path
            return frozenset(
                self._rows[row, keys] for keys in coefficient_rows.row(row, index)[1] if (row, keys) in self._rows
            )
        its = self.named(name)
        return its - self.off or its

    def named(self, name: str) -> frozenset[int]:
        """The numbers that a name in a settings file fits."""
        try:
            found = coefficient_rows.fitting(self.cells, name, self.model, self.model)
        except ChoicegraphError:
            return frozenset()
        return frozenset(self._nth[c] for c in found)

    def alone(self, k: int) -> bool:
        """Whether the file can name a number by itself: `asc[*/*]`, for any other key, is the name of all of them too."""
        return len(self.named(self.cells[k].shown)) == 1


def said(wholes: Callable[[str, str], Whole | None], cells: Mapping[str, "Said"]) -> dict[str, State]:
    """What a scenario says of the coefficients that have several numbers: the id of such a row -> its state."""
    out: dict[str, State] = {}
    for row, cell in cells.items():
        part, _, rest = row.partition("/")
        model, _, name = rest.partition("/")
        whole = wholes(model, name.partition("[")[0]) if part == COEFFICIENTS else None
        if whole is not None and (of := whole.stands_for(cell, name)):
            out.setdefault(whole.row, State()).entries.append(Entry(row, cell, of))
    return out


def one_value(whole: Whole, own: Mapping[int, str]) -> str:
    """The value of all the numbers, or "" where they differ or some are not said."""
    its = {own.get(k, "") for k in whole.live | own.keys()}
    return its.pop() if len(its) == 1 else ""


def in_a_row(whole: Whole, its: dict, file: str) -> dict[str, dict]:
    """What the closed row says of a column, as any other row does: {cells: what it says itself} or {below: what it has from
    another}. text: the value of all the numbers, "" where they differ."""
    if "all" in its:
        return {"cells": its["all"]}
    if its["own"]:
        study = {k: x["text"] if isinstance(x, dict) else x for k, x in its["own"].items()}
        text = "" if isinstance(next(iter(its["own"].values())), dict) else one_value(whole, study)
        path = (COEFFICIENTS, whole.model, whole.name)
        return {"cells": {"text": text, "note": its["note"], "file": file, "path": list(path)}}
    theirs = {k: text for k, (text, _) in its["theirs"].items()}
    return {"below": {"text": one_value(whole, theirs), "from": next(iter(its["theirs"].values()))[1]}}


def of_each(
    wholes: Callable[[str, str], Whole | None], own: dict[str, State], below: list[tuple[str, dict[str, State]]]
) -> dict[str, dict]:
    """What the page needs of a scenario in each such row: {own: a number -> what it says itself, theirs: a number -> [what
    one says that it starts from, its name], note: the comments in its file}. below: those that it starts from, the nearest
    first."""
    out: dict[str, dict] = {}
    for row in dict.fromkeys(row for its in (own, *(its for _, its in below)) for row in its):
        mine = own.get(row, State())
        theirs: dict[int, list[str]] = {}
        for name, its in below:
            for k, text in (its[row].own if row in its else {}).items():
                if k not in mine.owner:
                    theirs.setdefault(k, [text, name])
        notes = [e.said.note for e in mine.entries if e.said.note]
        if mine.own or theirs:
            out[row] = {"own": mine.own, "theirs": theirs, "note": "; ".join(dict.fromkeys(notes))}
    return out


def ranges(
    wholes: Callable[[str, str], Whole | None], cells: dict[str, dict]
) -> tuple[dict[str, dict], dict[str, dict]]:
    """The cells of a study: those of other rows, and of the coefficients with several numbers {all: the cell of the range
    that they share, own: a number -> the cell of its own}. A range of some of them has a row of its own."""
    others, out = dict[str, dict](), dict[str, dict]()
    for row, cell in cells.items():
        part, _, rest = row.partition("/")
        model, _, name = rest.partition("/")
        whole = wholes(model, name.partition("[")[0]) if part == COEFFICIENTS else None
        of = whole.named(name) if whole is not None else frozenset()
        if whole is None or 1 < len(of) < len(whole.cells) or not of:
            others[row] = cell
            continue
        its = out.setdefault(whole.row, {"own": {}, "theirs": {}, "note": ""})
        if len(of) == 1:
            its["own"][next(iter(of))] = {**cell, "row": row}
        else:
            its["all"] = {**cell, "row": row}
    return others, out


# ---------------------------------------------------------------------- what the page shows of the row
def shown(whole: Whole, project: "Project") -> dict:
    """The numbers of the row: {by: what its keys are, keys: the values of each, as [id, words], at: the place of each number
    among these, base: the project's own, off: those that switch an option off, every: the name of all in a file}. A
    coefficient with more keys than two has the last one, and the others together."""
    words = project.loaded.words
    alike = len({len(k) for k in whole.keys}) == 1
    keys = [(*k[:-1], k[-1]) if alike else (whole.cells[i].shown,) for i, k in enumerate(whole.keys)]
    by = _key_names(project, whole, len(keys[0])) if alike else [()]
    places: list[tuple[str, ...]] = [("/".join(k[:-1]), k[-1]) if len(k) > 2 else k for k in keys]
    names = [by[:-1], by[-1:]] if len(by) > 2 else [[n] for n in by]
    values = []
    for n, of in enumerate(names):
        its = list(dict.fromkeys(p[n] for p in places))
        values.append(_ordered(its, [x for one in of for x in one], words, whole.model))
    at = [{v: i for i, (v, _) in enumerate(some)} for some in values]
    return {
        "by": [" and ".join(filter(None, (_called(one, words) for one in of))) for of in names],
        "keys": values,
        "at": [[at[n][v] for n, v in enumerate(p)] for p in places],
        "names": [c.shown for c in whole.cells],
        "base": [text_of(c.value) for c in whole.cells],
        "off": sorted(whole.off),
        "every": whole.every,
    }


def _ordered(its: list[str], under: list[str], words: "Words", model: str) -> list[list[str]]:
    """The values of a key with their words, in the order that the words have them, and the one for any value last."""

    def said(value: str) -> str:
        return ", ".join("any" if v == ANY else words.name(v, *under, model) for v in value.split("/"))

    def place(value: str) -> int | None:
        return words.place(value, *under, model)

    listed = [v for v in its if v != ANY]
    if all(place(v) is not None for v in listed):
        listed.sort(key=lambda v: place(v) or 0)
    return [[v, said(v)] for v in (*listed, *([ANY] if ANY in its else []))]


def _key_names(project: "Project", whole: Whole, many: int) -> list[tuple[str, ...]]:
    """What the model reads each key from, as `purpose`; `alt` for the alternative."""
    names: list[dict[str, None]] = [{} for _ in range(many)]
    for read in project.reads(whole.model):
        if read.name == whole.name and len(read.index) == many:
            for n, key in enumerate(read.index):
                last = read.by_alt and n == many - 1
                names[n].setdefault("alt" if last else str(getattr(key, "name", "")))
    return [tuple(filter(None, n)) for n in names]


def _called(names: Iterable[str], words: "Words") -> str:
    """A key in a word or two."""
    from .plain_names import plain_name

    name = next(iter(names), "")
    if name in ("", "alt"):
        return "option" if name else ""
    return words.pills.get(name) or plain_name(name).lower()


# ---------------------------------------------------------------------- writing
def set_numbers(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What a scenario says of the numbers of a coefficient: {column, row, was} with all: one value for every number, or with
    values: {a number as the file names it: its value}. "" takes a number out, so that it is as the project has it, or as the
    scenario that this one starts from. was: what the page showed for each number that changes; where the file says something
    else by now, nothing is written."""
    from . import scenario_sheet as sheet

    with ws._at_once():
        column = sheet._column(ws, args.get("column"))
        _, model, name = sheet.parts_of(str(args.get("row") or ""))
        whole = sheet.Project(ws, ws._loaded()).whole(model, name)
        if whole is None:
            raise EditError(f"{name} of {model} has no values to change one by one")
        state = said(lambda m, n: whole if (m, n) == (model, name) else None, column.cells()).get(whole.row, State())
        asked = {k: str(v or "").strip() for k, v in (args.get("values") or {}).items()}
        if "all" in args:
            asked = dict.fromkeys((whole.cells[k].shown for k in whole.live), str(args["all"] or "").strip())
        if unknown := next((n for n in asked if n not in whole.at), None):
            raise EditError(f"{name} of {model} has no value {unknown}")
        for shown_as, value in asked.items():
            if value:
                _number(shown_as if len(asked) == 1 else name, value)
            if "was" in args:
                still_shown(
                    shown_as, state.own.get(whole.at[shown_as], ""), (args["was"] or {}).get(shown_as, ""), value
                )
        plan = _for_all(whole, state, asked) if "all" in args else _one_by_one(whole, state, asked)
        if not (plan.gone or plan.set or plan.new or plan.all):
            return {"changes": ws.changes(), "sheet": sheet.sheet(ws)}
        return sheet._done(ws, _written(ws, column, whole, state, plan))


@dataclass
class Plan:
    """What becomes of the entries of a scenario's file."""

    gone: list[Entry] = field(default_factory=list)
    set: list[tuple[Entry, str]] = field(default_factory=list)  # its value from now on
    new: dict[int, str] = field(default_factory=dict)  # a number that gets a value of its own
    all: str = ""  # the value of all of them, where the file has none yet


def _number(name: str, value: str) -> float:
    number = typed(value, {"type": "number"})
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        raise EditError(f"{name} is a number, not {value!r}")
    return float(number)


def _alike(a: str, b: str) -> bool:
    try:
        return a == b or _number("", a) == _number("", b)
    except EditError:  # a value that somebody wrote by hand
        return False


def _for_all(whole: Whole, state: State, asked: Mapping[str, str]) -> Plan:
    value = next(iter(asked.values()), "")
    of_all = [e for e in state.entries if e.of >= whole.live]
    others = [e for e in state.entries if e not in of_all[:1] and e.of & whole.live]
    if not value:
        return Plan(gone=of_all[:1] + others)
    if of_all:
        its = [] if _alike(of_all[0].said.text, value) else [(of_all[0], value)]
        return Plan(gone=others, set=its)
    return Plan(gone=others, all=value) if whole.every else _one_by_one(whole, state, asked)


def _one_by_one(whole: Whole, state: State, asked: Mapping[str, str]) -> Plan:
    """Each number by its own name, and what was for several is taken apart only where one of them goes back."""
    want, given = dict(state.own), {whole.at[n]: v for n, v in asked.items()}
    for k, value in given.items():
        if value:
            want[k] = value
        else:
            want.pop(k, None)
    apart = [e for e in state.entries if len(e.of) > 1 and any(k not in want for k in e.of)]
    several = State([e for e in state.entries if len(e.of) > 1 and e not in apart])
    exact: dict[int, list[Entry]] = {}
    for entry in state.entries:
        if len(entry.of) == 1:
            exact.setdefault(next(iter(entry.of)), []).append(entry)
    plan, mine = Plan(gone=list(apart)), set[int]()  # mine: the numbers that need a value of their own
    for k in sorted({*want, *exact}):
        have, else_ = exact.get(k, []), several.owner.get(k)
        if k not in want or k in given and else_ is not None and _alike(else_.said.text, want[k]):
            plan.gone += have  # it is so without them
            continue
        if have:
            plan.set += [(e, want[k]) for e in have if not _alike(e.said.text, want[k])]
        elif else_ is None or not _alike(else_.said.text, want[k]):
            plan.new[k] = want[k]
        else:
            continue
        mine.add(k)
    left = {id(e) for k, e in several.owner.items() if k not in mine}
    plan.gone += [e for e in several.entries if id(e) not in left]  # each of its numbers has its own by now
    plan.set = [(e, v) for e, v in plan.set if e not in plan.gone]
    return plan


class _Files:
    """The files of a scenario while an edit is made of them."""

    def __init__(self, ws: "Workspace", column: "Column", model: str) -> None:
        from . import scenario_sheet

        self.sheet, self.ws, self.column, self.model = scenario_sheet, ws, column, model
        self.changes = scenario_sheet._copied(ws, column)
        self.csv = column.csvs().get(model)

    def put(self, file: str, edit: Callable[[str], str | None]) -> None:
        self.changes = self.sheet._put(self.ws, self.changes, file, edit)

    def value(self, row: str, was: "Said | None", value: str) -> None:
        """A value of the scenario's file itself; "": none."""
        self.put(self.column.rel, lambda text: self.sheet._with_cell(text, row, was, value))

    def values(self) -> int:
        """How many the file itself gives the model."""
        raw = held(self.sheet._text_there(self.changes, self.ws.root / self.column.rel))
        given = value_at(raw, (COEFFICIENTS, self.model))
        return len([k for k in given if k != FILE]) if isinstance(given, dict) else 0

    def new_rows(self, rows: list[tuple[str, str, float]]) -> None:
        """Rows more in the CSV that the scenario names for the model, or in a new one."""
        if self.csv is None:
            folder, stem, n = self.ws.root / self.sheet.FOLDER, f"{self.column.name}_{self.model}", 2
            csv = f"{stem}.csv"
            while (folder / csv).exists():
                csv, n = f"{stem}_{n}.csv", n + 1
            self.csv = csv
            self.put(self.column.rel, lambda text: _naming(text, self.model, csv))
        self.put(f"{self.sheet.FOLDER}/{self.csv}", lambda text: coefficient_rows.edited(text or _EMPTY, {}, rows))

    def without(self, file: str, rows: set[coefficient_rows.Row]) -> None:
        """A CSV without some of its rows; it goes with the last one, and the scenario names it no more."""
        left = coefficient_rows.without(self.sheet._text_there(self.changes, self.ws.root / file), rows)
        self.put(file, lambda _: left)
        if left is None:
            self.put(self.column.rel, lambda text: self.sheet._without_csv(text, self.model))


def _written(ws: "Workspace", column: "Column", whole: Whole, state: State, plan: Plan) -> list[Change]:
    """The changes that a plan makes to the scenario's file and to its CSV."""
    files = _Files(ws, column, whole.model)
    few = files.values() - sum(e.in_file for e in plan.gone) + len(plan.new) <= MANY
    few = few and all(e.in_file for e in state.entries)
    new, more = (
        dict(plan.new),
        list[tuple[str, str, float]](),
    )  # more: rows of a CSV, for many, or for what has no name alone
    if new and not few:  # the few that the file has go there too, but one with a comment
        to = {id(e): value for e, value in plan.set}
        moved = [e for e in state.entries if e.in_file and len(e.of) == 1 and e not in plan.gone and not e.said.note]
        new |= {next(iter(e.of)): to.get(id(e), e.said.text) for e in moved}
        plan = replace(plan, set=[(e, v) for e, v in plan.set if e not in moved], gone=plan.gone + moved)
    of_csv: dict[str, dict[tuple[coefficient_rows.Row, str], float]] = {}
    for entry, value in plan.set:
        if entry.in_file:
            files.value(entry.row, entry.said, value)
        else:
            of_csv.setdefault(entry.said.file, {})[entry.line, "value"] = _number("", value)
    for file, values in of_csv.items():
        files.put(file, partial(coefficient_rows.edited, values=values, more=[]))
    if plan.all:
        files.value(f"{COEFFICIENTS}/{whole.model}/{whole.every}", None, plan.all)
    for k in sorted(new):
        cell = whole.cells[k]
        if few and whole.alone(k):
            files.value(f"{COEFFICIENTS}/{whole.model}/{cell.shown}", None, new[k])
        else:
            more += [(cell.name, index, _number(cell.shown, new[k])) for index in cell.rows]
    if more:
        files.new_rows(more)

    # last, so that a file which loses all that it had is not taken for one that says nothing any more
    gone: dict[str, set[coefficient_rows.Row]] = {}
    for entry in plan.gone:
        if entry.in_file:
            files.value(entry.row, entry.said, "")
        else:
            gone.setdefault(entry.said.file, set()).add(entry.line)
    for file, rows in gone.items():
        files.without(file, rows)
    return files.changes


def _naming(text: str, model: str, csv: str) -> str:
    """The scenario's text with a CSV of changed rows for a model, beside the values that it gives the model itself."""
    given = value_at(held(text), (COEFFICIENTS, model))
    return with_key(text, (COEFFICIENTS, model, FILE) if isinstance(given, dict) else (COEFFICIENTS, model), csv)
