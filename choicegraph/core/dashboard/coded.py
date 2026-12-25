"""A panel's rows as codes, which can be counted under any filter without going back to the run's tables.

    trips     trip_mode   (left out: school escorting)        codes    groups
    0         WALK                                            2        1  DRIVE
    1         DRIVE                                           1        2  WALK
    2         DRIVE       escorting                           0

`coded` goes over a table once for a panel and notes for each row the number of its group: what it is shared out by or grouped by,
with its bin for a histogram, and 0 for a row that the panel's where: or value: leaves out. Codes are in the
smallest type that holds them, so most panels take a byte a row. A value with few different numbers (the people on a trip) is part
of the group too; one with many (a distance) is an array of its own.

`share` makes of what was counted (core.dashboard.counting) the table that `core.tables.summaries.partial` makes of the rows
themselves, so that `merged` works out shares, means and histograms of both.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import polars as pl

from ...data import Skims
from ...narrow import widen_series
from ..tables.constants import Constants
from ..tables.summaries import Summary, bin_of, counted_rows, equal_bins
from .counting import Counted

ROWS = 1 << 20  # rows worked out at a time
FEW = 256  # a value with at most this many different numbers is part of the group
DIRECT = 1 << 24  # groups that could be there: up to this many are looked up by their place in an array


@dataclass(frozen=True)
class Coded:
    """The rows of a table as one panel counts them. codes and values are names of arrays (core.dashboard.arrays)."""

    groups: pl.DataFrame  # the group of code k is row k - 1: its key columns, and __bin and __max, or __v
    codes: str | None  # None: every row is in the one group
    values: str | None = None


class Rows:
    """A table of a run, read a panel at a time."""

    def __init__(
        self, read: Callable[[set[str]], pl.DataFrame], skims: Skims | None, constants: Constants | None
    ) -> None:
        """read: the table with these columns, as stored (narrow)."""
        self._read, self._skims, self._constants = read, skims, constants
        self._numbered: dict[str, tuple[np.ndarray, pl.Series]] = {}  # of the panels before, which share columns

    def of(self, s: Summary) -> pl.DataFrame:
        """The table with the columns that the summary reads."""
        return self._read(set(s.columns()))

    def numbered(self, df: pl.DataFrame, column: str) -> tuple[np.ndarray, pl.Series]:
        if column not in self._numbered:
            self._numbered[column] = numbered(df[column])
        return self._numbered[column]

    def counted(self, s: Summary, df: pl.DataFrame, where: str) -> Iterator[tuple[np.ndarray, pl.DataFrame]]:
        """The rows of df that the summary counts, some at a time: their places, and `__v`, the value of each."""
        for first in range(0, max(df.height, 1), ROWS):
            some = df.slice(first, ROWS).with_row_index("__row", first)
            rows, _ = counted_rows(s, some, self._skims, where, self._constants)
            yield rows["__row"].to_numpy(), rows


def coded(s: Summary, rows: Rows, where: str, put: Callable[[np.ndarray], str]) -> Coded:
    """The rows of `from:` as summary `s` (not a Python one) counts them. put: keeps an array and gives its name."""
    df = rows.of(s)
    n = df.height
    kept = np.zeros(n, bool)
    value = np.zeros(n) if s.kind == "stat" and s.value is not None else None
    bins = np.zeros(n, np.uint32) if s.kind == "bins" else None
    for at, some in rows.counted(s, df, where):
        kept[at] = True
        if value is not None:
            value[at] = some["__v"].to_numpy()
        if bins is not None:
            v = some["__v"].to_numpy()
            index = bin_of(s, v, where)
            # a value just above an edge (by a billionth of the width) does not call for the equal bin it is in
            bins[at] = 2 * index + (equal_bins(s, v) <= index if s.width else 0)
    keys = [*s.by, s.share_of] if s.share_of is not None else list(s.by)
    parts: list[tuple[str, np.ndarray, pl.Series]] = [(k, *rows.numbered(df, k)) for k in keys]
    if bins is not None:
        last = int(np.max(bins, initial=0))
        parts.append(("__bin", bins, pl.Series(np.arange(last + 1))))
    if value is not None and (few := _few(value, kept, DIRECT // _product(parts))) is not None:
        parts.append(("__v", *few))
        value = None
    codes, groups = _grouped(parts, kept)
    if s.kind == "bins":
        groups = _bins(s, groups)
    if value is not None:
        return Coded(groups, put(codes), put(_exact(value)))
    return Coded(groups, None if len(groups) == 1 and kept.all() else put(codes))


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


# ---------------------------------------------------------------- numbers for values
def numbered(column: pl.Series) -> tuple[np.ndarray, pl.Series]:
    """(the number of each row's value, the values), as a step is given them (core.steps `handed`); an empty cell is one of them."""
    n = len(column)
    whole = column.cast(pl.UInt8) if column.dtype == pl.Boolean else column
    whole = whole.to_physical() if isinstance(column.dtype, pl.Enum) else whole
    if n and whole.dtype.is_integer() and column.null_count() < n:
        low, high = int(whole.min()), int(whole.max())  # type: ignore[arg-type]
        if high - low < max(4 * n, 1 << 16):  # each value has a place in an array; 0 is that of an empty cell
            place = np.zeros(high - low + 2, bool)
            places = lambda a: (whole.slice(a, ROWS).cast(pl.Int64) - low + 1).fill_null(0).to_numpy()
            for first in range(0, n, ROWS):
                place[places(first)] = True
            number = np.cumsum(place) - 1
            out = np.empty(n, smallest(number[-1]))
            for first in range(0, n, ROWS):
                out[first : first + ROWS] = number[places(first)]
            found = pl.Series(np.flatnonzero(place) + low - 1)
            if place[0]:
                found = found.scatter(0, None)
            if isinstance(column.dtype, pl.Enum):
                return out, column.dtype.categories.gather(found).alias(column.name)
            return out, widen_series(found.cast(column.dtype)).alias(column.name)
    values = column.unique().sort()
    table = values.to_frame("value").with_row_index("number")
    at = column.to_frame("value").join(table, on="value", how="left", nulls_equal=True, maintain_order="left")["number"]
    return at.to_numpy().astype(smallest(max(len(values) - 1, 0))), widen_series(values).alias(column.name)


def smallest(largest: int) -> type[np.unsignedinteger]:
    """The smallest unsigned type that holds the number."""
    return next(t for t in (np.uint8, np.uint16, np.uint32) if largest <= np.iinfo(t).max)


def _product(parts: list[tuple[str, np.ndarray, pl.Series]]) -> int:
    out = 1
    for _, _, values in parts:
        out *= max(len(values), 1)
    return out


def _few(value: np.ndarray, kept: np.ndarray, room: int) -> tuple[np.ndarray, pl.Series] | None:
    """The values as `numbered` gives them, when they are few and at most `room`; None when they are many."""
    found = np.empty(0)
    for first in range(0, len(value), ROWS):
        found = np.union1d(found, value[first : first + ROWS][kept[first : first + ROWS]])
        if len(found) > min(FEW, room):
            return None
    out = np.zeros(len(value), np.uint8)
    for first in range(0, len(value) if len(found) else 0, ROWS):
        some = np.searchsorted(found, value[first : first + ROWS])
        out[first : first + ROWS] = np.where(kept[first : first + ROWS], some, 0)
    return out, pl.Series(found, dtype=pl.Float64)


def _grouped(parts: list[tuple[str, np.ndarray, pl.Series]], kept: np.ndarray) -> tuple[np.ndarray, pl.DataFrame]:
    """The code of each row, by what it holds in every part, and the groups that have rows, in the order of the parts' values."""
    n, most = len(kept), _product(parts)

    def places(first: int) -> np.ndarray:
        """The place, from 1, of some rows' groups among all that could be there; 0 for a row that is left out."""
        out = np.zeros(min(ROWS, n - first), np.int64)
        for _, numbers, values in parts:
            out *= len(values)
            out += numbers[first : first + ROWS]
        return np.where(kept[first : first + ROWS], out + 1, 0)

    if most <= DIRECT:
        there = np.zeros(most + 1, bool)
        for first in range(0, n, ROWS):
            there[places(first)] = True
        there[0] = True
        found = np.flatnonzero(there)
        number = np.cumsum(there) - 1
        find = lambda at: number[at]
    else:
        found = np.zeros(1, np.int64)
        for first in range(0, n, ROWS):
            found = np.union1d(found, places(first))
        find = lambda at: np.searchsorted(found, at)
    codes = np.empty(n, smallest(len(found) - 1))
    for first in range(0, n, ROWS):
        codes[first : first + ROWS] = find(places(first))
    at = found[1:] - 1
    columns = []
    for name, _, values in reversed(parts):
        at, one = np.divmod(at, max(len(values), 1))
        columns.append(values.gather(one).alias(name))
    return codes, pl.DataFrame(columns[::-1]) if columns else pl.DataFrame({"__one": np.zeros(len(found) - 1, bool)})


def _bins(s: Summary, groups: pl.DataFrame) -> pl.DataFrame:
    """The groups with `__bin`, and in `__max` the upper edge of the last equal bin that the rows call for, or none for bins given by
    their edges."""
    bin_, short = pl.col("__bin") // 2, pl.col("__bin") % 2
    start, width = s.bins[:2] if s.width else (0.0, 0.0)
    most = pl.lit(start) + width * (bin_ + 1 - short) if s.width else pl.lit(None, pl.Float64)
    return groups.with_columns(__max=most, __bin=bin_)


def _exact(value: np.ndarray) -> np.ndarray:
    """The values in 4 bytes each, when that holds every one of them exactly."""
    with np.errstate(over="ignore"):
        small = value.astype(np.float32)
    return small if np.array_equal(small, value) else value
