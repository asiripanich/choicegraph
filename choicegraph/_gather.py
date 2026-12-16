"""Numba kernel behind data.gather_od for large lookups. It is a module of its own so that
Numba keeps the compiled code on disk: a function made inside another is compiled again
in every run."""

import numba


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
