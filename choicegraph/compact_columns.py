"""Store narrow, compute wide.

A stored integer column takes the smallest of Int8, Int16, Int32 and Int64 that holds its values
(with room to grow), so a column of counts and codes costs a byte or two a row, not eight. A text
column with few distinct labels is a Polars `Enum`: one byte a row (two above 255 labels) instead
of a 16-byte string view. Nothing computes in a narrow type: NumPy and Polars both wrap around
silently (an Int8 100 * 2 is -56), and an Enum joins to nothing but another Enum with the same
labels, so every place that reads a stored column into arithmetic or a join widens it first
(`widen`, `wide_numpy`, `to_polars(schema=...)`): integers to Int64, labels to String.
Users declare no types: the type follows the values, and a later write that needs more room (a
larger number, a new label) widens the column. Keys, links and real-valued columns are not narrowed.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
import polars as pl

_NARROW = (pl.Int8, pl.Int16, pl.Int32, pl.UInt8, pl.UInt16, pl.UInt32)
_WIDEST = (pl.UInt64, pl.Int128)  # not signed, and not one that NumPy can read
_STEPS = ((np.int8, pl.Int8), (np.int16, pl.Int16), (np.int32, pl.Int32))
WEIGHT = "weight"  # a table's column of weights, which is not stored while every weight is 1
ENUM_FIRST = 255  # a column with at most this many labels becomes an Enum (one byte a row)
ENUM_SHARE = 16  # or up to ENUM_MOST labels when each is on average used by this many rows or more
ENUM_MOST = 65_535  # past this many labels a column is text again (an Enum is two bytes a row up to here)


def is_narrow(dtype: pl.DataType) -> bool:
    """A stored type that is not what arithmetic and joins want: a narrow integer or an Enum."""
    return dtype in _NARROW or isinstance(dtype, pl.Enum)


def wide_type(dtype: pl.DataType) -> type[pl.DataType] | None:
    """The type a stored narrow type is computed in (None: it is computed as it is)."""
    if dtype in _NARROW:
        return pl.Int64
    if isinstance(dtype, pl.Enum):
        return pl.String
    return None


def narrow(s: pl.Series) -> pl.Series:
    """The series in the smallest type that holds it with room to grow: an integer column in the
    smallest signed integer type that holds twice its range, a text column with up to ENUM_FIRST
    labels (or more, while each is used by ENUM_SHARE rows or more) as an Enum. Whole numbers past the largest Int64
    are UInt64, or real numbers when one is below 0. Other types and an all-null column are as they were, but an
    all-null UInt64 is Int64, as the other parts of its column are."""
    if s.dtype == pl.String:
        labels = s.drop_nulls().unique()
        few = labels.len() <= ENUM_FIRST or (labels.len() <= ENUM_MOST and labels.len() * ENUM_SHARE <= s.len())
        if not labels.len() or not few:
            return s
        return s.cast(pl.Enum(labels.sort().to_list()))
    if not s.dtype.is_integer() or s.dtype == pl.Int8:
        return s
    lo, hi = s.min(), s.max()
    if lo is None or hi is None:
        return s.cast(pl.Int64) if s.dtype in _WIDEST else s
    lo, hi = int(lo), int(hi)  # type: ignore[arg-type]
    for np_type, pl_type in _STEPS:
        info = np.iinfo(np_type)
        if info.min <= 2 * min(lo, 0) and 2 * max(hi, 0) <= info.max:
            return s if s.dtype == pl_type else s.cast(pl_type)
    for wide, dtype in ((np.int64, pl.Int64), (np.uint64, pl.UInt64)):
        if np.iinfo(wide).min <= lo and hi <= np.iinfo(wide).max:
            return s if s.dtype == dtype else s.cast(dtype)
    return s.cast(pl.Float64)


def narrowable(dtype: pl.DataType) -> bool:
    return dtype.is_integer() or dtype == pl.String


def narrow_frame(df: pl.DataFrame, skip: set[str] | frozenset[str] = frozenset()) -> pl.DataFrame:
    """Every integer and text column of df narrowed, except those in skip (keys and links)."""
    return df.with_columns(narrow(df[c]) for c in df.columns if c not in skip and narrowable(df[c].dtype))


def is_mixed(types: Iterable[pl.DataType]) -> bool:
    """Whether the parts of a column are whole numbers, some UInt64 and others signed. Polars itself makes 128-bit
    integers of them, which NumPy cannot read, and its older versions real numbers, which round an id."""
    kinds = set(types)
    return pl.UInt64 in kinds and any(t.is_signed_integer() for t in kinds) and all(t.is_integer() for t in kinds)


def mixed_type(lowest: Iterable[Any]) -> type[pl.DataType]:
    """The type that holds such parts, by the lowest number of each: UInt64, or real numbers when one is below 0."""
    return pl.Float64 if any(low is not None and low < 0 for low in lowest) else pl.UInt64


def stacked(frames: list[pl.DataFrame], rechunk: bool = False) -> pl.DataFrame:
    """The rows of the frames one after another, each column in a type that holds all its parts."""
    for c in frames[0].columns:
        parts = [df[c] for df in frames if c in df.columns]
        if is_mixed(s.dtype for s in parts):
            wide = mixed_type(s.min() for s in parts)
            frames = [df.with_columns(pl.col(c).cast(wide)) for df in frames]
    return pl.concat(frames, how="vertical_relaxed", rechunk=rechunk)


def without_int128(df: pl.DataFrame) -> pl.DataFrame:
    """df with its 128-bit integers as Int64, UInt64 or real numbers, whichever holds them: NumPy cannot read them.
    Polars makes them where a formula adds or compares unsigned 64-bit integers and signed ones."""
    wide = [widen_series(narrow(df[c])) for c, t in df.schema.items() if t == pl.Int128]
    return df.with_columns(wide) if wide else df


def label_type(old: pl.DataType, new: pl.Series) -> pl.DataType | type[pl.DataType] | None:
    """The type that holds a stored label column (`old`, Enum or String) and new values, when
    either is an Enum: the Enum with the labels of both (old labels first, so existing codes keep
    their place), String past ENUM_MOST labels, and String when the stored column is text. None: neither
    is an Enum, nothing to decide."""
    if not isinstance(old, pl.Enum) and not isinstance(new.dtype, pl.Enum):
        return None
    if new.dtype == old:
        return old
    if not isinstance(old, pl.Enum):  # text stored as text stays text
        return pl.String
    have = list(old.categories)
    seen = set(have)
    used = new.drop_nulls().cast(pl.String).unique()
    more = sorted(label for label in used.to_list() if label not in seen)
    if not more:
        return old
    labels = [*have, *more]
    return pl.Enum(labels) if len(labels) <= ENUM_MOST else pl.String


def weighted(df: pl.DataFrame) -> pl.DataFrame:
    """A stored table with its weight: a weight of 1.0 on every row is not stored, so it is made here."""
    return df if WEIGHT in df.columns else df.with_columns(pl.lit(1.0).alias(WEIGHT))


def widen(df: pl.DataFrame) -> pl.DataFrame:
    """df with its narrow integer columns as Int64 and its Enum columns as String, for arithmetic
    and joins. A frame with none is returned as it is; the other columns are shared, not copied."""
    wide = [pl.col(c).cast(w) for c, t in df.schema.items() if (w := wide_type(t)) is not None]
    return df.with_columns(wide) if wide else df


def widen_series(s: pl.Series) -> pl.Series:
    w = wide_type(s.dtype)
    return s if w is None else s.cast(w)


def wide_numpy(s: pl.Series) -> np.ndarray:
    """The column as a NumPy array that is safe to compute with: narrow integers as int64, labels as text. So are
    unsigned 64-bit integers, whose difference wraps around below 0, unless one is past the largest int64."""
    if s.dtype in _WIDEST:
        s = narrow(s)
    return widen_series(s).to_numpy()
