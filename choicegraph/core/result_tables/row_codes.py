"""A panel's rows as codes, which can be counted under any filter without going back to the run's tables.

    trips     trip_mode   (left out: school escorting)        codes    groups
    0         WALK                                            2        1  DRIVE
    1         DRIVE                                           1        2  WALK
    2         DRIVE       escorting                           0

`coded` goes over a table once for a panel and notes for each row the number of its group: what it is shared out by or grouped by,
with its bin for a histogram, and 0 for a row that the panel's where: or value: leaves out. Codes are in the
smallest type that holds them, so most panels take a byte a row. A value with few different numbers (the people on a trip) is part
of the group too; one with many (a distance) is an array of its own.

`share` makes of what was counted (core.result_tables.counting) the table that `core.tables.summaries.partial` makes of the rows
themselves, so that `merged` works out shares, means and histograms of both.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from ...data import Skims
from ..tables import table_formulas as cexpr
from ..tables.constants import Constants
from ..tables.summaries import Summary, bin_index, counted_rows, equal_bins
from .columns import Column, Columns, exact, numbered, smallest
from .counting import BLOCK, Counted, in_blocks
from .index_files import Arrays

FEW = 256  # a value with at most this many different numbers is part of the group
DIRECT = 1 << 24  # groups that could be there: up to this many are looked up by their place in an array


@dataclass(frozen=True)
class Coded:
    """The rows of a table as one panel counts them. codes and values are names of arrays (core.result_tables.index_files)."""

    groups: pl.DataFrame  # the group of code k is row k - 1: its key columns, and __bin and __max, or __v
    codes: str | None  # None: every row is in the one group
    values: str | None = None


@dataclass(frozen=True)
class _Part:
    """One of the things that tell the groups of a panel apart."""

    name: str
    values: pl.Series  # each once
    numbers: np.ndarray  # the number of each row's value among them, once `places` has them
    places: np.ndarray | None = None  # of a column of the run: the place in `values` of each of its own numbers

    def of(self, first: int, last: int) -> np.ndarray:
        some = self.numbers[first:last]
        return some if self.places is None else self.places[some]


def coded(
    s: Summary, columns: Columns, where: str, arrays: Arrays, skims: Skims | None, constants: Constants | None
) -> Coded:
    """The rows of `from:` as summary `s` (not a Python one) counts them. where: starts a message about it."""
    table = str(s.table)
    n = columns.height(table)
    held = columns.named(table, s.columns(), where)
    kept, value, bins = np.ones(n, bool), None, None
    if s.value is not None:
        kept[:] = False
        value = np.zeros(n) if s.kind == "stat" else None
        bins = np.zeros(n, np.uint32) if s.kind == "bins" else None
        alone = replace(s, by=(), share_of=None)
        its = {name: held[name] for name in alone.columns()}

        def block(first: int, last: int) -> None:
            some, _ = counted_rows(alone, columns.frame(table, its, first, last), skims, where, constants)
            at, v = some["__row"].to_numpy(), some["__v"].to_numpy()
            kept[at] = True
            if value is not None:
                value[at] = v
            if bins is not None:
                index = bin_index(s, v, where)
                # a value just above an edge (by a billionth of the width) does not call for the equal bin it is in
                bins[at] = 2 * index + (equal_bins(s, v) <= index if s.width else 0)

        in_blocks(block, n)
    elif s.where is not None:
        kept = columns.kept(table, cexpr.parse(s.where), where)
    keys = [*s.by, s.share_of] if s.share_of is not None else list(s.by)
    parts = [_key(k, held[k], columns, arrays, n) for k in keys]
    if bins is not None:
        last = int(np.max(bins, initial=0))
        parts.append(_Part("__bin", pl.Series(np.arange(last + 1)), bins))
    if value is not None and (few := _few(value, kept, DIRECT // _product(parts))) is not None:
        parts.append(few)
        value = None
    codes, groups = _grouped(parts, kept)
    if s.kind == "bins":
        groups = _bins(s, groups)
    if value is not None:
        return Coded(groups, arrays.put(codes), arrays.put(exact(value)))
    return Coded(groups, None if len(groups) == 1 and kept.all() else arrays.put(codes))


def share(s: Summary, groups: pl.DataFrame, found: Counted) -> pl.DataFrame:
    """The panel's sums by group, as `core.tables.summaries.partial` gives them for the rows that were counted (a group may
    have several rows, which `merged` adds up)."""
    there = found.rows > 0
    out = groups.filter(pl.Series(there)).with_columns(count=pl.Series(found.weights[there], dtype=pl.Float64))
    if s.kind == "share_of":
        return out.select(*s.by, str(s.share_of), "count")
    if s.kind == "bins":
        return out.select(*s.by, "__bin", "count", "__max")
    if s.stat in ("sum", "mean"):
        total = pl.col("__v") * pl.col("count") if found.total is None else pl.Series(found.total[there])
        return out.select(*s.by, "count", total.alias("sum"))
    if s.stat in ("min", "max"):
        end = found.low if s.stat == "min" else found.high
        most = pl.col("__v") if end is None else pl.Series(end[there])
        return out.select(*s.by, "count", pl.when(pl.col("count") > 0).then(most).alias(str(s.stat)))
    return out.select(*s.by, "count")


# ---------------------------------------------------------------- numbers for groups
def _key(name: str, column: Column, columns: Columns, arrays: Arrays, n: int) -> _Part:
    """A column that rows are grouped by."""
    if column.values is None:
        numbers, values = numbered(columns.some(column, 0, n))
        return _Part(name, values.alias(name), numbers)
    own, values = numbered(column.values)  # a formula or a link may give one value to several numbers
    return _Part(name, values.alias(name), arrays.get(column.array), np.append(0, own.astype(np.int64)))


def _product(parts: list[_Part]) -> int:
    out = 1
    for part in parts:
        out *= max(len(part.values), 1)
    return out


def _few(value: np.ndarray, kept: np.ndarray, room: int) -> _Part | None:
    """The values as a part of the group, when they are few and at most `room`; None when they are many."""
    found = np.empty(0)
    for first in range(0, len(value), BLOCK):
        found = np.union1d(found, value[first : first + BLOCK][kept[first : first + BLOCK]])
        if len(found) > min(FEW, room):
            return None
    out = np.zeros(len(value), np.uint8)
    for first in range(0, len(value) if len(found) else 0, BLOCK):
        some = np.searchsorted(found, value[first : first + BLOCK])
        out[first : first + BLOCK] = np.where(kept[first : first + BLOCK], some, 0)
    return _Part("__v", pl.Series(found, dtype=pl.Float64), out)


def _grouped(parts: list[_Part], kept: np.ndarray) -> tuple[np.ndarray, pl.DataFrame]:
    """The code of each row, by what it holds in every part, and the groups that have rows, in the order of the parts' values."""
    n, most = len(kept), _product(parts)

    def places(first: int, last: int) -> np.ndarray:
        """The place, from 1, of some rows' groups among all that could be there; 0 for a row that is left out."""
        out = np.zeros(last - first, np.int64)
        for part in parts:
            out *= len(part.values)
            out += part.of(first, last)
        out += 1
        out *= kept[first:last]
        return out

    if most <= DIRECT:
        there = np.zeros(most + 1, bool)

        def look(first: int, last: int) -> None:
            there[places(first, last)] = True

        in_blocks(look, n)
        there[0] = True
        found = np.flatnonzero(there)
        number = (np.cumsum(there) - 1).astype(smallest(len(found) - 1))
        find = lambda at: number[at]
    else:
        found = np.zeros(1, np.int64)
        for some in in_blocks(lambda first, last: np.unique(places(first, last)), n):
            found = np.union1d(found, some)
        find = lambda at: np.searchsorted(found, at)
    codes = np.empty(n, smallest(len(found) - 1))

    def write(first: int, last: int) -> None:
        codes[first:last] = find(places(first, last))

    in_blocks(write, n)
    at = found[1:] - 1
    columns = []
    for part in reversed(parts):
        at, one = np.divmod(at, max(len(part.values), 1))
        columns.append(part.values.gather(one).alias(part.name))
    return codes, pl.DataFrame(columns[::-1]) if columns else pl.DataFrame({"__one": np.zeros(len(found) - 1, bool)})


def _bins(s: Summary, groups: pl.DataFrame) -> pl.DataFrame:
    """The groups with `__bin`, and in `__max` the upper edge of the last equal bin that the rows call for, or none for bins given by
    their edges."""
    bin_, short = pl.col("__bin") // 2, pl.col("__bin") % 2
    start, width = s.bins[:2] if s.width else (0.0, 0.0)
    most = pl.lit(start) + width * (bin_ + 1 - short) if s.width else pl.lit(None, pl.Float64)
    return groups.with_columns(__max=most, __bin=bin_)
