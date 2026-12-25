"""Counting the rows that a filter keeps, group by group.

Each row of a table has a code: 0 when a panel does not count it, else the number of its group. `counted` goes over the
rows once, in blocks, and adds up what the panels of one table ask for. It never copies the rows: a row that the filter leaves
out is counted as code 0, whose sums nobody reads.

A small table is added up with NumPy. A large one has the compiled loops of `kernel`, on several threads, which give the same
numbers: the blocks do not depend on how many threads there are, and are put together in their order.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ...machine import cores

FEW = 200_000  # a table of fewer rows is added up with NumPy, in less time than it takes to load the compiled loops
BLOCK = 1 << 20  # rows a thread takes at a time
LANES = 4  # sums that the compiled loops keep side by side (see kernel)
WIDE = 4096  # a panel with more groups than this has one lane
ONE = np.ones(1)  # the weight of every row of a table without weights
ALL = np.ones(1, bool)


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
    low: np.ndarray | None = (
        None  # the least and the largest value of the rows with a weight; inf and -inf where there is none
    )
    high: np.ndarray | None = None


def counted(asked: Sequence[Asked], keep: np.ndarray | None = None, weight: np.ndarray | None = None) -> list[Counted]:
    """What each panel of a table asked for, over the rows that `keep` says (None: all of them), each counting its
    weight (None: 1)."""
    if not asked:
        return []
    n = len(asked[0].codes)
    size = max(BLOCK, 8 * max(a.groups for a in asked))
    starts = range(0, max(n, 1), size)
    part = lambda first: [_block(a, first, min(first + size, n), keep, weight, n >= FEW) for a in asked]
    threads = min(cores.threads(), len(starts))
    if threads > 1:
        with ThreadPoolExecutor(threads, thread_name_prefix="choicegraph-dashboard") as pool:
            blocks = list(pool.map(part, starts))
    else:
        blocks = [part(first) for first in starts]
    out = blocks[0]
    for block in blocks[1:]:
        for whole, more in zip(out, block, strict=True):
            _add(whole, more)
    for each in out:
        if weight is None:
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


def _block(
    asked: Asked, first: int, last: int, keep: np.ndarray | None, weight: np.ndarray | None, compiled: bool
) -> Counted:
    """The rows from first to last."""
    codes = _closed(asked.codes[first:last])
    kept = None if keep is None else _closed(keep[first:last])
    w = None if weight is None else _closed(weight[first:last])
    v = None if asked.values is None else _closed(asked.values[first:last])
    return (_loops if compiled else _numpy)(codes, asked.groups + 1, kept, w, v, asked.extremes)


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
    codes: np.ndarray, size: int, keep: np.ndarray | None, w: np.ndarray | None, v: np.ndarray | None, extremes: bool
) -> Counted:
    from .kernel import add, count, reach  # Numba is loaded only for a large table

    lanes = 1 if size > WIDE else LANES
    kept, step = (_closed(ALL), 0) if keep is None else (keep, 1)
    weight, by = (_closed(ONE), 0) if w is None else (w, 1)
    rows = np.zeros((lanes, size), np.int64)
    count(codes, kept, step, rows)
    out = Counted(rows.sum(0)[1:], np.zeros(size - 1))
    if w is not None:
        sums = np.zeros((lanes, size))
        add(codes, kept, step, w, _closed(ONE), 0, sums)
        out.weights = sums.sum(0)[1:]
    if v is not None and extremes:
        low, high = np.full((lanes, size), np.inf), np.full((lanes, size), -np.inf)
        reach(codes, kept, step, v, weight, by, low, high)
        out.low, out.high = low.min(0)[1:], high.max(0)[1:]
    elif v is not None:
        sums = np.zeros((lanes, size))
        add(codes, kept, step, v, weight, by, sums)
        out.total = sums.sum(0)[1:]
    return out


def led(parent: np.ndarray, above: np.ndarray, own: np.ndarray | None = None) -> np.ndarray:
    """Which rows are kept: those whose row of the table above is (`parent`, below 0 for none), and that `own` keeps."""
    n = len(parent)
    if not len(above):
        return np.zeros(n, bool)
    if n < FEW:
        kept = (parent >= 0) & above[parent]
        return kept if own is None else kept & own
    from .kernel import lead

    out = np.empty(n, bool)
    parent, above = _closed(parent), _closed(above)
    mine, step = _closed(ALL if own is None else own), int(own is not None)
    starts = range(0, n, BLOCK)
    with ThreadPoolExecutor(min(cores.threads(), len(starts))) as pool:
        list(pool.map(lambda a: lead(a, min(a + BLOCK, n), parent, above, mine, step, out), starts))
    return out
