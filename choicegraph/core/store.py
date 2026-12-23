"""The world: entities, links and published measures, in one state.

A run is one year, so the world holds one version of every table and no history. An
entity's stored frame has its key, its attributes, its weight and one Int64 column per
one-target link it declares (the target's key; null: no target). Links to many rows are
kept as source and target pairs. A write that changes a column makes a new frame that
shares every column it did not write, so `checkpoint` holds old frames without copying
them, and an update never moves a row.

Columns are stored narrow and computed wide (see `choicegraph.narrow`): an integer column takes the
smallest of Int8, Int16, Int32 and Int64 that holds its first values with room to spare, and only
widens after that; a weight of 1.0 on every row is not stored. Keys, links and real values keep
their types. Whatever hands a table to arithmetic (`Project.view`, `DataContext`, `to_polars`) widens
it first.

    world.add("firms", df)
    world.link("firms.building", firm_ids, bldg_ids)       # sets the column; a move overwrites it
    world.update("buildings", df_with_new_price)           # rows keep their place
    world.remove("persons", dead_ids)                      # also nulls and drops the links to them
    snap = world.snapshot()
    snap.table("buildings")     # attrs + links as columns + derived attrs
    snap.context("tours")       # a DataContext for the choice engine
"""

from __future__ import annotations

import ast
import functools
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import yaml

from ..data import DataContext, DataError, Skims
from ..narrow import label_type, narrow, narrowable
from ..rng import RandomStreams
from ..spec import NAMESPACES, PARAM
from . import expr as cexpr
from .catalog import SkimCatalog, SkimSource
from .decl import WEIGHT, Declarations, EntityDecl

HOUSEHOLDS = "households"  # the entity a run in blocks divides, and a skipped household ends

# A key made from a parent: parent * KEY_BASE + maker * KEY_ROWS + ordinal (child_keys)
KEY_BASE = 1000
KEY_ROWS = 100
_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")
_RESERVED = (NAMESPACES - {"person", "hh"}) | {PARAM}  # person and hh are ordinary names here


class KeyIndex:
    """Where each key of a table sits, built once for a table so that many lookups against it (one per chunk
    of choosers) cost the size of what is looked up, not of the table: keys that are nearly consecutive whole
    numbers are read straight off an array, others are searched in sorted order (16 bytes a row)."""

    def __init__(self, table: pl.DataFrame, key: str):
        self.rows = table.height  # an index serves the table's rows as they stand: another height, another index
        ids = table[key].cast(pl.Int64).to_numpy()
        self.order = np.argsort(ids, kind="stable")
        self.sorted = ids[self.order]
        self.dense = None
        if (
            len(ids) and ids.min() >= 0 and ids.max() < 4 * len(ids) + 1024
        ):  # a few ids per row: an array, else a search
            self.dense = np.full(int(ids.max()) + 1, -1, np.int64)
            self.dense[ids[self.order[::-1]]] = self.order[::-1]  # the first row of a key

    def values(self, column: pl.Series, keys: pl.Series) -> pl.Series:
        """The column's value at each key's row; null where the key is null or no row has it."""
        return self.take(column, self.positions(keys))

    def positions(self, keys: pl.Series) -> np.ndarray:
        """The row of each key, -1 where the key is null or no row has it."""
        valid = keys.is_not_null().to_numpy()
        k = keys.fill_null(0).cast(pl.Int64).to_numpy()
        if self.dense is not None:
            inside = valid & (k >= 0) & (k < len(self.dense))
            pos = np.where(inside, self.dense[np.where(inside, k, 0)], -1)
        elif len(self.sorted):
            at = np.clip(np.searchsorted(self.sorted, k), 0, len(self.sorted) - 1)
            pos = np.where(valid & (self.sorted[at] == k), self.order[at], -1)
        else:
            pos = np.full(len(k), -1, np.int64)
        return pos

    def take(self, column: pl.Series, pos: np.ndarray) -> pl.Series:
        found = pos >= 0
        if not found.any():
            return pl.Series(column.name, [None] * len(pos), dtype=column.dtype)
        got = column.gather(np.where(found, pos, 0))
        return (
            got
            if found.all()
            else pl.select(pl.when(pl.Series(found)).then(got).otherwise(None)).to_series().alias(column.name)
        )


def _all_different(values: np.ndarray) -> bool:
    """Whether no value is there twice (Polars hashes: several times faster than np.unique on large arrays)."""
    return bool(pl.Series(values).n_unique() == len(values))


def child_keys(parents, ordinals=None, maker: int = 0, where: str = "new rows") -> np.ndarray:
    """Keys for rows made from parent rows: parent * 1000 + maker * 100 + ordinal.

    parents:  each new row's parent key (a tour's person, a trip's tour).
    ordinals: each row's number under its parent, 1 to 99; left out, rows are numbered
              in the order given. A number that means something (the second work tour)
              keeps a row's key when the parent's other rows change.
    maker:    0 to 9, one per step that makes rows of the entity, so two steps never
              give one parent's rows the same key.

    Person 123's second row from maker 3 is 123302. Keys depend on nothing else: not on
    the rows before, their order or how many there are."""
    parents = np.asarray(parents, dtype=np.int64)
    if not 0 <= maker < KEY_BASE // KEY_ROWS:
        raise DataError(
            f"{where}: more than {KEY_BASE // KEY_ROWS} steps make rows of this entity from parents; "
            f"keys made from parents have room for {KEY_BASE // KEY_ROWS}"
        )
    if ordinals is None:
        order = np.argsort(parents, kind="stable")
        s = parents[order]
        at = np.arange(len(s))
        first = np.maximum.accumulate(np.where(np.r_[True, s[1:] != s[:-1]], at, 0)) if len(s) else at
        ordinals = np.empty(len(s), dtype=np.int64)
        ordinals[order] = at - first + 1
    ordinals = np.asarray(ordinals, dtype=np.int64)
    if ordinals.shape != parents.shape:
        raise DataError(f"{where}: {len(parents)} parents but {len(ordinals)} ordinals")
    if not len(parents):
        return np.empty(0, dtype=np.int64)
    if ordinals.min() < 1 or ordinals.max() >= KEY_ROWS:
        raise DataError(
            f"{where}: a parent's new rows are numbered 1 to {KEY_ROWS - 1}, got {int(ordinals.min())} to "
            f"{int(ordinals.max())}"
        )
    if parents.min() < 0 or parents.max() > (np.iinfo(np.int64).max - KEY_BASE) // KEY_BASE:
        raise DataError(
            f"{where}: parent keys from {int(parents.min())} to {int(parents.max())} leave no room for keys "
            f"made from them (parent * {KEY_BASE})"
        )
    keys = parents * KEY_BASE + maker * KEY_ROWS + ordinals
    if not _all_different(keys):
        raise DataError(f"{where}: two new rows have the same parent and ordinal")
    return keys


def parse_sample(which, where: str) -> int | float | tuple[int, ...] | None:
    """A sample setting: None (every row), a count, a share (10% as 0.1) or keys.
    Text is read as YAML, as --option gives it: "[12, 15]"."""
    value = which
    if isinstance(value, str):
        share = _PERCENT.match(value)
        if share:
            rate = float(share.group(1)) / 100
            if not 0 < rate <= 1:
                raise DataError(f"{where}: {which} must be above 0% and at most 100%")
            return rate
        try:
            value = yaml.safe_load(value)
        except yaml.YAMLError:
            pass  # refused below, as text
    if value is None or value == "all":
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    if isinstance(value, (list, tuple)) and value:
        if all(isinstance(k, int) and not isinstance(k, bool) for k in value):
            return tuple(value)
    raise DataError(
        f"{where}: takes a number of rows above 0, a percent such as 10%, a list of ids such as [12, 15], "
        f"or all; got {which!r}"
    )


def _stack(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Stored rows one after another, in one chunk: a left join copies its left table when that
    has several chunks, and every step's view of a stored table is joined to its links."""
    return pl.concat(frames, how="vertical_relaxed", rechunk=True)


def _same_weight(current: pl.DataFrame | None, new: pl.DataFrame) -> tuple[pl.DataFrame | None, pl.DataFrame]:
    """The stored rows and the new rows with or without a weight column together. A weight of 1.0 on
    every row is not stored (view gives it back where it is read); once any row has another weight,
    every row of the table has a column."""
    unit = bool((new[WEIGHT] == 1.0).all())
    have = current is not None and WEIGHT in current.columns
    if current is not None and not have and not unit:
        current = current.with_columns(pl.lit(1.0).alias(WEIGHT))
        have = True
    if unit and not have:
        return current, new.drop(WEIGHT)
    return current, new


def _same_labels(current: pl.DataFrame | None, new: pl.DataFrame) -> tuple[pl.DataFrame | None, pl.DataFrame]:
    """The stored rows and the new rows with one type for each label column: an Enum with the labels
    of both (an Enum holds only the labels it lists, so a new label makes a new type)."""
    if current is None:
        return current, new
    for c in new.columns:
        if c in current.columns and current[c].dtype != new[c].dtype:
            wider = label_type(current[c].dtype, new[c])
            if wider is not None:
                current = current.with_columns(current[c].cast(wider))
                new = new.with_columns(new[c].cast(wider))
    return current, new


def _wider(old: pl.Series, new: pl.Series) -> pl.DataType:
    """The type that holds both, as stacking the two columns would give (an all-null column
    takes the other's type; an integer and a float give a float)."""
    if old.dtype == new.dtype:
        return old.dtype
    both = [pl.DataFrame({"x": old.head(0)}), pl.DataFrame({"x": new.head(0)})]
    return pl.concat(both, how="vertical_relaxed")["x"].dtype


class World:
    """The state of a run: the rows of every table, the links between them, the measures and the skims."""

    def __init__(
        self, decl: Declarations, skims: Skims | None = None, zones: str = "zones", streams: RandomStreams | None = None
    ):
        problems = decl.check()
        if problems:
            raise DataError("declarations do not fit together:\n  " + "\n  ".join(problems))
        self.decl = decl
        self._streams = streams or RandomStreams(0)
        self.skim_catalog = SkimCatalog()  # the run's skims; project.yaml's skims: fills it
        if skims is not None:
            self.use_skims(skims, zones)
        self.zones = zones
        self._rows: dict[str, pl.DataFrame] = {}
        self._links: dict[str, pl.DataFrame] = {}
        self._measures: dict[str, pl.DataFrame] = {}
        self._max_key: dict[str, int] = {}
        self._snapshot: Snapshot | None = None
        # Derived columns outlive a snapshot: each is kept with the version of every table
        # column and link it read, and worked out again only when one of those has changed.
        self._versions: dict[str, int] = {}
        self._derived: dict[tuple[str, str], tuple] = {}  # (entity, column) -> stamp, skims, values
        self._reads: dict[tuple[str, str], frozenset[str]] = {}
        self._wanted: frozenset[tuple[str, str]] | None = None  # None: keep every derived column
        self.sample_rates: dict[str, float] = {}  # table -> the share of its input rows that sample kept
        self._slice: tuple[int, int] | None = None  # (block, blocks): this world holds one share of the households
        self._share: dict[str, np.ndarray] | None = None  # table -> keys of its rows in that share, when loaded as one

    # ---------------------------------------------------------------- skims
    def use_skims(self, skims: Skims, zones: str = "zones") -> None:
        """Give the run skims held in memory. An input adapter that builds its skims calls
        this; a store on disk goes under skims: in project.yaml instead, and when project.yaml
        names one, it is the run's and the adapter's are not used."""
        if not self.skim_catalog:
            self.skim_catalog.add(SkimSource(skims=skims))
        self.zones = zones

    def current_skims(self) -> Skims | None:
        """The skims a model reads: the catalog's store, with the newest version laid over it."""
        return self.skim_catalog.current()

    @property
    def skims(self):
        raise AttributeError(  # so that hasattr and help() find no such name
            "skims are not read through the world: a model reads them through od./do. terms in "
            "its spec, and a python step through step.skims, after naming them under skims: "
            "in its settings"
        )

    # ---------------------------------------------------------------- random inputs
    def draw(self, name: str, keys) -> np.ndarray:
        """Keyed uniform draws for an input adapter (a random input, like a value of
        time drawn per household). Each key's draw depends only on the project's seed,
        the name and the key, so dropping or adding rows changes no one else's draw."""
        return self._streams.step(f"input.{name}").uniform(np.asarray(keys, np.int64))[:, 0]

    def normal(self, name: str, keys) -> np.ndarray:
        """Keyed standard normal draws, from two uniform ones (Box-Muller)."""
        u1, u2 = self.draw(f"{name}_a", keys), self.draw(f"{name}_b", keys)
        return np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2)

    def _in_slice(self, keys) -> np.ndarray:
        """Which of these household keys belong to this world's share of the households (all of them
        when the world holds every household). A household's block is its keyed draw, so it is the
        same whatever else is loaded, and in every run."""
        keys = np.asarray(keys, np.int64)
        if self._slice is None:
            return np.ones(len(keys), dtype=bool)
        rank, size = self._slice
        return np.minimum((self.draw("slice", keys) * size).astype(np.int64), size - 1) == rank

    def sample(self, name: str, df: pl.DataFrame, which) -> pl.DataFrame:
        """The rows of an input table that a run uses, for an input adapter, and in a run in blocks
        only this block's share of the households (`sample` of households first, so the
        households a run uses do not depend on the number of blocks):

            hh = world.sample("households", hh, sample)   # the run's sample:

        which: None or all (every row); a number (that many rows at random); a share such
        as 10%; or a list of keys (those rows). The rows drawn depend on the project's
        seed and their keys alone, not on the file's order, and a bigger sample holds
        every row of a smaller one. Rows keep the order of df.

        A random sample's share of df is kept in sample_rates, and od_matrices divides by
        it. Rows picked by key stand for themselves: their rate is 1."""
        kept = self._sampled(name, df, which)
        if self._slice is not None and name == HOUSEHOLDS:
            kept = kept.filter(pl.Series(self._in_slice(kept[self._entity(name).key])))
        return kept

    def _sampled(self, name: str, df: pl.DataFrame, which) -> pl.DataFrame:
        key = self._entity(name).key
        self.sample_rates.pop(name, None)
        wanted = parse_sample(which, f"sample of {name}")
        if wanted is None:
            return df
        if isinstance(wanted, tuple):
            kept = df.filter(pl.col(key).is_in(pl.Series(wanted, dtype=pl.Int64).implode()))
            missing = sorted(set(wanted) - set(kept[key].to_list()))
            if missing:
                raise DataError(f"sample of {name}: the input has no {key} {missing[:5]}")
            return kept
        n = wanted if isinstance(wanted, int) else max(1, round(wanted * df.height))
        if n >= df.height:
            return df
        keys = df[key].to_numpy()
        first = np.lexsort((keys, self.draw(f"sample.{name}", keys)))[:n]
        self.sample_rates[name] = n / df.height
        return df[np.sort(first)]

    # ---------------------------------------------------------------- loops
    def _checkpoint(self) -> tuple[dict, dict, dict]:
        """The rows, links and last keys as they stand, for restore. Frames are never
        changed in place, so this copies no data."""
        return dict(self._rows), dict(self._links), dict(self._max_key)

    def _restore(self, checkpoint: tuple[dict, dict, dict]) -> None:
        """Back to a checkpoint, as if nothing had been added, updated, linked or removed
        since. Measures and skims stay: a loop's next iteration reads the last one's."""
        rows, links, keys = checkpoint
        self._rows, self._links, self._max_key = dict(rows), dict(links), dict(keys)
        self._derived.clear()  # any column may differ now
        self._changed()

    def _keep_derived(self, wanted: Iterable[tuple[str, str]] | None) -> None:
        """Keep a derived column across snapshots only if (entity, column) is in `wanted`: the
        columns the step running and the steps after it read by name. What is held and not
        wanted is dropped now. None keeps every column (a world used on its own). The cache
        only saves work: a column that is not there is worked out again when asked for."""
        self._wanted = None if wanted is None else frozenset(wanted)
        if self._wanted is not None:
            for key in [k for k in self._derived if k not in self._wanted]:
                del self._derived[key]

    # ---------------------------------------------------------------- writes
    def _changed(self, *what: str) -> None:
        """what: the columns (persons.age), rows (rows:persons) and links (link:persons.household)
        written. Name everything written: derived columns that read none of it are kept."""
        self._snapshot = None
        for w in what:
            self._versions[w] = self._versions.get(w, 0) + 1

    def _derived_reads(self, name: str, d: str) -> frozenset[str]:
        """Everything stored that derived column d of an entity is worked out from, through
        other derived columns, aggregates and link paths."""
        if (name, d) in self._reads:
            return self._reads[name, d]
        out: set[str] = set()
        seen: set[tuple[str, str]] = set()

        def expression(entity: str, tree: ast.AST) -> None:
            for n in cexpr.names(tree):
                column(entity, n)
            for p in cexpr.paths(tree):
                resolved = self.decl.resolve_path(entity, p)
                if resolved is not None:
                    hops, last = resolved
                    out.update(f"link:{h.id}" for h in hops)
                    column(hops[-1].target if hops else entity, last)

        def column(entity: str, c: str) -> None:
            if (entity, c) in seen:
                return
            seen.add((entity, c))
            out.add(f"rows:{entity}")
            e = self._entity(entity)
            link = self.decl.link(entity, c)
            if link is not None:
                out.add(f"link:{link.id}")
            elif c not in e.derived:
                out.add(f"{entity}.{c}")
            else:
                tree = cexpr.parse(e.derived[c], f"{entity}.{c}")
                expression(entity, tree)
                for agg in cexpr.aggregates(tree):
                    assert isinstance(agg.args[0], ast.Name)
                    via, related = self.decl.rows_of(entity, agg.args[0].id)
                    out.update((f"link:{via.id}", f"rows:{related}"))
                    for arg in agg.args[1:]:
                        expression(related, arg)

        column(name, d)
        self._reads[name, d] = frozenset(out)
        return self._reads[name, d]

    def _stamp(self, name: str, d: str) -> tuple:
        return tuple(self._versions.get(r, 0) for r in sorted(self._derived_reads(name, d)))

    def _entity(self, name: str):
        try:
            return self.decl.entities[name]
        except KeyError:
            raise DataError(f"entity {name!r} is not declared by any loaded package") from None

    def _conform(self, name: str, df: pl.DataFrame, partial: bool) -> pl.DataFrame:
        e = self._entity(name)
        if e.key not in df.columns:
            raise DataError(f"{name}: key column {e.key!r} missing")
        unknown = [c for c in df.columns if c not in e.columns]
        if unknown:
            raise DataError(f"{name}: columns {unknown} are not declared; add them to the entity's attrs")
        if not partial:
            missing = [a for a in e.attrs if a not in df.columns]
            if missing:
                raise DataError(f"{name}: declared attributes {missing} missing")
            if WEIGHT not in df.columns:
                if e.weight:
                    raise DataError(f"{name}: declared with weight: true but has no weight column")
                df = df.with_columns(pl.lit(1.0).alias(WEIGHT))
            df = df.select(e.columns).with_columns(pl.col(WEIGHT).cast(pl.Float64))
            if (df[WEIGHT] < 0).any():
                raise DataError(f"{name}: negative weights")
        if df[e.key].is_duplicated().any():
            raise DataError(f"{name}: key {e.key!r} has duplicates")
        df = df.with_columns(pl.col(e.key).cast(pl.Int64))
        return df.with_columns(narrow(df[c]) for c in df.columns if c != e.key and narrowable(df[c].dtype))

    def _link_columns(self, name: str) -> list[str]:
        return [link.name for link in self.decl.one_links(name)]

    def _drawn(self, e: EntityDecl, df: pl.DataFrame) -> pl.DataFrame:
        """`df` with the columns declared with draw: that it lacks: a uniform or standard normal draw per row."""
        lacks = {a: c.draw for a, c in e.attrs.items() if c.draw is not None and a not in df.columns}
        if not lacks or e.key not in df.columns:
            return df
        keys = df[e.key].cast(pl.Int64)
        return df.with_columns(
            pl.Series(a, self.normal(name, keys) if how == "normal" else self.draw(name, keys))
            for a, (how, name) in lacks.items()
        )

    def add(self, name: str, df: pl.DataFrame) -> None:
        """New entities. Rows added again replace the earlier ones, with their links (the
        links to them from other tables go too): a step that runs again (a loop's next
        iteration, a re-run) makes the same rows with the same keys. The new rows go last,
        and their one-target links are null until `link` sets them."""
        e = self._entity(name)
        df = self._conform(name, self._drawn(e, df), partial=False)
        df = df.with_columns([pl.lit(None, pl.Int64).alias(c) for c in self._link_columns(name)])
        current = self._rows.get(name)
        current, df = _same_weight(current, df)
        current, df = _same_labels(current, df)
        if current is not None and current.height and df.height:
            again = current.filter(pl.col(e.key).is_in(df[e.key].implode()))
            if again.height:
                self.remove(name, again[e.key].to_numpy())
                current = self._rows[name]
        self._rows[name] = _stack([df] if current is None else [current, df])
        if df.height:
            self._max_key[name] = max(self._max_key.get(name, 0), int(df[e.key].max()))
        self._changed(f"rows:{name}", *self._touching(name))

    def new_keys(self, name: str, n: int | None = None, *, parents=None, ordinals=None, maker: int = 0) -> np.ndarray:
        """Keys for new entities.

        new_keys(name, n): the next `n` unused keys (never reused, even after removal).
        They depend on how many rows came before, so they suit entities with no parent.

        new_keys(name, parents=keys): one key per parent key, made from the parent's key
        and the row's place among that parent's new rows (child_keys). The same row gets
        the same key in every run, whatever other rows are made, so its random draws and
        its rows in two runs' logs line up. Steps call step.new_keys, which fills in
        `maker`, the digit that keeps apart the steps that make rows of one entity."""
        if parents is None:
            if n is None:
                raise DataError(f"{name}: new_keys needs a count or parents")
            start = self._max_key.get(name, 0) + 1
            return np.arange(start, start + n, dtype=np.int64)
        keys = child_keys(parents, ordinals, maker, where=name)
        if n is not None and n != len(keys):
            raise DataError(f"{name}: new_keys was asked for {n} keys and given {len(keys)} parents")
        return keys

    def _touching(self, name: str) -> list[str]:
        """The stamps of the links that start or end at an entity."""
        return [f"link:{n}" for n, k in self.decl.links.items() if name in (k.source, k.target)]

    def _put(self, name: str, df: pl.DataFrame, what: str) -> None:
        """Set the columns of df (after its key) for the rows with its keys. Rows keep their
        places and the new frame shares every column that is not written. A key with no row
        is an error. A column takes the type that holds its old and new values."""
        e = self._entity(name)
        rows = self._rows[name]
        columns = [c for c in df.columns if c != e.key]
        links = set(self._link_columns(name))
        if WEIGHT in columns and WEIGHT not in rows.columns:  # every weight was 1.0 and not stored
            rows = rows.with_columns(pl.lit(1.0).alias(WEIGHT))
        aligned = df.height == rows.height and df[e.key].equals(rows[e.key])  # every row, in order
        if not aligned:
            keyed = pl.DataFrame({e.key: rows[e.key]}).join(
                df.with_columns(pl.lit(True).alias("_hit")), on=e.key, how="left", maintain_order="left"
            )
            hit = keyed["_hit"].fill_null(False)
            if int(hit.sum()) != df.height:
                raise DataError(f"{name}: {df.height - int(hit.sum())} keys to {what} have no row")
        out = []
        for c in columns:
            old, fresh = rows[c], (df[c] if aligned else keyed[c])
            wider: pl.DataType | type[pl.DataType]
            if old.null_count() == old.len() and c not in links and narrowable(fresh.dtype):
                wider = narrow(fresh).dtype  # its first values: the column takes its type now, and only widens after
            else:
                wider = label_type(old.dtype, fresh) or _wider(old, fresh)
            fresh = fresh if fresh.dtype == wider else fresh.cast(wider)
            if not aligned:
                fresh = fresh.zip_with(hit, old if old.dtype == wider else old.cast(wider))
            if fresh.dtype == pl.String:  # text written in parts: once its labels are few, it is an Enum
                fresh = narrow(fresh)
            out.append(fresh.alias(c))
        self._rows[name] = rows.with_columns(out)

    def update(self, name: str, df: pl.DataFrame) -> None:
        """Set columns of existing entities; columns not in df keep their values and rows keep
        their places. A key with no row is an error."""
        e = self._entity(name)
        df = self._conform(name, df, partial=True)
        if not df.height and name not in self._rows:
            return  # a model with no choosers, over a table nothing was ever added to
        if name not in self._rows:
            raise DataError(f"{name}: {df.height} keys to update have no row; nothing was added to it")
        if not df.height:
            return
        self._put(name, df, "update")
        self._changed(*(f"{name}.{c}" for c in df.columns if c != e.key))

    def remove(self, name: str, keys) -> None:
        """Remove entities (a death, a demolition) and every link that touches them: the links
        to them from other rows become null, and pairs of links to many rows go."""
        e = self._entity(name)
        rows = self._rows.get(name)
        if rows is None:
            return
        keys = pl.Series(np.asarray(keys, dtype=np.int64))
        gone = rows[e.key].is_in(keys.implode())
        if not gone.any():
            return
        dead = rows.filter(gone)[e.key]
        self._rows[name] = rows.filter(~gone)
        for lname, link in self.decl.links.items():
            if link.many:
                pairs = self._links.get(lname)
                if pairs is None:
                    continue
                drop = None
                if link.source == name:
                    drop = pairs["source"].is_in(dead.implode())
                if link.target == name:
                    t = pairs["target"].is_in(dead.implode())
                    drop = t if drop is None else (drop | t)
                if drop is not None and drop.any():
                    self._links[lname] = pairs.filter(~drop)
            elif link.target == name and link.source in self._rows:
                table = self._rows[link.source]
                pointing = table[link.name].is_in(dead.implode())
                if pointing.any():
                    self._rows[link.source] = table.with_columns(
                        pl.when(~pointing).then(table[link.name]).otherwise(None).alias(link.name)
                    )
        self._changed(f"rows:{name}", *self._touching(name))

    def link(self, name: str, sources, targets) -> None:
        """Set links; `name` is the link's entity and name, persons.household. A one-target link
        overwrites the source's target (a move, a new job); a link to many rows adds pairs.
        A source with no row is an error."""
        decl = self.decl.links.get(name)
        if decl is None:
            raise DataError(
                f"link {name!r} is not declared; name a link by its entity and name, such as persons.household"
            )
        sources = np.asarray(sources, dtype=np.int64)
        targets = np.asarray(targets, dtype=np.int64)
        if sources.shape != targets.shape:
            raise DataError(f"link {name}: {len(sources)} sources but {len(targets)} targets")
        if not len(sources):
            return
        key = self._entity(decl.source).key
        if decl.many:
            have = self._rows.get(decl.source)
            if have is None or not bool(pl.Series(sources).is_in(have[key].implode()).all()):
                raise DataError(f"link {name}: a source has no row in {decl.source}")
            pairs = pl.DataFrame({"source": sources, "target": targets})
            current = self._links.get(name)
            self._links[name] = _stack([pairs] if current is None else [current, pairs])
        else:
            if not _all_different(sources):
                raise DataError(f"link {name}: a source is linked twice in one call, but it allows one target")
            if decl.source not in self._rows:
                raise DataError(f"link {name}: {decl.source} has no rows, so the sources have none")
            self._put(decl.source, pl.DataFrame({key: sources, decl.name: targets}), f"link in {name}")
        self._changed(f"link:{name}")

    def unlink(self, name: str, sources) -> None:
        """Take away the links of these sources: a one-target link becomes null, and a link to
        many rows loses its pairs. A source with no row or no link is left as it is."""
        decl = self.decl.links.get(name)
        if decl is None:
            raise DataError(f"link {name!r} is not declared")
        sources = pl.Series(np.asarray(sources, dtype=np.int64))
        if decl.many:
            pairs = self._links.get(name)
            if pairs is None:
                return
            self._links[name] = pairs.filter(~pairs["source"].is_in(sources.implode()))
        else:
            rows = self._rows.get(decl.source)
            if rows is None:
                return
            key = self._entity(decl.source).key
            drop = rows[key].is_in(sources.implode())
            if not drop.any():
                return
            self._rows[decl.source] = rows.with_columns(
                pl.when(~drop).then(rows[decl.name]).otherwise(None).alias(decl.name)
            )
        self._changed(f"link:{name}")

    def publish(self, measure: str, df: pl.DataFrame) -> None:
        """A measure other packages read, such as travel.logsum by zone and purpose."""
        m = self.decl.measures.get(measure)
        if m is None:
            raise DataError(f"measure {measure!r} is not declared under publishes: in any package")
        need = ["key", *m.by, "value"]
        missing = [c for c in need if c not in df.columns]
        if missing:
            raise DataError(f"measure {measure}: columns {missing} missing")
        self._measures[measure] = df.select(need).with_columns(pl.col("key").cast(pl.Int64))
        self._changed()

    def measure(self, measure: str) -> pl.DataFrame | None:
        """The values last published (None if there are none)."""
        return self._measures.get(measure)

    # ---------------------------------------------------------------- reads
    def snapshot(self) -> "Snapshot":
        if self._snapshot is None:
            self._snapshot = Snapshot(self)
        return self._snapshot

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path, reuse: Any = None) -> None:
        """Every entity (with its one-target links as columns), many-link and measure, one parquet file each.
        Skims are inputs and are not saved. reuse (core.checkpoints.Reuse): a table the checkpoint
        before saved and a step did not replace is linked to its file, not written again."""
        folder = Path(folder)
        for kind, tables in (("entity", self._rows), ("link", self._links), ("measure", self._measures)):
            if tables:  # a folder only when it holds a table
                (folder / kind).mkdir(parents=True, exist_ok=True)
            for name, df in tables.items():
                if reuse is None:
                    df.write_parquet(folder / kind / f"{name}.parquet")
                else:
                    reuse.table(kind, name, df, folder / kind / f"{name}.parquet", f"{kind}/{name}.parquet")
        (folder / "keys.json").write_text(json.dumps(self._max_key))

    @classmethod
    def load(
        cls,
        folder: str | Path,
        decl: Declarations,
        skims: Skims | None = None,
        *,
        slice: tuple[int, int] | None = None,
        streams: RandomStreams | None = None,
        only: dict[str, set[str] | None] | None = None,
    ) -> "World":
        """A saved world. slice=(rank, blocks): only that block's households and what belongs to them
        (the world of a block that starts from a save: core.blocks); the other tables whole. only: the tables
        to read, each with the columns wanted besides its key and links (None: every column); the other tables
        are left out, as are the other columns of a table (what a step that writes a file reads)."""
        folder = Path(folder)
        world = cls(decl, skims, streams=streams)
        keep: dict[str, np.ndarray] = {}
        if slice is not None:
            from .share import share_keys

            world._slice = slice
            keep = world._share = share_keys(folder, decl, world._in_slice)
        for kind, tables in (("entity", world._rows), ("link", world._links), ("measure", world._measures)):
            for path in sorted((folder / kind).glob("*.parquet")):
                name = path.stem
                if only is not None and (kind != "entity" or name not in only):
                    continue
                lazy = pl.scan_parquet(path)
                if kind == "entity" and name in keep:
                    lazy = lazy.filter(pl.col(decl.entities[name].key).is_in(pl.Series(keep[name]).implode()))
                elif kind == "link" and name in decl.links and decl.links[name].source in keep:
                    lazy = lazy.filter(pl.col("source").is_in(pl.Series(keep[decl.links[name].source]).implode()))
                if only is not None and only[name] is not None:
                    have = lazy.collect_schema().names()
                    wanted = {decl.entities[name].key, WEIGHT, *only[name]}  # type: ignore[misc]
                    wanted |= {link.name for link in decl.one_links(name)}
                    lazy = lazy.select([c for c in have if c in wanted])
                tables[name] = lazy.collect()
        world._max_key = {k: int(v) for k, v in json.loads((folder / "keys.json").read_text()).items()}
        return world

    def memory(self) -> dict[str, int]:
        """Bytes held per table."""
        out = {f"entity:{k}": int(v.estimated_size()) for k, v in self._rows.items()}
        out.update({f"link:{k}": int(v.estimated_size()) for k, v in self._links.items()})
        out.update({f"measure:{k}": int(v.estimated_size()) for k, v in self._measures.items()})
        return out


def relations_of(decl: Declarations, chooser: str) -> dict[str, tuple[str, str]]:
    """Spec namespaces reachable from a chooser through one-target links: namespace -> (the
    entity it reaches, the path of links to it).

    Each link is a namespace (person.age from tours) and so is the target
    entity's alias where it has one; further hops chain (hh = person.household).
    """
    out: dict[str, tuple[str, str]] = {}
    frontier: list[tuple[str, str | None]] = [(chooser, None)]  # (entity, namespace that reaches it)
    seen = {chooser}
    while frontier:
        nxt: list[tuple[str, str | None]] = []
        for entity, via in frontier:
            for link in decl.one_links(entity):
                key = link.name if via is None else f"{via}.{link.name}"
                target = link.target
                names = [link.name]
                alias = decl.entities[target].alias
                if alias:
                    names.append(alias)
                for ns in names:
                    if ns not in out and ns not in _RESERVED:
                        out[ns] = (target, key)
                if target not in seen:
                    seen.add(target)
                    nxt.append((target, names[-1] if names[-1] in out and out[names[-1]][1] == key else link.name))
        frontier = nxt
    return out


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
        self._hopped: dict[tuple[str, tuple[str, ...]], pl.Series] = {}  # (entity, path's first links) -> keys there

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
        """Derived column d as an earlier snapshot worked it out, if nothing it read has changed."""
        found = self.world._derived.get((name, d))
        if found is None or (name, d) in self._building:
            return None
        stamp, skims, values = found
        same = skims is self.world.current_skims() and stamp == self.world._stamp(name, d)
        return values if same else None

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
            self._paths_together(name, [e.derived[d] for d in ready], extra)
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
            stamp = world.current_skims()
            for v in made:
                if world._wanted is None or (name, v.name) in world._wanted:
                    world._derived[name, v.name] = (world._stamp(name, v.name), stamp, v)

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
        self._paths_together(name, [source], extra)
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
        for p in sorted({p for inner in inners if inner is not None for p in cexpr.paths(inner)}):
            rows = rows.with_columns(self.path_values(related, rows, p, own=True).alias(p))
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

    def path_values(
        self, name: str, df: pl.DataFrame, path: str, table=None, indexes: dict | None = None, own: bool = False
    ) -> pl.Series:
        """Values of a link path (parcel.zone_id) aligned to the rows of df.

        `table(entity)`, when given, is the entity with the columns earlier steps
        attached (zone accessibility); the path may end at one of them. `indexes`: a dict the
        key indexes of the tables on the path are kept in, for a caller that asks for the values of
        many slices of rows (the chunks of a step), valid while the world does not change; left out, each hop
        joins the whole table. own: df holds all the rows of `name` as this snapshot does (a derived column's
        rows), so the keys a path's first links lead to are kept for the next path that starts the same."""
        hops, last = self._resolved(name, path, table)
        keys = self._walk(name, df, path, hops, indexes, own)
        target = hops[-1].target if hops else name
        t = self.columns(target, {last})
        if last not in t.columns and table is not None:
            t = table(target)
        k = self.world._entity(target).key
        if indexes is not None:
            return self._index(indexes, target, t).values(t[last], keys).alias(last)
        return pl.DataFrame({k: keys}).join(t.select(k, last), on=k, how="left", maintain_order="left")[last]

    def _resolved(self, name: str, path: str, table) -> tuple[list, str]:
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

    def paths_values(self, name: str, df: pl.DataFrame, paths: list[str], table, indexes: dict) -> list[pl.Series]:
        """`path_values` of several link paths for the same rows (the paths a chunk of a step reads), each named by
        its path. The rows of a table that a chain of links leads to are found once, however many paths go that
        way: `person.age` and `person.household.income` search the persons once, and ten `person.*` columns too."""
        keys_of: dict[tuple[str, ...], pl.Series] = {}  # a chain of links -> the keys it leads to, per row of df
        rows_of: dict[tuple[str, ...], tuple[KeyIndex, np.ndarray]] = {}  # and their rows in the table they are in

        def keys(hops: list) -> pl.Series:
            chain = tuple(h.name for h in hops)
            if chain not in keys_of:
                if len(hops) <= 1:
                    keys_of[chain] = df[hops[0].name] if hops else df[self.world._entity(name).key]
                else:
                    link = hops[-1]
                    source = self.columns(link.source, set())
                    index, at = rows(hops[:-1], link.source, source)
                    keys_of[chain] = index.take(source[link.name], at)
            return keys_of[chain]

        def rows(hops: list, target: str, t: pl.DataFrame) -> tuple[KeyIndex, np.ndarray]:
            chain = tuple(h.name for h in hops)
            index = self._index(indexes, target, t)
            held = rows_of.get(chain)
            if held is None or held[0] is not index:
                held = rows_of[chain] = (index, index.positions(keys(hops)))
            return held

        out = []
        for path in paths:
            hops, last = self._resolved(name, path, table)
            target = hops[-1].target if hops else name
            t = self.columns(target, {last})
            if last not in t.columns and table is not None:
                t = table(target)
            index, at = rows(hops, target, t)
            out.append(index.take(t[last], at).alias(path))
        return out

    def _walk(self, name: str, df: pl.DataFrame, path: str, hops: list, indexes: dict | None, own: bool) -> pl.Series:
        """The keys of the rows that a path's links lead to, for each row of df (see path_values)."""
        keys = df[hops[0].name] if hops else df[self.world._entity(name).key]
        walked = path.split(".")[:1]
        for link in hops[1:]:
            walked.append(link.name)
            memo = (name, tuple(walked))
            if own and memo in self._hopped:
                keys = self._hopped[memo]
                continue
            source_table = self.columns(link.source, set())
            k = self.world._entity(link.source).key
            if indexes is not None:
                keys = self._index(indexes, link.source, source_table).values(source_table[link.name], keys)
            else:
                keys = pl.DataFrame({k: keys}).join(
                    source_table.select(k, link.name), on=k, how="left", maintain_order="left"
                )[link.name]
            if own:
                self._hopped[memo] = keys
        return keys

    def _paths_together(self, name: str, sources: list[str], extra: dict[str, pl.Series]) -> None:
        """The link paths that formulas read, as columns of `extra` (see path_values): the paths that end at
        columns of one table, by the same links, take one join between them."""
        decl, df = self.world.decl, self._partial[name]
        groups: dict[tuple[str, ...], list[tuple[str, str]]] = {}
        for p in sorted({p for source in sources for p in cexpr.reads(source, name).paths} - extra.keys()):
            resolved = decl.resolve_path(name, p)
            if resolved is None:
                extra[p] = self.path_values(name, df, p, own=True)  # says why
                continue
            groups.setdefault(tuple(h.name for h in resolved[0]), []).append((p, resolved[1]))
        for found in groups.values():
            if len(found) == 1:
                extra[found[0][0]] = self.path_values(name, df, found[0][0], own=True)
                continue
            hops = decl.resolve_path(name, found[0][0])[0]  # type: ignore[index]
            keys = self._walk(name, df, found[0][0], hops, None, True)
            target = hops[-1].target if hops else name
            lasts = list(dict.fromkeys(last for _, last in found))
            t = self.columns(target, set(lasts))
            k = self.world._entity(target).key
            joined = pl.DataFrame({k: keys}).join(t.select(k, *lasts), on=k, how="left", maintain_order="left")
            for p, last in found:
                extra[p] = joined[last]

    def _index(self, indexes: dict, name: str, table: pl.DataFrame) -> KeyIndex:
        found = indexes.get(name)
        if found is None or found.rows != table.height:
            found = indexes[name] = KeyIndex(table, self.world._entity(name).key)
        return found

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
    ) -> DataContext:
        """A DataContext for the engine, with namespaces from the declared links.

        `table(name)` supplies every table (default: this snapshot's); a project
        passes its view, so columns a choice or step made are
        seen through links too (person.household.cars).

        `positions`: a dict the context keeps the row positions of its tables' keys in; contexts that
        share one (the chunks of a step) work out the positions in a related table once."""
        table = table or self.table
        decl = self.world.decl
        rel = self.relations(chooser)
        names = {chooser, *(t for t, _ in rel.values())}
        zones = alternatives or self.world.zones
        if zones in decl.entities:
            names.add(zones)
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
