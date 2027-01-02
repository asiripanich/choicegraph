"""A run's columns as numbers, which filters and panels read instead of the tables.

    trips.trip_mode    number    values               trips.destination    number    values    destination.county
    WALK               2         1  DRIVE             114                  1         1  114    1  North
    DRIVE              1         2  WALK              7                    2         2  7      2  South
    WALK               2                              114                  1

A column with few different values takes a byte or two for each row. A filter on it is worked out once for each value and then
looked up for each row, so another income in `income < 50000` costs next to nothing. What a formula or a link makes of such
a column has the same numbers and other values: a county of the destination is no new array.

`Columns.of` makes a column out of what the run's tables hold (core.result_tables.run_columns) the first time it is asked for, and
keeps it beside the arrays of the panels (core.result_tables.index_files). It gives what the project gives a step (Project._following), and
leaves to the project what counts or adds up rows of other tables.
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..._closest_name import near
from ...compact_columns import WEIGHT, stacked, widen_series, without_int128
from ...data import Skims
from ...errors import DataError, SpecError
from ..packages.declarations import Declarations, LinkDecl
from ..settings.segments import end_of
from ..tables import table_formulas as cexpr
from .counting import BLOCK, in_blocks, taken
from .run_columns import Source, rows_of

if TYPE_CHECKING:
    from .index_files import Arrays

MOST = 1 << 16  # a column with more different values than this holds the value of each row itself


@dataclass(frozen=True)
class Column:
    """A column of a table. The arrays go by their names."""

    array: str  # the number of each row's value, from 1; without `values`, the value itself
    values: pl.Series | None = None  # the values, as a step is given them; one may be there twice, or in no row
    empty: str | None = None  # of a column that holds its values: which rows are empty, where some are
    wide: bool = False  # the array holds in 4 bytes each what are numbers of 8


class Columns:
    """The columns of a run, made when they are asked for."""

    def __init__(self, decl: Declarations, source: Source, arrays: Arrays, skims: Skims | None) -> None:
        self._decl, self.source, self._arrays, self._skims = decl, source, arrays, skims
        self._known: dict[tuple[str, str], Column | None] = {}
        self._rows: dict[tuple[str, str], np.ndarray] = {}  # (table, link) -> the row that each row's link leads to
        self._heights: dict[str, int] = {}
        self._read: set[tuple[str, str]] = set()  # the columns taken from the run's tables as they are

    def height(self, table: str) -> int:
        if table not in self._heights:
            self._heights[table] = self.source.height(table)
        return self._heights[table]

    def of(self, table: str, name: str) -> Column | None:
        """A column, or one at the end of a link path; None when the table has none of this name."""
        at = (table, name)
        if at not in self._known:
            found = self._arrays.column(table, name)
            if found is None and (found := self._make(table, name)) is not None:
                self._arrays.keep(table, name, found)
            self._known[at] = found
        return self._known[at]

    def has(self, table: str, name: str) -> bool:
        """Whether the column was worked out already."""
        return self._known.get((table, name)) is not None or self._arrays.column(table, name) is not None

    def named(self, table: str, names: Collection[str], where: str) -> dict[str, Column]:
        """These columns, in the order of their names; an error that starts with `where` when one is not there."""
        found = {name: self.of(table, name) for name in sorted(names)}
        if missing := [name for name, column in found.items() if column is None]:
            raise DataError(f"{where}: {self.none(table, *missing)}")
        return {name: column for name, column in found.items() if column is not None}

    def none(self, table: str, name: str, *more: str) -> str:
        """That the table has no such column, and what may have been meant."""
        if more:
            return f"{table} has no column {', '.join(map(repr, (name, *more)))}"
        e, links = self._decl.entities[table], self._decl.one_links(table)
        have = {e.key, *e.attrs, *e.derived, *(link.name for link in links), *self.source.made(table)} - {name}
        return f"{table} has no column {name!r}{end_of(self._decl, table, name) if '.' in name else near(name, have)}"

    def rows(self, table: str, link: LinkDecl) -> np.ndarray:
        """The row of the link's table that each row leads to; -1 for none."""
        found = self._rows.get((table, link.name))
        if found is None:
            keys = self.source.stored(table, link.name)
            ids = self.source.stored(link.target, self._decl.entities[link.target].key)
            none = keys is None or ids is None or not len(ids)
            found = np.full(self.height(table), -1, np.int32) if none else rows_of(keys, ids)  # type: ignore[arg-type]
            self._rows[table, link.name] = found
        return found

    def rest(self) -> None:
        """Let go of what is only of use while several columns are made."""
        self._rows.clear()

    def loose(self) -> set[tuple[str, str]]:
        """The columns that take no longer to read from the run's tables again than half a second for twenty million rows: they
        are not worth their place on disk until a filter names them."""
        return set(self._read)

    def forget(self, columns: Collection[tuple[str, str]]) -> None:
        """Make these again when they are next asked for."""
        for at in columns:
            self._known.pop(at, None)
            self._read.discard(at)

    # ---------------------------------------------------------------- reading them
    def some(self, column: Column, first: int, last: int) -> pl.Series:
        """What the rows from first to last hold."""
        array = self._arrays.get(column.array)[first:last]
        if column.values is not None:
            return column.values.gather(np.subtract(array, 1, dtype=np.uint32))
        out = pl.Series(array.astype(np.float64) if column.wide else array)
        if column.empty is not None:
            out = out.set(pl.Series(self._arrays.get(column.empty)[first:last]), None)
        return out

    def frame(self, table: str, columns: dict[str, Column], first: int, last: int) -> pl.DataFrame:
        """The rows from first to last, with their places in `__row`."""
        held = {name: self.some(c, first, last) for name, c in columns.items()}
        return pl.DataFrame({"__row": pl.int_range(first, last, dtype=pl.UInt32, eager=True), **held})

    def kept(self, table: str, tree: ast.AST, where: str) -> np.ndarray:
        """The rows for which the expression is true. An error starts with `where`."""
        if isinstance(tree, ast.BoolOp):  # true for `a and b` is true for a and true for b, whatever is empty
            join = np.logical_and if isinstance(tree.op, ast.And) else np.logical_or
            out = self.kept(table, tree.values[0], where)
            for other in tree.values[1:]:
                join(out, self.kept(table, other, where), out=out)
            return out
        columns = self.named(table, cexpr.names(tree) | cexpr.paths(tree), where)
        array = _one_array(columns)
        if array is not None:
            flags = self._flags(pl.DataFrame({name: c.values for name, c in columns.items()}), tree, where)
            return taken(self._arrays.get(array), np.append(False, flags))
        out = np.empty(self.height(table), bool)

        def block(first: int, last: int) -> None:
            out[first:last] = self._flags(self.frame(table, columns, first, last), tree, where)

        in_blocks(block, len(out))
        return out

    def _flags(self, df: pl.DataFrame, tree: ast.AST, where: str) -> np.ndarray:
        try:
            flags = self._worked_out(df, tree)
        except pl.exceptions.PolarsError as exc:
            raise SpecError(f"{where}: {(str(exc).strip() or type(exc).__name__).splitlines()[0]}") from None
        if flags.dtype not in (pl.Boolean, pl.Null):
            raise SpecError(f"{where}: a filter is true or false for each row, such as income < 50000")
        return flags.cast(pl.Boolean).fill_null(False).to_numpy()

    def _worked_out(self, df: pl.DataFrame, tree: ast.AST) -> pl.Series:
        value = cexpr.to_polars(tree, self._skims, df.schema, self._decl.constants)
        # not select: a formula of no column has df's height
        return without_int128(df.with_columns(value.alias("__value")))["__value"]

    # ---------------------------------------------------------------- making them
    def _make(self, table: str, name: str) -> Column | None:
        if "." in name:
            first, _, rest = name.partition(".")
            link = self._decl.link(table, first)
            return None if link is None or link.many else self._led(table, link, rest)
        formula = self._decl.entities[table].derived.get(name)
        column = self.source.stored(table, name)
        if column is None and formula is not None:
            made = self._derived(table, cexpr.parse(formula, f"{table}.{name}"))
            if made is not None:
                return made
            column = self.source.worked_out(table, name)
        elif column is not None:
            self._read.add((table, name))
        if column is None:
            return None if name != WEIGHT else self._put([pl.Series([1.0]).new_from_index(0, self.height(table))])
        return self._put([column.slice(first, BLOCK) for first in range(0, max(len(column), 1), BLOCK)])

    def _led(self, table: str, link: LinkDecl, rest: str) -> Column | None:
        """A column of the rows that a link leads to."""
        end = self.of(link.target, rest)
        if end is None:
            return None
        by = self.of(table, link.name) if self.height(link.target) <= MOST else None
        if by is not None and by.values is not None:  # few places to lead to: a value for each
            ids = self.source.stored(link.target, self._decl.entities[link.target].key)
            if ids is None or by.values.dtype == pl.Null:
                rows = np.full(len(by.values), -1, np.int32)
            else:
                rows = rows_of(by.values, ids)
            return Column(by.array, self.at(end, rows))
        rows = self.rows(table, link)
        blocks = in_blocks(lambda first, last: self._numbers_at(end, rows[first:last]), len(rows))
        if end.values is None:
            return self._put([b for b in blocks if isinstance(b, pl.Series)])
        values = pl.concat([end.values, end.values.clear(1)])  # the last one for a row that the link leads nowhere from
        codes = np.concatenate([b for b in blocks if isinstance(b, np.ndarray)])
        return Column(self._arrays.put(codes.astype(smallest(len(values)), copy=False)), values)

    def _numbers_at(self, column: Column, rows: np.ndarray) -> np.ndarray | pl.Series:
        """What some rows hold: the numbers of their values, or the values of a column that holds them; the number after the
        last for a row that is not there (-1)."""
        if column.values is None:
            return self.at(column, rows)
        codes, last = self._arrays.get(column.array), len(column.values) + 1
        if not len(codes):
            return np.full(len(rows), last, np.uint32)
        found = codes[np.maximum(rows, 0)]
        if (gone := rows < 0).any():
            found = np.where(gone, np.uint32(last), found)
        return found

    def at(self, column: Column, rows: np.ndarray) -> pl.Series:
        """What some rows hold; nothing for a row that is not there (-1)."""
        array = self._arrays.get(column.array)
        there = np.flatnonzero(rows >= 0)
        if column.values is not None:
            places = np.zeros(len(rows), np.uint32)
            places[there] = array[rows[there]]
            return pl.concat([column.values.clear(1), column.values]).gather(places)
        gone = rows < 0
        found = np.zeros(len(rows), array.dtype)
        found[there] = array[rows[there]]
        if column.empty is not None:
            gone[there] = self._arrays.get(column.empty)[rows[there]]
        out = pl.Series(found.astype(np.float64) if column.wide else found)
        return out.set(pl.Series(gone), None) if gone.any() else out

    def _derived(self, table: str, tree: ast.AST) -> Column | None:
        """A column that a formula makes of its own row, and of those that links lead to; None for the project to work out."""
        names = cexpr.names(tree) | cexpr.paths(tree)
        if cexpr.aggregates(tree) or any(self._made_by_a_step(table, name) for name in names):
            return None
        columns = {name: self.of(table, name) for name in sorted(names)}
        there = {name: c for name, c in columns.items() if c is not None}
        if len(there) < len(columns):
            return None
        if isinstance(tree, ast.Name | ast.Attribute):
            return next(iter(there.values()))
        array = _one_array(there)
        if array is not None:
            df = pl.DataFrame({name: c.values for name, c in there.items()})
            return Column(array, widen_series(self._worked_out(df, tree)))
        return self._put(
            in_blocks(lambda a, b: self._worked_out(self.frame(table, there, a, b), tree), self.height(table))
        )

    def _made_by_a_step(self, table: str, path: str) -> bool:
        """Whether the path ends at a column that a step put beside those of entities.yaml: a formula does not see it."""
        *links, last = path.split(".")
        for name in links:
            link = self._decl.link(table, name)
            if link is None:
                return True
            table = link.target
        return last in self.source.made(table)

    def _put(self, blocks: list[pl.Series]) -> Column:
        """Keep a column, given as the values of its rows, block after block."""
        parts = in_blocks(lambda k, _: _few(blocks[k]), len(blocks), 1)
        few = [p for p in parts if p is not None]
        if len(few) == len(parts):
            values = _joined([v for _, v in few]).unique().sort()
            if values.dtype == pl.Null:
                return Column(self._arrays.put(np.ones(sum(map(len, blocks)), np.uint8)), values)
            if len(values) <= MOST or not _plain(values.dtype):
                size = smallest(len(values))
                table = values.to_frame("value").with_row_index("number", 1)
                codes = [_renumbered(numbers, own.cast(values.dtype), table).astype(size) for numbers, own in few]
                return Column(self._arrays.put(np.concatenate(codes)), values)
        whole = _joined(blocks)
        empty = whole.is_null() if whole.null_count() else None
        array = (whole if empty is None else whole.fill_null(0)).to_numpy()
        small = exact(array) if array.dtype == np.float64 else array
        at = None if empty is None else self._arrays.put(empty.to_numpy())
        return Column(self._arrays.put(small), None, at, wide=small is not array)


def _one_array(columns: dict[str, Column]) -> str | None:
    """The array of numbers that all these columns share, so that a formula of them can be worked out value by value."""
    arrays = {c.array for c in columns.values()}
    return arrays.pop() if len(arrays) == 1 and all(c.values is not None for c in columns.values()) else None


def _joined(parts: list[pl.Series]) -> pl.Series:
    """One after the other, in a type that holds them all."""
    return stacked([p.to_frame("value") for p in parts])["value"]


def _plain(dtype: pl.DataType) -> bool:
    """Whether an array can hold the values themselves."""
    return dtype.is_numeric() and not dtype.is_decimal()


def _few(some: pl.Series) -> tuple[np.ndarray, pl.Series] | None:
    """`numbered`, for a block that an array can't hold the values of or that has few; None for the others."""
    if _plain(some.dtype) and some.head(4 * MOST).n_unique() > MOST:
        return None
    numbers, values = numbered(some)
    return None if len(values) > MOST and _plain(some.dtype) else (numbers, values)


def _renumbered(numbers: np.ndarray, own: pl.Series, table: pl.DataFrame) -> np.ndarray:
    """A block's numbers of its own values, as those of the values of all blocks (`table`)."""
    joined = own.to_frame("value").join(table, on="value", how="left", nulls_equal=True, maintain_order="left")
    return joined["number"].to_numpy()[numbers]


def numbered(column: pl.Series) -> tuple[np.ndarray, pl.Series]:
    """(the number of each row's value from 0, the values), as a step is given them (core.steps `handed`); an empty cell is one of
    them, the first."""
    n = len(column)
    whole = column.cast(pl.UInt8) if column.dtype == pl.Boolean else column
    whole = whole.to_physical() if isinstance(column.dtype, pl.Enum) else whole
    if n and whole.dtype.is_integer() and column.null_count() < n:
        low, high = int(whole.min()), int(whole.max())  # type: ignore[arg-type]
        if high - low < max(4 * n, 1 << 16):  # each value has a place in an array; 0 is that of an empty cell
            places = (whole.cast(pl.Int64) - low + 1).fill_null(0).to_numpy()
            there = np.zeros(high - low + 2, bool)
            there[places] = True
            number = np.cumsum(there) - 1
            found = pl.Series(np.flatnonzero(there) + low - 1)
            if there[0]:
                found = found.scatter(0, None)
            if isinstance(column.dtype, pl.Enum):
                found = column.dtype.categories.gather(found)
            else:
                found = widen_series(found.cast(column.dtype))
            return number.astype(smallest(number[-1]))[places], found.alias(column.name)
    values = column.unique().sort()
    table = values.to_frame("value").with_row_index("number")
    at = column.to_frame("value").join(table, on="value", how="left", nulls_equal=True, maintain_order="left")["number"]
    return at.to_numpy().astype(smallest(max(len(values) - 1, 0))), widen_series(values).alias(column.name)


def smallest(largest: int) -> type[np.unsignedinteger]:
    """The smallest unsigned type that holds the number."""
    return next(t for t in (np.uint8, np.uint16, np.uint32) if largest <= np.iinfo(t).max)


def exact(value: np.ndarray) -> np.ndarray:
    """The values in 4 bytes each, when that holds every one of them exactly."""
    with np.errstate(over="ignore"):
        small = value.astype(np.float32)
    return small if np.array_equal(small, value, equal_nan=True) else value
