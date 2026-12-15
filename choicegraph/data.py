"""Data processing layer (Polars).

Turns raw inputs into validated, model-ready tables and exposes them to the
engine through a read-only DataContext. Knows nothing about choice models.

* Schema / Column  : the contract each table must meet, including dtypes
* DerivedRegistry  : derived variables as Polars expressions; inputs are read
                     from the expression itself
* Skims            : dense OD matrices keyed by (name, period); memory-mappable
* DataContext      : tables + ID columns + relations + skims

Tables are Polars DataFrames with an explicit ID column (no row index). The
engine pulls numeric columns out as NumPy arrays, zero-copy where possible.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from .spec import Ref, SKIM_NS


class DataError(ValueError):
    pass


# ---------------------------------------------------------------- schemas
_DTYPE_CHECKS = {
    "int": lambda t: t.is_integer(),
    "float": lambda t: t.is_float() or t.is_integer(),
    "bool": lambda t: t == pl.Boolean,
    "category": lambda t: t in (pl.String, pl.Categorical) or isinstance(t, (pl.Categorical, pl.Enum)),
    "str": lambda t: t == pl.String,
}


@dataclass(frozen=True)
class Column:
    dtype: str  # "int", "float", "bool", "category", "str"
    ge: float | None = None
    le: float | None = None
    nullable: bool = False


@dataclass(frozen=True)
class Schema:
    table: str
    id: str
    columns: dict[str, Column]

    def validate(self, df: pl.DataFrame) -> list[str]:
        problems = []
        if self.id not in df.columns:
            problems.append(f"{self.table}: id column {self.id!r} missing")
        elif df[self.id].is_duplicated().any():
            problems.append(f"{self.table}: id column {self.id!r} has duplicates")
        for name, col in self.columns.items():
            if name not in df.columns:
                problems.append(f"{self.table}.{name}: missing")
                continue
            s = df[name]
            if not _DTYPE_CHECKS[col.dtype](s.dtype):
                problems.append(f"{self.table}.{name}: expected {col.dtype}, found {s.dtype}")
                continue
            if not col.nullable and s.null_count():
                problems.append(f"{self.table}.{name}: {s.null_count()} null values")
            if col.ge is not None and (s < col.ge).any():
                problems.append(f"{self.table}.{name}: values below {col.ge}")
            if col.le is not None and (s > col.le).any():
                problems.append(f"{self.table}.{name}: values above {col.le}")
        return problems


# ---------------------------------------------------------------- derived variables
@dataclass(frozen=True)
class Derived:
    table: str
    name: str
    expr: pl.Expr

    @property
    def inputs(self) -> list[str]:
        return self.expr.meta.root_names()


@dataclass
class DerivedRegistry:
    """derived("households", "income_k", (pl.col("income") / 1000).clip(10, 250))"""

    items: list[Derived] = field(default_factory=list)

    def __call__(self, table: str, name: str, expr: pl.Expr) -> Derived:
        d = Derived(table, name, expr.alias(name))
        self.items.append(d)
        return d

    def apply(self, tables: dict[str, pl.DataFrame]) -> dict[str, pl.DataFrame]:
        out = dict(tables)
        for d in self.items:  # registration order = dependency order
            df = out[d.table]
            missing = [c for c in d.inputs if c not in df.columns]
            if missing:
                raise DataError(f"derived {d.table}.{d.name}: inputs {missing} not found")
            out[d.table] = df.with_columns(d.expr)
        return out


# ---------------------------------------------------------------- skims
PARALLEL_GATHER_MIN = 200_000  # rows; below this numpy's single-threaded gather is quicker than starting threads
_gather_kernel = None


def gather_od(m: np.ndarray, o: np.ndarray, d: np.ndarray, rows: np.ndarray, out: np.ndarray) -> None:
    """out[rows] = m[o[rows], d[rows]], on all cores for large row sets.

    A large OD lookup is one random read per row from a matrix far bigger than
    the CPU cache, so it waits on memory, and several cores wait in parallel.
    12M lookups at 5,000 zones: 1.5 s with numpy on one core."""
    global _gather_kernel
    if rows.size < PARALLEL_GATHER_MIN:
        out[rows] = m[o[rows], d[rows]]
        return
    if _gather_kernel is None:
        import numba

        @numba.njit(parallel=True, cache=True, nogil=True)
        def kernel(m, o, d, rows, out):
            for i in numba.prange(rows.size):
                r = rows[i]
                out[r] = m[o[r], d[r]]

        _gather_kernel = kernel
    _gather_kernel(
        np.asarray(m),
        np.ascontiguousarray(o, dtype=np.int64),
        np.ascontiguousarray(d, dtype=np.int64),
        np.ascontiguousarray(rows, dtype=np.int64),
        out,
    )


class PeriodGroups:
    """Time periods factorised once (tuned): labels plus an integer code per row."""

    def __init__(self, labels, codes):
        self.labels, self.codes = np.asarray(labels), np.asarray(codes)
        self._rows = None

    def broadcast(self, shape):
        return PeriodGroups(self.labels, np.broadcast_to(self.codes.reshape(-1, *([1] * (len(shape) - 1))), shape))

    def rows(self):
        if self._rows is None:
            flat = self.codes.ravel()
            order = np.argsort(flat, kind="stable")
            bounds = np.searchsorted(flat[order], np.arange(len(self.labels) + 1))
            self._rows = [(str(self.labels[i]), order[bounds[i] : bounds[i + 1]]) for i in range(len(self.labels))]
        return self._rows


class Skims:
    """Dense OD matrices keyed by (name, period). Never a dataframe."""

    def __init__(self, zone_ids, matrices: dict[tuple[str, str], np.ndarray]):
        self.zone_ids = np.asarray(zone_ids)
        self._order = np.argsort(self.zone_ids)
        self._sorted = self.zone_ids[self._order]
        self._m = matrices

    def names(self) -> set[str]:
        return {name for name, _ in self._m}

    def periods(self) -> list[str]:
        return sorted({p for _, p in self._m})

    def matrix(self, name: str, period: str) -> np.ndarray:
        try:
            return self._m[(name, period)]
        except KeyError:
            raise DataError(f"skim {name!r} has no period {period!r}") from None

    def positions(self, zones) -> np.ndarray:
        zones = np.asarray(zones)
        pos = np.searchsorted(self._sorted, zones.ravel())
        pos = np.clip(pos, 0, len(self._sorted) - 1)
        if (self._sorted[pos] != zones.ravel()).any():
            raise DataError("zone ids not in skim zone system")
        return self._order[pos].reshape(zones.shape)

    @property
    def whole(self) -> "Skims":
        """The skims that hold whole matrices: these, or with two zone levels the ones
        between large zones (twozone.TwoZoneSkims)."""
        return self

    def block(self, name: str, period: str, orig, dest=None) -> np.ndarray:
        """Part of a matrix: the origins in orig (positions or a slice) by the
        destinations in dest (positions; all of them by default)."""
        m = self.matrix(name, period)
        return m[orig] if dest is None else m[np.ix_(orig, dest)]

    def lookup(self, name: str, orig, dest, period) -> np.ndarray:
        return self.gather(name, self.positions(orig), self.positions(dest), period)

    def gather(self, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
        """lookup() for zones given as positions (arrays of one shape)."""
        if isinstance(period, PeriodGroups):  # tuned path: no per-call string sort
            out, of, df = np.empty(o.size, dtype=float), o.ravel(), d.ravel()
            for label, rows in period.rows():
                if len(rows):
                    gather_od(self.matrix(name, label), of, df, rows, out)
            return out.reshape(o.shape)
        period = np.broadcast_to(np.asarray(period, dtype=object), o.shape)
        out = np.empty(o.shape, dtype=float)
        for p in np.unique(period):
            mask = period == p
            out[mask] = self.matrix(name, p)[o[mask], d[mask]]
        return out

    # memory-mapped storage: one .npy per matrix, opened read-only on demand
    def save(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "zone_ids.npy", self.zone_ids)
        index = []
        for (name, period), m in self._m.items():
            fname = f"{name}__{period}.npy"
            np.save(folder / fname, np.ascontiguousarray(m))
            index.append({"name": name, "period": period, "file": fname})
        (folder / "index.json").write_text(json.dumps(index, indent=1))

    @classmethod
    def open(cls, folder: str | Path, **kw) -> "Skims":
        folder = Path(folder)
        if (folder / "manifest.json").exists():  # skim store: lazy, float32, shared
            from .skimstore import SkimStore

            return SkimStore.open(folder, **kw)
        index = json.loads((folder / "index.json").read_text())
        mats = {(e["name"], e["period"]): np.load(folder / e["file"], mmap_mode="r") for e in index}
        return cls(np.load(folder / "zone_ids.npy"), mats)


# ---------------------------------------------------------------- context
@dataclass
class DataContext:
    """Read-only view handed to the engine.

    ids maps each table to its ID column. relations maps a spec namespace to
    (table, key), where key is a column on the chooser table or a reference
    through another namespace, e.g.
    {"person": ("persons", "person_id"), "hh": ("households", "person.hh_id")}.

    A relation can also be the string "chooser": the attributes sit on the
    chooser row itself. Fractional runs use this, where a row is a weighted
    population segment, so the same spec that reads hh.cars from a households
    table in micro-simulation reads it from the segment row instead.
    """

    tables: dict[str, pl.DataFrame]
    ids: dict[str, str]
    relations: dict[str, tuple[str, str] | str] = field(default_factory=dict)
    skims: Skims | None = None
    zones: str = "zones"
    _pos_cache: dict = field(default_factory=dict, repr=False, compare=False)
    # namespace -> (timetable.Timetable, owner column on the chooser table);
    # specs read chooser x alternative features from it, e.g. tt.fits, tt.adjacent_before
    timetables: dict = field(default_factory=dict)

    def with_table(self, name: str, df: pl.DataFrame, id_column: str | None = None) -> "DataContext":
        """New context with one table replaced; the original is untouched."""
        ids = {**self.ids, name: id_column or self.ids[name]}
        if ids[name] not in df.columns:
            raise DataError(f"table {name!r} has no id column {ids[name]!r}")
        return DataContext(
            {**self.tables, name: df}, ids, self.relations, self.skims, self.zones, timetables=self.timetables
        )  # keep timetables

    def table(self, name: str) -> pl.DataFrame:
        try:
            return self.tables[name]
        except KeyError:
            raise DataError(f"table {name!r} not in data context") from None

    def id_column(self, name: str) -> str:
        return self.ids[name]

    def positions(self, table: str, keys) -> np.ndarray:
        """Row positions in `table` for the given ID values."""
        cached = self._pos_cache.get(table)
        if cached is None or cached[0] is not self.tables[table]:
            ids = self.table(table)[self.id_column(table)].to_numpy()
            order = np.argsort(ids, kind="stable")
            dense = None  # ids that are small whole numbers: each id's row, read straight off
            if ids.dtype.kind in "iu" and len(ids) and ids.min() >= 0 and ids.max() < 50 * len(ids) + 1_000_000:
                dense = np.full(int(ids.max()) + 1, -1, np.int64)
                dense[ids[order[::-1]]] = order[::-1]  # the first row of an id, as the search below finds
            cached = (self.tables[table], ids[order], order, dense)
            self._pos_cache[table] = cached
        _, sorted_ids, order, dense = cached
        keys = np.asarray(keys)
        if dense is not None and keys.dtype.kind in "iu":
            inside = (keys >= 0) & (keys < len(dense))
            pos = dense[keys] if inside.all() else np.where(inside, dense[np.where(inside, keys, 0)], -1)
            if (pos < 0).any():
                raise DataError(f"{int((pos < 0).sum())} keys have no match in {table}")
            return pos
        pos = np.clip(np.searchsorted(sorted_ids, keys), 0, len(sorted_ids) - 1)
        bad = sorted_ids[pos] != keys
        if bad.any():
            raise DataError(f"{int(bad.sum())} keys have no match in {table}")
        return order[pos]

    def check(
        self, choosers: pl.DataFrame, refs: set[Ref], submodels: set[str] | frozenset[str] = frozenset()
    ) -> list[str]:
        """List every reference that cannot be resolved, without computing anything."""
        problems = []
        chooser_cols = set(choosers.columns)
        zone_cols = set(self.table(self.zones).columns) if self.zones in self.tables else set()
        for r in sorted(refs, key=str):
            if r.ns == "chooser" and r.name not in chooser_cols:
                problems.append(f"{r}: no column {r.name!r} on the chooser table")
            elif r.ns in self.relations:
                rel = self.relations[r.ns]
                if rel == "chooser":
                    if r.name not in chooser_cols:
                        problems.append(f"{r}: no column {r.name!r} on the chooser table")
                else:
                    assert not isinstance(rel, str)
                    table, _ = rel
                    if r.name not in self.table(table).columns:
                        problems.append(f"{r}: no column {r.name!r} on {table}")
            elif r.ns in ("orig", "dest") and r.name not in zone_cols:
                problems.append(f"{r}: no column {r.name!r} on {self.zones}")
            elif r.ns in SKIM_NS and (self.skims is None or r.name not in self.skims.names()):
                problems.append(f"{r}: no skim named {r.name!r}")
            elif r.ns in self.timetables:  # timetable features
                from .timetable import FEATURES

                tt, owner = self.timetables[r.ns]
                if r.name not in FEATURES:
                    problems.append(f"{r}: unknown timetable feature; known: {sorted(FEATURES)}")
                elif owner not in chooser_cols:
                    problems.append(f"{r}: no owner column {owner!r} on the chooser table")
            elif r.ns == "logsum" and r.name not in submodels:
                problems.append(f"{r}: no sub-model {r.name!r} was passed to compile()")
            elif r.ns not in ("chooser", "orig", "dest", "logsum", "alt", *SKIM_NS) and r.ns not in self.relations:
                problems.append(f"{r}: namespace {r.ns!r} has no relation in the data context")
        return problems

    def related(self, choosers: pl.DataFrame, ns: str, column: str) -> np.ndarray:
        """Values of a related table's column aligned to chooser rows."""
        rel = self.relations[ns]
        if rel == "chooser":
            return choosers[column].to_numpy()
        assert not isinstance(rel, str)
        table, key = rel
        if "." in key:
            key_ns, key_col = key.split(".", 1)
            keys = self.related(choosers, key_ns, key_col)
        else:
            keys = choosers[key].to_numpy()
        return self.table(table)[column].to_numpy()[self.positions(table, keys)]

    def zone_values(self, column: str, zone_ids) -> np.ndarray:
        return self.table(self.zones)[column].to_numpy()[self.positions(self.zones, zone_ids)]
