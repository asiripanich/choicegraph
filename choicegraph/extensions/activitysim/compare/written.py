"""What a step wrote, held against ActivitySim's tables: the rows it made, and their columns.

The two sides give a new tour or trip different ids, so the rows are matched by what names them (`SAME_ROW`). Columns
that ActivitySim has no namesake of (a trip's school_escort) are handed on to the project's later steps, which read them.
"""

from __future__ import annotations

from collections.abc import Collection

import polars as pl

from choicegraph.core.packages.decl import PackageDecl, StepDecl

from .columns import Columns, differing
from .found import CHOICE_SCHEMA, ModelFound
from .tables import Tables, column_of, ids_in

# table -> what names a row of it on both sides. In this order: a table links to rows of those before it
SAME_ROW = {
    "tours": ("person", "parent_tour", "tour_category", "tour_type", "tour_type_num"),
    "trips": ("tour", "outbound", "trip_num"),
    "vehicles": ("household", "vehicle_num"),
    "escort_bundles": ("household", "direction", "bundle_num"),
}
# step -> the columns in which it numbers rows by their ids, which are ActivitySim's here
BY_ID = {"renumber_tours": ("tour_num",)}


class Written:
    """The tables that the project's steps wrote, after each ActivitySim step."""

    def __init__(self, tables: Tables, columns: Columns):
        self.tables, self.columns, self.project, self.decl = tables, columns, tables.project, tables.decl
        touched = {(t.package, int(t.step.rpartition(":")[2])): t.writes for t in self.project.graph.touched}
        steps = {at: self.decl.packages[at[0]].steps[at[1]] for at in self.project.plan.steps}
        self._writes = {id(step): touched[at] for at, step in steps.items()}  # in run order

    def by(self, step: StepDecl) -> set[tuple[str, str]]:
        """The (table, column) pairs that a step writes."""
        return {w for w in self._writes[id(step)] if w[0] in self.decl.entities}

    def _after(self, steps: list[tuple[PackageDecl, StepDecl]]) -> set[tuple[str, str]]:
        """The columns that the project's steps after these write."""
        order = list(self._writes)
        last = max(order.index(id(step)) for _, step in steps)
        return {w for step in order[last + 1 :] for w in self._writes[step]}

    def hold(
        self,
        found: ModelFound,
        steps: list[tuple[PackageDecl, StepDecl]],
        chosen: Collection[tuple[str, str]],
        unseen: Collection[tuple[str, str]],
        own: Collection[tuple[str, str]],
        follows: bool,
    ) -> None:
        """Compare what the steps wrote with ActivitySim's tables after its step.

        chosen: the columns that hold choices, which ActivitySim fills for those who had none to make. unseen: those of
        models that showed no probabilities, whose choices are compared here. own: those that hold the steps' own
        choices, compared already. follows: the steps went on with choices that differ, or that could not be compared,
        so that what else they wrote follows from those and is not compared."""
        after, later = self.tables.at + 1, self._after(steps)
        by_id = {column for _, step in steps for column in BY_ID.get(step.label, ())}
        written: dict[str, set[str]] = {}
        for table, column in sorted(w for _, step in steps for w in self.by(step)):
            written.setdefault(table, set()).add(column)
        ids: dict[str, pl.DataFrame] = {}  # table -> the ids of a row here and there
        for table in [*(t for t in SAME_ROW if t in written), *(t for t in written if t not in SAME_ROW)]:
            theirs, before = (self.tables.theirs(table, at) for at in (after, after - 1))
            if theirs is None:
                continue
            key, ours = self.decl.entities[table].key, self.project.view(table, set())
            had = pl.Series(key, [], pl.Int64) if before is None else before[key].cast(pl.Int64)
            ids[table] = same = pl.DataFrame({"_ours": had, "_theirs": had})
            columns = written[table]
            if table in SAME_ROW:
                pairs = self._new_rows(table, ours, theirs, had)
                ids[table] = same = pl.concat([same, pairs.select("_ours", "_theirs").drop_nulls()])
                if pairs.height:
                    columns = {c for c in ours.columns if c != key}
                alone = pairs.filter(pl.col("_ours").is_null() | pl.col("_theirs").is_null())
                if alone.height:  # a row that one side alone made; what the others hold follows from it
                    found.rows_alone[table] = alone.rename({"_theirs": "activitysim", "_ours": "choicegraph"})
            columns = columns & set(ours.columns) - {"weight"}
            self._hand_on(table, columns, ours, theirs, ids)
            if follows or table in found.rows_alone:
                continue
            differ = found.differ.filter(pl.col("table") == table)["id"]
            for column in sorted(columns):
                at = (table, column)
                values = self._values(table, column, ours, theirs, ids)
                if values is None or at in own or at in self.columns.at_fault:
                    continue
                if column in by_id:
                    self.columns.left_out.add(at)
                    continue
                both = same.join(values[0], on="_ours", how="left").join(values[1], on="_theirs", how="left")
                if at in unseen and ours[column].dtype == pl.String:
                    self._as_choices(found, table, both)
                    continue
                if at in chosen:  # the value most of those without a choice here have is ActivitySim's for none
                    both = both.filter(~pl.col("_theirs").is_in(differ.implode()))  # told as choices
                    none = both.filter(pl.col("choicegraph").is_null())["activitysim"].drop_nulls().mode()
                    both = both.filter(
                        pl.col("choicegraph").is_not_null() | ~pl.col("activitysim").is_in(none[:1].implode())
                    )
                elif at in later:
                    both = both.filter(pl.col("choicegraph").is_not_null())  # a later step fills it
                shown = both.select(pl.col("_theirs").alias(key), "activitysim", "choicegraph")
                self.columns.add(found.step, table, column, shown)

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
        made = both.filter(pl.col("choicegraph").is_not_null())
        wrong = made.filter(pl.Series(differing(made["choicegraph"], made["activitysim"])))
        found.choices += made.height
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
