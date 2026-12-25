"""Data processing layer (Polars).

Turns raw inputs into validated, model-ready tables and exposes them to the
engine through a read-only DataContext. Knows nothing about choice models.

* Skims            : dense OD matrices keyed by (name, period); memory-mappable
* DataContext      : tables + ID columns + relations + skims

Tables are Polars DataFrames with an explicit ID column (no row index). The
engine pulls numeric columns out as NumPy arrays, zero-copy where possible.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import polars as pl

from .errors import DataError as DataError
from .narrow import is_narrow, wide_numpy, widen_series
from .spec import Ref, SKIM_NS


# ---------------------------------------------------------------- skims
class CodedMatrix:
    """A skim matrix held as small integer codes and a table of its distinct values (a skim store
    keeps the matrix so when few values repeat over many cells: 1 byte a cell when it has at most
    256 distinct values, 2 bytes when at most 65,536). A cell is `values[codes[o, d]]`, exactly
    the float32 the plain store holds, so everything computed from it is the same.

    It answers the reads a run makes: `m[o, d]` for positions, a row or a block, `shape`, `dtype`,
    `T`. `np.asarray(m)` decodes the whole matrix, 4 bytes a cell in this process's own memory:
    for tests and `export_omx`, never for a run (`decoded` counts them)."""

    decoded = 0  # whole-matrix decodes in this process, which a run should never make

    def __init__(self, codes: np.ndarray, values: np.ndarray):
        self.codes, self.values = codes, values

    @property
    def shape(self) -> tuple[int, ...]:
        return self.codes.shape

    @property
    def ndim(self) -> int:
        return self.codes.ndim

    @property
    def size(self) -> int:
        return self.codes.size

    @property
    def dtype(self) -> np.dtype:
        return self.values.dtype

    @property
    def T(self) -> "CodedMatrix":
        return CodedMatrix(self.codes.T, self.values)

    def __getitem__(self, index):
        return self.values[self.codes[index]]

    def __len__(self) -> int:
        return len(self.codes)

    def __array__(self, dtype=None, copy=None) -> np.ndarray:
        CodedMatrix.decoded += 1
        out = self.values[self.codes]
        return out if dtype is None else out.astype(dtype, copy=False)

    def astype(self, dtype) -> np.ndarray:
        return np.asarray(self, dtype)

    def __repr__(self) -> str:
        return f"CodedMatrix({self.codes.shape}, {self.codes.dtype} codes, {len(self.values)} values)"


PARALLEL_GATHER_MIN = 200_000  # rows; below this numpy's single-threaded gather is quicker than starting threads
_gather_kernel = None
_gather_coded_kernel = None


def gather_od(m: "np.ndarray | CodedMatrix", o: np.ndarray, d: np.ndarray, rows: np.ndarray, out: np.ndarray) -> None:
    """out[rows] = m[o[rows], d[rows]], on all cores for large row sets.

    A large OD lookup is one random read per row from a matrix far bigger than
    the CPU cache, so it waits on memory, and several cores wait in parallel.
    12M lookups at 5,000 zones: 1.5 s with numpy on one core."""
    global _gather_kernel, _gather_coded_kernel
    if rows.size < PARALLEL_GATHER_MIN:
        out[rows] = m[o[rows], d[rows]]
        return
    o, d, rows = (np.ascontiguousarray(a, dtype=np.int64) for a in (o, d, rows))
    if isinstance(m, CodedMatrix):
        if _gather_coded_kernel is None:
            from ._gather import gather_coded

            _gather_coded_kernel = gather_coded
        _gather_coded_kernel(np.asarray(m.codes), np.asarray(m.values), o, d, rows, out)
        return
    if _gather_kernel is None:
        from ._gather import gather  # imported only for large lookups

        _gather_kernel = gather
    _gather_kernel(np.asarray(m), o, d, rows, out)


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

    def matrix(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        try:
            return self._m[(name, period)]
        except KeyError:
            have = sorted(p for n, p in self._m if n == name)
            raise DataError(f"skim {name!r} has no period {period!r} (has {have})") from None

    def transposed(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        """The matrix with its two zone axes swapped, C-contiguous and read-only, so that a
        kernel reading a column (every origin to one destination) walks along a row instead.
        A copy kept by this object; a skim store keeps one on disk that every process shares."""
        held = self.__dict__.setdefault("_transposed", {})
        if (name, period) not in held:
            copy = np.ascontiguousarray(self.matrix(name, period).T)
            copy.flags.writeable = False
            held[(name, period)] = copy
        return held[(name, period)]

    def positions(self, zones) -> np.ndarray:
        zones = np.asarray(zones)
        pos = np.searchsorted(self._sorted, zones.ravel())
        pos = np.clip(pos, 0, len(self._sorted) - 1)
        bad = self._sorted[pos] != zones.ravel()
        if bad.any():
            raise DataError(f"zone ids not in skim zone system: {_some(zones.ravel()[bad])}")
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


def _has_period(skims: "Skims", period: str) -> bool:
    """Whether skims answer for a fixed period: they have it, or have only matrices with no period."""
    periods = skims.periods()
    return period in periods or periods == ["ALL"]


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
    # the columns that link a row to one row of another table (persons.workplace_zone_id): empty means it has none
    links: frozenset[str] = frozenset()

    def with_table(self, name: str, df: pl.DataFrame, id_column: str | None = None) -> "DataContext":
        """New context with one table replaced; the original is untouched."""
        ids = {**self.ids, name: id_column or self.ids[name]}
        if ids[name] not in df.columns:
            raise DataError(f"table {name!r} has no id column {ids[name]!r}")
        return DataContext(
            {**self.tables, name: df},
            ids,
            self.relations,
            self.skims,
            self.zones,
            _pos_cache=self._pos_cache,  # the chunks of a step share the positions they find
            timetables=self.timetables,
            links=self.links,
        )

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
            ids = wide_numpy(self.table(table)[self.id_column(table)])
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
                raise _no_match(table, keys[pos < 0])
            return pos
        pos = np.clip(np.searchsorted(sorted_ids, keys), 0, len(sorted_ids) - 1)
        bad = sorted_ids[pos] != keys
        if bad.any():
            raise _no_match(table, keys[bad])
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
            elif r.ns in SKIM_NS and (self.skims is None or r.skim not in self.skims.names()):
                problems.append(f"{r}: no skim named {r.skim!r}")
            elif r.ns in SKIM_NS and r.pinned and self.skims is not None and not _has_period(self.skims, r.pinned):
                problems.append(f"{r}: the skims have no period {r.pinned!r} (they have {self.skims.periods()})")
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
            return wide_numpy(choosers[column])
        assert not isinstance(rel, str)
        table, key = rel
        if "." in key:
            key_ns, key_col = key.split(".", 1)
            keys = self.related(choosers, key_ns, key_col)
        else:
            keys = wide_numpy(choosers[key])
        return _gathered(self.table(table)[column], self.positions(table, keys))

    def zone_values(self, column: str, zone_ids) -> np.ndarray:
        return _gathered(self.table(self.zones)[column], self.positions(self.zones, zone_ids))


def _no_match(table: str, keys: np.ndarray) -> DataError:
    return DataError(f"{keys.size} keys have no match in {table}: {_some(keys)}")


def _some(keys: np.ndarray, show: int = 5) -> str:
    """`12, 40, empty, ...`: the first of these keys, each once. An empty link among numbers makes floats of them all."""

    def said(k) -> str:
        return "empty" if k is None or k != k else str(int(k)) if isinstance(k, float) and k.is_integer() else str(k)

    found = list(dict.fromkeys(map(said, keys.ravel().tolist())))
    return ", ".join(found[:show] + ["..."] * (len(found) > show))


def _gathered(column: pl.Series, positions: np.ndarray) -> np.ndarray:
    """The column's values at `positions` (any shape), as a NumPy array that is safe to compute with
    (narrow integers as int64, labels as text). A table may hold the column in a narrow type: the rows
    asked for are taken first and then widened, so the whole column is never cast. NumPy makes floats of
    whole numbers with nulls among them, so those are taken first too: only a null that was asked for does."""
    if not column.dtype.is_integer() and (not is_narrow(column.dtype) or column.null_count()):
        return wide_numpy(column)[positions]
    positions = np.asarray(positions)
    taken = widen_series(column.gather(positions.reshape(-1))).to_numpy()
    return taken.reshape(positions.shape)
