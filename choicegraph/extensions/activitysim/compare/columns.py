"""Comparing the columns that both sides work out: an annotated column of a table, an accessibility, a kept logsum.

A derived column of choicegraph's is compared after the ActivitySim step that made its namesake, in the rows that step
wrote, and worked out from ActivitySim's tables. It is compared again after a step that wrote something it reads, as
ActivitySim keeps what it worked out and choicegraph works it out anew. One that differs is named once, and from then on
the project's models read ActivitySim's values of it (`Columns.hold`): a wrong column is a difference in that column, not
in every model after it.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.core.packages.step_dependencies import stored

from .comparison_results import ColumnFound
from .known_faults import COLUMNS, rows_of
from .set_tables import FIXED, Tables, column_of, ids_in

CLOSE = 1e-5  # ActivitySim keeps skims, and what it works out from them, in single precision


class Columns:
    """The columns compared so far, and those that differ."""

    def __init__(self, tables: Tables):
        self.tables = tables
        self.compared: set[tuple[str, str]] = set()
        self.found: list[ColumnFound] = []
        self.at_fault: set[tuple[str, str]] = set()
        self.left_out: set[tuple[str, str]] = set()  # columns that number rows in the order of their ids
        self._made: set[tuple[str, str]] = set()  # the derived columns whose namesakes ActivitySim has made

    def check_inputs(self) -> None:
        """The columns and links the project reads from its input files, before any table is set."""
        t = self.tables
        first = next((k for k in range(len(t.run.steps)) if t.theirs("persons", k) is not None), None)
        if first is None:
            return
        for name in FIXED:
            theirs, ours = t.theirs(name, first), t.project.view(name, set())
            assert theirs is not None
            here = {column: pl.col(column) for column in t.decl.entities[name].attrs if column in theirs.columns}
            for link in t.decl.one_links(name):
                if (column := column_of(link, theirs.columns)) is not None:
                    here[link.name] = ids_in(column)
            for column, values in here.items():
                if (name, column) in t.written and ours[column].null_count() == ours.height:
                    continue  # no input: a step fills it
                self._compare(t.run.steps[first], name, column, theirs.select(pl.first(), values.alias(column)), ours)

    def check(self, at: int) -> None:
        """The derived columns whose namesakes the step at this place made; the tables are set to it."""
        self.hold()
        t = self.tables
        new = {}
        for name, e in t.decl.entities.items():
            theirs = t.theirs(name, at)
            if theirs is None:
                continue
            before = t.theirs(name, at - 1)
            for column in e.derived:
                if column in theirs.columns and (name, column) not in self.at_fault:
                    rows = _made(theirs, before, column)
                    if rows.height:
                        new[name, column] = rows
                        self._made.add((name, column))
        while new:  # a column that reads one at fault is compared again, given ActivitySim's values of that one
            differ = {}
            for (name, column), rows in new.items():
                ours = t.project.world.snapshot().columns(name, {column})
                key = t.decl.entities[name].key
                both = rows.join(ours.select(key, pl.col(column).alias("_ours")), on=key, how="left")
                differ[name, column] = bool(differing(both["_ours"], both[column]).any())
            wrong = {column for column, is_so in differ.items() if is_so}
            first = {column for column in wrong if not (stored(t.decl, {column}) - {column}) & wrong}
            for name, column in sorted(new.keys() - (wrong - first)):
                ours = t.project.world.snapshot().columns(name, {column})
                self._compare(t.run.steps[at], name, column, new.pop((name, column)), ours)
            self.at_fault |= first
            self.hold()
        self._check_kept(at)

    def _check_kept(self, at: int) -> None:
        """The derived columns that the step made anew only here: ActivitySim works a column out once, so one that reads
        what the step wrote is what it was before."""
        t, step = self.tables, self.tables.run.steps[at]
        wrote, kept = set(), []
        for name in t.decl.entities:
            theirs, before = t.theirs(name, at), t.theirs(name, at - 1)
            if theirs is None or before is None or before.height != theirs.height:
                continue
            same = [c for c in theirs.columns if c in before.columns and theirs[c].equals(before[c])]
            wrote |= {(name, c) for c in theirs.columns if c not in same}
            kept += [(name, c) for c in same if (name, c) in self._made]
        for name, column in kept:
            if (name, column) in self.at_fault or not stored(t.decl, {(name, column)}) & wrote:
                continue
            theirs, ours = t.theirs(name), t.project.world.snapshot().columns(name, {column})
            assert theirs is not None
            if self._compare(step, name, column, theirs, ours):
                self.at_fault.add((name, column))
        self.hold()

    def hold(self) -> None:
        """Give the columns found at fault ActivitySim's values, where its tables have them now."""
        t = self.tables
        for name in sorted({name for name, _ in self.at_fault}):
            theirs = t.theirs(name)
            columns = [
                c for table, c in sorted(self.at_fault) if theirs is not None and table == name and c in theirs.columns
            ]
            if theirs is not None and columns:
                t.project.world._hold(name, theirs.select(t.decl.entities[name].key, *columns))

    def _compare(self, step: str, name: str, column: str, theirs: pl.DataFrame, ours: pl.DataFrame) -> bool:
        """Compare theirs (key, column) with a column of ours, and say whether it differs."""
        key = self.tables.decl.entities[name].key
        both = theirs.select(key, pl.col(column).alias("activitysim")).join(
            ours.select(key, pl.col(column).alias("choicegraph")), on=key, how="left", maintain_order="left"
        )
        return self.add(step, name, column, both)

    def add(self, step: str, name: str, column: str, both: pl.DataFrame) -> bool:
        """A column compared, from (key, activitysim, choicegraph): the rows that differ are kept, unless an earlier step
        left the same two values in the row, or ActivitySim's step now puts right what was told of its earlier one (the
        tables hold its wrong value here). Says whether any was kept."""
        if not both.height:
            return False
        self.compared.add((name, column))
        differ = both.filter(pl.Series(differing(both["choicegraph"], both["activitysim"])))
        for told in self.found:
            if (told.table, told.column) == (name, column) and differ.height:
                key, a, b = differ.columns
                for then in ((a, b), (b, a)):
                    was = _as_text(told.differ.select(key, *(pl.col(c).alias(to) for c, to in zip(then, (a, b)))))
                    again = _as_text(differ).join(was, on=[key, a, b], how="semi", nulls_equal=True)
                    differ = differ.filter(~pl.first().is_in(again[:, 0].implode()))
        if not differ.height:
            return False
        says = pl.Series("known_fault", [None] * differ.height, pl.String)
        if faults := COLUMNS.get((name, column)):
            theirs = rows_of(self.tables, name, self.tables.run.steps.index(step))
            shown = differ.join(theirs, on=differ.columns[0], how="left", maintain_order="left")
            can = {fault: rows for fault, rows in faults.items() if set(rows.meta.root_names()) <= set(shown.columns)}
            for fault, rows in reversed(can.items()):  # the first that shows
                says = shown.select(pl.when(rows).then(pl.lit(fault)).otherwise(says).alias("known_fault"))[:, 0]
        self.found.append(ColumnFound(step, name, column, both.height, differ.with_columns(says)))
        return True


def _as_text(rows: pl.DataFrame) -> pl.DataFrame:
    """(key, activitysim, choicegraph) in one type each, so that the rows of two steps can be held against each other."""
    return rows.select(pl.first(), *(_text(rows[c]).alias(c) for c in ("activitysim", "choicegraph")))


def _made(theirs: pl.DataFrame, before: pl.DataFrame | None, column: str) -> pl.DataFrame:
    """(key, column) of the rows whose value the step made. New rows alone that are all blank it added without working the
    column out: a later step does (the vehicle of at-work subtours)."""
    rows = theirs.select(theirs.columns[0], column)
    if before is None or column not in before.columns:
        return rows
    if before.height == theirs.height and before[column].equals(theirs[column]):
        return rows.clear()
    made = rows.join(before.select(before.columns[0], column), on=rows.columns, how="anti", nulls_equal=True)
    added = made.join(before, on=made.columns[0], how="anti")
    return made.clear() if added.height == made.height == made[column].null_count() else made


def differing(ours: pl.Series, theirs: pl.Series) -> np.ndarray:
    """Where two columns do not hold the same. Numbers are the same to single precision; an empty value is
    ActivitySim's -1, False or empty text."""
    if _counts(ours) and _counts(theirs):
        a, b = _numbers(ours), _numbers(theirs)
        none = [-1.0, 0.0] if pl.Boolean in (ours.dtype, theirs.dtype) else [-1.0]
        blank_a, blank_b = np.isnan(a), np.isnan(b)
        with np.errstate(invalid="ignore"):
            close = np.abs(a - b) <= CLOSE * np.maximum(1.0, np.maximum(np.abs(a), np.abs(b)))
        same = close | (a == b) | (blank_a & blank_b) | (blank_a & np.isin(b, none)) | (blank_b & np.isin(a, none))
        return ~same
    return (_text(ours) != _text(theirs)).to_numpy()


def _counts(values: pl.Series) -> bool:
    return values.dtype.is_numeric() or values.dtype in (pl.Boolean, pl.Null)


def _numbers(values: pl.Series) -> np.ndarray:
    return values.cast(pl.Float64).fill_null(np.nan).to_numpy()


def _text(values: pl.Series) -> pl.Series:
    if values.dtype.is_float():
        values = values.fill_nan(None)
        values = values.cast(pl.Int64) if (values.drop_nulls() % 1 == 0).all() else values
    text = values.cast(pl.String).fill_null("").replace(["nan", "None", "-1"], "")
    return text.str.to_lowercase() if values.dtype == pl.Boolean else text
