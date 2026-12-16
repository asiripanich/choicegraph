"""The world: entities, links and published measures, all dated.

Time is a column. Every entity row is a version valid from one year
(inclusive) to another (exclusive), and so is every link. A snapshot for a
year is the set of versions valid in that year, so a 2026 travel run reads the
2026 population the demographic model wrote, and nothing is rewritten in
place: a move is a closed link plus a new one, a rent rise is a new version of
the building row. Only changed rows are stored, which keeps a 15-year run
close to the size of one year.

    world.add("firms", df, year=2026)
    world.link("firms.building", firm_ids, bldg_ids, year=2026)   # closes the old link
    world.update("buildings", df_with_new_price, year=2031)
    world.remove("persons", dead_ids, year=2031)              # also ends their links
    snap = world.snapshot(2031)
    snap.table("buildings")     # attrs + links as columns + derived attrs, as of 2031
    snap.context("tours")       # a DataContext for the choice engine
"""

from __future__ import annotations

import ast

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
from ..rng import RandomStreams
from ..spec import NAMESPACES, PARAM
from . import expr as cexpr
from .catalog import EVERY_YEAR, SkimCatalog, SkimSource
from .decl import WEIGHT, Declarations

FOREVER = 2**31 - 1
# A key made from a parent: parent * KEY_BASE + maker * KEY_ROWS + ordinal (child_keys)
KEY_BASE = 1000
KEY_ROWS = 100
_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")
_FROM, _TO = "_from", "_to"
_RESERVED = (NAMESPACES - {"person", "hh"}) | {PARAM}  # person and hh are ordinary names here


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
    if len(np.unique(keys)) != len(keys):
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


def _drop_never_valid(df: pl.DataFrame) -> pl.DataFrame:
    """Without the versions closed in the year they began (_to == _from): valid in no year, so
    never read. A table with none comes back as it was, so a view of it need not filter."""
    return df.filter(pl.col(_FROM) < pl.col(_TO))


class World:
    def __init__(
        self, decl: Declarations, skims: Skims | None = None, zones: str = "zones", streams: RandomStreams | None = None
    ):
        problems = decl.check()
        if problems:
            raise DataError("declarations do not fit together:\n  " + "\n  ".join(problems))
        self.decl = decl
        self._streams = streams or RandomStreams(0)
        self.skim_catalog = SkimCatalog()  # year -> skims; project.yaml's skims: fills it
        if skims is not None:
            self.use_skims(skims, zones)
        self.zones = zones
        self._rows: dict[str, pl.DataFrame] = {}
        self._links: dict[str, pl.DataFrame] = {}
        self._measures: dict[str, pl.DataFrame] = {}
        self._max_key: dict[str, int] = {}
        self._snapshots: dict[int, Snapshot] = {}
        # Derived columns outlive a snapshot: each is kept with the version of every table
        # column and link it read, and worked out again only when one of those has changed.
        self._versions: dict[str, int] = {}
        self._derived: dict[tuple[str, str], tuple] = {}  # (entity, column) -> year, stamp, skims, values
        self._reads: dict[tuple[str, str], frozenset[str]] = {}
        self._wanted: frozenset[tuple[str, str]] | None = None  # None: keep every derived column
        self.sample_rates: dict[str, float] = {}  # table -> the share of its input rows that sample kept

    # ---------------------------------------------------------------- skims
    def use_skims(self, skims: Skims, zones: str = "zones", year: int | None = EVERY_YEAR) -> None:
        """Add skims held in memory to the catalog, for `year` and the years after it
        up to the next entry (no year: every year that has no entry of its own). An
        input adapter that builds its skims calls this; stores on disk go under
        skims: in project.yaml instead."""
        self.skim_catalog.add(year, SkimSource(skims=skims))
        self.zones = zones

    def skims_for(self, year: int) -> Skims | None:
        """The skims a model reads in `year`: the catalog's latest entry at or before it."""
        return self.skim_catalog.for_year(year)

    @property
    def skims(self):
        raise DataError(
            "skims are not read through the world: a model reads them through od./do. terms in "
            "its spec, and a python step through step.skims, after naming them under skims: "
            "in package.yaml"
        )

    # ---------------------------------------------------------------- random inputs
    def draw(self, name: str, keys) -> np.ndarray:
        """Keyed uniform draws for an input adapter (a random input, like a value of
        time drawn per household). Each key's draw depends only on the project's seed,
        the name and the key, so dropping or adding rows changes no one else's draw."""
        return self._streams.step(f"input.{name}").uniform(np.asarray(keys, np.int64))[:, 0]

    def sample(self, name: str, df: pl.DataFrame, which) -> pl.DataFrame:
        """The rows of an input table that a run uses, for an input adapter:

            hh = world.sample("households", hh, households)   # the project's option

        which: None or all (every row); a number (that many rows at random); a share such
        as 10%; or a list of keys (those rows). The rows drawn depend on the project's
        seed and their keys alone, not on the file's order, and a bigger sample holds
        every row of a smaller one. Rows keep the order of df.

        A random sample's share of df is kept in sample_rates, and od_matrices divides by
        it. Rows picked by key stand for themselves: their rate is 1."""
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
    def checkpoint(self) -> tuple[dict, dict, dict]:
        """The rows, links and last keys as they stand, for restore. Frames are never
        changed in place, so this copies no data."""
        return dict(self._rows), dict(self._links), dict(self._max_key)

    def restore(self, checkpoint: tuple[dict, dict, dict]) -> None:
        """Back to a checkpoint, as if nothing had been added, updated, linked or removed
        since. Measures and skims stay: a loop's next iteration reads the last one's."""
        rows, links, keys = checkpoint
        self._rows, self._links, self._max_key = dict(rows), dict(links), dict(keys)
        self._derived.clear()  # any column may differ now
        self._changed()

    def keep_derived(self, wanted: Iterable[tuple[str, str]] | None) -> None:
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
        self._snapshots.clear()
        for w in what:
            self._versions[w] = self._versions.get(w, 0) + 1

    def derived_reads(self, name: str, d: str) -> frozenset[str]:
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
        return tuple(self._versions.get(r, 0) for r in sorted(self.derived_reads(name, d)))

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
        return df.with_columns(pl.col(e.key).cast(pl.Int64))

    def add(self, name: str, df: pl.DataFrame, year: int) -> None:
        """New entities, valid from `year`. Rows added again in the year they were first
        added replace the earlier ones, with their links: a step that runs again in a year
        (a loop's next iteration, a re-run) makes the same rows with the same keys."""
        e = self._entity(name)
        df = self._conform(name, df, partial=False)
        current = self._rows.get(name)
        if current is not None:
            alive = current.filter((pl.col(_TO) > year) & pl.col(e.key).is_in(df[e.key].implode()))
            older = alive.filter(pl.col(_FROM) < year)
            if older.height:
                raise DataError(f"{name}: {older.height} keys already exist, e.g. {older[e.key][:3].to_list()}")
            if alive.height:
                self.remove(name, alive[e.key].to_numpy(), year)
                current = self._rows[name]
        rows = df.with_columns(pl.lit(year, pl.Int32).alias(_FROM), pl.lit(FOREVER, pl.Int32).alias(_TO))
        self._rows[name] = _stack([rows] if current is None else [current, rows])
        if df.height:
            self._max_key[name] = max(self._max_key.get(name, 0), int(df[e.key].max()))
        self._changed(f"rows:{name}")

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

    def update(self, name: str, df: pl.DataFrame, year: int) -> None:
        """New versions of existing entities from `year`; columns not in df keep their values."""
        e = self._entity(name)
        df = self._conform(name, df, partial=True)
        if not df.height and name not in self._rows:
            return  # a model with no choosers, over a table nothing was ever added to
        rows = self._rows[name]
        keys = df[e.key].implode()
        active = (pl.col(_FROM) <= year) & (pl.col(_TO) > year) & pl.col(e.key).is_in(keys)
        current = rows.filter(active)
        if current.height != df.height:
            raise DataError(f"{name}: {df.height - current.height} keys to update are not alive in {year}")
        new = current.drop([c for c in df.columns if c != e.key]).join(df, on=e.key, how="left")
        new = new.select(rows.columns).with_columns(pl.lit(year, pl.Int32).alias(_FROM))
        # close the old versions; a version that started this year is replaced instead
        rows = rows.filter(~(active & (pl.col(_FROM) == year)))
        rows = rows.with_columns(pl.when(active).then(pl.lit(year, pl.Int32)).otherwise(pl.col(_TO)).alias(_TO))
        before = self._rows[name][e.key]
        self._rows[name] = _stack([rows, new])
        moved = [] if before.equals(self._rows[name][e.key]) else [f"rows:{name}"]  # rows changed or changed order
        self._changed(*(f"{name}.{c}" for c in df.columns if c != e.key), *moved)

    def remove(self, name: str, keys, year: int) -> None:
        """End entities (a death, a demolition) and every link that touches them."""
        e = self._entity(name)
        keys = pl.Series(np.asarray(keys, dtype=np.int64)).implode()
        rows = self._rows[name]
        active = (pl.col(_TO) > year) & pl.col(e.key).is_in(keys)
        self._rows[name] = _drop_never_valid(
            rows.with_columns(pl.when(active).then(pl.lit(year, pl.Int32)).otherwise(pl.col(_TO)).alias(_TO))
        )
        for lname, link in self.decl.links.items():
            if lname not in self._links:
                continue
            cond = None
            if link.source == name:
                cond = pl.col("source").is_in(keys)
            if link.target == name:
                t = pl.col("target").is_in(keys)
                cond = t if cond is None else (cond | t)
            if cond is not None:
                lf = self._links[lname]
                self._links[lname] = _drop_never_valid(
                    lf.with_columns(
                        pl.when(cond & (pl.col(_TO) > year))
                        .then(pl.lit(year, pl.Int32))
                        .otherwise(pl.col(_TO))
                        .alias(_TO)
                    )
                )
        self._changed(
            f"rows:{name}", *(f"link:{n}" for n, k in self.decl.links.items() if name in (k.source, k.target))
        )

    def link(self, name: str, sources, targets, year: int) -> None:
        """Start links from `year`; `name` is the link's entity and name, persons.household.
        For a one-target link the source's current link is closed first (a move, a new job)."""
        decl = self.decl.links.get(name)
        if decl is None:
            raise DataError(
                f"link {name!r} is not declared; name a link by its entity and name, such as persons.household"
            )
        sources = np.asarray(sources, dtype=np.int64)
        targets = np.asarray(targets, dtype=np.int64)
        if sources.shape != targets.shape:
            raise DataError(f"link {name}: {len(sources)} sources but {len(targets)} targets")
        current = self._links.get(name)
        if not decl.many:
            if len(np.unique(sources)) != len(sources):
                raise DataError(f"link {name}: a source is linked twice in one call, but it allows one target")
            if current is not None:
                src = pl.Series(sources).implode()
                open_ = (pl.col(_TO) > year) & pl.col("source").is_in(src)
                if not decl.dated and current.filter(open_ & (pl.col(_FROM) < year)).height:
                    raise DataError(
                        f"link {name} is not dated, so it cannot change after it is set; declare it with dated: true"
                    )
                current = current.filter(~(open_ & (pl.col(_FROM) == year)))
                current = current.with_columns(
                    pl.when(open_).then(pl.lit(year, pl.Int32)).otherwise(pl.col(_TO)).alias(_TO)
                )
        new = pl.DataFrame(
            {
                "source": sources,
                "target": targets,
                _FROM: np.full(len(sources), year, np.int32),
                _TO: np.full(len(sources), FOREVER, np.int32),
            }
        )
        self._links[name] = _stack([new] if current is None else [current, new])
        self._changed(f"link:{name}")

    def unlink(self, name: str, sources, year: int) -> None:
        if name not in self._links:
            return
        src = pl.Series(np.asarray(sources, dtype=np.int64)).implode()
        lf = self._links[name]
        self._links[name] = _drop_never_valid(
            lf.with_columns(
                pl.when((pl.col(_TO) > year) & pl.col("source").is_in(src))
                .then(pl.lit(year, pl.Int32))
                .otherwise(pl.col(_TO))
                .alias(_TO)
            )
        )
        self._changed(f"link:{name}")

    def publish(self, measure: str, df: pl.DataFrame, year: int) -> None:
        """A measure other packages read, such as travel.logsum by zone and purpose."""
        m = self.decl.measures.get(measure)
        if m is None:
            raise DataError(f"measure {measure!r} is not declared under publishes: in any package")
        need = ["key", *m.by, "value"]
        missing = [c for c in need if c not in df.columns]
        if missing:
            raise DataError(f"measure {measure}: columns {missing} missing")
        df = df.select(need).with_columns(pl.lit(year, pl.Int32).alias("_year"), pl.col("key").cast(pl.Int64))
        old = self._measures.get(measure)
        if old is not None:
            old = old.filter(pl.col("_year") != year)
        self._measures[measure] = df if old is None else pl.concat([old, df], how="vertical_relaxed")
        self._changed()

    def measure(self, measure: str, year: int) -> pl.DataFrame | None:
        """The latest values published in or before `year` (None if there are none)."""
        df = self._measures.get(measure)
        if df is None:
            return None
        df = df.filter(pl.col("_year") <= year)
        if not df.height:
            return None
        return df.filter(pl.col("_year") == df["_year"].max())

    # ---------------------------------------------------------------- reads
    def snapshot(self, year: int) -> "Snapshot":
        snap = self._snapshots.get(year)
        if snap is None:
            snap = self._snapshots[year] = Snapshot(self, year)
        return snap

    def history(self, name: str) -> pl.DataFrame:
        """Every version of an entity, with its _from and _to years."""
        return self._rows[name]

    def link_history(self, name: str) -> pl.DataFrame:
        return self._links.get(
            name, pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64, _FROM: pl.Int32, _TO: pl.Int32})
        )

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path, reuse: Any = None) -> None:
        """Every version of every entity, link and measure, one parquet file each.
        Skims are inputs and are not saved. reuse (core.checkpoints.Reuse): a table the checkpoint
        before saved and a step did not replace is linked to its file, not written again."""
        folder = Path(folder)
        for kind, tables in (("entity", self._rows), ("link", self._links), ("measure", self._measures)):
            (folder / kind).mkdir(parents=True, exist_ok=True)
            for name, df in tables.items():
                if reuse is None:
                    df.write_parquet(folder / kind / f"{name}.parquet")
                else:
                    reuse.table(kind, name, df, folder / kind / f"{name}.parquet", f"{kind}/{name}.parquet")
        (folder / "keys.json").write_text(json.dumps(self._max_key))

    @classmethod
    def load(cls, folder: str | Path, decl: Declarations, skims: Skims | None = None) -> "World":
        folder = Path(folder)
        world = cls(decl, skims)
        for kind, tables in (("entity", world._rows), ("link", world._links), ("measure", world._measures)):
            for path in sorted((folder / kind).glob("*.parquet")):
                tables[path.stem] = pl.read_parquet(path)
        world._max_key = {k: int(v) for k, v in json.loads((folder / "keys.json").read_text()).items()}
        return world

    def memory(self) -> dict[str, int]:
        """Bytes held per table: versions are stored once, not per year."""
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


@dataclass
class Snapshot:
    world: World
    year: int

    def __post_init__(self) -> None:
        self._tables: dict[str, pl.DataFrame] = {}
        self._partial: dict[str, pl.DataFrame] = {}  # derived columns worked out so far
        self._counted: dict[tuple[str, str], pl.Series] = {}  # (entity, aggregate's text): worked out together
        self._building: set[tuple[str, str]] = set()  # (entity, derived column) being worked out

    def _active(self, df: pl.DataFrame) -> pl.DataFrame:
        """The versions valid in this year, without their years. Where every version is (a run
        of one year), the view is the stored columns themselves: nothing is filtered or copied."""
        if df.height and cast(int, df[_FROM].max()) <= self.year < cast(int, df[_TO].min()):
            return df.drop(_FROM, _TO)
        return df.filter((pl.col(_FROM) <= self.year) & (pl.col(_TO) > self.year)).drop(_FROM, _TO)

    def links(self, name: str) -> pl.DataFrame:
        return self._active(self.world.link_history(name))

    def raw(self, name: str) -> pl.DataFrame:
        """The entity's live rows; before any row is added, its columns have no type yet, so
        formulas over them (count(vehicles, body == 'Van')) work on strings and numbers alike."""
        if name not in self.world._rows:
            e = self.world._entity(name)
            return pl.DataFrame(schema={e.key: pl.Int64, **{a: pl.Null for a in e.attrs}, WEIGHT: pl.Float64})
        return self._active(self.world._rows[name])

    def table(self, name: str) -> pl.DataFrame:
        """Attributes, one-target links as columns (the target key) and derived attributes."""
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
            df = self.raw(name)
            for link in self.world.decl.one_links(name):
                lf = self.links(link.id).select(pl.col("source").alias(e.key), pl.col("target").alias(link.name))
                df = df.join(lf, on=e.key, how="left", maintain_order="left")
            self._partial[name] = df
        have = set(self._partial[name].columns)
        kept = [k for d in sorted(set(need) & set(e.derived) - have) if (k := self._kept(name, d)) is not None]
        if kept:
            self._partial[name] = self._partial[name].with_columns(kept)
        for d in sorted(set(need) & set(e.derived)):
            self._derive(name, d)
        return self._partial[name]

    def _kept(self, name: str, d: str) -> pl.Series | None:
        """Derived column d as an earlier snapshot worked it out, if nothing it read has changed."""
        found = self.world._derived.get((name, d))
        if found is None or (name, d) in self._building:
            return None
        year, stamp, skims, values = found
        same = year == self.year and skims is self.world.skims_for(self.year) and stamp == self.world._stamp(name, d)
        return values if same else None

    def _derive(self, name: str, d: str) -> None:
        """Add derived column d (and the derived columns it reads) to the entity's partial table."""
        if d in self._partial[name].columns:
            return
        kept = self._kept(name, d)
        if kept is not None:
            self._partial[name] = self._partial[name].with_columns(kept)
            return
        if (name, d) in self._building:
            raise DataError(f"{name}: derived attribute {d!r} depends on itself in a loop")
        self._building.add((name, d))
        try:
            values = self.formula(name, self.world._entity(name).derived[d])
            self._partial[name] = self._partial[name].with_columns(values.alias(d))
            world = self.world
            if world._wanted is None or (name, d) in world._wanted:
                world._derived[name, d] = (
                    self.year,
                    world._stamp(name, d),
                    world.skims_for(self.year),
                    values.alias(d),
                )
        finally:
            self._building.discard((name, d))

    def formula(self, name: str, source: str) -> pl.Series:
        """A formula's value for every row of raw(name), working out the derived columns it reads."""
        e = self.world._entity(name)
        tree = cexpr.parse(source, name)
        self.columns(name, cexpr.names(tree) & set(e.derived))
        df = self._partial[name]
        for agg in cexpr.aggregates(tree):
            col = ast.unparse(agg)
            if col not in df.columns:
                if (name, col) not in self._counted:
                    self._aggregate_with_others(name, agg)
                df = df.with_columns(self._counted[name, col].alias(col))
        for p in sorted(cexpr.paths(tree)):
            df = df.with_columns(self.path_values(name, df, p).alias(p))
        value = cexpr.to_polars(tree, self.year, self.world.skims_for(self.year))
        return df.with_columns(value.alias("_value"))["_value"]

    def _aggregate_with_others(self, name: str, agg: ast.Call) -> None:
        """Work out an aggregate of a derived column of `name`, and with it every other
        aggregate over the same related rows that the entity's derived columns hold and
        that reads only columns those rows already have. A household with forty counts of
        its members (count(members, age < 18)) then joins and groups its persons once,
        not forty times. An aggregate that reads a link path, or a derived column not
        worked out yet, waits for its own turn, so no column is worked out early."""
        e, decl = self.world._entity(name), self.world.decl
        over = agg.args[0].id  # type: ignore[attr-defined]
        related = decl.rows_of(name, over)[1]
        inner = agg.args[1] if len(agg.args) > 1 else None
        need = set() if inner is None else cexpr.names(inner) | {q.split(".")[0] for q in cexpr.paths(inner)}
        have = set(self.columns(related, need).columns)
        found = {ast.unparse(agg): agg}
        for source in e.derived.values():
            for other in cexpr.aggregates(cexpr.parse(source, name)):
                text = ast.unparse(other)
                if text in found or (name, text) in self._counted or not other.args:
                    continue
                if not isinstance(other.args[0], ast.Name) or other.args[0].id != over:
                    continue
                reads = other.args[1] if len(other.args) > 1 else None
                if reads is None or not (cexpr.paths(reads) or cexpr.aggregates(reads) or cexpr.names(reads) - have):
                    found[text] = other
        values = self._aggregates(name, self._partial[name], list(found.values()))
        self._counted.update({(name, text): v for text, v in zip(found, values, strict=True)})

    def _aggregates(self, name: str, df: pl.DataFrame, aggs: list) -> list[pl.Series]:
        """Aggregates over the same related rows (the same first argument), each aligned to
        the rows of df: the related rows are joined and grouped once for all of them."""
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
        else:  # related rows point here (back:)
            pairs = rows.select(pl.col(rkey), pl.col(link.name).alias("_owner"))
        for p in sorted({p for inner in inners if inner is not None for p in cexpr.paths(inner)}):
            rows = rows.with_columns(self.path_values(related, rows, p).alias(p))
        skims = self.world.skims_for(self.year)
        rows = rows.select(
            rkey,
            *[
                (pl.lit(True) if inner is None else cexpr.to_polars(inner, self.year, skims)).alias(f"_v{i}")
                for i, inner in enumerate(inners)
            ],
        )
        joined = pairs.join(rows, on=rkey, how="inner")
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

    def path_values(self, name: str, df: pl.DataFrame, path: str, table=None) -> pl.Series:
        """Values of a link path (parcel.zone_id) aligned to the rows of df.

        `table(entity)`, when given, is the entity with the columns earlier steps this
        year attached (zone accessibility); the path may end at one of them."""
        decl, made = self.world.decl, None
        if table is not None:
            current: str | None = name
            for p in path.split(".")[:-1]:
                link = decl.link(current, p) if current else None
                current = link.target if link is not None and not link.many else None
            if current in decl.entities:
                made = {current: set(table(current).columns)}
        resolved = decl.resolve_path(name, path, made)
        if resolved is None:
            raise DataError(f"{name}: link path {path!r} does not resolve")
        hops, last = resolved
        keys = df[hops[0].name] if hops else df[self.world._entity(name).key]
        for link in hops[1:]:
            source_table = self.columns(link.source, set())
            k = self.world._entity(link.source).key
            keys = pl.DataFrame({k: keys}).join(
                source_table.select(k, link.name), on=k, how="left", maintain_order="left"
            )[link.name]
        target = hops[-1].target if hops else name
        t = self.columns(target, {last})
        if last not in t.columns and table is not None:
            t = table(target)
        k = self.world._entity(target).key
        return pl.DataFrame({k: keys}).join(t.select(k, last), on=k, how="left", maintain_order="left")[last]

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
    ) -> DataContext:
        """A DataContext for the engine, with namespaces from the declared links.

        `table(name)` supplies every table (default: this snapshot's); a project
        passes its year view, so columns a choice or step made this year are
        seen through links too (person.household.cars)."""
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
            tables, ids, cast("dict[str, tuple[str, str] | str]", rel), self.world.skims_for(self.year), zones
        )
