"""`parameters:` of a settings file: which coefficients may change, and how far. Calibration and estimation read it the same way.

    parameters:
      - rows: {tour_mode_choice: "ASC_*[work/*]"}   # cells of that model's coefficients file; or {re: "^ASC_"}
        group: alt                                  # one number for each alternative
        move: [-2, 2]                               # how far a number may go from the value now
        bounds: [-20, 20]                           # where the value itself must stay
        keep_sign: true                             # no cell crosses 0
        name: asc                                   # how outputs call the number

A row pattern is a cell as the CSV writes it, `name[key/key]`, the last key the alternative for a
coefficient read by alternative. `*` stands for any text in a name or a key, `[*]` for the CSV's own `*` row, `a|b`
for either, and a name alone takes every cell of that name. `{re: TEXT}` is a regular expression instead, searched for
in the cell written that way. A pattern picks cells of the CSV as written: the row `asc,*` is one cell for each
alternative it has a value for.

`group:` says which cells share one number: `one` (the default) all the cells of the entry, `each` one number for
every cell, or one or more of `name`, `index` and `alt` for a number for each value of these. A calibration adds the
number to each cell of its group (a shift); an estimation gives every cell of the group that value (a tie, so
`group: name` is how cells of one coefficient name are estimated as one). A cell belongs to one group.

A cell at -999 or 999 or beyond switches an alternative off and is never picked up.

Reading is separate from the files: `parse` checks the block, `groups` picks the cells of the models' coefficient
tables (name, index, value, alt: CompiledModel.coefficients), `table` and `rows` write what was picked.
"""

from __future__ import annotations

import difflib
import fnmatch
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ...data import key_text
from ...engine import ALT_COLUMN, ANY, KEY_SEP
from ...errors import SpecError

PARAMETER_KEYS = ("rows", "group", "move", "bounds", "keep_sign", "name")
GROUP = ("name", "index", "alt")  # group: one number for each value of these; `one` for none, `each` for all three
MOVE = (-5.0, 5.0)  # of a number, unless the entry says another
DECIMALS = 6  # of a shift, as it is written
DIGITS = 10  # of a tie, as it is written: a coefficient of a large variable is far below any fixed number of decimals
UNAVAILABLE = 999.0  # a cell at or beyond -999 or 999 switches an alternative off: it is never picked up
_PATTERN = re.compile(r"^\s*([^\[\]\s]+)\s*(?:\[(.*)\])?\s*$")


@dataclass(frozen=True)
class Pattern:
    """One row pattern: `name[key/key]` with `*` and `a|b`, or a regular expression."""

    text: str
    regex: bool = False

    @property
    def shown(self) -> str:
        return f"re: {self.text}" if self.regex else self.text


@dataclass(frozen=True)
class Parameter:
    """One entry of parameters:."""

    rows: dict[str, tuple[Pattern, ...]]  # model -> its row patterns
    group: tuple[str, ...]  # one number for each value of these (none: one number for all the cells)
    lo: float  # move:, how far a number may go from the value now
    hi: float
    bounds: tuple[float | None, float | None] | None  # of a cell's value itself
    keep_sign: bool
    name: str | None
    where: str  # for messages: the file and the entry
    extra: dict = field(default_factory=dict)  # the keys the caller allowed besides the ones above, as written

    @property
    def grouped(self) -> str:
        """group: as a table says it."""
        return "one" if not self.group else "each" if len(self.group) == len(GROUP) else ", ".join(self.group)


@dataclass(frozen=True)
class Cell:
    """One value of a coefficients file: a row, and the alternative's column for a coefficient read by alternative."""

    model: str  # the model the settings file names the file by
    name: str
    index: str  # as the CSV writes it
    alt: str
    value: float

    @property
    def written(self) -> str:
        """The cell as a spec reads it and a pattern picks it: name[key/alternative]."""
        keys = [k for k in (self.index, self.alt) if k]
        return self.name + (f"[{KEY_SEP.join(keys)}]" if keys else "")

    @property
    def shown(self) -> str:
        return f"{self.model}: {self.written}"


@dataclass(frozen=True)
class Group:
    """The cells that share one number, and how far the number may go."""

    name: str
    lo: float  # the entry's move:, cut to what bounds: and keep_sign: leave
    hi: float
    cells: tuple[Cell, ...]
    entry: Parameter | None = None

    @property
    def key(self) -> list[set[str]]:
        """What the group is for, as the sets of values a row of a target linked to it must hold one of each of: the
        alternatives of its cells (when they have one), and for an entry grouped by index or name, each key of the
        index and the name. A key the CSV writes as a list (`work|school`) is any of its values."""
        out: list[set[str]] = []
        alts = {c.alt for c in self.cells if c.alt}
        if alts:
            out.append(alts)
        cell = self.cells[0]  # the cells of a group share what its entry groups by
        for part in () if self.entry is None else self.entry.group:
            if part == "index":
                out += [{v.strip() for v in k.split("|")} for k in cell.index.split(KEY_SEP) if k and k != "*"]
            elif part == "name":
                out.append({cell.name})
        return out


# ---------------------------------------------------------------------------- reading the block
def _listed(value) -> list:
    return [] if value is None else list(value) if isinstance(value, (list, tuple)) else [value]


def _pair(value, where: str, what: str, open_ends: bool = False) -> tuple:
    ok = isinstance(value, (list, tuple)) and len(value) == 2
    for v in value if ok else ():
        ok = ok and ((v is None and open_ends) or (isinstance(v, (int, float)) and not isinstance(v, bool)))
    if not ok:
        raise SpecError(f"{where} is [lowest, highest], {what}")
    return tuple(None if v is None else float(v) for v in value)


def parse(raw, where: str, extra_keys: tuple[str, ...] = (), move: tuple[float, float] = MOVE) -> tuple[Parameter, ...]:
    """The entries of a `parameters:` list, checked but for the project they are for. `where` names the file and the
    key in messages. extra_keys: more keys an entry may hold for the caller (calibration's `link`); each is kept,
    as written, in Parameter.extra. move: that of an entry that gives none."""
    entries = _listed(raw)
    if not entries:
        raise SpecError(
            f"{where}: needs parameters:, the coefficient rows that may change, such as "
            f'- rows: {{tour_mode_choice: "ASC[work/*]"}}'
        )
    return tuple(_parameter(entry, f"{where}[{i}]", extra_keys, move) for i, entry in enumerate(entries))


def row_patterns(raw: dict, where: str) -> dict[str, tuple[Pattern, ...]]:
    """model -> its row patterns, from a mapping as `rows:` writes it."""
    rows = {}
    for model, patterns in raw.items():
        found = []
        for p in _listed(patterns):
            if isinstance(p, dict) and set(p) == {"re"} and isinstance(p["re"], str) and p["re"]:
                try:
                    re.compile(p["re"])
                except re.error as exc:
                    raise SpecError(f"{where}.{model}: re: {p['re']!r} is not a regular expression: {exc}") from None
                found.append(Pattern(p["re"], True))
            elif isinstance(p, str) and _PATTERN.match(p) is not None:
                found.append(Pattern(p))
            else:
                raise SpecError(
                    f"{where}.{model}: {p!r} is not a row pattern: name, name[key/key], or {{re: expression}}"
                )
        if not found:
            raise SpecError(f"{where}.{model}: has no row pattern")
        rows[str(model)] = tuple(found)
    return rows


def _parameter(entry, where: str, extra_keys: tuple[str, ...], move: tuple[float, float]) -> Parameter:
    if not isinstance(entry, dict) or not isinstance(entry.get("rows"), dict) or not entry["rows"]:
        raise SpecError(
            f'{where}: needs rows:, a model and its row patterns, such as rows: {{tour_mode: "asc[*/bus]"}}'
        )
    keys = (*PARAMETER_KEYS, *extra_keys)
    unknown = [k for k in entry if k not in keys]
    if unknown:
        close = difflib.get_close_matches(str(unknown[0]), keys, n=1)
        raise SpecError(
            f"{where}: unknown key {unknown[0]!r}"
            + (f"; did you mean {close[0]!r}?" if close else "")
            + f". An entry takes {', '.join(keys)}"
        )
    rows = row_patterns(entry["rows"], f"{where}: rows")
    given = entry.get("group", "one")
    group = () if given == "one" else GROUP if given == "each" else tuple(_listed(given))
    if any(g not in GROUP for g in group) or len(set(group)) < len(group):
        raise SpecError(
            f"{where}: group: is one (a single number), each (a number for every cell), or one or more of "
            f"{', '.join(GROUP)} (a number for each value); got {given!r}"
        )
    lo, hi = _pair(
        entry.get("move", move),
        f"{where}: move:",
        "how far the number may go from the value now, such as [-2, 2]",
    )
    if not lo <= 0 <= hi or lo == hi:
        raise SpecError(f"{where}: move: is [lowest, highest] around 0, such as [-2, 2]; got [{lo:g}, {hi:g}]")
    bounds = None
    if entry.get("bounds") is not None:
        bounds = _pair(
            entry["bounds"],
            f"{where}: bounds:",
            "where a cell's value itself must stay, such as [-10, 0]; leave an end open with null",
            open_ends=True,
        )
        if bounds[0] is not None and bounds[1] is not None and not bounds[0] < bounds[1]:
            raise SpecError(f"{where}: bounds: the lowest is below the highest; got [{bounds[0]:g}, {bounds[1]:g}]")
    keep_sign = entry.get("keep_sign", False)
    if not isinstance(keep_sign, bool):
        raise SpecError(f"{where}: keep_sign: is true or false; got {keep_sign!r}")
    name = entry.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise SpecError(f"{where}: name: is text, how the outputs call the number")
    extra = {k: entry[k] for k in extra_keys if k in entry}
    return Parameter(rows, group, lo, hi, bounds, keep_sign, name, where, extra)


# ---------------------------------------------------------------------------- cells and groups
def cells(model: str, table: pl.DataFrame) -> list[Cell]:
    """The cells of a model's coefficient table (name, index, value, alt: CompiledModel.coefficients)."""
    return [
        Cell(model, r["name"], r["index"] or "", r[ALT_COLUMN] or "", float(r["value"]))
        for r in table.iter_rows(named=True)
    ]


def _fits(pattern: str, value: str) -> bool:
    """Whether a pattern part takes a value: `*` any text inside it, `a|b` either, and a CSV key that is itself a
    list (`work|school`) by any of its values. `1` and `1.0` are one code, as in the CSVs."""
    values, wanted = ({part.strip() for part in text.split("|")} for text in (value, pattern))
    values |= {value, *map(key_text, values)}
    return any(fnmatch.fnmatchcase(v, p) for p in wanted | set(map(key_text, wanted)) for v in values)


def _matches(pattern: Pattern, cell: Cell) -> bool:
    if pattern.regex:
        return re.search(pattern.text, cell.written) is not None
    m = _PATTERN.match(pattern.text)
    assert m is not None
    if not _fits(m[1], cell.name):
        return False
    if m[2] is None:
        return True
    keys = [k for k in cell.index.split(KEY_SEP) if k] + ([cell.alt] if cell.alt else [])
    parts = [p.strip() for p in m[2].split(KEY_SEP)] if m[2].strip() else []
    alt = parts[-1:] if cell.alt else []
    if cell.index == ANY and set(parts[: len(parts) - len(alt)]) == {ANY}:
        parts = [ANY, *alt]  # its row is for any index, however many keys the spec reads
    return len(parts) == len(keys) and all(_fits(p, k) for p, k in zip(parts, keys))


def _bounds(low: float | None, high: float | None) -> str:
    """bounds: as text, an open end as -inf or inf."""
    return f"[{'-inf' if low is None else format(low, 'g')}, {'inf' if high is None else format(high, 'g')}]"


def _range(entry: Parameter, picked: list[Cell]) -> tuple[float, float]:
    """How far a number of these cells may go: the entry's move:, cut so that every cell stays inside bounds: and,
    with keep_sign:, on its side of 0. A cell outside bounds: as the file has it is an error. A calibration that stopped
    at a bound may have written a cell a little past it, because a shift is written to DECIMALS places: that is at the bound."""
    lo, hi = entry.lo, entry.hi
    near = 10.0**-DECIMALS
    if entry.bounds is not None:
        low, high = entry.bounds
        for cell in picked:
            if (low is not None and cell.value < low - near) or (high is not None and cell.value > high + near):
                shown = _bounds(low, high)
                raise SpecError(
                    f"{entry.where}: {cell.shown} is {cell.value:g} in its file, outside bounds: {shown}; "
                    f"widen the bounds or leave the row out"
                )
        if low is not None:
            lo = max(lo, low - min(c.value for c in picked))
        if high is not None:
            hi = min(hi, high - max(c.value for c in picked))
    if entry.keep_sign:
        above = [c.value for c in picked if c.value > 0]
        below = [c.value for c in picked if c.value < 0]
        if above:
            lo = max(lo, -min(above))
        if below:
            hi = min(hi, -max(below))
    return min(lo, 0.0), max(hi, 0.0)


class Cells:
    """The cells of one model's coefficient table, for the row patterns that pick them. Those of a name are found
    without a look at the others: an import ties hundreds of coefficients, each by its cells."""

    def __init__(self, model: str, table: pl.DataFrame):
        self.model, self.all = model, cells(model, table)
        self._by_name: dict[str, list[Cell]] = {}
        for cell in self.all:
            for name in {cell.name, *(n.strip() for n in cell.name.split("|"))}:
                self._by_name.setdefault(name, []).append(cell)
        # a cell by itself as the file writes it, where no cell of its name is for several keys: an import names thousands so
        self._alone: dict[str, list[Cell]] = {}
        for its in self._by_name.values():
            if not any(set(c.name + c.index + c.alt) & set("*?[]|.") for c in its):
                self._alone.update({c.written: [c] for c in its if c.index or c.alt})

    @property
    def names(self) -> set[str]:
        """The names of its coefficients."""
        return {cell.name for cell in self.all}

    def pick(self, pattern: Pattern, where: str) -> list[Cell]:
        """The cells of a pattern; an error that starts with `where` when it picks none."""
        if not pattern.regex and pattern.text in self._alone:
            return [*self._alone[pattern.text]]
        m = None if pattern.regex else _PATTERN.match(pattern.text)
        plain = m is not None and not set(m[1]) & set("*?[]|")
        hit = [c for c in (self._by_name.get(m[1], []) if m and plain else self.all) if _matches(pattern, c)]
        if hit:
            return hit
        raise SpecError(
            f"{where}: {pattern.shown!r} is no cell of its coefficients file"
            + ("" if m is None else self._like(m[1], pattern.text))
            + (
                f". An expression is searched for in a cell written name[key/alternative], such as {self.all[0].written}"
                if pattern.regex and self.all
                else ". Write a cell as the coefficients CSV has it, its keys joined by /: name[key/alternative]"
            )
        )

    def _like(self, name: str, text: str) -> str:
        """What the file has instead: the cells of the name, those like the pattern first, or the names like it."""
        written = [c.written for c in self.all if _fits(name, c.name)]
        if not written:
            near = difflib.get_close_matches(name, sorted({c.name for c in self.all}), n=3)
            return f"; coefficients like it: {', '.join(near)}" if near else ""
        first = difflib.get_close_matches(text, written, n=6, cutoff=0.0)
        more = f" and {len(written) - len(first)} more" if len(written) > len(first) else ""
        return f"; {name} has {', '.join(first)}{more}"


def groups(
    entries: tuple[Parameter, ...], tables: dict[str, pl.DataFrame], stay: Collection[Cell] = ()
) -> tuple[list[Group], list[str]]:
    """(the groups the entries make, notes on cells left out). tables: for each model they name, its coefficient
    table. stay: cells no group takes, whatever the entries say; an entry with no other cell makes no group. Raises
    SpecError for a model or a pattern that picks nothing, a cell two groups hold, and two entries that make a group
    of one name."""
    out: list[Group] = []
    notes: list[str] = []
    taken: dict[tuple, str] = {}
    every: dict[str, Cells] = {}
    for entry in entries:
        found: dict[tuple, dict[Cell, None]] = {}  # the cells of each group, in order
        kept = False  # whether a cell it picks is one of stay
        for model, patterns in entry.rows.items():
            if model not in tables:
                near = difflib.get_close_matches(model, list(tables), n=3)
                raise SpecError(
                    f"{entry.where}: rows.{model}: the run has no model {model} with a coefficients file"
                    + (f"; closest: {', '.join(near)}" if near else "")
                )
            if model not in every:
                every[model] = Cells(model, tables[model])
            for pattern in patterns:
                hit = every[model].pick(pattern, f"{entry.where}: rows.{model}")
                off = [c for c in hit if abs(c.value) >= UNAVAILABLE]
                if off:
                    notes.append(
                        f"{entry.where}: {pattern.shown!r} leaves out {len(off)} cells at {off[0].value:g}, which "
                        f"switch an alternative off (such as {off[0].shown})"
                    )
                for cell in hit:
                    if abs(cell.value) >= UNAVAILABLE:
                        continue
                    if cell in stay:
                        kept = True
                        continue
                    key = tuple(getattr(cell, p) for p in entry.group)
                    found.setdefault(key, {})[cell] = None
        if not found and not kept:
            raise SpecError(f"{entry.where}: every cell its rows pick switches an alternative off; nothing can change")
        base = entry.name or "; ".join(f"{m}: {' '.join(p.shown for p in ps)}" for m, ps in entry.rows.items())
        for key, those in found.items():
            picked = list(those)
            name = base if not entry.group else f"{base} {{{', '.join(k or '-' for k in key)}}}"
            for cell in picked:
                at = (cell.model, cell.name, cell.index, cell.alt)
                if at in taken:
                    raise SpecError(
                        f"{entry.where}: {cell.shown} is in two groups ({taken[at]!r} and {name!r}); "
                        f"a cell belongs to one"
                    )
                taken[at] = name
            lo, hi = _range(entry, picked)
            if hi - lo < 10.0**-DECIMALS:
                notes.append(f"{entry.where}: {name!r} cannot move: bounds: and keep_sign: leave its cells no room")
            out.append(Group(name, lo, hi, tuple(picked), entry))
    named: set[str] = set()
    for group in out:
        if group.name in named and group.entry is not None:
            raise SpecError(
                f"{group.entry.where}: two entries of parameters: make a group called {group.name!r}; give each a name:"
            )
        named.add(group.name)
    return out, notes


# ---------------------------------------------------------------------------- what was picked
def table(found: list[Group], files: Callable[[Cell], str] = lambda cell: "") -> pl.DataFrame:
    """The parameter table: one row for each cell of a group, with its group, its file, its value, how far the group
    may move and the bounds on the value. files: the file that gives a cell its value, as the table names it."""
    lines = []
    for group in found:
        entry = group.entry
        low, high = (None, None) if entry is None or entry.bounds is None else entry.bounds
        for cell in group.cells:
            lines.append(
                (
                    group.name,
                    "" if entry is None else entry.grouped,
                    cell.model,
                    files(cell),
                    cell.name,
                    cell.index,
                    cell.alt,
                    cell.value,
                    group.lo,
                    group.hi,
                    low,
                    high,
                    False if entry is None else entry.keep_sign,
                )
            )
    schema = {
        "group": pl.String,
        "grouped": pl.String,
        "model": pl.String,
        "file": pl.String,
        "name": pl.String,
        "index": pl.String,
        "alt": pl.String,
        "value": pl.Float64,
        "move_lowest": pl.Float64,
        "move_highest": pl.Float64,
        "bound_lowest": pl.Float64,
        "bound_highest": pl.Float64,
        "keep_sign": pl.Boolean,
    }
    return pl.DataFrame(lines, schema=schema, orient="row")


def table_lines(found: list[Group]) -> list[str]:
    """The parameter table by group, a line each, for the console: its cells and their values, and how far it may
    move (the entry's move:, cut to what bounds: and keep_sign: leave)."""
    lines = []
    for group in found:
        values = [c.value for c in group.cells]
        files = sorted({c.model for c in group.cells})
        span = f"{min(values):g}" if min(values) == max(values) else f"{min(values):g} to {max(values):g}"
        entry = group.entry
        extra = []
        if entry is not None and entry.bounds is not None:
            low, high = entry.bounds
            extra.append(f"bounds {_bounds(low, high)}")
        if entry is not None and entry.keep_sign:
            extra.append("keeps its sign")
        lines.append(
            f"{group.name}: {len(group.cells)} cells of {', '.join(files)}, now {span}; may move "
            f"{group.lo:g} to {group.hi:+g}" + "".join(f", {e}" for e in extra)
        )
    return lines


def moved(cell: Cell, value: float) -> float:
    """A cell's value with a shift added: the shift to DECIMALS places, and the sum without the float's tail
    (-0.15239190000000002). A shift of 0 leaves the cell as its file has it."""
    value = round(float(value), DECIMALS)
    return cell.value if value == 0 else round(cell.value + value, DECIMALS + 4)


def rows(found: list[Group], values, *, add: bool = True, every: bool = False) -> dict[str, pl.DataFrame]:
    """The coefficient rows the groups change at these values, for each model: name, index and value, as a scenario's
    or `coefficients:`'s CSV has them (the alternative is the index's last key). add: the number is added to each
    cell (a shift, calibration); with add=False it is the value every cell of its group takes (a tie, estimation).
    A row keeps the index the file has, `work|school` or a lone `*` too, so that it stays one cell.
    With add, a shift at 0 changes nothing and is left out, unless every: is set."""
    out: dict[str, list[tuple[str, str, float]]] = {}
    for group, value in zip(found, np.asarray(values, float), strict=True):
        if add and round(float(value), DECIMALS) == 0 and not every:
            continue
        for cell in group.cells:
            after = moved(cell, value) if add else float(f"{value:.{DIGITS}g}")
            index = KEY_SEP.join(k for k in (cell.index, cell.alt) if k)
            out.setdefault(cell.model, []).append((cell.name, index, after))
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64}
    return {model: pl.DataFrame(lines, schema=schema, orient="row") for model, lines in out.items()}
