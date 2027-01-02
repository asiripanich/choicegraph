"""How much each hundredth of the households adds to a table, which says how far chance alone could move it.

Every household is in one of LOTS lots, by a hash of its id: the same lot in every run of these households. Each lot is a small
sample of them all, so how much the lots differ says how much the whole would change with other random numbers and with
other households like these (core.saved.seeds.from_lots makes the range of it).

`apart` gives an array of LOTS lines with a number for each row of the table: what the lot adds to the value that the row shows.
Of a count or a sum it is how much more the lot has than its households would have on average, as how many households there
are is not chance. A mean is a ratio, and so is a share, so there it is how far the lot pulls the ratio: (its sum - the
mean x its rows) / all rows. The least and the largest value are of one row, so chance cannot be told
from the lots, and neither from a table that Python code makes.

Beside each other, two runs of the same households have what their lots changed. Most of what a household does by chance is
the same in both, as each has its own random numbers, and drops out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
import polars as pl

from ..saved.results import value_shown, within
from ..tables.summaries import Summary, merged
from . import counting, row_codes
from .counting import LOTS, Counted
from .row_codes import Coded

MOST = 5000  # rows of a table: a longer one is no table to look at a row of, and would take LOTS numbers for each
LOT = "__lot"


def lots_of(ids: np.ndarray) -> np.ndarray:
    """The lot of each household. Ids that follow each other are in lots that do not (the mixing of SplitMix64)."""
    x = ids.astype(np.int64).view(np.uint64) + np.uint64(0x9E3779B97F4A7C15)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return ((x ^ (x >> np.uint64(31))) % np.uint64(LOTS)).astype(np.uint8)


def under(lots: np.ndarray, parent: np.ndarray) -> np.ndarray:
    """The lots of the rows of a table, from those of the table above. parent: the row there of each (-1: none, in lot 0)."""
    table, out = np.append(lots, np.uint8(0)), np.empty(len(parent), np.uint8)
    counting.in_blocks(
        lambda first, last: np.take(table, parent[first:last], out=out[first:last], mode="wrap"), len(parent)
    )
    return out


def has(s: Summary) -> bool:
    """Whether the lots say how far chance can move the value that this summary shows."""
    return s.kind in ("share_of", "bins") or (s.kind == "stat" and s.stat in ("count", "sum", "mean"))


def apart(
    s: Summary, c: Coded, frame: pl.DataFrame, found: Counted, homes: np.ndarray
) -> tuple[np.ndarray, np.ndarray | None] | None:
    """What each lot adds to the value of each row of `frame`, the panel's table, and of a share also what it adds to the count
    behind it, as several rows may be added up. found: what was counted of its groups, lot by lot (`counting.counted` with
    lots); homes: how many households each lot has."""
    keys = [*s.by, *([str(s.share_of)] if s.kind == "share_of" else ["lo", "hi"] if s.kind == "bins" else [])]
    if not 0 < frame.height <= MOST:
        return None
    each = replace(s, by=(LOT, *s.by))
    n = len(c.groups)
    lot = pl.Series(LOT, np.tile(np.arange(LOTS, dtype=np.uint8), n))
    long = c.groups[np.repeat(np.arange(n), LOTS)].with_columns(lot)
    long = merged(each, [row_codes.share(each, long, found)])
    place = frame.select(*keys, pl.int_range(pl.len()).alias("__row"))
    if keys:
        long = long.join(place, on=keys, how="inner", nulls_equal=True)
    else:
        long = long.with_columns(__row=pl.lit(0))

    def lines(numbers: pl.Series) -> np.ndarray:
        out = np.zeros((LOTS, frame.height))
        out[long[LOT].to_numpy(), long["__row"].to_numpy()] = numbers.fill_null(0.0).fill_nan(0.0).to_numpy()
        return out

    value = value_shown([name for name in frame.columns if name not in keys], s.stat)  # as the row shows it
    whole, counts = frame["count"].to_numpy(), None
    if value == "share":
        rows = lines(long["count"])
        counts = beyond(rows, homes).astype(np.float32)
        wholes = _wholes(frame, within(s))
        rows -= frame["share"].fill_null(0.0).to_numpy() * _added(rows, wholes)[:, wholes]
        whole = _added(whole[None, :], wholes)[0, wholes]
    elif value == "mean":
        rows = lines(long["count"])
        rows = lines(long["mean"]) * rows - frame["mean"].fill_null(0.0).to_numpy() * rows
    else:
        return beyond(lines(long[value]), homes).astype(np.float32), None
    return np.divide(rows, whole, out=np.zeros_like(rows), where=whole > 0).astype(np.float32), counts


def beyond(rows: np.ndarray, homes: np.ndarray) -> np.ndarray:
    """How much more each lot has of a sum than its share of the households would."""
    return rows - rows.sum(axis=0) * (homes / max(homes.sum(), 1))[:, None]


def _wholes(frame: pl.DataFrame, by: Sequence[str]) -> np.ndarray:
    """The number of the whole that each row is a share of, from 0."""
    if not by:
        return np.zeros(frame.height, np.int64)
    return frame.select(pl.struct(by).rank("dense").cast(pl.Int64) - 1).to_series().to_numpy()


def _added(rows: np.ndarray, wholes: np.ndarray) -> np.ndarray:
    """The rows added up by their whole."""
    out = np.zeros((len(rows), int(wholes.max(initial=0)) + 1))
    np.add.at(out.T, wholes, rows.T)
    return out
