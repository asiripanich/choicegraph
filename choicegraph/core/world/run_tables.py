"""The world: entities, links and published measures, in one state.

A run is one year, so the world holds one version of every table and no history. An
entity's stored frame has its key, its attributes, its weight and one Int64 column per
one-target link it declares (the target's key; null: no target). Links to many rows are
kept as source and target pairs. A write that changes a column makes a new frame that
shares every column it did not write, so `checkpoint` holds old frames without copying
them, and an update never moves a row.

Columns are stored narrow and computed wide (see `choicegraph.compact_columns`): an integer column takes the
smallest of Int8, Int16, Int32 and Int64 that holds its first values with room to spare, and only
widens after that; a weight of 1.0 on every row is not stored. Keys, links and real values keep
their types. Whatever hands a table to arithmetic (`Project.view`, `DataContext`, `to_polars`) widens
it first.

    world.add("firms", df)
    world.link("firms.building", firm_ids, bldg_ids)       # sets the column; a move overwrites it
    world.add_rows("firms", df, {"building": bldg_ids})    # both; the columns that df lacks start empty
    world.update("buildings", df_with_new_price)           # rows keep their place
    world.remove("persons", dead_ids)                      # also nulls and drops the links to them
    world.snapshot().table("buildings")                    # the rows with their derived columns (table_views.py)
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from ...compact_columns import WEIGHT, is_mixed, label_type, mixed_type, narrow, narrowable, stacked
from ...data import Skims
from ...errors import DataError
from ...random_draws import RandomStreams
from ..packages.declarations import HOUSEHOLDS, Declarations, EntityDecl
from ..packages.step_dependencies import ALL, Names, stored
from ..tables.join_parquet import is_empty, mixes, sort_of, stack_scan
from .block_rows import overlap, share_keys
from .skim_catalog import SkimCatalog, SkimSource
from .table_views import Snapshot

# A key made from a parent: parent * KEY_BASE + maker * KEY_ROWS + ordinal (child_keys)
KEY_BASE = 1000
KEY_ROWS = 100
_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")


def _all_different(values: np.ndarray | pl.Series) -> bool:
    """Whether no value is there twice (n_unique: several times faster than np.unique or is_duplicated on large arrays)."""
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
    return stacked(frames, rechunk=True)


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
    return current, new if current is None else new.select(current.columns)


def _same_sort(name: str, current: pl.DataFrame | None, new: pl.DataFrame) -> tuple[pl.DataFrame | None, pl.DataFrame]:
    """The stored rows and the new rows, each column with one sort of values. One that holds no value takes the type of
    the other; text beside numbers would turn the numbers into text, and is refused."""
    if current is None:
        return current, new
    for c in new.columns:
        if c not in current.columns or sort_of(current.schema[c]) == sort_of(new.schema[c]):
            continue
        if is_empty(current[c]):
            current = current.with_columns(pl.lit(None, new.schema[c]).alias(c))
        elif is_empty(new[c]):
            new = new.with_columns(pl.lit(None, current.schema[c]).alias(c))
        elif said := mixes(current[c], new[c]):
            raise DataError(f"{name}.{c} {said}; give every row the same sort of values")
    return current, new


def _nulls(name: str, like: pl.Series) -> pl.Series:
    """A column with no value, of the type and length of another."""
    return pl.Series(name, [None], like.dtype).new_from_index(0, like.len())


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


def _wider(old: pl.Series, new: pl.Series) -> pl.DataType | type[pl.DataType]:
    """The type that holds both, as stacking the two columns would give (an all-null column
    takes the other's type; an integer and a float give a float)."""
    if old.dtype == new.dtype:
        return old.dtype
    if is_mixed([old.dtype, new.dtype]):
        return mixed_type([old.min(), new.min()])
    both = [pl.DataFrame({"x": old.head(0)}), pl.DataFrame({"x": new.head(0)})]
    return pl.concat(both, how="vertical_relaxed")["x"].dtype


def _among(file: Path, key: str, keys: np.ndarray) -> pl.Expr:
    """Which rows of a saved table have one of these keys of its own."""
    if len(keys) == pl.scan_parquet(file).select(pl.len()).collect().item():
        return pl.lit(True)
    return pl.col(key).is_in(pl.Series(keys).implode())


def _asked_for(only: dict[str, set[str] | None], kind: str, name: str) -> bool:
    """Whether a load of `only` these tables and columns reads the file of a table, or of a link to many rows."""
    if kind == "entity":
        return name in only
    if kind == "measure":
        return True  # small, and a step that runs once may read one
    source, _, link = name.partition(".")
    wanted = only.get(source, set())
    return kind == "link" and (wanted is None or link in wanted)


class World:
    """The state of a run: the rows of every table, the links between them, the measures and the skims."""

    def __init__(
        self, decl: Declarations, skims: Skims | None = None, zones: str = "zones", streams: RandomStreams | None = None
    ):
        problems = decl.check()
        if problems:
            raise DataError("declarations do not fit together:\n  " + "\n  ".join(problems))
        self.decl = decl
        self.streams = streams or RandomStreams(0)
        self.skim_catalog = SkimCatalog()  # the run's skims; project.yaml's skims: fills it
        if skims is not None:
            self.use_skims(skims, zones)
        self.zones = zones
        self._rows: dict[str, pl.DataFrame] = {}
        self._links: dict[str, pl.DataFrame] = {}
        self._measures: dict[str, pl.DataFrame] = {}
        self._max_key: dict[str, int] = {}
        self._numbered: dict[str, list[np.ndarray]] | None = None  # the keys new_keys counted on to, where they matter
        self._snapshot: Snapshot | None = None
        self._skims = self.skim_catalog.copy()  # the skims that the snapshot and the derived columns kept read
        # Derived columns outlive a snapshot: each is kept until something it is worked out from is written.
        self._derived: dict[tuple[str, str], pl.Series] = {}  # (entity, column) -> values
        self._reads: dict[tuple[str, str], Names] = {}  # (entity, column) -> all it is worked out from
        self._wanted: frozenset[tuple[str, str]] | None = None  # None: keep every derived column
        self.sample_rates: dict[str, float] = {}  # table -> the share of its input rows that sample kept
        # of a survey that keeps homes aside (core.world.homes_kept_aside): how many of its homes each one that was loaded stands for
        self.homes_in_part = 1.0
        self._slice: tuple[int, int] | None = None  # (block, blocks): this world holds one share of the households
        # when loaded as one: of each save it is loaded from, table -> the keys of its rows in that share
        self._shares: list[dict[str, np.ndarray]] = []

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
        return self.streams.step(f"input.{name}").uniform(np.asarray(keys, np.int64))[:, 0]

    def normal(self, name: str, keys) -> np.ndarray:
        """Keyed standard normal draws, from two uniform ones (Box-Muller)."""
        u1, u2 = self.draw(f"{name}_a", keys), self.draw(f"{name}_b", keys)
        return np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2)

    def _in_slice(self, keys, share: tuple[int, int] | None = None) -> np.ndarray:
        """Which of these household keys belong to this world's share of the households (all of them
        when the world holds every household), or to another `share`. A household's block is its keyed draw, so it is
        the same whatever else is loaded, and in every run."""
        keys, share = np.asarray(keys, np.int64), share or self._slice
        if share is None:
            return np.ones(len(keys), dtype=bool)
        return self._block_of(keys, share[1]) == share[0]

    def _block_of(self, households: np.ndarray, blocks: int) -> np.ndarray:
        """Which of this many blocks each of these households goes to."""
        return np.minimum((self.draw("slice", households) * blocks).astype(np.int64), blocks - 1)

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
            kept = df.filter(pl.col(key).cast(pl.Int64).is_in(pl.Series(wanted, dtype=pl.Int64).implode()))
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
        wanted is dropped now, with the snapshot, which holds every column asked of it. None keeps
        every column (a world used on its own). The cache only saves work: a column that is not
        there is worked out again when asked for."""
        self._wanted = None if wanted is None else frozenset(wanted)
        if self._wanted is not None:
            self._snapshot = None
            for key in [k for k in self._derived if k not in self._wanted]:
                del self._derived[key]

    # ---------------------------------------------------------------- writes
    def _changed(self, written: Collection[tuple[str, str]] = ()) -> None:
        """written: the columns and links written, as (table, name), and (table, ALL) for a table that gained or lost
        rows, or ("skims", ALL). Name everything written: derived columns that read none of it are kept."""
        self._snapshot = None
        for at in list(self._derived):
            if any(read in written or (read[0], ALL) in written for read in self._reads[at]):
                del self._derived[at]

    def _kept(self, name: str, d: str, by: Snapshot) -> pl.Series | None:
        """Derived column d of an entity as an earlier snapshot worked it out, if nothing it reads has changed. None for
        a snapshot from before the last write: what is kept holds for the tables as they are now."""
        return self._derived.get((name, d)) if by is self._snapshot else None

    def _keep(self, name: str, values: pl.Series, by: Snapshot) -> None:
        """Keep a derived column for the snapshots after the one it was worked out by, unless that one is from before
        the last write."""
        at = (name, values.name)
        if by is not self._snapshot or not (self._wanted is None or at in self._wanted):
            return
        if at not in self._reads:
            self._reads[at] = stored(self.decl, {at})
        self._derived[at] = values

    def _hold(self, name: str, df: pl.DataFrame) -> None:
        """Take these values for derived columns of an entity, as if they had been worked out so: df has the key and the
        columns. They stand until something a column is worked out from is written, as any kept column does. For looking
        at a step apart from an error in a column before it."""
        e, columns = self._entity(name), [c for c in df.columns if c in self._entity(name).derived]
        aligned = self._rows[name].select(e.key).join(df, on=e.key, how="left", maintain_order="left")
        self._changed({(name, c) for c in columns})
        for c in columns:
            self._reads.setdefault((name, c), stored(self.decl, {(name, c)}))
            self._derived[name, c] = aligned[c]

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
        self._check_keys(name, df[e.key])
        df = df.with_columns(pl.col(e.key).cast(pl.Int64))
        return df.with_columns(narrow(df[c]) for c in df.columns if c != e.key and narrowable(df[c].dtype))

    def _check_keys(self, name: str, keys: pl.Series) -> None:
        """Raise DataError when a key is there twice."""
        if not _all_different(keys):
            raise DataError(f"{name}: key {keys.name!r} has duplicates")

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
        if current is not None and current.height and df.height:
            again = current.filter(pl.col(e.key).is_in(df[e.key].implode()))
            if again.height:
                self.remove(name, again[e.key].to_numpy())
                current = self._rows[name]
        current, df = _same_sort(name, current, df)
        current, df = _same_weight(current, df)
        current, df = _same_labels(current, df)
        self._rows[name] = _stack([df] if current is None else [current, df])
        if df.height:
            self._max_key[name] = max(self._max_key.get(name, 0), int(df[e.key].max()))
        self._changed(self._rows_of(name))

    def add_rows(self, name: str, rows: pl.DataFrame, links: Mapping[str, Any] | None = None) -> None:
        """New entities with their links, as `add` and `link` make them. A declared column that rows does not have
        starts empty, for a later step to fill. links: by the name of a link to one row, the key each row is linked
        to, in the order of rows; null: no link."""
        e = self._entity(name)
        empty = [a for a, c in e.attrs.items() if a not in rows.columns and c.draw is None]  # add makes the draws
        self.add(name, rows.with_columns(pl.lit(None).alias(a) for a in empty))
        for link, targets in (links or {}).items():
            targets = pl.Series(targets)
            linked = targets.is_not_null()
            self.link(f"{name}.{link}", rows[e.key].filter(linked), targets.filter(linked))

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
            keys = np.arange(n, dtype=np.int64) + self._max_key.get(name, 0) + 1
            if self._numbered is not None:
                self._numbered.setdefault(name, []).append(keys)
            return keys
        keys = child_keys(parents, ordinals, maker, where=name)
        if n is not None and n != len(keys):
            raise DataError(f"{name}: new_keys was asked for {n} keys and given {len(keys)} parents")
        return keys

    def _keys_there(self, name: str, keys: np.ndarray) -> np.ndarray:
        """Those of the keys that rows of the table have."""
        rows = self._rows.get(name)
        if rows is None or not len(keys) or int(keys.min()) > self._max_key.get(name, 0):
            return keys[:0]
        return keys[pl.Series(keys).is_in(rows[self._entity(name).key].implode()).to_numpy()]

    def _rows_of(self, name: str) -> Names:
        """What changes when an entity gains or loses rows: all of it, and the links to it."""
        return {(name, ALL), *((k.source, k.name) for k in self.decl.links.values() if k.target == name)}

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
            if sort_of(old.dtype) != sort_of(fresh.dtype):  # text where numbers were, in every row or not at all
                left = old.head(0) if aligned else old.filter(~hit)
                if said := mixes(left, fresh):
                    raise DataError(f"{name}.{c} {said}; give every row the same sort of values")
                if is_empty(fresh):
                    fresh = _nulls(c, old)
                elif is_empty(left):
                    old = _nulls(c, fresh)
            if is_empty(old) and c not in links and narrowable(fresh.dtype):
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
        self._changed({(name, c) for c in df.columns if c != e.key})

    def _no_for_blanks(self, name: str, column: str) -> None:
        """False in the rows with no value, of a column of true and false (or of 0 and 1, or with no value at all)."""
        rows = self._rows.get(name)
        if rows is None or not rows[column].has_nulls():
            return
        held = rows[column]
        if held.dtype != pl.Boolean and not held.dtype.is_numeric() and not is_empty(held):
            return  # text that an input put there: no False belongs in it
        key = self._entity(name).key
        self.update(name, rows.filter(held.is_null()).select(key, pl.lit(False).alias(column)))

    def remove(self, name: str, keys) -> None:
        """Remove entities (a death, a demolition) and every link that touches them: the links
        to them from other rows become null, and pairs of links to many rows go."""
        self._remove(name, keys)

    def _remove(self, name: str, keys, unlink: bool = True) -> None:
        """unlink: False for rows that another process holds, where the links to them lead."""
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
        if unlink:
            self._unlink_from(name, dead)
        for lname, link in self.decl.links.items():
            pairs = self._links.get(lname) if link.many and link.source == name else None
            if pairs is not None and (drop := pairs["source"].is_in(dead.implode())).any():
                self._links[lname] = pairs.filter(~drop)
        self._changed(self._rows_of(name))

    def _unlink_from(self, name: str, keys: pl.Series) -> None:
        """Take away every link to these rows of an entity, which need not be there: a one-target link becomes null, and
        pairs of a link to many rows go."""
        if not len(keys):
            return
        for lname, link in self.decl.links.items():
            if link.target != name:
                continue
            if link.many:
                pairs = self._links.get(lname)
                if pairs is not None and (drop := pairs["target"].is_in(keys.implode())).any():
                    self._links[lname] = pairs.filter(~drop)
            elif link.source in self._rows:
                table = self._rows[link.source]
                pointing = table[link.name].is_in(keys.implode())
                if pointing.any():
                    self._rows[link.source] = table.with_columns(
                        pl.when(~pointing).then(table[link.name]).otherwise(None).alias(link.name)
                    )
        self._changed({(link.source, link.name) for link in self.decl.links.values() if link.target == name})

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
        self._changed({(decl.source, decl.name)})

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
        self._changed({(decl.source, decl.name)})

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

    def _take_measures(self, folder: Path) -> None:
        """The measures of the world saved in `folder` (`save`), in place of those published here."""
        self._measures.update({f.stem: pl.read_parquet(f) for f in sorted((folder / "measure").glob("*.parquet"))})
        self._changed()

    # ---------------------------------------------------------------- reads
    def _size(self, name: str) -> int:
        """How many rows a table has; 0 while it has none."""
        return self._rows[name].height if name in self._rows else 0

    def snapshot(self) -> Snapshot:
        """The tables as they stand: the same snapshot until a table is written or models read other skims."""
        if not self._skims.same_as(self.skim_catalog):
            self._skims = self.skim_catalog.copy()
            self._changed({("skims", ALL)})
        if self._snapshot is None:
            self._snapshot = Snapshot(self)
        return self._snapshot

    def _part(self, rows: dict[str, np.ndarray], links: dict[str, np.ndarray]) -> World:
        """This world with only the rows and the pairs of links to many rows that these masks keep, to read from: what
        they do not name is shared, and derived columns are worked out for its rows alone and not kept."""

        def kept(tables: dict[str, pl.DataFrame], masks: dict[str, np.ndarray]) -> dict[str, pl.DataFrame]:
            return {n: df.filter(pl.Series(masks[n])) if n in masks else df for n, df in tables.items()}

        world = copy.copy(self)
        world._rows, world._links = kept(self._rows, rows), kept(self._links, links)
        world._snapshot, world._derived = None, {}
        world._wanted = frozenset()
        return world

    def _copy(self) -> World:
        """This world to write to: this one stays as it is. No table is ever changed in place, so the tables are shared,
        with the derived columns worked out so far."""
        world = copy.copy(self)
        world._rows, world._links, world._measures = dict(self._rows), dict(self._links), dict(self._measures)
        world._max_key, world._derived = dict(self._max_key), dict(self._derived)
        return world

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path, reuse: Any = None) -> None:
        """Every entity (with its one-target links as columns), many-link and measure, one parquet file each.
        Skims are inputs and are not saved. reuse (core.saved.checkpoints.Reuse): a table the checkpoint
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
        (folder / "keys.json").write_text(json.dumps(self._max_key), encoding="utf-8")

    @classmethod
    def load(
        cls,
        folder: str | Path,
        decl: Declarations,
        skims: Skims | None = None,
        *,
        slice: tuple[int, int] | None = None,
        saves: Sequence[Path] = (),
        households: Collection[int] | None = None,
        streams: RandomStreams | None = None,
        only: dict[str, set[str] | None] | None = None,
        links: bool = True,
    ) -> "World":
        """A saved world. slice=(rank, blocks): only that block's households and what belongs to them, and in the first
        block what belongs to no household; the other tables whole. saves: the folders of the worlds that hold a share of
        the households each, when there are several, to read in place of `folder`: those that hold some of the block's
        (core.world.block_rows), and without a slice every one. households: only the households with these keys and what
        belongs to them (to look at one: core.explain). only: the tables
        to read, each with the columns wanted besides its key and links to one row (None: every column); the other tables
        are left out, as are the other columns of a table (what a step that writes a file reads). A link to many rows is
        read when it is among the columns wanted (`step_dependencies.stored` names it for a column that counts over it). links: False
        leaves out the links to one row that are not among them either."""
        world = cls(decl, skims, streams=streams)
        world._slice, share = slice, slice or (0, 1)
        folders = [Path(saves[k]) for k in overlap(*share, len(saves))] if saves else [Path(folder)]
        if households is not None:  # as a block that is not the first, which has the rows of no household too
            wanted = list(households)
            world._shares = [share_keys(folders[0], decl, lambda keys, _: np.isin(keys, wanted), (1, 2))]
        elif slice is not None or len(folders) > 1:
            world._shares = [share_keys(f, decl, world._in_slice, share, [Path(s) for s in saves]) for f in folders]
        keep = world._shares or [{}]
        divided = set().union(*keep)
        for kind, tables in (("entity", world._rows), ("link", world._links), ("measure", world._measures)):
            for name in sorted({path.stem for f in folders for path in (f / kind).glob("*.parquet")}):
                if only is not None and not _asked_for(only, kind, name):
                    continue
                # a block that made no joint tour has no such table
                files = [(path, k) for f, k in zip(folders, keep) if (path := f / kind / f"{name}.parquet").exists()]
                if kind == "entity" and name in divided:
                    key = decl.entities[name].key
                    lazy = stack_scan(
                        [path for path, _ in files], name, rows=[_among(p, key, k[name]) for p, k in files]
                    )
                elif kind == "link" and name in decl.links and (source := decl.links[name].source) in divided:
                    of = [
                        pl.col("source").is_in(pl.Series(k.get(source, []), dtype=pl.Int64).implode()) for _, k in files
                    ]
                    lazy = stack_scan([path for path, _ in files], name, rows=of)
                else:  # every save has the whole of it
                    lazy = pl.scan_parquet(files[0][0])
                if only is not None and kind == "entity" and only[name] is not None:
                    have = lazy.collect_schema().names()
                    asked = {decl.entities[name].key, WEIGHT, *only[name]}  # type: ignore[misc]
                    asked |= {link.name for link in decl.one_links(name)} if links else set()
                    lazy = lazy.select([c for c in have if c in asked])
                tables[name] = lazy.collect()
        for f in folders:
            for name, last in json.loads((f / "keys.json").read_bytes()).items():
                world._max_key[name] = max(world._max_key.get(name, 0), int(last))
        return world

    def _borrow(self, other: "World") -> None:
        """Have the tables of another world beside its own, the same rows and not a copy: to be read only."""
        self._rows, self._links = {**other._rows, **self._rows}, {**other._links, **self._links}

    def memory(self) -> dict[str, int]:
        """Bytes held per table."""
        out = {f"entity:{k}": int(v.estimated_size()) for k, v in self._rows.items()}
        out.update({f"link:{k}": int(v.estimated_size()) for k, v in self._links.items()})
        out.update({f"measure:{k}": int(v.estimated_size()) for k, v in self._measures.items()})
        return out
