"""Numba kernels behind large skim lookups: data.gather_od, and the pairs of small zones
(two_zone_skims.PairSkim.overlay). They are a module of their own so that a small lookup does not load
Numba, and so that `choicegraph compile` finds them."""

import numba
import numpy as np

from .every_core import every_core


@every_core
def gather(m, o, d, rows, out):
    for i in numba.prange(rows.size):
        r = rows[i]
        out[r] = m[o[r], d[r]]


@every_core
def gather_coded(codes, values, o, d, rows, out):
    for i in numba.prange(rows.size):
        r = rows[i]
        out[r] = values[codes[o[r], d[r]]]


@every_core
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
