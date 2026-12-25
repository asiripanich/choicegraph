"""The compiled loops behind core.dashboard.counting for large tables. They are a module of their own so that counting a small
table does not load Numba.

`step` and `by` are 0 for an array of one place that holds for every row, else 1. The first dimension of the sums is the
lanes, 1 or 4 of them: one is taken for each row in turn, so that two rows of one group don't wait for each other.
"""

import numba


@numba.njit(cache=True, nogil=True)
def count(codes, keep, step, rows):
    lane = rows.shape[0] - 1
    for i in range(codes.size):
        rows[i & lane, codes[i] * keep[i * step]] += 1


@numba.njit(cache=True, nogil=True)
def add(codes, keep, step, values, weight, by, sums):
    lane = sums.shape[0] - 1
    for i in range(codes.size):
        sums[i & lane, codes[i] * keep[i * step]] += values[i] * weight[i * by]


@numba.njit(cache=True, nogil=True)
def reach(codes, keep, step, values, weight, by, low, high):
    lane = low.shape[0] - 1
    for i in range(codes.size):
        if keep[i * step] and weight[i * by] > 0:
            v, k = values[i], codes[i]
            if v < low[i & lane, k]:
                low[i & lane, k] = v
            if v > high[i & lane, k]:
                high[i & lane, k] = v


@numba.njit(cache=True, nogil=True)
def lead(first, last, parent, above, own, step, out):
    kept = 0
    for i in range(first, last):
        p = parent[i]
        out[i] = own[i * step] and p >= 0 and above[p]
        kept += out[i]
    return kept
