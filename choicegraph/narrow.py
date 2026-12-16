"""Store narrow, compute wide.

A stored integer column takes the smallest of Int8, Int16, Int32 and Int64 that holds its values
(with room to grow), so a column of counts and codes costs a byte or two a row, not eight. Nothing
computes in a narrow type: NumPy and Polars both wrap around silently (an Int8 100 * 2 is -56), so
every place that reads a stored column into arithmetic widens it first (`widen`, `wide_numpy`).
Users declare no types: the type follows the values, and a later write that needs more room
widens the column. Keys, links and real-valued columns are not narrowed.
"""

from __future__ import annotations

import numpy as np
import polars as pl

_NARROW = (pl.Int8, pl.Int16, pl.Int32, pl.UInt8, pl.UInt16, pl.UInt32)
_STEPS = ((np.int8, pl.Int8), (np.int16, pl.Int16), (np.int32, pl.Int32))


def is_narrow(dtype: pl.DataType) -> bool:
    return dtype in _NARROW


def narrow(s: pl.Series) -> pl.Series:
    """The series in the smallest signed integer type that holds twice its range (room for the
    next write not to change the type); other types and an all-null column are as they were."""
    if not s.dtype.is_integer() or s.dtype in (pl.Int8, pl.UInt64) or not s.len():
        return s
    lo, hi = s.min(), s.max()
    if lo is None or hi is None:
        return s
    lo, hi = int(lo), int(hi)  # type: ignore[arg-type]
    for np_type, pl_type in _STEPS:
        info = np.iinfo(np_type)
        if info.min <= 2 * min(lo, 0) and 2 * max(hi, 0) <= info.max:
            return s if s.dtype == pl_type else s.cast(pl_type)
    return s if s.dtype == pl.Int64 else s.cast(pl.Int64)


def narrow_frame(df: pl.DataFrame, skip: set[str] | frozenset[str] = frozenset()) -> pl.DataFrame:
    """Every integer column of df narrowed, except those in skip (keys and links)."""
    return df.with_columns(narrow(df[c]) for c in df.columns if c not in skip and df[c].dtype.is_integer())


def widen(df: pl.DataFrame) -> pl.DataFrame:
    """df with its narrow integer columns as Int64, for arithmetic. A frame with none is
    returned as it is; the other columns are shared, not copied."""
    wide = [pl.col(c).cast(pl.Int64) for c, t in df.schema.items() if t in _NARROW]
    return df.with_columns(wide) if wide else df


def widen_series(s: pl.Series) -> pl.Series:
    return s.cast(pl.Int64) if s.dtype in _NARROW else s


def wide_numpy(s: pl.Series) -> np.ndarray:
    """The column as a NumPy array that is safe to compute with: narrow integers as int64."""
    if s.dtype in _NARROW:
        return s.cast(pl.Int64).to_numpy()
    return s.to_numpy()
