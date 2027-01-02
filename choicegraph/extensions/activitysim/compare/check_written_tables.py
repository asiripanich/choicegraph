"""What a step wrote, held against ActivitySim's tables: the rows it made, and their columns.

Every column that either side's step changed is compared, also one that the project's step leaves alone and ActivitySim's
does not: the tables would take it from ActivitySim for the steps after it, and nobody would see that the project lacks
it. The two sides give a new tour or trip different ids, so the rows are matched by what names them (`SAME_ROW`). Columns
that ActivitySim has no namesake of (a trip's school_escort) are handed on to the project's later steps, which read them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from choicegraph.core.packages.declarations import PackageDecl, StepDecl

from ....core.packages.step_dependencies import node_place
from .choices import empty
from .columns import Columns, differing
from .comparison_results import CHOICE_SCHEMA, ModelFound
from .set_tables import Tables, column_of, ids_in

Cells = set[tuple[str, str]]  # (table, column)
# table -> what names a row of it on both sides. In this order: a table links to rows of those before it
SAME_ROW = {
    "tours": ("person", "parent_tour", "tour_category", "tour_type", "tour_type_num"),
    "trips": ("tour", "outbound", "trip_num"),
    "vehicles": ("household", "vehicle_num"),
    "escort_bundles": ("household", "direction", "bundle_num"),
}
# step -> (table, column): what it numbers in the order of the rows' ids, which are ActivitySim's here, not in the order
# that its rows were made in
BY_ID = {"renumber_tours": ("tours", "tour_num")}


@dataclass
class Chosen:
    """The columns that hold the choices of the steps of one ActivitySim step.

    fills: what ActivitySim writes in a column for a row that had no choice to make, where that is not empty. told: the
    rows of each whose values are choices compared already. unseen: those of models that showed no probabilities, whose
    choices are compared here. follows: the steps went on with choices that differ, or that cannot be compared, so that
    what else they wrote follows from those."""

    fills: Mapping[str, Any]
    told: dict[tuple[str, str], pl.Series] = field(default_factory=dict)
    unseen: Cells = field(default_factory=set)
    follows: bool = False


class Written:
    """The tables that the project's steps wrote, after each ActivitySim step."""

    def __init__(self, tables: Tables, columns: Columns):
        self.tables, self.columns, self.project, self.decl = tables, columns, tables.project, tables.decl
        touched = {node_place(t.step): t.writes for t in self.project.graph.touched}
        steps = {at: self.decl.packages[at[0]].steps[at[1]] for at in self.project.plan.steps}
        self._writes = {id(step): touched[at] for at, step in steps.items()}

    def by(self, step: StepDecl) -> Cells:
        """The (table, column) pairs that a step writes."""
        return {w for w in self._writes[id(step)] if w[0] in self.decl.entities}

    def hold(self, found: ModelFound, steps: list[tuple[PackageDecl, StepDecl]], chosen: Chosen) -> None:
        """Compare what the steps wrote with ActivitySim's tables after its step."""
        after = self.tables.at + 1
        by_id = {BY_ID[step.label] for _, step in steps if step.label in BY_ID}
        written: dict[str, set[str]] = {}
        for table, column in sorted(w for _, step in steps for w in self.by(step)):
            written.setdefault(table, set()).add(column)
        ids: dict[str, pl.DataFrame] = {}  # table -> the ids of a row here and there
        for table in [*SAME_ROW, *(t for t in self.decl.entities if t not in SAME_ROW)]:
            if table not in self.decl.entities:
                continue
            theirs, before = (self.tables.theirs(table, at) for at in (after, after - 1))
            if theirs is None or (before is None and table not in written):
                continue
            changed = set() if before is None else self._changed(table, theirs, before)
            if not changed and table not in written:
                continue
            key, ours = self.decl.entities[table].key, self.project.view(table, set())
            had = pl.Series(key, [], pl.Int64) if before is None else before[key].cast(pl.Int64)
            left = had.filter(had.is_in(ours[key].implode()) & had.is_in(theirs[key].implode()))
            ids[table] = same = pl.DataFrame({"_ours": left, "_theirs": left})
            columns = written.get(table, set()) | changed
            if table in SAME_ROW:
                pairs = self._new_rows(table, ours, theirs, had)
                ids[table] = same = pl.concat([same, pairs.select("_ours", "_theirs").drop_nulls()])
                if pairs.height:
                    columns = {c for c in ours.columns if c != key}
                alone = pairs.filter(pl.col("_ours").is_null() | pl.col("_theirs").is_null())
                gone = self._gone(had, ours[key], theirs[key])
                if alone.height or gone.height:  # rows of one side alone; what the others hold follows from them
                    rows = pl.concat([alone, gone], how="diagonal")
                    found.rows_alone[table] = rows.rename({"_theirs": "activitysim", "_ours": "choicegraph"})
            columns = columns & set(ours.columns) - {"weight"}
            self._hand_on(table, columns, ours, theirs, ids)
            if chosen.follows or table in found.rows_alone:
                found.apart |= bool(columns)
                continue
            for column in sorted(columns):
                at = (table, column)
                values = self._values(table, column, ours, theirs, ids)
                if values is None or at in self.columns.at_fault:
                    continue
                if at in by_id:
                    self.columns.left_out.add(at)
                    continue
                both = same.join(values[0], on="_ours", how="left").join(values[1], on="_theirs", how="left")
                if (fill := chosen.fills.get(column)) is not None:  # no choice to make on either side
                    filled = empty(both["activitysim"], fill) & ~empty(both["activitysim"])
                    both = both.filter(both["choicegraph"].is_not_null() | ~filled)
                if at in chosen.unseen and ours[column].dtype == pl.String:
                    self._as_choices(found, table, both)
                    continue
                if at in chosen.told:
                    both = both.filter(~pl.col("_theirs").is_in(chosen.told[at].implode()))
                shown = both.select(pl.col("_theirs").alias(key), "activitysim", "choicegraph")
                self.columns.add(found.step, table, column, shown)

    def _changed(self, table: str, theirs: pl.DataFrame, before: pl.DataFrame) -> set[str]:
        """The columns and links that the project's table stores and ActivitySim's step changed."""
        e = self.decl.entities[table]
        here = {c: c for c in (*e.attrs, *self.tables.made.get(table, ()))}
        here |= {link.name: column_of(link, theirs.columns) or "" for link in self.decl.one_links(table)}
        return {
            name
            for name, column in here.items()
            if column in theirs.columns and (column not in before.columns or not theirs[column].equals(before[column]))
        }

    @staticmethod
    def _gone(had: pl.Series, ours: pl.Series, theirs: pl.Series) -> pl.DataFrame:
        """The rows there were before that one side alone took away: the id on the side that still has it."""
        here, there = had.is_in(ours.implode()), had.is_in(theirs.implode())
        rows = pl.DataFrame({"_ours": had, "_theirs": had, "here": here, "there": there}).filter(here != there)
        return rows.select(
            pl.when("here").then("_ours").alias("_ours"), pl.when("there").then("_theirs").alias("_theirs")
        )

    def _values(
        self, table: str, column: str, ours: pl.DataFrame, theirs: pl.DataFrame, ids: dict[str, pl.DataFrame]
    ) -> tuple[pl.DataFrame, pl.DataFrame] | None:
        """A column on the two sides, by key; None where ActivitySim's table has none of the name."""
        link = self.decl.link(table, column)
        their_column = column_of(link, theirs.columns) if link is not None else column
        if their_column not in theirs.columns:
            return None
        key = self.decl.entities[table].key
        mine = ours.select(pl.col(key).alias("_ours"), pl.col(column).alias("choicegraph"))
        if link is not None and link.target in ids:  # the row it links to, by its id there
            there = ids[link.target].select(pl.col("_ours").alias("choicegraph"), "_theirs")
            mine = mine.join(there, on="choicegraph", how="left").select(
                "_ours", pl.col("_theirs").alias("choicegraph")
            )
        return mine, theirs.select(pl.col(key).alias("_theirs"), pl.col(their_column).alias("activitysim"))

    def _as_choices(self, found: ModelFound, table: str, both: pl.DataFrame) -> None:
        """Choices of a model that showed no probabilities, compared by the column that holds them."""
        both = both.filter(both["choicegraph"].is_not_null() | ~empty(both["activitysim"]))
        wrong = both.filter(pl.Series(differing(both["choicegraph"], both["activitysim"])))
        found.choices += both.height
        rows = wrong.select(
            pl.lit(table).alias("table"),
            pl.col("_theirs").alias("id"),
            self.tables.household(table, wrong["_theirs"].to_numpy(), self.tables.at + 1).alias("household"),
            pl.col("activitysim", "choicegraph").cast(pl.String),
            pl.lit(False).alias("rounding"),
        )
        found.differ = pl.concat([found.differ, rows.cast({"id": pl.Int64})], how="diagonal").select(*CHOICE_SCHEMA)

    def _hand_on(
        self, table: str, columns: set[str], ours: pl.DataFrame, theirs: pl.DataFrame, ids: dict[str, pl.DataFrame]
    ) -> None:
        """Keep the columns and links that ActivitySim's table has no namesake of, by its ids of the rows."""
        key, links = self.decl.entities[table].key, {link.name: link for link in self.decl.one_links(table)}
        mine = [
            c
            for c in sorted(columns)
            if c not in theirs.columns and (c not in links or column_of(links[c], theirs.columns) is None)
        ]
        if mine:
            rows = ids[table].join(ours.select(pl.col(key).alias("_ours"), *mine), on="_ours", how="inner")
            for name in mine:
                if name in links and (there := ids.get(links[name].target)) is not None:
                    of = there.select(pl.col("_ours").alias(name), pl.col("_theirs").alias("_there"))
                    rows = rows.join(of, on=name, how="left").drop(name).rename({"_there": name})
            self.tables.keep_own(table, rows.select(pl.col("_theirs").alias(key), *mine))

    def _new_rows(self, table: str, ours: pl.DataFrame, theirs: pl.DataFrame, had: pl.Series) -> pl.DataFrame:
        """The rows made on either side: their ids there and here, null where one has none, and what names them (and the
        place among rows of one name)."""
        key = self.decl.entities[table].key
        names = {}
        for c in SAME_ROW[table]:
            link = self.decl.link(table, c)
            column = c if link is None else column_of(link, theirs.columns)
            if c in ours.columns and column in theirs.columns:
                names[c] = pl.col(column) if link is None else ids_in(column)
        here = ours.filter(~pl.col(key).is_in(had.implode())).select(pl.col(key).alias("_ours"), *names)
        there = theirs.filter(~pl.col(key).is_in(had.implode()))
        there = there.select(pl.col(key).alias("_theirs"), *(e.alias(c) for c, e in names.items()))
        here, there = (df.with_columns(pl.int_range(pl.len()).over(list(names)).alias("_nth")) for df in (here, there))
        return here.join(there, on=[*names, "_nth"], how="full", nulls_equal=True, coalesce=True).drop("_nth")
