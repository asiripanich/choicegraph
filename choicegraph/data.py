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

from .compact_columns import is_narrow, wide_numpy, widen_series
from .errors import DataError as DataError
from .kernels.when_to_use import pays
from .random_draws import RandomStreams
from .skim_read_ahead import Cells
from .spec_expressions import SKIM_NS, ZONE_NS, Ref


class RowIndex:
    """The row of each id of a table, for many lookups. `find` gives the rows of keys of any shape: the first one of
    an id given twice, and -1 for a key that no row has.

    Ids that are whole numbers near each other are read straight off an array with a place for every number up to
    the largest; others are searched in sorted order, which is several times slower and takes 16 bytes a row.
    That array may have 4 places of 8 bytes for each row, and 1,024 more; with roomy, for the few tables that are
    looked up all the time, 50 for each row and a million more."""

    def __init__(self, ids, roomy: bool = False):
        ids = np.asarray(ids)
        most = 50 * len(ids) + 1_000_000 if roomy else 4 * len(ids) + 1024
        self._row_of: np.ndarray | None = None  # the row of each number, -1 where it is no id
        self._sorted: tuple[np.ndarray, np.ndarray] | None = None  # the ids in order, and the row of each
        if ids.dtype.kind in "iu" and len(ids) and ids.min() >= 0 and ids.max() < most:
            self._row_of = np.full(int(ids.max()) + 1, -1, np.int64)
            self._row_of[ids[::-1]] = np.arange(len(ids))[::-1]  # the first row of an id is written last
        else:
            order = np.argsort(ids, kind="stable")
            self._sorted = ids[order], order

    def find(self, keys) -> np.ndarray:
        keys, row_of = np.asarray(keys), self._row_of
        if row_of is not None and keys.dtype.kind in "iu":
            if not keys.size or (keys.min() >= 0 and keys.max() < len(row_of)):
                return row_of[keys]
            inside = (keys >= 0) & (keys < len(row_of))
            return np.where(inside, row_of[np.where(inside, keys, 0)], -1)
        if self._sorted is None:  # keys of another type than the ids, such as whole numbers held as floats
            assert row_of is not None
            ids = np.flatnonzero(row_of >= 0)
            self._sorted = ids, row_of[ids]
        ids, rows = self._sorted
        if not len(ids):
            return np.full(keys.shape, -1, np.int64)
        at = np.minimum(np.searchsorted(ids, keys), len(ids) - 1)
        return np.where(ids[at] == keys, rows[at], -1)


def positions(keys, wanted) -> np.ndarray:
    """The row of each `wanted` key in `keys`, which are in any order and all different. Stops with a DataError
    when one is not there."""
    at = RowIndex(keys).find(wanted)
    if (at < 0).any():
        raise DataError(f"{int((at < 0).sum())} keys have no row, e.g. {np.asarray(wanted)[at < 0][:5].tolist()}")
    return at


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


def gather_od(m: "np.ndarray | CodedMatrix", o: np.ndarray, d: np.ndarray, rows: np.ndarray, out: np.ndarray) -> None:
    """out[rows] = m[o[rows], d[rows]], on all cores for large row sets. rows: positions in order, each once.

    A large OD lookup is one random read per row from a matrix far bigger than
    the CPU cache, so it waits on memory, and several cores wait in parallel.
    12M lookups at 5,000 zones: 1.5 s with numpy on one core."""
    if not pays(rows.size, PARALLEL_GATHER_MIN):
        if rows.size == out.size:  # every row, as when all are in one period: nothing to pick
            out[:] = m[o, d]
        else:
            out[rows] = m[o[rows], d[rows]]
        return
    from .kernels.skim_lookups import gather, gather_coded  # Numba is loaded only for large lookups

    o, d, rows = (np.ascontiguousarray(a, dtype=np.int64) for a in (o, d, rows))
    if isinstance(m, CodedMatrix):
        gather_coded(np.asarray(m.codes), np.asarray(m.values), o, d, rows, out)
    else:
        gather(np.asarray(m), o, d, rows, out)


_TRUTH = {"true": "True", "false": "False"}


def key_text(value: object) -> str:
    """A value as the text that rows are looked up by. A whole number has no .0: NumPy reads a column of codes with an
    empty cell as floats, and its 1.0 is still the code 1. True and False are as Python writes them, for true too."""
    text = _TRUTH.get(str(value), str(value))
    whole = text.removesuffix(".0")
    return whole if whole.removeprefix("-").isdecimal() else text


def factorise(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(the distinct values as text, floats as `key_text` writes them, in the order of the numbers or of the text; the
    position in them of each value)."""
    if values.dtype.kind == "O":  # a text column: Polars finds the few distinct texts and sorts only those
        try:
            text = pl.Series(values)
        except TypeError:  # text and other things, such as NaN for a blank
            text = pl.Series(values.astype(str))
        if text.dtype == pl.String and not text.null_count():
            distinct = text.unique().sort()
            coded = text.cast(pl.Enum(distinct)).to_physical().to_numpy()
            return distinct.to_numpy().astype(str), coded.astype(np.int64)
    if values.dtype.kind not in "iubf":
        values = values.astype(str)
    labels, codes = np.unique(values, return_inverse=True)
    if values.dtype.kind == "f":  # + 0.0 as -0.0 is the number 0 too
        labels = np.array([key_text(v) for v in (labels + 0.0).astype(str).tolist()], dtype=str)
    return labels.astype(str), codes.ravel()


def key_texts(column: pl.Series) -> pl.Series:
    """The values of a column as `key_text` writes them; an empty cell stays empty."""
    labels, codes = factorise(column.to_numpy())
    text = pl.Series([key_text(label) for label in labels.tolist()], dtype=pl.String)
    return text.gather(pl.Series(codes).set(column.is_null(), None))


class PeriodGroups:
    """Time periods factorised once (tuned): labels plus an integer code per row."""

    def __init__(self, labels, codes):
        self.labels, self.codes = np.asarray(labels), np.asarray(codes)
        self._rows = None

    @classmethod
    def of(cls, period, shape: tuple[int, ...]) -> "PeriodGroups":
        """The periods of an array of this shape: one label for all of it, an array of labels, or groups made before."""
        if isinstance(period, PeriodGroups):
            return period if period.codes.shape == shape else period.broadcast(shape)
        period = np.asarray(period)
        labels, codes = factorise(period.ravel())
        return cls(labels, np.broadcast_to(codes.reshape(period.shape), shape))

    def broadcast(self, shape):
        return PeriodGroups(self.labels, np.broadcast_to(self.codes.reshape(-1, *([1] * (len(shape) - 1))), shape))

    def rows(self):
        if self._rows is None:
            flat = self.codes.ravel()
            self._rows = [(str(label), np.flatnonzero(flat == i)) for i, label in enumerate(self.labels)]
        return self._rows


class Skims:
    """Dense OD matrices keyed by (name, period). Never a dataframe."""

    def __init__(self, zone_ids, matrices: dict[tuple[str, str], np.ndarray]):
        self.zone_ids = np.asarray(zone_ids)
        self._index = RowIndex(self.zone_ids, roomy=True)
        self._m = matrices

    def names(self) -> set[str]:
        return {name for name, _ in self._m}

    def periods(self) -> list[str]:
        return sorted({p for _, p in self._m})

    def has(self, name: str, period: str) -> bool:
        """Whether matrix() answers for a skim and period; with period "", whether the skim has one matrix for every period."""
        return (name, period) in self._m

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

    def expect(self, reads: "list[tuple[str, str, bool, Cells]]") -> None:
        """A kernel is about to read these cells: (skim, period, whether of the transposed matrix, the cells). Skims in
        memory have nothing to do; a store may have them read from the disk together (`ahead`)."""

    def stay(self, names) -> bool:
        """Whether every matrix of these skims stays in memory once it is read."""
        return True

    def cells_of(self, wanted):
        """For each (what it is for, skim, period, `skim_read_ahead.Cells`): what it is for, and the skim's values at these cells."""
        for what, name, period, cells in wanted:
            yield what, self.matrix(name, period)[cells.at]

    def positions(self, zones) -> np.ndarray:
        """The row of each zone in the matrices."""
        pos = self._index.find(zones)
        if (pos < 0).any():
            bad = np.ravel(pos < 0)
            ids = np.unique(np.ravel(zones)[bad])
            raise DataError(
                f"zone ids not in skim zone system: {ids[:10].tolist()}{' ...' if len(ids) > 10 else ''} "
                f"(first at positions {np.flatnonzero(bad)[:5].tolist()})"
            )
        return pos

    @property
    def whole(self) -> "Skims":
        """The skims that hold whole matrices: these, or with two zone levels the ones
        between large zones (two_zone_skims.TwoZoneSkims)."""
        return self

    def block(self, name: str, period: str, orig, dest=None) -> np.ndarray:
        """Part of a matrix: the origins in orig (positions or a slice) by the
        destinations in dest (positions; all of them by default)."""
        m = self.matrix(name, period)
        return m[orig] if dest is None else m[np.ix_(orig, dest)]

    def block_back(self, name: str, period: str, orig, dest) -> np.ndarray:
        """The way back of `block`: from each zone of dest to each of orig, in the same shape."""
        return self.block(name, period, dest, orig).T

    def lookup(self, name: str, orig, dest, period) -> np.ndarray:
        return self.gather(name, self.positions(orig), self.positions(dest), period)

    def gather(self, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
        """lookup() for zones given as positions."""
        o, d = np.broadcast_arrays(o, d)
        out, of, df = np.empty(o.size, dtype=float), o.ravel(), d.ravel()
        for label, rows in PeriodGroups.of(period, o.shape).rows():
            if len(rows) or not o.size:  # a lookup of no rows still refuses a skim that is not there
                gather_od(self.matrix(name, label), of, df, rows, out)
        return out.reshape(o.shape)


def _has_period(skims: "Skims", name: str, period: str) -> bool:
    """Whether a skim answers for a fixed period: it has it, or the skims have only matrices with no period."""
    return skims.has(name, period) or skims.periods() == ["ALL"]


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
    # namespace -> (time_windows.Timetable, owner column on the chooser table);
    # specs read chooser x alternative features from it, e.g. tt.fits, tt.adjacent_before
    timetables: dict = field(default_factory=dict)
    # the columns that link a row to one row of another table (persons.workplace_zone_id): empty means it has none
    links: frozenset[str] = frozenset()
    # the run's random numbers, for the zones a logsum draws (via_zone_logsums.py)
    streams: RandomStreams = field(default_factory=lambda: RandomStreams(0))
    # table -> every row of it, where `tables` holds only the choosers of a chunk: what a link (persons.friend) or a
    # model's zones and alternatives are looked up in
    whole: dict[str, pl.DataFrame] = field(default_factory=dict)

    def with_table(self, name: str, df: pl.DataFrame, id_column: str | None = None) -> "DataContext":
        """New context with one table replaced; the original is untouched."""
        return self._with(name, df, id_column, {k: v for k, v in self.whole.items() if k != name})

    def with_choosers(self, name: str, df: pl.DataFrame, id_column: str | None = None) -> "DataContext":
        """New context with other rows of the choosers' table; a link that leads back to it still finds every row."""
        return self._with(name, df, id_column, self.whole)

    def _with(
        self, name: str, df: pl.DataFrame, id_column: str | None, whole: dict[str, pl.DataFrame]
    ) -> "DataContext":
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
            streams=self.streams,
            whole=whole,
        )

    def every_row(self, name: str) -> pl.DataFrame:
        """The table with every row, also that of the choosers, of which table() gives the chunk's."""
        return self.whole[name] if name in self.whole else self.table(name)

    def table(self, name: str) -> pl.DataFrame:
        try:
            return self.tables[name]
        except KeyError:
            raise DataError(f"table {name!r} not in data context") from None

    def id_column(self, name: str) -> str:
        return self.ids[name]

    def positions(self, table: str, keys) -> np.ndarray:
        """Row positions in `table` for the given ID values."""
        cached, rows = self._pos_cache.get(table), self.every_row(table)
        if cached is None or cached[0] is not rows:
            index = RowIndex(wide_numpy(rows[self.id_column(table)]), roomy=True)
            cached = self._pos_cache[table] = (rows, index)
        pos = cached[1].find(keys)
        if (pos < 0).any():
            lost = np.asarray(keys)[pos < 0]
            raise DataError(f"{lost.size} keys have no match in {table}: {_some(lost)}")
        return pos

    def check(
        self, choosers: pl.DataFrame, refs: set[Ref], submodels: set[str] | frozenset[str] = frozenset()
    ) -> list[str]:
        """List every reference that cannot be resolved, without computing anything."""
        problems = []
        chooser_cols = set(choosers.columns)
        zone_cols = set(self.every_row(self.zones).columns) if self.zones in self.tables else set()
        skims = set() if self.skims is None else self.skims.names()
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
                    if r.name not in self.every_row(table).columns:
                        problems.append(f"{r}: no column {r.name!r} on {table}")
            elif r.ns in ZONE_NS and r.name not in zone_cols:
                problems.append(f"{r}: no column {r.name!r} on {self.zones}")
            elif r.ns in SKIM_NS and r.skim not in skims:
                problems.append(f"{r}: no skim named {r.skim!r}")
            elif (
                r.ns in SKIM_NS
                and r.pinned
                and self.skims is not None
                and not _has_period(self.skims, r.skim, r.pinned)
            ):
                has = [p for p in self.skims.periods() if self.skims.has(r.skim, p)]
                problems.append(f"{r}: skim {r.skim!r} has no period {r.pinned!r} (it has {has})")
            elif r.ns in self.timetables:  # timetable features
                from .time_windows import FEATURES

                tt, owner = self.timetables[r.ns]
                if r.name not in FEATURES:
                    problems.append(f"{r}: unknown timetable feature; known: {sorted(FEATURES)}")
                elif owner not in chooser_cols:
                    problems.append(f"{r}: no owner column {owner!r} on the chooser table")
            elif r.ns == "logsum" and r.name not in submodels:
                problems.append(f"{r}: no sub-model {r.name!r} was passed to compile()")
            elif r.ns not in ("chooser", *ZONE_NS, "logsum", "alt", *SKIM_NS) and r.ns not in self.relations:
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
        return _gathered(self.every_row(table)[column], self.positions(table, keys))

    def zone_values(self, column: str, zone_ids) -> np.ndarray:
        return _gathered(self.every_row(self.zones)[column], self.positions(self.zones, zone_ids))


def _some(keys: np.ndarray, show: int = 5) -> str:
    """`12, 40, empty, ...`: the first of these keys, each once."""
    found = list(dict.fromkeys("empty" if k is None or k != k else key_text(k) for k in keys.ravel().tolist()))
    return ", ".join(found[:show] + ["..."] * (len(found) > show))


def _gathered(column: pl.Series, positions: np.ndarray) -> np.ndarray:
    """The column's values at `positions` (any shape), as a NumPy array that is safe to compute with
    (narrow integers as int64, labels as text). A table may hold the column in a narrow type: the rows
    asked for are taken first and then widened, so the whole column is never cast. A column with nulls
    is cast whole, as NumPy turns an integer column into floats only when it is read with them."""
    if not is_narrow(column.dtype) or column.null_count():
        return wide_numpy(column)[positions]
    positions = np.asarray(positions)
    taken = widen_series(column.gather(positions.reshape(-1))).to_numpy()
    return taken.reshape(positions.shape)
