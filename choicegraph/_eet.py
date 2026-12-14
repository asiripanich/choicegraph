"""Numba kernel behind rng.pick_with_errors for large problems.

Each chooser takes the alternative with the highest utility plus error term. The error
is drawn inside the loop from the chooser's and the alternative's keys (the hash of
rng.StepStream.uniform, one value at a time), so nothing of size (n, J) is made besides
the utilities, and an unavailable alternative costs no draw."""

import math

import numba
import numpy as np

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)
_INV53 = 1.0 / float(1 << 53)


@numba.njit(inline="always")
def _mix(x):
    x = x + _GOLDEN
    x = (x ^ (x >> np.uint64(30))) * _M1
    x = (x ^ (x >> np.uint64(27))) * _M2
    return x ^ (x >> np.uint64(31))


@numba.njit(inline="always")
def unit(row_key, alt_key):
    """Uniform(0,1) of one chooser and one alternative, as StepStream.uniform gives it."""
    return (np.float64(_mix(row_key + alt_key * _M1) >> np.uint64(11)) + 0.5) * _INV53


@numba.njit(parallel=True, cache=True, nogil=True)
def argmax_with_errors(U, ids, keys, step_key, out, margin):
    n, J = U.shape
    for i in numba.prange(n):
        row = _mix(ids[i] * _GOLDEN ^ step_key)
        best, second, arg = -np.inf, -np.inf, 0
        for j in range(J):
            u = U[i, j]
            if u == -np.inf:
                continue
            t = u - math.log(-math.log(unit(row, keys[j])))
            if t > best:
                second, best, arg = best, t, j
            elif t > second:
                second = t
        out[i] = arg
        margin[i] = best - second
