"""Counting the rows that a filter keeps, group by group.

Each row of a table has a code: 0 when a panel does not count it, else the number of its group. `counted` goes over the
rows once, in blocks, and adds up what the panels of one table ask for. It never copies the rows: a row that the panel leaves
out is counted as code 0, whose sums nobody reads.

A small table is added up with NumPy. A large one has the compiled loops of `kernel`, on several threads, which give the same
numbers: the blocks do not depend on how many threads there are, and are put together in their order.

Threads of Python and not of Numba (prange), whose own may be used by one caller at a time: a dashboard answers several.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property
from typing import TypeVar

import numpy as np

from ...kernels.when_to_use import pays
from ...machine import cores

FEW = 200_000  # a table of fewer rows is added up with NumPy, in less time than it takes to load the compiled loops
BLOCK = 1 << 20  # rows a thread takes at a time
LANES = 4  # sums that the compiled loops keep side by side (see kernel)
WIDE = 4096  # for more groups than this they keep one
ONE = np.ones(1)  # the weight of every row of a table without weights
LOTS = 100  # the lots that households are in (core.result_tables.chance_margin)

_T = TypeVar("_T")


@dataclass(frozen=True)
class Asked:
    """What one panel wants of the rows."""

    codes: np.ndarray  # unsigned: the group of each row, 0 for a row it leaves out
    groups: int
    values: np.ndarray | None = None  # what is added up (total), or looked through for the least and the largest
    extremes: bool = False


@dataclass
class Counted:
    """What was found, with a place for each group; that of group k is k - 1."""

    rows: np.ndarray  # int64: how many rows, whatever their weight
    weights: np.ndarray  # float64: their weight
    total: np.ndarray | None = None  # the weighted sum of the values
    # the least and the largest value of the rows with a weight; inf and -inf where there is none
    low: np.ndarray | None = None
    high: np.ndarray | None = None


def counted(
    asked: Sequence[Asked],
    keep: np.ndarray | None = None,
    weight: np.ndarray | None = None,
    lots: np.ndarray | None = None,
) -> list[Counted]:
    """What each panel of a table asked for, over the rows that `keep` says (None: all of them), each counting its
    weight (None: 1). lots: the lot of each row, to count each group lot by lot: its LOTS numbers stand after each other."""
    if not asked:
        return []
    n = len(asked[0].codes)

    def block(first: int, last: int) -> list[Counted]:
        some = _Some(last - first, None if keep is None else keep[first:last])
        return [_block(a, first, last, some, weight, pays(n, FEW), lots) for a in asked]

    most = max(a.groups for a in asked) * (1 if lots is None else LOTS)
    blocks = in_blocks(block, n, max(BLOCK, 8 * most))
    out = blocks[0]
    for more in blocks[1:]:
        for whole, its in zip(out, more, strict=True):
            _add(whole, its)
    if weight is None:
        for each in out:
            each.weights = each.rows.astype(np.float64)
    return out


def every_row(n: int, keep: np.ndarray | None = None, weight: np.ndarray | None = None) -> Counted:
    """What `counted` gives for a panel of one group that every one of the n rows is in."""
    rows = n if keep is None else int(np.count_nonzero(keep))
    if weight is not None:
        weights = float(weight.sum() if keep is None else weight.sum(where=keep))
    else:
        weights = float(rows)
    return Counted(np.array([rows]), np.array([weights]))


def _add(whole: Counted, more: Counted) -> None:
    whole.rows += more.rows
    whole.weights += more.weights
    if whole.total is not None and more.total is not None:
        whole.total += more.total
    if whole.low is not None and more.low is not None:
        np.minimum(whole.low, more.low, out=whole.low)
    if whole.high is not None and more.high is not None:
        np.maximum(whole.high, more.high, out=whole.high)


class _Some:
    """The rows of a block that the filter keeps."""

    def __init__(self, n: int, keep: np.ndarray | None) -> None:
        """keep: a flag for each of the block's n rows (None: all are kept)."""
        self._n, self.keep = n, keep
        self.most = keep is None or 2 * int(np.count_nonzero(keep)) > n

    @cached_property
    def flags(self) -> np.ndarray:
        return _closed(np.ones(self._n, np.uint8) if self.keep is None else np.asarray(self.keep).view(np.uint8))

    @cached_property
    def places(self) -> np.ndarray:
        """The places of the rows that are kept."""
        if self.keep is None:
            return _closed(np.arange(self._n, dtype=np.uint32))
        from .counting_kernel import places

        at = np.empty(self._n + 1, np.uint32)  # one more: a place is written before it is known to be kept
        return _closed(at[: places(self.flags, at)])


def _block(
    asked: Asked,
    first: int,
    last: int,
    some: _Some,
    weight: np.ndarray | None,
    compiled: bool,
    lots: np.ndarray | None = None,
) -> Counted:
    """What a panel asked for, of the rows from first to last."""
    codes, size = _closed(asked.codes[first:last]), asked.groups + 1
    if lots is not None:
        codes, size = _closed(_by_lot(codes, lots[first:last])), asked.groups * LOTS + 1
    w = None if weight is None else _closed(weight[first:last])
    v = None if asked.values is None else _closed(asked.values[first:last])
    if compiled:
        return _loops(codes, size, some, w, v, asked.extremes)
    return _numpy(codes, size, some.keep, w, v, asked.extremes)


def _by_lot(codes: np.ndarray, lots: np.ndarray) -> np.ndarray:
    """The code of each row's group and lot in one: 1 to LOTS for the first group, and 0 for a row that is left out."""
    out = codes.astype(np.uint32)
    there = out > 0
    out *= LOTS
    out += lots
    out -= LOTS - 1
    out *= there
    return out


def _closed(a: np.ndarray) -> np.ndarray:
    """The array closed to writing, as one read from a file is: the loops are compiled once for each type of array."""
    a = np.asarray(a).view()
    a.flags.writeable = False
    return a


def _numpy(
    codes: np.ndarray, size: int, keep: np.ndarray | None, w: np.ndarray | None, v: np.ndarray | None, extremes: bool
) -> Counted:
    at = codes if keep is None else np.where(keep, codes, 0)
    out = Counted(np.bincount(at, minlength=size)[1:], np.zeros(size - 1))
    if w is not None:
        out.weights = np.bincount(at, weights=w, minlength=size)[1:]
    if v is None:
        return out
    if not extremes:
        wide = v.astype(np.float64)
        out.total = np.bincount(at, weights=wide if w is None else wide * w, minlength=size)[1:]
        return out
    out.low, out.high = np.full(size, np.inf), np.full(size, -np.inf)
    there = at > 0 if w is None else (at > 0) & (w > 0)
    np.minimum.at(out.low, at[there], v[there])
    np.maximum.at(out.high, at[there], v[there])
    out.low, out.high = out.low[1:], out.high[1:]
    return out


def _loops(
    codes: np.ndarray, size: int, some: _Some, w: np.ndarray | None, v: np.ndarray | None, extremes: bool
) -> Counted:
    from .counting_kernel import add, count, count_flags, reach  # Numba is loaded only for a large table

    lanes = 1 if size > WIDE else LANES
    weight, by = (_closed(ONE), 0) if w is None else (w, 1)
    rows = np.zeros((lanes, size), np.int64)
    if some.most:
        count_flags(codes, some.flags, rows)
    else:
        count(codes, some.places, rows)
    out = Counted(rows.sum(0)[1:], np.zeros(size - 1))
    if w is not None:
        sums = np.zeros((lanes, size))
        add(codes, some.places, w, _closed(ONE), 0, sums)
        out.weights = sums.sum(0)[1:]
    if v is not None and extremes:
        low, high = np.full(size, np.inf), np.full(size, -np.inf)
        reach(codes, some.places, v, weight, by, low, high)
        out.low, out.high = low[1:], high[1:]
    elif v is not None:
        sums = np.zeros((lanes, size))
        add(codes, some.places, v, weight, by, sums)
        out.total = sums.sum(0)[1:]
    return out


def led(parent: np.ndarray, above: np.ndarray, own: np.ndarray | None = None) -> np.ndarray:
    """Which rows are kept: those whose row of the table above is (`parent`, -1 for none), and that `own` keeps."""
    table = np.append(above, False)  # the last place, which -1 is
    out = np.empty(len(parent), bool)

    def some(first: int, last: int) -> None:
        np.take(table, parent[first:last], out=out[first:last], mode="wrap")
        if own is not None:
            out[first:last] &= own[first:last]

    in_blocks(some, len(parent))
    return out


def taken(codes: np.ndarray, table: np.ndarray) -> np.ndarray:
    """table[codes], for a table of flags."""
    if not pays(len(codes), FEW):
        return table[codes]
    from .counting_kernel import take

    out, table = np.empty(len(codes), bool), _closed(table)
    in_blocks(lambda first, last: take(_closed(codes[first:last]), table, out[first:last]), len(codes))
    return out


def in_blocks(do: Callable[[int, int], _T], n: int, size: int = BLOCK) -> list[_T]:
    """What `do` gives for each block of n rows, from its first to its last, on several threads."""
    starts = range(0, max(n, 1), size)
    threads = min(cores.threads(), len(starts))
    if threads == 1:
        return [do(first, min(first + size, n)) for first in starts]
    with ThreadPoolExecutor(threads, thread_name_prefix="choicegraph-dashboard") as pool:
        return list(pool.map(lambda first: do(first, min(first + size, n)), starts))
