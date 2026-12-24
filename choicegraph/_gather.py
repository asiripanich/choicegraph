"""Numba kernels behind large skim lookups: data.gather_od, and the pairs of small zones
(twozone.PairSkim.overlay). They are a module of their own so that a small lookup does not load
Numba, and so that `choicegraph compile` finds them."""

import numba
import numpy as np


@numba.njit(parallel=True, cache=True, nogil=True)
def gather(m, o, d, rows, out):
    for i in numba.prange(rows.size):
        r = rows[i]
        out[r] = m[o[r], d[r]]


@numba.njit(parallel=True, cache=True, nogil=True)
def gather_coded(codes, values, o, d, rows, out):
    for i in numba.prange(rows.size):
        r = rows[i]
        out[r] = values[codes[o[r], d[r]]]


@numba.njit(parallel=True, cache=True, nogil=True)
def overlay(start, dest, values, o, d, out):
    for i in numba.prange(o.size):
        lo, end = start[o[i]], start[o[i] + 1]
        hi = end
        while lo < hi:
            mid = (lo + hi) >> 1
            if dest[mid] < d[i]:
                lo = mid + 1
            else:
                hi = mid
        if lo < end and dest[lo] == d[i] and not np.isnan(values[lo]):
            out[i] = values[lo]
