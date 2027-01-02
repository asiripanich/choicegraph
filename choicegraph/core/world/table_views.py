"""The tables of a run as a step reads them: the stored rows with their links and the derived columns worked out.

A `Snapshot` hides from its callers how a derived column comes about: which columns it needs first, the rows of other
tables it counts or adds up (each table joined and grouped once for all the columns that read it), the values at the
end of its link paths, and what an earlier snapshot worked out that still holds. `World.snapshot()` gives the one of
the world as it stands.

    snap = world.snapshot()
    snap.table("buildings")     # attrs + links as columns + derived attrs
    snap.context("tours")       # a DataContext for the choice engine
"""

from __future__ import annotations

import ast
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import polars as pl

from ...compact_columns import WEIGHT, narrow, narrowable, weighted
from ...data import DataContext, RowIndex, Skims
from ...errors import DataError
from ...random_draws import RandomStreams
from ..packages.declarations import LinkDecl
from ..tables import table_formulas as cexpr
from .links import relations_of

if TYPE_CHECKING:
    from .run_tables import World


# Aggregates over the same related rows worked out together (bounds the transient copies).
AGGREGATE_BATCH = 8
# ... or as many as fit this many cells (aggregates x related rows), so a chunk's rows are joined once for all of them.
AGGREGATE_CELLS = 4_000_000


def _plain_inner(inner: str, have: set[str]) -> bool:
    """An aggregate's expression that reads no link path, no aggregate and only columns in `have`."""
    r = cexpr.reads(inner)
    return not (r.paths or r.aggregates or r.names - have)


def aligned(keys: pl.Series, aggs: list[ast.Call], owners: pl.DataFrame) -> list[pl.Series]:
    """The aggregates (`Snapshot.by_owner`) of the rows with these keys, each a column named by its text. A row that has no
    related rows counts 0 of them, sums to 0, has not any, and has no mean."""
    texts = [ast.unparse(agg) for agg in aggs]
    found = pl.DataFrame({"_owner": keys}).join(
        owners.select("_owner", *texts), on="_owner", how="left", maintain_order="left"
    )
    none = {"count": 0, "sum": 0, "any": False}
    return [
        found[text].fill_null(none[func]) if (func := cast(ast.Name, agg.func).id) in none else found[text]
        for text, agg in zip(texts, aggs, strict=True)
    ]


@dataclass
class Snapshot:
    """The tables as they stood when the snapshot was made. One held across a write goes on giving the rows, links and
    skims of before the write, also for what it is first asked for afterwards; `World.snapshot()` gives the new ones.
    Its skims are there for as long as the run keeps their version (`keep_versions:` of a loop)."""

    world: World

    def __post_init__(self) -> None:
        # the frames, not copies of them: a write makes a new frame (see World)
        self._rows, self._links, self._skims = dict(self.world._rows), dict(self.world._links), self.world._skims
        self._tables: dict[str, pl.DataFrame] = {}
        self._partial: dict[str, pl.DataFrame] = {}  # derived columns worked out so far
        self._counted: dict[tuple[str, str], pl.Series] = {}  # (entity, aggregate's text): worked out together
        self._indexes: dict[str, RowIndex] = {}  # entity -> the row of each key

    def links(self, name: str) -> pl.DataFrame:
        """Source and target of a link: from the source's column for a one-target link (rows
        with no target left out), from the stored pairs for a link to many rows."""
        link = self.world.decl.links.get(name)
        if link is None:
            raise DataError(f"link {name!r} is not declared")
        if link.many:
            pairs = self._links.get(name)
            return pairs if pairs is not None else pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
        rows = self._rows.get(link.source)
        if rows is None:
            return pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
        key = self.world._entity(link.source).key
        return rows.select(pl.col(key).alias("source"), pl.col(link.name).alias("target")).drop_nulls("target")

    def _stored(self, name: str) -> pl.DataFrame:
        """The entity's stored frame as it is: key, attributes, weight and its links as columns.
        Before any row is added, its columns have no type yet, so formulas over them
        (count(vehicles, body == 'Van')) work on strings and numbers alike."""
        if name not in self._rows:
            e = self.world._entity(name)
            links = dict.fromkeys(self.world._link_columns(name), pl.Int64)
            return pl.DataFrame(schema={e.key: pl.Int64, **dict.fromkeys(e.attrs, pl.Null), **links})
        return self._rows[name]

    def raw(self, name: str) -> pl.DataFrame:
        """The entity's rows: its key, attributes and weight, without the link columns. A weight of 1.0
        on every row is not stored; here it is made, for this call only."""
        return weighted(self._stored(name).drop(self.world._link_columns(name)))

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
        """Attributes and links of an entity plus the derived columns in `need` and those they read, and its weight
        when that is in `need`.

        Derived columns are worked out one at a time, so households can count persons by a person column while persons
        read other household columns."""
        if name not in self._tables:
            derived = self.world._entity(name).derived
            if name not in self._partial:
                self._partial[name] = self._stored(name)  # as stored: no filter, no join, no copy
            have = set(self._partial[name].columns)
            wanted = sorted(set(need) & set(derived) - have)
            kept = [k for d in wanted if (k := self.world._kept(name, d, by=self)) is not None]
            if kept:
                self._partial[name] = self._partial[name].with_columns(kept)
            before = self._partial[name].columns
            self._derive_many(name, wanted)
            self._partial[name] = self._in_order(name, self._partial[name], wanted, before)
        df = self._partial[name]
        return weighted(df) if WEIGHT in need else df

    def _derive_many(self, name: str, wanted: list[str]) -> None:
        """Add derived columns (and the derived columns they read) to the entity's partial table. The
        columns that read no other column still to be worked out are worked out together, with one
        `with_columns` (Polars runs its columns side by side and the call's own cost is paid once); the columns
        that read those follow in the next round. No column reads itself (`Declarations.check`)."""
        world, derived = self.world, self.world._entity(name).derived
        todo: list[str] = []
        stack = list(wanted)
        while stack:  # the columns still to work out: wanted, and the same-table columns they read
            d = stack.pop(0)
            if d in todo or d in self._partial[name].columns:
                continue
            kept = world._kept(name, d, by=self)
            if kept is not None:
                self._partial[name] = self._partial[name].with_columns(kept)
                continue
            todo.append(d)
            stack += sorted(cexpr.reads(derived[d], name).names & set(derived))
        while todo := [d for d in todo if d not in self._partial[name].columns]:
            have = set(self._partial[name].columns)
            ready = [d for d in todo if not (cexpr.reads(derived[d], name).names & set(derived)) - have]
            df = self._with_reads(name, [derived[d] for d in ready], [derived[d] for d in todo])
            ready = [d for d in ready if d not in self._partial[name].columns]  # not one that another table asked for
            skims = self._skims.current()
            values = df.with_columns(  # not select: a column that is a constant has the table's height
                cexpr.to_polars(cexpr.parse(derived[d], name), skims, df.schema, world.decl.constants).alias(d)
                for d in ready
            ).select(ready)
            made = [narrow(v) if narrowable(v.dtype) else v for v in values.get_columns()]
            self._partial[name] = self._partial[name].with_columns(made)
            for v in made:
                world._keep(name, v, by=self)

    def _with_reads(self, name: str, formulas: list[str], coming: Collection[str] = ()) -> pl.DataFrame:
        """The entity's rows with its columns so far and what else these formulas read: the aggregates over related
        rows and the values at the end of link paths, each a column named by its text. A table that several formulas
        read is worked out and joined once for all of them, and for the formulas `coming` after them."""
        reads = [cexpr.reads(source, name) for source in formulas]
        aggregates = {ast.unparse(agg): agg for r in reads for agg in r.aggregates}
        by_rows: dict[str, list[ast.Call]] = {}
        for text, agg in aggregates.items():
            if (name, text) not in self._counted:
                by_rows.setdefault(agg.args[0].id, []).append(agg)  # type: ignore[attr-defined]
        for aggs in by_rows.values():
            self._aggregate_with_others(name, aggs, coming)
        paths = self.path_values(name, self._partial[name], sorted({p for r in reads for p in r.paths}))
        # read again: the tables the formulas read may have asked for columns of this one
        df = self._partial[name].with_columns(
            *(self._counted[name, text].alias(text) for text in aggregates), *paths.values()
        )
        return weighted(df) if any(WEIGHT in r.names for r in reads) else df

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

    def formula(self, name: str, source: str) -> pl.Series:
        """A formula's value for every row of raw(name), working out the derived columns it reads."""
        self.columns(name, set(cexpr.reads(source, name).names))
        df = self._with_reads(name, [source])
        tree, constants = cexpr.parse(source, name), self.world.decl.constants
        value = cexpr.to_polars(tree, self._skims.current(), df.schema, constants)
        return df.with_columns(value.alias("_value"))["_value"]

    def _aggregate_with_others(self, name: str, aggs: list[ast.Call], coming: Collection[str]) -> None:
        """Work out aggregates of derived columns of `name` over the same related rows, and with them every other
        aggregate over those rows that the formulas `coming` hold and that reads only columns those rows
        already have. A household asked for forty counts of its members (count(members, age < 18)) then joins and
        groups its persons once, not once for each round of columns that read each other. An aggregate that reads a
        link path, or a derived column not worked out yet, waits for its own turn, so no column is worked out early."""
        decl = self.world.decl
        over = aggs[0].args[0].id  # type: ignore[attr-defined]
        related = decl.rows_of(name, over)[1]
        need = {n for agg in aggs for inner in agg.args[1:] for n in cexpr.names(inner)}
        have = set(self.columns(related, need).columns)
        found = {ast.unparse(agg): agg for agg in aggs}
        for source in coming:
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
        the rows of df."""
        key = df[self.world.decl.entities[name].key]
        return [column for batch, owners in self.by_owner(name, aggs) for column in aligned(key, batch, owners)]

    def by_owner(self, name: str, aggs: list, table=None) -> Iterator[tuple[list[ast.Call], pl.DataFrame]]:
        """Aggregates over the same related rows, as (some of them, a frame of `_owner`, the keys of `name` that have
        such rows, and a column named by each one's text), which `aligned` puts beside any rows of `name`. They are
        worked out in batches of AGGREGATE_BATCH: a batch's value columns, joined rows and groups are let go before the
        next, so a household with forty counts of its members holds a few columns at a time, not forty.

        `table(entity)`, when given: as in path_values, for columns of the related rows that earlier steps attached."""
        related = self.world.decl.rows_of(name, aggs[0].args[0].id)[1]
        size = max(AGGREGATE_BATCH, AGGREGATE_CELLS // max(1, self._stored(related).height))
        for i in range(0, len(aggs), size):
            yield aggs[i : i + size], self._owners(name, aggs[i : i + size], table)

    def _owners(self, name: str, aggs: list, table=None) -> pl.DataFrame:
        """One batch of aggregates: the related rows are joined and grouped once for all of them."""
        decl = self.world.decl
        link, related = decl.rows_of(name, aggs[0].args[0].id)
        rkey = decl.entities[related].key
        inners = [agg.args[1] if len(agg.args) > 1 else None for agg in aggs]
        names = {n for inner in inners if inner is not None for n in cexpr.names(inner)}
        rows = self.columns(related, names)
        if table is not None and (lacks := sorted(names - set(rows.columns))):
            rows = rows.join(table(related).select(rkey, *lacks), on=rkey, how="left", maintain_order="left")
        if link.many:  # this entity -> many related rows
            pairs = self.links(link.id).select(pl.col("source").alias("_owner"), pl.col("target").alias(rkey))
        paths = sorted({p for inner in inners if inner is not None for p in cexpr.paths(inner)})
        rows = rows.with_columns(self.path_values(related, rows, paths, table).values())
        skims = self._skims.current()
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
        return joined.group_by("_owner").agg(
            [value[agg.func.id](pl.col(f"_v{i}")).alias(ast.unparse(agg)) for i, agg in enumerate(aggs)]
        )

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
            t, given = tables[hops[-1].target], None
            if last not in t.columns and table is not None:
                t = given = table(hops[-1].target)
            out[path] = t[last].gather(self._led_to(df, hops, given, found)).alias(path)
        return out

    def _led_to(
        self, df: pl.DataFrame, hops: list[LinkDecl], given: pl.DataFrame | None, found: dict[tuple, pl.Series]
    ) -> pl.Series:
        """The row that these links lead to from each row of df, null for none: a row of `given`, the last link's table
        as a step hands it in, or without one of that table as it is stored. found: the answers so far for the same df."""
        at = (*(link.name for link in hops), given is None)
        if at not in found:
            link = hops[-1]
            if len(hops) == 1:
                keys = df[link.name]
            else:
                keys = self._stored(link.source)[link.name].gather(self._led_to(df, hops[:-1], None, found))
            index = self._index(link.target, given)
            rows = pl.Series(index.find(keys.fill_null(0).cast(pl.Int64).to_numpy()))
            found[at] = rows.set((rows < 0) | keys.is_null(), None)
        return found[at]

    def _index(self, entity: str, given: pl.DataFrame | None) -> RowIndex:
        """Where the row of each key is, in the entity's table or in `given`, which may hold other rows of it."""
        key = self.world._entity(entity).key
        keys = self._stored(entity)[key]
        if given is not None and not given[key].equals(keys):
            return RowIndex(given[key].to_numpy())
        if entity not in self._indexes:
            self._indexes[entity] = RowIndex(keys.to_numpy())
        return self._indexes[entity]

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
        skims: Skims | None = None,
        streams: RandomStreams | None = None,
    ) -> DataContext:
        """A DataContext for the engine, with namespaces from the declared links.

        `table(name)` supplies every table (default: this snapshot's); a project
        passes its view, so columns a choice or step made are
        seen through links too (person.household.cars).

        `choosers`: the rows that choose (a chunk of them), which `context.table(chooser)` then gives. A link that leads
        back to their table, and zones that choose among the zones, find every row that `table(chooser)` gives.

        `positions`: a dict the context keeps the row positions of its tables' keys in; contexts that
        share one (the chunks of a step) work out the positions in a related table once.

        `also`: a table that no link reaches, whose rows a model's alternatives are (vehicle_types).

        `skims`: the skims the model reads, instead of the snapshot's own.

        `streams`: the random numbers of the step, instead of the run's."""
        table = table or self.table
        decl = self.world.decl
        rel = self.relations(chooser)
        zones = alternatives or self.world.zones
        names = {chooser, *(t for t, _ in rel.values()), *(t for t in (zones, also) if t in decl.entities)}
        tables, whole = {n: table(n) for n in names}, {}
        if choosers is not None:
            whole[chooser], tables[chooser] = tables[chooser], choosers
        if alt_table is not None:
            tables[zones] = alt_table
            whole.pop(zones, None)  # the alternatives are these rows only
        ids = {n: decl.entities[n].key for n in tables}
        return DataContext(
            tables,
            ids,
            cast("dict[str, tuple[str, str] | str]", rel),
            skims or self._skims.current(),
            zones,
            _pos_cache={} if positions is None else positions,
            links=frozenset(link.name for entity in decl.entities for link in decl.one_links(entity)),
            streams=streams or self.world.streams,
            whole=whole,
        )
