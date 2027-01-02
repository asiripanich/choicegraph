"""The compiled loops behind core.result_tables.counting for large tables. They are a module of their own so that counting a small
table does not load Numba.

`places` lists the rows that a filter keeps, and the loops go over that list (`at`). A count can also be had from the flags (1
for a row that is kept, 0 for one left out), which is faster when most rows are kept: a flag is added to its group's count, so no
row takes a branch.

The sums have four rows, or one for very many groups, which the rows of the table take in turn: two rows of one group then
don't wait for each other. `by` is 0 for a weight of one place that holds for every row, else 1. Codes are read as uint32 because
Numba looks out for negative places of signed numbers, which takes longer than the sum.
"""

import numba
import numpy as np

from ...kernels.cache import guard_saves

guard_saves()


@numba.njit(cache=True, nogil=True)
def places(keep, at):
    k = 0
    for i in range(keep.size):
        at[k] = i
        k += keep[i]
    return k


@numba.njit(cache=True, nogil=True)
def count_flags(codes, keep, rows):
    n, lane = codes.size, rows.shape[0] - 1
    a, b, c, d = rows[0], rows[1 & lane], rows[2 & lane], rows[3 & lane]
    fours = n - n % 4
    for i in range(0, fours, 4):
        a[np.uint32(codes[i])] += keep[i]
        b[np.uint32(codes[i + 1])] += keep[i + 1]
        c[np.uint32(codes[i + 2])] += keep[i + 2]
        d[np.uint32(codes[i + 3])] += keep[i + 3]
    for i in range(fours, n):
        a[np.uint32(codes[i])] += keep[i]


@numba.njit(cache=True, nogil=True)
def count(codes, at, rows):
    n, lane = at.size, rows.shape[0] - 1
    a, b, c, d = rows[0], rows[1 & lane], rows[2 & lane], rows[3 & lane]
    fours = n - n % 4
    for i in range(0, fours, 4):
        a[np.uint32(codes[at[i]])] += 1
        b[np.uint32(codes[at[i + 1]])] += 1
        c[np.uint32(codes[at[i + 2]])] += 1
        d[np.uint32(codes[at[i + 3]])] += 1
    for i in range(fours, n):
        a[np.uint32(codes[at[i]])] += 1


@numba.njit(cache=True, nogil=True)
def add(codes, at, values, weight, by, sums):
    n, lane = at.size, sums.shape[0] - 1
    a, b, c, d = sums[0], sums[1 & lane], sums[2 & lane], sums[3 & lane]
    fours = n - n % 4
    for k in range(0, fours, 4):
        w, x, y, z = at[k], at[k + 1], at[k + 2], at[k + 3]
        a[np.uint32(codes[w])] += values[w] * weight[w * by]
        b[np.uint32(codes[x])] += values[x] * weight[x * by]
        c[np.uint32(codes[y])] += values[y] * weight[y * by]
        d[np.uint32(codes[z])] += values[z] * weight[z * by]
    for k in range(fours, n):
        w = at[k]
        a[np.uint32(codes[w])] += values[w] * weight[w * by]


@numba.njit(cache=True, nogil=True)
def reach(codes, at, values, weight, by, low, high):
    for k in range(at.size):
        i = at[k]
        if weight[i * by] > 0:
            v, g = values[i], np.uint32(codes[i])
            low[g] = min(low[g], v)
            high[g] = max(high[g], v)


@numba.njit(cache=True, nogil=True)
def take(codes, table, out):
    for i in range(codes.size):
        out[i] = table[np.uint32(codes[i])]
