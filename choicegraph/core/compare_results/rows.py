"""One panel of the dashboard: a base and the runs beside it, row by row.

    {"key": ["WALK"], "parts": ["Walk"], "label": "Walk", "group": "NONMOTORIZED",
     "values": {"": 0.12, "dearer_driving": 0.13},                      # "" is the base, as a run may be called base
     "spans": {"dearer_driving": [0.128, 0.132]},                       # the range of a value, where it has one
     "changes": {"dearer_driving": {"change": 0.01, "low": 0.008, "high": 0.012, "clear": true, "moved_by": null}}}

A row is an alternative of a model, a bin, or a group of one of the project's summaries; a model with nests has a row for
each of these too (`groups`). Its parts are what the columns that name it hold, and its label is these in one. Its value is
the panel's one value to show (core.saved.results.value_shown: a share where there is one), its change that value less the
base's. Runs of several seeds are paired seed by seed: the change is the mean of the pairs' changes, and low and high the
range that holds the average change of many runs 95 times in 100 (core.saved.seeds). With fewer than 3 seeds that range is worked
out from how differently the lots of households changed (core.result_tables.chance_margin), where the table can tell. Where no household changed
what a row counts, the range has no width, and `"nobody": true` stands beside it. Beside a study they are the range of its draws. A change is clear when
its range leaves out zero and it is not zero itself. The range of a value (`spans`) is the same of the value itself: 95 in
100 for the mean over the seeds, also of a base of several, and the range of a study's draws. The biggest change of a column
is its largest clear one, of a nest or of an alternative, and where none is clear the largest of any.

As in `choicegraph compare`, a row that a run lacks counts 0 where the value is a count, a sum or a share, and has no value
where it is a mean or a Python summary's. A share of nobody has no value either: a filter may keep nobody, and a `within:`
group of a summary may have nobody in one of the runs (core.saved.results.zero_where_missing).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any

import numpy as np
import polars as pl

from ...data import key_text
from ...errors import SpecError
from ..result_tables.index import Table
from ..result_tables.tables_shown import Panel
from ..saved import seeds
from ..saved.compare_two_runs import retyped
from ..saved.results import ZERO_WHEN_MISSING, groups_of, key_columns, value_shown, within, zero_where_missing
from ..tables.summaries import Summary
from .row_kinds import About

Number = float | None
BASE_SIDE = ""  # what a row's values call the base
MOST = 60  # rows of one panel that are given: a table by zone has a thousand
FEW = 500  # a change of fewer rows than this may well be chance: the screen fades it
HANDFUL = 20  # a row with fewer behind it is of a handful of people: `few`, which an AI chat does not show
NO_ZONE = -1  # what stands in a column of zones for a row that has none
NO_WIDTH = 0.00005  # a range of a share as close to 0 as this is shown as 0.00 points
SAME = 1e-9  # a difference this small beside the numbers themselves is the rounding of a sum


@dataclass(frozen=True)
class Column:
    """What stands in one column beside the base."""

    name: str
    pairs: Sequence[tuple[Table | None, Table | None]]  # what the change is from, and its own; None: has no such table
    ranges: pl.DataFrame | None = None  # of a study: the panel's key columns, low, high and moved_by
    nests: pl.DataFrame | None = None  # those of the nests' shares: group, low, high and moved_by
    of_change: bool = False  # whether the ranges are of the change, or of the value
    of_value: pl.DataFrame | None = None  # the ranges of the value, where the others are of the change
    nests_of_value: pl.DataFrame | None = None
    weights: Sequence[float] | None = (
        None  # its change is that of the pairs, each times its number, added up; None: their mean
    )
    study: bool = False  # of a study, whose ranges are not of chance


@dataclass(frozen=True)
class Shown:
    """A panel and the tables that stand in it."""

    panel: Panel
    about: About
    keys: list[str]  # the columns that name its rows; []: it is one number, or nothing names its rows
    base: list[Table]  # the base's, one for each seed; []: the base has no such panel
    columns: list[Column]
    counts: bool = False  # its rows are shown by their counts, also where the panel has shares
    # a run that a column stands beside, and that is neither the base nor a column -> its tables, whose values are in the rows
    others: Mapping[str, list[Table]] = field(default_factory=dict)

    @property
    def tables(self) -> list[Table]:
        pairs = (t for c in self.columns for pair in c.pairs for t in pair if t is not None)
        return [*self.base, *pairs, *(t for its in self.others.values() for t in its)]

    def rows_in(self, run: str) -> int | None:
        """How many rows are behind it in the base (BASE_SIDE), or in another run that a column stands beside; None: it can't tell."""
        tables = self.base if run == BASE_SIDE else self.others.get(run)
        if tables is None:
            tables = [now for c in self.columns if c.name == run for _, now in c.pairs if now is not None]
        counts = [t.rows for t in tables if t.rows is not None]
        return round(sum(counts) / len(counts)) if counts else None

    def value(self, values: list[str]) -> str:
        """Which of the numbers of a row is shown."""
        shown = value_shown(values, self.panel.summary.stat)
        return "count" if self.counts and shown == "share" and "count" in values else shown


@dataclass(frozen=True)
class _Numbers:
    """The numbers of one column, each an array with a number for every row (NaN: none)."""

    name: str
    value: np.ndarray
    change: np.ndarray | None = None  # None: there is nothing to take the change from
    low: np.ndarray | None = None
    high: np.ndarray | None = None
    moved_by: Sequence[str | None] | None = None
    span: tuple[np.ndarray, np.ndarray] | None = None  # the low and the high end of the value
    nobody: np.ndarray | None = None  # the rows whose range has no width, as no household changed what they count

    @cached_property
    def clear(self) -> np.ndarray:
        """Which of the changes have a range that leaves out zero."""
        if self.low is None or self.high is None:
            return np.zeros(len(self.value), bool)
        away = (self.low > 0) | (self.high < 0)
        if self.nobody is not None:
            away &= ~self.nobody
        return away if self.change is None else away & (self.change != 0)  # a study's draws can move what it does not


def usable(table: Table | None, narrowed: bool, types: Mapping[str, pl.DataType]) -> Table | None:
    """The table, or None where there is none. narrowed: whether the filters reach the panel in any run: a run whose
    Python summary could not be worked out for the rows kept has that of everyone, which can't stand beside the others.
    types: those that columns take which are not of one type in every run (core.saved.compare_two_runs.types_in_all)."""
    if table is None or (narrowed and not table.narrowed) or not table.frame.width:
        return None
    return replace(table, frame=retyped(table.frame, types))


def alike(a: Panel, b: Panel) -> bool:
    """Whether two runs' panels of one name count the same thing, so that their rows can stand beside each other."""

    def says(p: Panel) -> tuple:
        s = p.summary
        return s.kind, s.table, s.share_of, s.by, s.stat, s.bins, s.width

    return says(a) == says(b)


def keys_for(panel: Panel, tables: Sequence[Table], whole: pl.DataFrame | None = None) -> list[str]:
    """The columns that name the panel's rows. A Python summary is asked of its table for everyone too (`whole`), as the few
    rows that a filter leaves may do without a name."""
    s = panel.summary
    frames = [t.frame for t in tables]
    if s.kind != "python":
        return key_columns(s, *frames)
    if whole is not None and set(whole.columns) == set(frames[0].columns):
        frames = [whole, *frames]
    return key_columns(None, *frames)


@dataclass(frozen=True)
class _Behind:
    """How many are behind each row of a panel, in the run that has the fewest of them."""

    grid: _Grid  # of the counts
    tables: Sequence[Table]
    few: np.ndarray  # of each row: fewer than FEW, in some run, behind it or behind the whole that it is a share of
    of_few: np.ndarray  # of each row: behind that whole

    def of_groups(self, inside: np.ndarray) -> np.ndarray:
        """The same of groups of rows, which add up their counts; inside: rows x groups."""
        return _few(np.nan_to_num(self.grid.lines(self.tables)) @ inside) | (self.of_few @ inside > 0)


def _few(lines: np.ndarray) -> np.ndarray:
    """The rows that a few, and not nobody, are behind in some line."""
    return np.any((lines > 0) & (lines < HANDFUL), axis=0)


def _behind(s: Summary, keys: list[str], value: str, tables: Sequence[Table]) -> _Behind | None:
    """The counts beside the values of a panel; None where its tables have none, as a Python summary's may not, and of counts,
    which are the values themselves."""
    if value == "count" or not all("count" in t.frame.columns for t in tables):
        return None
    grid = _Grid(keys, "count", s)
    for t in tables:
        grid.add(t)
    rows = grid.sorted()
    lines = grid.lines(tables)
    of_few = np.zeros(len(rows), dtype=bool)
    if value == "share":  # a share of nobody in a handful is 0, which tells of the handful too
        whole = groups_of(at[: grid.within] for at in rows) if keys else np.zeros(len(rows), dtype=np.intp)
        for group in np.unique(whole):
            own = whole == group
            of_few[own] = _few(np.nansum(lines[:, own], axis=1)[:, None])[0]
    return _Behind(grid, tables, _few(lines) | of_few, of_few)


def made(shown: Shown) -> dict | str:
    """The panel's rows, or why it has none:

    value, whole      the value shown, and whether it counts whole things: a count, or a sum of whole numbers
    alternatives      the rows, at most MOST of them, and `more`, the number of the others
    groups            those of a model's nests
    biggest           column -> its biggest change: {key, label, change, clear, nest: whether it is one of `groups`}
    by_zone           whether they are zones
    clock             which of their columns hold a period of the day, and at what hour each begins (core.compare_results.row_kinds)
    one               whether it is one number
    counted           whether it says how many are behind each row: a row or a group with fewer than HANDFUL has `few`"""
    panel, keys, base, columns = shown.panel, shown.keys, shown.base, shown.columns
    s, tables = panel.summary, shown.tables
    values = [c for c in tables[0].frame.columns if c not in keys and tables[0].frame[c].dtype.is_numeric()]
    if not values:
        return "it has no number to show"
    value = shown.value(values)
    grid = _Grid(keys, value, s)
    for t in tables:
        grid.add(t)
    rows = grid.sorted()
    behind = _behind(s, keys, value, tables)
    named = _names(shown.about, panel, keys)

    def parts(at: tuple) -> list[str]:
        return _parts(named, keys, s.kind == "bins", at)

    own = (
        _several(BASE_SIDE, grid.lines(base), grid.lots(base))
        if base
        else _Numbers(BASE_SIDE, np.full(len(rows), np.nan))
    )
    own, *each = (_possible(n, value) for n in (own, *(_numbers(c, grid, keys) for c in columns)))
    each += [_possible(_several(n, grid.lines(its), grid.lots(its)), value) for n, its in shown.others.items()]
    first = _first(own.value, each)
    if s.kind == "bins":
        first.sort()  # a gap in them is easier to read than bins out of order
    nests = [panel.groups.get(at[-1], at[-1]) for at in rows] if panel.groups and keys else None
    out: dict[str, Any] = {
        "value": value,
        "whole": value == "count" or (value == "sum" and grid.whole),
        "alternatives": [
            {
                **_row(k, rows[k], parts(rows[k]), own, each),
                **({"group": plain(nests[k])} if nests is not None else {}),
                **({"few": True} if behind is not None and behind.few[k] else {}),
            }
            for k in first
        ],
        "more": len(rows) - len(first),
        "groups": [],
        "by_zone": shown.about.by_zone(panel, keys, rows),
        "clock": shown.about.clocks(keys, rows),
        "one": not keys and len(rows) == 1,
        "counted": value == "count" or behind is not None,
    }
    if nests is not None:
        out["groups"] = _groups(panel, {at: parts(at) for at in rows}, nests, grid, shown, behind)
    out["biggest"] = {n.name: big for n in each if (big := _biggest_of(out["groups"], out["alternatives"], n.name))}
    return out


def ranges_of(shown: Shown, column: Column) -> pl.DataFrame:
    """The panel's key columns, then low and high: the range of the column's change in every row, also those that `made`
    leaves to `more`. Empty ones where it has none."""
    frames = shown.tables
    values = [c for c in frames[0].frame.columns if c not in shown.keys and frames[0].frame[c].dtype.is_numeric()]
    s = shown.panel.summary
    grid = _Grid(shown.keys, shown.value(values), s)
    for t in frames:
        grid.add(t)
    rows = grid.sorted()
    found = _numbers(column, grid, shown.keys)
    ends = {name: end for name, end in (("low", found.low), ("high", found.high)) if end is not None}
    schema = {k: t for k, t in frames[0].frame.schema.items() if k in shown.keys}
    keys = pl.DataFrame(rows, schema=schema, orient="row") if shown.keys else pl.DataFrame({"row": range(len(rows))})
    return keys.with_columns(
        (pl.Series(ends[name]) if name in ends else pl.Series([None] * len(rows), dtype=pl.Float64))
        .fill_nan(None)
        .alias(name)
        for name in ("low", "high")
    )


def _biggest_of(nests: Sequence[dict], rows: Sequence[dict], column: str) -> dict | None:
    """The biggest change of a column among the rows as JSON has them: a clear one before any other, and of a nest and its
    only alternative the nest."""
    best = None
    for row, nest in [*((row, True) for row in nests), *((row, False) for row in rows)]:
        c = row["changes"].get(column)
        change = _reach(c) if c else 0.0
        if change and (best is None or (c["clear"], abs(change)) > (best["clear"], abs(best["change"]) * (1 + SAME))):
            best = {"key": row["key"], "label": row["label"], "change": change, "clear": c["clear"], "nest": nest}
    return best


def _reach(c: Mapping) -> float:
    """A change; where it is 0, the end of its range that is farther from zero: a study's project as it is does not change,
    and its draws do. 0 where there is none to speak of, as from or to a share of nobody."""
    return 0.0 if c["change"] is None else c["change"] or max(c["low"] or 0.0, c["high"] or 0.0, key=abs)


# --------------------------------------------------------------------------- the numbers
class _Grid:
    """Every row that any of the tables has, and each table as one line of numbers over those rows."""

    def __init__(self, keys: list[str], value: str, summary: Summary) -> None:
        self.keys, self.value = keys, value
        self.zero = summary.kind != "python" and value in ZERO_WHEN_MISSING
        self.within = len(within(summary))  # the first of the keys, which name what a share is of
        self._read: dict[int, tuple[list[tuple], np.ndarray]] = {}
        self._at: dict[tuple, int] = {}
        self._several = False  # rows that nothing names, matched by their order
        self.whole = True  # whether every number is a whole one

    def add(self, table: Table) -> None:
        frame = table.frame
        self._several = self._several or (not self.keys and frame.height > 1)
        rows = frame.select(self.keys).rows() if self.keys else [(k,) for k in range(frame.height)]
        numbers = frame[self.value].cast(pl.Float64).fill_null(math.nan).to_numpy()
        numbers = np.where(np.isfinite(numbers), numbers, math.nan)
        self.whole = self.whole and bool((numbers[~np.isnan(numbers)] % 1 == 0).all())
        self._read[id(table)] = rows, numbers
        self._at.update(dict.fromkeys(rows, 0))

    def sorted(self) -> list[tuple]:
        """The rows in order: numbers by size, text by the alphabet, a missing value last."""
        rows = sorted(self._at, key=lambda at: [(v is None, isinstance(v, str), v if v is not None else 0) for v in at])
        self._at = {at: k for k, at in enumerate(rows)}
        return rows if self.keys or self._several else [()] * len(rows)

    def lines(self, tables: Sequence[Table | None]) -> np.ndarray:
        """A line for each table."""
        out = np.full((len(tables), len(self._at)), math.nan)
        lacks = np.zeros(out.shape, bool)
        for line, lacked, table in zip(out, lacks, tables, strict=True):
            if table is not None:
                rows, numbers = self._read[id(table)]
                at, lacked[:] = [self._at[row] for row in rows], True
                line[at], lacked[at] = numbers, False
        if self.zero:
            whole = groups_of(at[: self.within] for at in self._at)
            out = zero_where_missing(out.T, np.full(len(whole), self.value == "share"), whole, lacks.T).T
        return out

    def lots(self, tables: Sequence[Table | None], counts: bool = False) -> list[np.ndarray | None]:
        """What each lot of households adds to each row of each table (core.result_tables.chance_margin), None where a table does not say.
        counts: of a share, what it adds to the count behind it."""
        out: list[np.ndarray | None] = []
        for table in tables:
            own = (
                None
                if table is None
                else table.lots
                if table.count_lots is None or not (counts or self.value == "count")
                else table.count_lots
            )
            if own is None:
                out.append(None)
                continue
            its = np.zeros((len(own), len(self._at)))
            its[:, [self._at[row] for row in self._read[id(table)][0]]] = own
            out.append(its)
        return out

    def unmoved(
        self, pairs: Sequence[tuple[Table | None, Table | None]], inside: np.ndarray | None = None
    ) -> np.ndarray:
        """The rows that no lot of households changed in any of the pairs: a share also moves when the others in its whole do,
        so of a share it is the count behind it. inside: which rows are added up to one."""
        before, after = (self.lots(side, counts=True) for side in zip(*pairs, strict=True))
        out = np.ones(len(self._at) if inside is None else inside.shape[1], bool)
        for a, b in zip(before, after, strict=True):
            if a is None or b is None:
                return np.zeros(len(out), bool)
            still = ~(a != b).any(axis=0)
            out &= still if inside is None else ~((~still) @ inside > 0)
        return out

    def at(self, key: tuple) -> int | None:
        return self._at.get(key)


def _numbers(c: Column, grid: _Grid, keys: list[str]) -> _Numbers:
    """A column's numbers from its tables, and from a study's ranges."""
    was, now = grid.lines([a for a, _ in c.pairs]), grid.lines([b for _, b in c.pairs])
    before, after = grid.lots([a for a, _ in c.pairs]), grid.lots([b for _, b in c.pairs])

    def placed(ranges: pl.DataFrame | None) -> dict[int | None, Range]:
        return {grid.at(at): r for at, r in _ranges(ranges, keys).items()} if ranges is not None else {}

    of_value = placed(c.of_value if c.of_change else c.ranges)
    if all(a is None for a, _ in c.pairs):
        return _spanned(_several(c.name, now, after), of_value)
    found = _beside(c.name, was, now, before, after, c.weights)
    if c.ranges is None:
        return _without_width(found, grid, c)
    return _spanned(_within(found, _mean(was), placed(c.ranges), c.of_change), of_value)


Lots = Sequence["np.ndarray | None"]  # of each table, what each lot of households adds to each row; None: it can't tell


def _several(name: str, lines: np.ndarray, lots: Lots = ()) -> _Numbers:
    """The mean of a run's seeds, and its range."""
    return _Numbers(name, _mean(lines), span=_range(lines, lots))


def _range(lines: np.ndarray, lots: Lots) -> tuple[np.ndarray, np.ndarray] | None:
    """The range of the mean of the lines (a line for each seed): from how the seeds differ or, of fewer than seeds.FEWEST,
    from how the lots of households do. None where neither can tell."""
    if len(lines) >= seeds.FEWEST:
        return seeds.spread(lines)
    there = [a for a in lots if a is not None]
    if not there or len(there) < len(lines):
        return None
    return seeds.from_lots(_mean(lines), np.mean(there, axis=0))


def _without_width(found: _Numbers, grid: _Grid, c: Column, inside: np.ndarray | None = None) -> _Numbers:
    """The numbers with the rows told whose range has no width as no household changed what they count."""
    if found.low is None or found.high is None or c.study:
        return found
    most = NO_WIDTH if grid.value == "share" else 0.0
    narrow = (np.abs(found.low) <= most) & (np.abs(found.high) <= most)
    return replace(found, nobody=narrow & grid.unmoved(c.pairs, inside))


def _possible(found: _Numbers, value: str) -> _Numbers:
    """The numbers with the ranges of their values cut at what a count or a share can be."""
    if found.span is None or value not in ("count", "share"):
        return found
    low, high = (np.clip(end, 0.0, 1.0 if value == "share" else None) for end in found.span)
    return replace(found, span=(low, high))


def _spanned(found: _Numbers, ranges: Mapping[int | None, Range]) -> _Numbers:
    """The numbers of a study with these ranges of its values: a row -> its range."""
    if not ranges:
        return found
    low, high = (np.full(len(found.value), math.nan) for _ in range(2))
    for k, (a, b, _) in ranges.items():
        if k is not None:
            low[k], high[k] = a, b
    return replace(found, span=(low, high))


Pair = tuple[Number, Number]  # in what a change is from, and in the run itself
Range = tuple[float, float, str | None]  # low, high, and the input that moves it most


def _ranges(frame: pl.DataFrame, keys: list[str]) -> dict[tuple, Range]:
    """row -> the range that a study's draws give it."""
    rows = frame.select(keys).rows() if keys else [(k,) for k in range(frame.height)]
    if "moved_by" not in frame.columns:
        frame = frame.with_columns(moved_by=pl.lit(None, pl.String))
    found = zip(*(frame[x].to_list() for x in ("low", "high", "moved_by")), strict=True)
    return {at: r for at, r in zip(rows, found, strict=True) if r[0] is not None and r[1] is not None}


def _within(found: _Numbers, was: np.ndarray, ranges: Mapping[int | None, Range], of_change: bool) -> _Numbers:
    """The numbers with a study's ranges, by the place of the row. was: what the change is from."""
    low, high = (np.full(len(found.value), math.nan) for _ in range(2))
    moved: list[str | None] = [None] * len(found.value)
    for k, (a, b, by) in ranges.items():
        if k is not None:
            low[k], high[k], moved[k] = a, b, by
    if not of_change:  # of the value: the base has one value, so the change moves as far as the value does
        low, high = low - was, high - was
    return _Numbers(found.name, found.value, found.change, low, high, moved)


def _beside(
    name: str,
    was: np.ndarray,
    now: np.ndarray,
    before: Lots = (),
    after: Lots = (),
    weights: Sequence[float] | None = None,
) -> _Numbers:
    """The mean of the pairs' values and changes, and the range of the change. before, after: the lots of either side. weights: as
    a Column has them; the value is then what the base would have with that change alone."""
    change = now - was
    change[np.abs(change) <= SAME * np.maximum(np.abs(now), np.abs(was))] = 0.0
    changed = [None if a is None or b is None else b - a for a, b in zip(before, after, strict=True)]
    if weights is not None:
        return _added(name, _mean(was), change, changed, np.asarray(weights))
    low, high = _range(change, changed) or (None, None)
    return _Numbers(name, _mean(now), _mean(change), low, high, span=_range(now, after))


def _added(name: str, was: np.ndarray, change: np.ndarray, changed: Lots, weights: np.ndarray) -> _Numbers:
    """The pairs' changes, each times its number, added up."""
    whole = weights @ change
    whole[np.abs(whole) <= SAME * np.maximum(np.abs(was), np.abs(change).max(axis=0))] = 0.0
    lots = [w * a for w, a in zip(weights, changed, strict=True) if a is not None]
    low, high = seeds.from_lots(whole, np.sum(lots, axis=0)) if len(lots) == len(weights) else (None, None)
    return _Numbers(name, was + whole, whole, low, high)


def one_row(
    own: Sequence[Number],
    each: Mapping[str, Sequence[Pair]],
    lots: Mapping[str, Sequence[tuple[np.ndarray, np.ndarray]]],
    weights: Mapping[str, Sequence[float] | None] | None = None,
    others: Mapping[str, Sequence[Number]] | None = None,
) -> dict:
    """One number of a run, such as how many rows are kept, as {values, changes} of a panel's row are. own: in each of the
    base's runs; each: column -> in the base's run and its own, pair by pair, `lots` the same of each lot of households, and
    `weights` as a Column has them; others: as Shown has them, in each of their runs."""

    def line(numbers: Sequence[Number]) -> np.ndarray:
        return np.array([[math.nan if n is None else n] for n in numbers], dtype=float)

    columns = []
    for name, p in each.items():
        before, after = ([side[:, None] for side in sides] for sides in zip(*lots[name], strict=True))
        found = _beside(
            name, line([a for a, _ in p]), line([b for _, b in p]), before, after, (weights or {}).get(name)
        )
        if found.low is not None and found.high is not None:
            found = replace(found, nobody=(found.low == 0) & (found.high == 0))
        columns.append(found)
    columns += [_Numbers(name, _mean(line(numbers))) for name, numbers in (others or {}).items()]
    row = _row(0, (), [], _Numbers(BASE_SIDE, _mean(line(own))), columns)
    return {"values": row["values"], "changes": row["changes"]}


# --------------------------------------------------------------------------- one row in every run
def each_table(shown: Shown, key: Sequence[object], nest: bool) -> tuple[list[Number], dict[str, list[Pair]]]:
    """The value of the row of this key, as JSON has it, in each of the base's tables, and for each column in both of every
    pair. nest: the row is one of `groups`."""
    values = [c for c in shown.tables[0].frame.columns if c not in shown.keys]
    values = [c for c in values if shown.tables[0].frame[c].dtype.is_numeric()]
    if not values:
        raise SpecError(f"{shown.panel.name} has no number to show")
    s = shown.panel.summary
    grid = _Grid(shown.keys, shown.value(values), s)
    for t in shown.tables:
        grid.add(t)
    of = shown.panel.groups if nest else {}
    at = [k for k, row in enumerate(grid.sorted()) if [*map(plain, row[:-1]), *_last(row, of)] == list(key)]
    if not at:
        raise SpecError(f"{shown.panel.name} has no row {json.dumps(list(key))}")

    def of_each(tables: Sequence[Table | None]) -> list[Number]:
        return [_number(x) for x in grid.lines(tables)[:, at].sum(axis=1)] if tables else []

    pairs = {c.name: list(zip(*(of_each(side) for side in zip(*c.pairs)), strict=True)) for c in shown.columns}
    return of_each(shown.base), pairs


@dataclass(frozen=True)
class Measured:
    """One number of a run beside the base's, which may be several rows of a panel added up."""

    base: float
    value: float
    base_lots: np.ndarray | None = (
        None  # what each lot of households adds to either (core.result_tables.chance_margin); None: it can't tell
    )
    value_lots: np.ndarray | None = None

    @property
    def change(self) -> float:
        return self.value - self.base

    @property
    def lots(self) -> np.ndarray | None:
        """What each lot changed."""
        return None if self.base_lots is None or self.value_lots is None else self.value_lots - self.base_lots

    @property
    def range(self) -> tuple[float, float] | None:
        """The range that holds the average change of many runs 95 times in 100."""
        return self.range_of(self.change, self.lots)

    @staticmethod
    def range_of(number: float, lots: np.ndarray | None) -> tuple[float, float] | None:
        """The range of any number worked out from such ones, by what each lot adds to it."""
        if lots is None or not math.isfinite(number):
            return None
        low, high = seeds.from_lots(np.array([number]), lots[:, None])
        return float(low[0]), float(high[0])


def measured(
    was: Table | None,
    now: Table | None,
    panel: Panel,
    keys: Sequence[Sequence[object]] = ((),),
    value: str | None = None,
) -> Measured:
    """Rows of a panel added up, in the base's table and in a run's. keys: of the rows, as JSON has them; those that neither
    table has are an error, and one that a single table lacks counts 0. value: count or share, of a panel that has both; None:
    the value that the panel shows."""
    there = [t for t in (was, now) if t is not None and t.frame.width]
    if len(there) < 2:
        why = next((t.why for t in (was, now) if t is not None and t.why), "one of the runs has no such table")
        raise SpecError(f"{panel.name}: {why}")
    named = keys_for(panel, there)
    values = [c for c in there[0].frame.columns if c not in named and there[0].frame[c].dtype.is_numeric()]
    if not values:
        raise SpecError(f"{panel.name} has no number to show")
    shown = value_shown(values, panel.summary.stat)
    if (value := value or shown) not in values:
        raise SpecError(f"{panel.name} has no {value}: it has {', '.join(values)}")
    found: list[tuple[float, np.ndarray | None]] = []
    asked, seen = [list(k) for k in keys], set[int]()
    for t in there:
        rows = [[plain(x) for x in row] for row in t.frame.select(named).rows()] if named else [[]] * t.frame.height
        at = [i for i, row in enumerate(rows) if row in asked]
        seen |= {asked.index(rows[i]) for i in at}
        numbers = t.frame[value].cast(pl.Float64).fill_null(math.nan).to_numpy()[at]
        lots = t.lots if value == shown else t.count_lots if value == "count" else None
        nobody = math.nan if value not in ZERO_WHEN_MISSING else 0.0
        found.append((float(numbers.sum()) if at else nobody, None if lots is None else lots[:, at].sum(axis=1)))
    if lacks := [key for i, key in enumerate(asked) if i not in seen]:
        raise SpecError(f"{panel.name} has no row {json.dumps(lacks[0])}")
    (base, before), (own, after) = found
    return Measured(base, own, before, after)


def _last(row: tuple, groups: Mapping[object, str]) -> list[object]:
    return [plain(groups.get(row[-1], row[-1]) if groups else row[-1])] if row else []


def _mean(lines: np.ndarray) -> np.ndarray:
    """The mean of each column over the lines that have it."""
    n = (~np.isnan(lines)).sum(axis=0)
    return np.where(n > 0, np.nansum(lines, axis=0) / np.maximum(n, 1), math.nan)


def _first(own: np.ndarray, each: Sequence[_Numbers]) -> list[int]:
    """The rows to give: all of them in their order, or of many the MOST that changed most in any column, those first
    and then by the base's value. The largest clear change of each column is always among them."""
    if len(own) <= MOST:
        return list(range(len(own)))
    sizes = [np.nan_to_num(np.abs(n.change)) for n in each if n.change is not None]
    size = np.max(sizes, axis=0) if sizes else np.zeros(len(own))
    order = np.lexsort((-np.nan_to_num(np.abs(own)), -size)).tolist()
    big = {k for n in each if n.change is not None and (k := _biggest(n)) is not None}
    rest = [k for k in order if k not in big][: MOST - len(big)]
    kept = big | set(rest)
    return [k for k in order if k in kept]


def _biggest(n: _Numbers) -> int | None:
    """The row whose clear change is the largest, or None when no change is clear."""
    clear = n.clear
    if n.change is None or not clear.any():
        return None
    return int(np.argmax(np.where(clear, np.nan_to_num(np.abs(n.change)), -1.0)))


def _groups(
    panel: Panel,
    parts: Mapping[tuple, list[str]],
    nests: list,
    grid: _Grid,
    shown: Shown,
    behind: _Behind | None = None,
) -> list[dict]:
    """A row for each nest: the shares of its alternatives added up in every run, and those put beside each other as any
    row is. An alternative in no nest is a group of its own. parts: of the panel's rows; nests: the nest of each."""
    rows = list(parts)
    order = {nest: k for k, nest in enumerate(dict.fromkeys(panel.groups.values()))}
    groups = list(dict.fromkeys((*at[:-1], nest) for at, nest in zip(rows, nests, strict=True)))
    groups.sort(key=lambda g: order.get(g[-1], len(order)))
    place = {g: k for k, g in enumerate(groups)}
    inside = np.zeros((len(rows), len(groups)))
    for k, (at, nest) in enumerate(zip(rows, nests, strict=True)):
        inside[k, place[(*at[:-1], nest)]] = 1.0
    alone = {at: said for at, said in parts.items() if at[-1] not in panel.groups}

    def added(tables: Sequence[Table | None]) -> np.ndarray:
        return grid.lines(tables) @ inside

    def lots(tables: Sequence[Table | None]) -> Lots:
        return [None if a is None else a @ inside for a in grid.lots(tables)]

    base = shown.base
    own = _several(BASE_SIDE, added(base), lots(base)) if base else _Numbers(BASE_SIDE, np.full(len(groups), math.nan))
    each = []
    for c in shown.columns:
        was, now = [a for a, _ in c.pairs], [b for _, b in c.pairs]
        found = _beside(c.name, added(was), added(now), lots(was), lots(now), c.weights)

        def placed(ranges: pl.DataFrame | None, nests: pl.DataFrame | None) -> dict[int | None, Range]:
            """The ranges of the alternatives in no nest and of the nests, by the place of the group."""
            its = {at: r for at, r in _ranges(ranges, grid.keys).items() if at in alone} if ranges is not None else {}
            its |= _ranges(nests, ["group"]) if nests is not None else {}
            return {place.get(g): r for g, r in its.items()}

        if all(a is None for a in was):
            found = _Numbers(c.name, found.value, span=found.span)
        elif c.ranges is not None:
            found = _within(found, _mean(added(was)), placed(c.ranges, c.nests), c.of_change)
        else:
            found = _without_width(found, grid, c, inside)
        of_nests = placed(c.of_value if c.of_change else c.ranges, c.nests_of_value if c.of_change else c.nests)
        each.append(_spanned(found, of_nests))
    each += [_several(name, added(its), lots(its)) for name, its in shown.others.items()]
    own, *each = (_possible(n, grid.value) for n in (own, *each))
    few = np.zeros(len(groups), dtype=bool) if behind is None else behind.of_groups(inside)
    return [
        {**_row(k, g, alone.get(g) or [_text(x) for x in g], own, each), **({"few": True} if few[k] else {})}
        for k, g in enumerate(groups)
    ]


# --------------------------------------------------------------------------- a row as JSON
def _row(k: int, key: tuple, parts: list[str], own: _Numbers, each: Sequence[_Numbers]) -> dict:
    values = {n.name: _number(n.value[k]) for n in (own, *each)}
    ends = {n.name: [_number(end[k]) for end in n.span] for n in (own, *each) if n.span is not None}
    spans = {name: span for name, span in ends.items() if None not in span}
    changes = {}
    for n in each:
        if n.change is None:
            continue
        low, high = (None if x is None else _number(x[k]) for x in (n.low, n.high))
        changes[n.name] = {
            "change": _number(n.change[k]),
            "low": low,
            "high": high,
            "clear": bool(n.clear[k]),
            "moved_by": None if n.moved_by is None else n.moved_by[k],
        }
        if n.nobody is not None and n.nobody[k]:
            changes[n.name]["nobody"] = True
    said = {"parts": parts, "label": ", ".join(parts)}
    return {"key": [plain(v) for v in key], **said, "values": values, "spans": spans, "changes": changes}


def _names(about: About, panel: Panel, keys: list[str]) -> dict[str, Mapping]:
    """key column -> what its codes mean, as entities.yaml says; of a zone, what a row without one lacks."""
    s, decl, out = panel.summary, about.decl, dict[str, Mapping]()
    for key in keys:
        place = about.place(s.table, key)
        if key == s.share_of and panel.text:
            out[key] = panel.text
        elif place is not None:
            out[key] = dict.fromkeys((None, NO_ZONE), f"no {place}" if place else _text(None))
        elif s.table is not None and (found := decl.resolve_path(s.table, key)) is not None:
            hops, name = found
            declared = decl.entities[hops[-1].target if hops else s.table].attrs.get(name)
            out[key] = {} if declared is None else {code: str(says) for code, says in declared.codes.items() if says}
    return out


def _parts(named: Mapping[str, Mapping], keys: list[str], bins: bool, at: tuple) -> list[str]:
    """What a row is called: what each of its columns says of it, such as its alternative, or from where to where a bin goes."""
    if len(at) != len(keys):  # a row that nothing names
        return [f"row {at[0] + 1}"] if at else []
    said = [named.get(k, {}).get(v) or _text(v) for k, v in zip(keys, at, strict=True)]
    if bins and keys[-2:] == ["lo", "hi"]:
        said[-2:] = [_between(*at[-2:])]
    return said


def _between(lo: float | None, hi: float | None) -> str:
    """2 to 5; 50 and more."""
    first, last = (None if x is None or not math.isfinite(x) else _text(x) for x in (lo, hi))
    if first is None:
        return "none" if last is None else f"up to {last}"
    return f"{first} and more" if last is None else f"{first} to {last}"


def _text(value: object) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return key_text(value)


def _number(x: float) -> float | None:
    """A number JSON has, or None."""
    return float(x) if math.isfinite(x) else None


def plain(x: object) -> object:
    """A key as a value JSON has: no NaN or infinity."""
    if isinstance(x, float) and not math.isfinite(x):
        return None if math.isnan(x) else "inf" if x > 0 else "-inf"
    return x
