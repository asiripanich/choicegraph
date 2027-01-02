"""Setting choicegraph's tables to those of an ActivitySim run after any of its steps.

    tables = Tables(project, run, base_seed)
    tables.set_to(12)            # as ActivitySim's stood after its step 12
    tables.theirs("tours")       # ActivitySim's table behind one of choicegraph's, keyed the same

A choicegraph table takes from ActivitySim's what it stores: the rows, the columns it declares or that a step makes, and
the links. What it works out itself (derived columns) it goes on working out, from ActivitySim's values.

Where ActivitySim's step empties a column that the project's step leaves (`Emptied`: the workplace of those who work from
home), the tables keep what the column held before, as the project's own do in a run.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cached_property

import numpy as np
import polars as pl

from choicegraph.core.packages.declarations import LinkDecl
from choicegraph.core.project import Project
from choicegraph.data import positions
from choicegraph.errors import DataError

from . import activitysim_draws
from .activitysim_run import AsimRun, zone_columns

# choicegraph's table -> ActivitySim's, where they have other names; the accessibility columns are zones' here
TABLES = {"zones": ("land_use", "accessibility")}
COLUMNS = {"escort_bundles": {"school_escort_direction": "direction"}}  # columns that have other names here
FIXED = ("households", "persons", "zones")  # their rows are the project's inputs
# links whose ActivitySim column is not called as the link, or as the link with _id
LINK_COLUMNS = {"chauffeur": "chauf_id", "chauffeur_tour": "chauf_tour_id"}
WINDOWS = "person_windows"
HOUSEHOLD_STEP = "initialize_households"  # where ActivitySim draws what a household or person has at random
Emptied = Mapping[str, Iterable[str]]  # ActivitySim's step -> the columns that it empties and the project's steps leave


class Tables:
    """The project's tables, moved from one state of the ActivitySim run to another."""

    def __init__(self, project: Project, run: AsimRun, base_seed: int, emptied: Emptied | None = None):
        self.project, self.run, self.base_seed = project, run, base_seed
        self.decl = project.declarations
        self.at = -1
        self._emptied = emptied or {}
        self._own: dict[str, pl.DataFrame] = {}  # what the project's step wrote and ActivitySim has no column for
        self._held: dict[str, pl.DataFrame] = {}  # what each table was last set to
        self._kept: dict[str, list[tuple[int, str, pl.DataFrame]]] = {}
        self.made = self._made_by_steps()
        self._check_inputs()

    def _made_by_steps(self) -> dict[str, set[str]]:
        """The columns that steps make and no table declares."""
        made: dict[str, set[str]] = {}
        for touched in self.project.graph.touched:
            for table, column in touched.writes:
                e = self.decl.entities.get(table)
                if e is not None and column != "*" and column not in {e.key, *e.attrs, *e.derived}:
                    if self.decl.link(table, column) is None:
                        made.setdefault(table, set()).add(column)
        return made

    @cached_property
    def written(self) -> set[tuple[str, str]]:
        """The (table, column) pairs that any step of the project's run writes."""
        return {w for t in self.project.graph.touched if t.in_plan for w in t.writes}

    def _check_inputs(self) -> None:
        """The project has the zones, households and persons of the run, and no other zones or persons of the run's
        households: those would be lost without a word when its tables are set to ActivitySim's."""
        homes: pl.Series | None = None
        for name in FIXED:
            theirs, ours = self.theirs(name, len(self.run.steps) - 1), self.project.view(name, set())
            if theirs is None:
                continue
            key = self.decl.entities[name].key
            self._refuse(name, theirs[key], ours[key], "of the ActivitySim run are not in the project's inputs")
            if name == "households":
                homes = theirs[key]  # the run may hold a sample of the project's
                continue
            of = ""
            if name == "persons" and homes is not None:
                ours, of = ours.filter(pl.col("household").is_in(homes.implode())), " of its households"
            self._refuse(name + of, ours[key], theirs[key], "in the project's inputs are not in the ActivitySim run")

    @staticmethod
    def _refuse(what: str, rows: pl.Series, others: pl.Series, why: str) -> None:
        """Stop when the others lack any of these rows."""
        alone = rows.filter(~rows.is_in(others.implode())).to_list()
        if alone:
            raise DataError(
                f"{len(alone)} {what} {why}, such as {', '.join(map(str, alone[:5]))}. Give both the same input files "
                f"(inputs: in project.yaml, or --inputs-dir)"
            )

    # ---------------------------------------------------------------- ActivitySim's side
    def theirs(self, name: str, at: int | None = None) -> pl.DataFrame | None:
        """ActivitySim's table behind the choicegraph table `name`, with choicegraph's name for the key; None when there
        is none yet, or none here."""
        if name not in self.decl.entities:
            return None
        at = self.at if at is None else at
        key = self.decl.entities[name].key
        found: pl.DataFrame | None = None
        for source in TABLES.get(name, (name,)):
            df = self.run.table(source, at)
            if df is None:
                continue
            df = df.rename(COLUMNS.get(name, {}))
            df = df.select(key, pl.exclude(key)) if key in df.columns else df.rename({df.columns[0]: key})
            if "vehicle_type" in df.columns and name == "vehicles":  # body_age_fuel, three columns here
                parts = pl.col("vehicle_type").str.split("_")
                whats = {"body_type": 0, "age": 1, "fuel_type": 2}
                df = df.with_columns(parts.list.get(i, null_on_oob=True).alias(c) for c, i in whats.items())
                df = df.with_columns(pl.col("age").cast(pl.Int64, strict=False))
            if found is None:
                found = df
            else:
                new = [c for c in df.columns if c not in found.columns]
                found = found.join(df.select(key, *new), on=key, how="left", maintain_order="left")
        if found is None:
            return None
        found = self._with_rows(name, self.run.with_own_zones(found, self._zone_links(name, found)))
        for since, column, before in self._left(name):
            if at >= since:  # what a later step of ActivitySim's puts there counts again
                empty = pl.col(column).is_null() | (pl.col(column) < 0)
                kept = found.select(key, column).join(before, on=key, how="left", maintain_order="left")
                values = pl.when(empty).then(pl.coalesce("_kept", column)).otherwise(column)
                found = found.with_columns(kept.select(values.alias(column)))
        return found

    def _left(self, name: str) -> list[tuple[int, str, pl.DataFrame]]:
        """(ActivitySim's step, column, the values it had before in the rows that the step emptied) of the columns of a
        table that ActivitySim's steps empty and the project's leave."""
        if name not in self._kept:
            self._kept[name] = []  # what is read below is as ActivitySim has it
            key = self.decl.entities[name].key
            for step, columns in self._emptied.items():
                at = self.run.steps.index(step)
                now, before = self.theirs(name, at), self.theirs(name, at - 1)
                for column in columns:
                    if now is None or before is None or column not in now.columns or column not in before.columns:
                        continue
                    both = now.select(key, pl.col(column).alias("_now")).join(
                        before.select(key, pl.col(column).alias("_kept")), on=key
                    )
                    was = both.filter((pl.col("_now").is_null() | (pl.col("_now") < 0)) & (pl.col("_kept") >= 0))
                    self._kept[name].append((at, column, was.select(key, "_kept")))
        return self._kept[name]

    def left(self) -> dict[str, list[str]]:
        """Why -> the columns that hold what ActivitySim's step emptied, and in how many rows."""
        out: dict[str, list[str]] = {}
        for name, columns in self._kept.items():
            for at, column, rows in columns:
                step = self.run.steps[at]
                why = f"ActivitySim's {step} empties it and the project's does not: its value from before was compared"
                if rows.height:
                    out.setdefault(why, []).append(f"{name}.{column} of {rows.height:,} {name}")
        return out

    def columns_of(self, name: str, at: int) -> set[str]:
        """The columns of the choicegraph table `name`, and its links, that ActivitySim's table had by then."""
        theirs = self.theirs(name, at)
        if theirs is None:
            return set()
        links = {link.name for link in self.decl.one_links(name) if column_of(link, theirs.columns) is not None}
        return {*theirs.columns, *links}

    def _with_rows(self, name: str, df: pl.DataFrame) -> pl.DataFrame:
        """The table with a column of the row for each link of ours to a table of alternatives whose columns ActivitySim
        writes instead: a tour's hours of stops out and back."""
        for link in self.decl.one_links(name):
            row = self.decl.entities[link.target]
            if column_of(link, df.columns) is not None or not row.attrs or not set(row.attrs) <= set(df.columns):
                continue
            rows = self.project.view(link.target, set(row.attrs)).select(*row.attrs, pl.col(row.key).alias(link.name))
            if rows.select(*row.attrs).is_unique().all():
                same = [pl.col(c).cast(rows[c].dtype, strict=False) for c in row.attrs]
                of = df.select(*same).join(rows, on=list(row.attrs), how="left", maintain_order="left")
                df = df.with_columns(of[link.name])
        return df

    def _zone_links(self, name: str, df: pl.DataFrame) -> list[str]:
        """The columns behind links to zones that their names did not give away."""
        known = set(zone_columns(df.columns))
        links = [link for link in self.decl.one_links(name) if link.target == self.project.world.zones]
        return [c for link in links if (c := column_of(link, df.columns)) is not None and c not in known]

    def household(self, name: str, ids: np.ndarray, at: int) -> pl.Series:
        """The household of each of these rows of a table."""
        if name == "households":
            return pl.Series(ids, dtype=pl.Int64)
        theirs = self.theirs(name, at)
        if theirs is None or "household_id" not in theirs.columns:
            return pl.Series([None] * len(ids), dtype=pl.Int64)
        return whole(theirs["household_id"])[positions(theirs[:, 0].to_numpy(), ids)]

    def hours_of_both(self, step: str) -> pl.DataFrame:
        """(key, start, end) of the tours that this ActivitySim step moved: from the first to the last hour of the tour as
        it was before and as it is now."""
        now, done = self.theirs("tours"), self.run.steps[: self.at + 1]
        old = self.theirs("tours", done.index(step) - 1) if step in done else None
        if now is None or old is None:
            return pl.DataFrame()
        key = now.columns[0]
        old, now = (df.select(whole(df[c]) for c in (key, "start", "end")) for df in (old, now))
        both = old.join(now, on=key).filter(
            (pl.col("start") != pl.col("start_right")) | (pl.col("end") != pl.col("end_right"))
        )
        return both.select(key, pl.min_horizontal("start", "start_right"), pl.max_horizontal("end", "end_right"))

    # ---------------------------------------------------------------- setting
    def keep_own(self, name: str, rows: pl.DataFrame) -> None:
        """Columns that the project's step wrote and ActivitySim's table lacks (a trip's school_escort), by ActivitySim's
        key: the table takes them the next time it is set."""
        self._own[name] = rows

    def set_to(self, at: int) -> None:
        """The tables as they stood after the step at this place (-1: before the first)."""
        self.at = at
        present = [e for e in self.decl.entities if (at >= 0 and self.theirs(e, at) is not None)]
        for name in present:
            self._set(name, self.theirs(name, at))
            if (own := self._own.pop(name, None)) is not None:
                self.write(name, own)
        members = self.decl.link("tours", "participants")
        if members is not None and "joint_tour_participants" in present:
            self._set_participants(members)

    def _set(self, name: str, theirs: pl.DataFrame | None) -> None:
        assert theirs is not None
        before = self._held.get(name)
        if before is not None and before.equals(theirs):
            return
        e, world, key = self.decl.entities[name], self.project.world, self.decl.entities[name].key
        self._held[name] = theirs
        attrs = [a for a in e.attrs if a in theirs.columns]
        links = [(link, c) for link in self.decl.one_links(name) if (c := column_of(link, theirs.columns)) is not None]
        now = self.project.view(name, set())[key] if name in world._rows else pl.Series(key, [], pl.Int64)
        gone = now.filter(~now.is_in(theirs[key].implode()))
        if len(gone):
            world.remove(name, gone.to_numpy())
        new = theirs.filter(~pl.col(key).is_in(now.implode()))
        if new.height:
            world.add_rows(name, new.select(pl.col(key).cast(pl.Int64), *(whole(new[a]) for a in attrs)))
            before = None
        columns = [a for a in attrs if self._differs(theirs, before, a)]
        if columns:
            world.update(name, theirs.select(pl.col(key).cast(pl.Int64), *(whole(theirs[a]) for a in columns)))
        for link, column in links:
            if self._differs(theirs, before, column):
                self._link(link, theirs.select(pl.col(key).alias("source"), ids_in(column).alias("target")))
        made = [c for c in sorted(self.made.get(name, ())) if c in theirs.columns and self._differs(theirs, before, c)]
        if made:
            self.project.attach(name, theirs.select(pl.col(key).cast(pl.Int64), *(whole(theirs[c]) for c in made)))

    def write(self, name: str, rows: pl.DataFrame) -> None:
        """Columns and links of choicegraph's own, by key: stored where the table declares them, else kept for the run."""
        e = self.decl.entities[name]
        for link in self.decl.one_links(name):
            if link.name in rows.columns:
                self._link(link, rows.select(pl.col(e.key).alias("source"), pl.col(link.name).alias("target")))
                rows = rows.drop(link.name)
        stored = [c for c in rows.columns if c in e.attrs]
        if stored:
            self.project.world.update(name, rows.select(e.key, *stored))
        if made := [c for c in rows.columns if c != e.key and c not in e.attrs]:
            self.project.attach(name, rows.select(e.key, *made))

    @staticmethod
    def _differs(theirs: pl.DataFrame, before: pl.DataFrame | None, column: str) -> bool:
        if before is None or column not in before.columns or before.height != theirs.height:
            return True
        return not before[column].equals(theirs[column]) or not before[:, 0].equals(theirs[:, 0])

    def _link(self, link: LinkDecl, pairs: pl.DataFrame) -> None:
        """Set a link to one row: its source's target, null for none."""
        world, linked = self.project.world, pairs.drop_nulls()
        world.unlink(link.id, pairs.filter(pl.col("target").is_null())["source"].to_numpy())
        world.link(link.id, linked["source"].to_numpy(), linked["target"].to_numpy())

    def _set_participants(self, link: LinkDecl) -> None:
        """A joint tour's participants, who go with it: links to many rows."""
        who = self.theirs("joint_tour_participants")
        assert who is not None
        world = self.project.world
        have = world.snapshot().links(link.id).sort("source", "target")
        pairs = who.select(pl.col("tour_id").alias("source"), pl.col("person_id").alias("target")).sort(
            "source", "target"
        )
        if have.equals(pairs):
            return
        if have.height:
            world.unlink(link.id, have["source"].unique().to_numpy())
        world.link(link.id, pairs["source"].to_numpy(), pairs["target"].to_numpy())

    def draw_inputs(self) -> None:
        """What the project draws for a household or a person when the tables load (a value of time), from the numbers
        ActivitySim drew for it."""
        for name in ("households", "persons"):
            e = self.decl.entities.get(name)
            drawn = {} if e is None else {a: c.draw for a, c in e.attrs.items() if c.draw is not None}
            if e is None or not drawn:
                continue
            ids = self.project.view(name, set())[e.key].cast(pl.Int64)
            of = (self.base_seed, name, HOUSEHOLD_STEP, ids.to_numpy())
            values = {
                a: activitysim_draws.normals(*of, k)
                if how == "normal"
                else activitysim_draws.uniforms(*of, k + 1)[:, k]
                for k, (a, (how, _)) in enumerate(drawn.items())
            }
            self.project.world.update(name, pl.DataFrame({e.key: ids, **values}))


def column_of(link: LinkDecl, columns: Iterable[str]) -> str | None:
    """The column of an ActivitySim table that holds this link of choicegraph's."""
    have = set(columns)
    return next((c for c in (LINK_COLUMNS.get(link.name), link.name, f"{link.name}_id") if c in have), None)


def ids_in(column: str) -> pl.Expr:
    """The ids a column of ActivitySim's holds, where -1 and a missing value are none."""
    ids = pl.col(column).cast(pl.Float64).fill_nan(None).cast(pl.Int64)
    return pl.when(ids >= 0).then(ids)


def whole(values: pl.Series) -> pl.Series:
    """A column that pandas made real because some of its rows are empty, as whole numbers."""
    if not values.dtype.is_float():
        return values
    known = values.fill_nan(None)
    return known.cast(pl.Int64) if known.len() and (known.drop_nulls() % 1 == 0).all() else known
