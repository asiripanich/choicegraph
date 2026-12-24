"""The tables of a run as a step reads them: the stored rows with their links and the derived columns worked out.

A `Snapshot` hides from its callers how a derived column comes about: which columns it needs first, the rows of other
tables it counts or adds up (each table joined and grouped once for all the columns that read it), the values at the
end of its link paths, and what an earlier snapshot worked out that still holds. `World.snapshot()` makes one, and it
stands until the world changes.

    snap = world.snapshot()
    snap.table("buildings")     # attrs + links as columns + derived attrs
    snap.context("tours")       # a DataContext for the choice engine
"""

from __future__ import annotations

import ast
import functools
from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import polars as pl

from ...errors import DataError
from ...data import DataContext, RowIndex
from ...narrow import WEIGHT, narrow, narrowable
from ..packages.decl import LinkDecl
from ..tables import expr as cexpr
from .links import relations_of

if TYPE_CHECKING:
    from .store import World


# Aggregates over the same related rows worked out together (bounds the transient copies).
AGGREGATE_BATCH = 8
# ... or as many as fit this many cells (aggregates x related rows), so a chunk's rows are joined once for all of them.
AGGREGATE_CELLS = 4_000_000


@functools.lru_cache(maxsize=None)
def _inner_reads(inner: str) -> cexpr.Reads:
    return cexpr.reads(inner)


def _plain_inner(inner: str, have: set[str]) -> bool:
    """An aggregate's expression that reads no link path, no aggregate and only columns in `have`."""
    r = _inner_reads(inner)
    return not (r.paths or r.aggregates or r.names - have)


@dataclass
class Snapshot:
    world: World

    def __post_init__(self) -> None:
        self._tables: dict[str, pl.DataFrame] = {}
        self._partial: dict[str, pl.DataFrame] = {}  # derived columns worked out so far
        self._counted: dict[tuple[str, str], pl.Series] = {}  # (entity, aggregate's text): worked out together
        self._building: set[tuple[str, str]] = set()  # (entity, derived column) being worked out
        self._indexes: dict[tuple[str, int], RowIndex] = {}  # (entity, its rows) -> where the row of each key is

    def links(self, name: str) -> pl.DataFrame:
        """Source and target of a link: from the source's column for a one-target link (rows
        with no target left out), from the stored pairs for a link to many rows."""
        link = self.world.decl.links.get(name)
        if link is None:
            raise DataError(f"link {name!r} is not declared")
        if link.many:
            pairs = self.world._links.get(name)
            return pairs if pairs is not None else pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
        rows = self.world._rows.get(link.source)
        if rows is None:
            return pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
        key = self.world._entity(link.source).key
        return rows.select(pl.col(key).alias("source"), pl.col(link.name).alias("target")).drop_nulls("target")

    def _stored(self, name: str) -> pl.DataFrame:
        """The entity's stored frame as it is: key, attributes, weight and its links as columns.
        Before any row is added, its columns have no type yet, so formulas over them
        (count(vehicles, body == 'Van')) work on strings and numbers alike."""
        if name not in self.world._rows:
            e = self.world._entity(name)
            links = {c: pl.Int64 for c in self.world._link_columns(name)}
            return pl.DataFrame(schema={e.key: pl.Int64, **{a: pl.Null for a in e.attrs}, **links})
        return self.world._rows[name]

    def raw(self, name: str) -> pl.DataFrame:
        """The entity's rows: its key, attributes and weight, without the link columns. A weight of 1.0
        on every row is not stored; here it is made, for this call only."""
        df = self._stored(name).drop(self.world._link_columns(name))
        return df if WEIGHT in df.columns else df.with_columns(pl.lit(1.0).alias(WEIGHT))

    def table(self, name: str) -> pl.DataFrame:
        """Attributes, one-target links as columns (the target key) and derived attributes, as stored:
        narrow integers, and no weight column while every weight is 1.0 (Project.view gives both back)."""
        if name not in self._tables:
            df = self.columns(name, set(self.world._entity(name).derived))
            # one fixed order, whatever order the columns were worked out or kept in: the
            # attributes and links as stored, then the derived columns as declared
            derived = self.world._entity(name).derived
            order = [c for c in df.columns if c not in derived] + [d for d in derived if d in df.columns]
            self._tables[name] = self._partial[name] = df.select(order)
            for key in [k for k in self._counted if k[0] == name]:  # every column that reads them is made
                del self._counted[key]
        return self._tables[name]

    def columns(self, name: str, need: set[str]) -> pl.DataFrame:
        """Attributes and links of an entity plus the derived columns in `need` and those they read.

        Derived columns are worked out one at a time, so households can count
        persons by a person column while persons read other household columns;
        only a column that ends up reading itself is a loop.
        """
        if name in self._tables:
            return self._tables[name]
        e = self.world._entity(name)
        if name not in self._partial:
            self._partial[name] = self._stored(name)  # as stored: no filter, no join, no copy
        have = set(self._partial[name].columns)
        kept = [k for d in sorted(set(need) & set(e.derived) - have) if (k := self._kept(name, d)) is not None]
        if kept:
            self._partial[name] = self._partial[name].with_columns(kept)
        wanted = sorted(set(need) & set(e.derived) - have)
        before = self._partial[name].columns
        self._derive_many(name, wanted)
        self._partial[name] = self._in_order(name, self._partial[name], wanted, before)
        return self._partial[name]

    def _kept(self, name: str, d: str) -> pl.Series | None:
        return None if (name, d) in self._building else self.world._kept(name, d)

    def _derive_many(self, name: str, wanted: list[str]) -> None:
        """Add derived columns (and the derived columns they read) to the entity's partial table. The
        columns that read no other column still to be worked out are worked out together, with one
        `with_columns` (Polars runs its columns side by side and the call's own cost is paid once); the columns
        that read those follow in the next round. A column that ends up reading itself is a loop."""
        e = self.world._entity(name)
        world = self.world
        todo: list[str] = []
        stack = list(wanted)
        while stack:  # the columns still to work out: wanted, and the same-table columns they read
            d = stack.pop(0)
            if d in todo or d in self._partial[name].columns:
                continue
            kept = self._kept(name, d)
            if kept is not None:
                self._partial[name] = self._partial[name].with_columns(kept)
                continue
            if (name, d) in self._building:
                raise DataError(f"{name}: derived attribute {d!r} depends on itself in a loop")
            todo.append(d)
            stack += sorted(cexpr.reads(e.derived[d], name).names & set(e.derived))
        while todo:
            have = set(self._partial[name].columns)
            todo = [d for d in todo if d not in have]
            if not todo:  # a column the last round read, worked out meanwhile by a nested call, was the last
                break
            ready = [d for d in todo if not (cexpr.reads(e.derived[d], name).names & set(e.derived)) - have]
            if not ready:
                raise DataError(f"{name}: derived attribute {todo[0]!r} depends on itself in a loop")
            todo = [d for d in todo if d not in ready]
            extra: dict[str, pl.Series] = {}  # the aggregates and link paths this round's formulas read
            self._count_together(name, ready)
            for d in ready:
                self._building.add((name, d))
                try:
                    self._prepare(name, e.derived[d], extra)
                finally:
                    self._building.discard((name, d))
            paths = {p for d in ready for p in cexpr.reads(e.derived[d], name).paths}
            extra |= self.path_values(name, self._partial[name], sorted(paths))
            ready = [d for d in ready if d not in self._partial[name].columns]  # one a nested call worked out
            if not ready:
                continue
            df = self._partial[name]
            if extra:
                df = df.with_columns([v.alias(k) for k, v in extra.items()])
            skims = world.current_skims()
            values = df.with_columns(  # not select: a column that is a constant has the table's height
                [
                    cexpr.to_polars(cexpr.parse(e.derived[d], name), skims, df.schema, world.decl.constants).alias(d)
                    for d in ready
                ]
            ).select(ready)
            made = [narrow(v) if narrowable(v.dtype) else v for v in values.get_columns()]
            self._partial[name] = self._partial[name].with_columns(made)
            for v in made:
                world._keep(name, v, by=self)

    def _in_order(self, name: str, df: pl.DataFrame, wanted: list[str], before: list[str]) -> pl.DataFrame:
        """df with the columns worked out since `before` in the order one at a time would have added them: each
        column after those it reads, `wanted` in turn."""
        derived = self.world._entity(name).derived
        seen = set(before)
        fresh = [c for c in df.columns if c not in seen]
        if len(fresh) < 2:
            return df
        ordered: list[str] = []
        done: set[str] = set()

        def visit(d: str) -> None:
            if d in done or d in seen or d not in derived:
                return
            done.add(d)
            for dep in sorted(cexpr.reads(derived[d], name).names & set(derived)):
                visit(dep)
            ordered.append(d)

        for d in wanted:
            visit(d)
        order = [c for c in df.columns if c in seen] + [c for c in fresh if c not in done] + ordered
        order = [c for c in order if c in df.columns]
        return df if order == df.columns else df.select(order)

    def _prepare(self, name: str, source: str, extra: dict[str, pl.Series]) -> None:
        """Work out the aggregates over related rows that a formula reads, each as a column of `extra` named
        by its text (one the round already holds is not worked out again)."""
        df = self._partial[name]
        for agg in cexpr.reads(source, name).aggregates:
            col = ast.unparse(agg)
            if col not in df.columns and col not in extra:
                if (name, col) not in self._counted:
                    self._aggregate_with_others(name, [agg])
                extra[col] = self._counted[name, col]

    def formula(self, name: str, source: str) -> pl.Series:
        """A formula's value for every row of raw(name), working out the derived columns it reads."""
        e = self.world._entity(name)
        tree = cexpr.parse(source, name)
        self.columns(name, set(cexpr.reads(source, name).names & set(e.derived)))
        extra: dict[str, pl.Series] = {}
        self._prepare(name, source, extra)
        extra |= self.path_values(name, self._partial[name], sorted(cexpr.reads(source, name).paths))
        df = self._partial[name]
        if extra:
            df = df.with_columns([v.alias(k) for k, v in extra.items()])
        value = cexpr.to_polars(tree, self.world.current_skims(), df.schema, self.world.decl.constants)
        return df.with_columns(value.alias("_value"))["_value"]

    def _count_together(self, name: str, ready: list[str]) -> None:
        """Work out the aggregates that a round's formulas read, together: the rows they read are worked out
        once and joined once. Every column of the round counts as being built meanwhile; when a related row's
        column needs one of them (a loop, or only a column that reads another of the round), nothing is
        kept and each formula's own turn (`_prepare`) works its aggregates out."""
        derived = self.world._entity(name).derived
        have = self._partial[name].columns
        by_rows: dict[str, list[ast.Call]] = {}
        for d in ready:
            for agg in cexpr.reads(derived[d], name).aggregates:
                text = ast.unparse(agg)
                if text not in have and (name, text) not in self._counted:
                    by_rows.setdefault(agg.args[0].id, []).append(agg)  # type: ignore[attr-defined]
        if not by_rows:
            return
        building = {(name, d) for d in ready}
        building -= self._building
        self._building |= building
        try:
            for aggs in by_rows.values():
                self._aggregate_with_others(name, list({ast.unparse(a): a for a in aggs}.values()))
        except DataError:
            pass  # a formula's own turn raises it if it is a loop
        finally:
            self._building -= building

    def _aggregate_with_others(self, name: str, aggs: list[ast.Call]) -> None:
        """Work out aggregates of derived columns of `name` over the same related rows, and with them every other
        aggregate over those rows that the entity's derived columns hold and that reads only columns those rows
        already have. A household with forty counts of its members (count(members, age < 18)) then joins and
        groups its persons once, not forty times. An aggregate that reads a link path, or a derived column not
        worked out yet, waits for its own turn, so no column is worked out early."""
        e, decl = self.world._entity(name), self.world.decl
        over = aggs[0].args[0].id  # type: ignore[attr-defined]
        related = decl.rows_of(name, over)[1]
        need: set[str] = set()
        for agg in aggs:
            if len(agg.args) > 1:
                need |= cexpr.names(agg.args[1]) | {q.split(".")[0] for q in cexpr.paths(agg.args[1])}
        have = set(self.columns(related, need).columns)
        found = {ast.unparse(agg): agg for agg in aggs}
        for source in e.derived.values():
            for other in cexpr.reads(source, name).aggregates:
                text = ast.unparse(other)
                if text in found or (name, text) in self._counted or not other.args:
                    continue
                if not isinstance(other.args[0], ast.Name) or other.args[0].id != over:
                    continue
                if len(other.args) < 2 or _plain_inner(ast.unparse(other.args[1]), have):
                    found[text] = other
        values = self._aggregates(name, self._partial[name], list(found.values()))
        self._counted.update({(name, text): v for text, v in zip(found, values, strict=True)})

    def _aggregates(self, name: str, df: pl.DataFrame, aggs: list) -> list[pl.Series]:
        """Aggregates over the same related rows (the same first argument), each aligned to
        the rows of df. They are worked out in batches of AGGREGATE_BATCH: a batch's value
        columns, joined rows and groups are let go before the next, so a household with forty
        counts of its members holds a few columns at a time, not forty."""
        out: list[pl.Series] = []
        related = self.world.decl.rows_of(name, aggs[0].args[0].id)[1]
        size = max(AGGREGATE_BATCH, AGGREGATE_CELLS // max(1, self._stored(related).height))
        for i in range(0, len(aggs), size):
            out += self._aggregate_batch(name, df, aggs[i : i + size])
        return out

    def _aggregate_batch(self, name: str, df: pl.DataFrame, aggs: list) -> list[pl.Series]:
        """One batch of aggregates: the related rows are joined and grouped once for all of them."""
        decl = self.world.decl
        link, related = decl.rows_of(name, aggs[0].args[0].id)
        key, rkey = decl.entities[name].key, decl.entities[related].key
        inners = [agg.args[1] if len(agg.args) > 1 else None for agg in aggs]
        need: set[str] = set()
        for inner in inners:
            if inner is not None:
                need |= cexpr.names(inner) | {q.split(".")[0] for q in cexpr.paths(inner)}
        rows = self.columns(related, need)
        if link.many:  # this entity -> many related rows
            pairs = self.links(link.id).select(pl.col("source").alias("_owner"), pl.col("target").alias(rkey))
        paths = sorted({p for inner in inners if inner is not None for p in cexpr.paths(inner)})
        rows = rows.with_columns(self.path_values(related, rows, paths).values())
        skims = self.world.current_skims()
        values = [
            (pl.lit(True) if inner is None else cexpr.to_polars(inner, skims, rows.schema, decl.constants)).alias(
                f"_v{i}"
            )
            for i, inner in enumerate(inners)
        ]
        if link.many:
            joined = pairs.join(rows.select(rkey, *values), on=rkey, how="inner")
        else:  # the related rows hold their owner: their own rows are the pairs
            joined = rows.select(pl.col(rkey), pl.col(link.name).alias("_owner"), *values)
        if any(
            isinstance(a.func, ast.Name) and a.func.id in ("sum", "mean") and joined.schema[f"_v{i}"].is_float()
            for i, a in enumerate(aggs)
        ):
            # Float sums depend on the order they add in. Put every group's rows in key order, so a
            # household's total does not change with the order its members were read in. Whole numbers
            # (and flags) add exactly in any order, so they are left as they are.
            joined = joined.sort(["_owner", rkey])
        value = {
            "count": lambda v: v.cast(pl.Int64).sum(),
            "sum": lambda v: v.sum(),
            "any": lambda v: v.cast(pl.Boolean).any(),
            "mean": lambda v: v.mean(),
        }
        funcs = [agg.func.id for agg in aggs]
        per = joined.group_by("_owner").agg([value[f](pl.col(f"_v{i}")).alias(f"_agg{i}") for i, f in enumerate(funcs)])
        found = df.select(pl.col(key)).join(per, left_on=key, right_on="_owner", how="left", maintain_order="left")
        out = []
        for i, f in enumerate(funcs):
            column = found[f"_agg{i}"]
            if f in ("count", "sum"):
                column = column.fill_null(0)
            elif f == "any":
                column = column.fill_null(False)
            out.append(column)
        return out

    def path_values(self, name: str, df: pl.DataFrame, paths: Collection[str], table=None) -> dict[str, pl.Series]:
        """The values at the end of link paths (parcel.zone_id), path -> its values, aligned to the rows of df, which are
        rows of `name`. Null where a link is null or the row it names is not there. Ask for all the paths a caller needs
        at once: those that share links find the rows they lead to once.

        `table(entity)`, when given, is the entity with the columns earlier steps attached (zone accessibility); a path
        may end at one of them."""
        ends = {path: self._resolved(name, path, table) for path in paths}
        need: dict[str, set[str]] = {}
        for hops, last in ends.values():
            if hops:
                need.setdefault(hops[-1].target, set()).add(last)
        tables = {target: self.columns(target, lasts) for target, lasts in need.items()}
        found: dict[tuple, pl.Series] = {}
        out = {}
        for path, (hops, last) in ends.items():
            if not hops:
                out[path] = df[last]
                continue
            t = tables[hops[-1].target]
            if last not in t.columns and table is not None:
                t = table(hops[-1].target)
            out[path] = t[last].gather(self._led_to(df, hops, t, found)).alias(path)
        return out

    def _led_to(
        self, df: pl.DataFrame, hops: list[LinkDecl], t: pl.DataFrame, found: dict[tuple, pl.Series]
    ) -> pl.Series:
        """The row of `t`, the rows of the last link's table, that these links lead to from each row of df, null for none.
        found: the answers so far for the same df, by links and height."""
        at = (*(link.name for link in hops), t.height)
        if at not in found:
            link = hops[-1]
            if len(hops) == 1:
                keys = df[link.name]
            else:
                before = self._stored(link.source)
                keys = before[link.name].gather(self._led_to(df, hops[:-1], before, found))
            index = self._indexes.get((link.target, t.height))  # a table a step hands in may have other rows
            if index is None:
                index = RowIndex(t[self.world._entity(link.target).key].cast(pl.Int64).to_numpy())
                self._indexes[link.target, t.height] = index
            rows = pl.Series(index.find(keys.fill_null(0).cast(pl.Int64).to_numpy()))
            found[at] = rows.set((rows < 0) | keys.is_null(), None)
        return found[at]

    def _resolved(self, name: str, path: str, table) -> tuple[list[LinkDecl], str]:
        """A link path's links and the column it ends at (see path_values)."""
        decl = self.world.decl
        resolved = decl.resolve_path(name, path)
        if resolved is None and table is not None:  # the path may end at a column a step attached
            current: str | None = name
            for p in path.split(".")[:-1]:
                link = decl.link(current, p) if current else None
                current = link.target if link is not None and not link.many else None
            if current in decl.entities:
                resolved = decl.resolve_path(name, path, {current: set(table(current).columns)})
        if resolved is None:
            raise DataError(f"{name}: link path {path!r} does not resolve")
        return resolved

    # ---------------------------------------------------------------- engine view
    def relations(self, chooser: str) -> dict[str, tuple[str, str]]:
        """Spec namespaces reachable from a chooser through one-target links (see `relations_of`)."""
        return relations_of(self.world.decl, chooser)

    def context(
        self,
        chooser: str,
        choosers: pl.DataFrame | None = None,
        alternatives: str | None = None,
        alt_table: pl.DataFrame | None = None,
        table=None,
        positions: dict | None = None,
        also: str | None = None,
    ) -> DataContext:
        """A DataContext for the engine, with namespaces from the declared links.

        `table(name)` supplies every table (default: this snapshot's); a project
        passes its view, so columns a choice or step made are
        seen through links too (person.household.cars).

        `positions`: a dict the context keeps the row positions of its tables' keys in; contexts that
        share one (the chunks of a step) work out the positions in a related table once.

        `also`: a table that no link reaches, whose rows a model's alternatives are (vehicle_types)."""
        table = table or self.table
        decl = self.world.decl
        rel = self.relations(chooser)
        zones = alternatives or self.world.zones
        names = {chooser, *(t for t, _ in rel.values()), *(t for t in (zones, also) if t in decl.entities)}
        tables = {n: table(n) for n in names}
        if choosers is not None:
            tables[chooser] = choosers
        if alt_table is not None:
            tables[zones] = alt_table
        ids = {n: decl.entities[n].key for n in tables}
        return DataContext(
            tables,
            ids,
            cast("dict[str, tuple[str, str] | str]", rel),
            self.world.current_skims(),
            zones,
            _pos_cache={} if positions is None else positions,
            links=frozenset(link.name for entity in decl.entities for link in decl.one_links(entity)),
        )
