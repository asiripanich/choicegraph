"""Numba kernels behind rng.pick, rng.pick_counts and rng.sample_rows for large problems.

Same answer as their numpy branch, without its (n, J) running-share and
comparison arrays: each row's running share is built in a reused buffer and each
draw is a binary search, so k draws cost k log J, not k J."""

import numba
import numpy as np


@numba.njit(parallel=True, cache=True, nogil=True)
def inverse_cdf(P, U, out, blocks):
    n, J = P.shape
    k = U.shape[1]
    for b in numba.prange(blocks):
        buf = np.empty(J)
        for i in range(b * n // blocks, (b + 1) * n // blocks):
            c = 0.0
            for j in range(J):  # sequential, as np.cumsum
                c += P[i, j]
                buf[j] = c
            for j in range(J):
                buf[j] /= c
            for d in range(k):
                x = U[i, d]
                lo, hi = 0, J
                while lo < hi:  # first j with buf[j] > x
                    mid = (lo + hi) // 2
                    if buf[mid] > x:
                        hi = mid
                    else:
                        lo = mid + 1
                out[i, d] = lo if lo < J else 0  # 0 when none passes, as argmax does


@numba.njit(parallel=True, cache=True, nogil=True)
def sample_rows(C, Q, row, U, k, at, counts, prob):
    """rng.sample_rows: chooser i makes its first k[i] draws of U[i] from row row[i] of the
    running shares C. The draws are sorted in place, so a chooser costs k log J."""
    n, size = U.shape
    J = C.shape[1]
    for i in numba.prange(n):
        g, m = row[i], k[i]
        for d in range(m):
            x = U[i, d]
            lo, hi = 0, J
            while lo < hi:  # first j with C[g, j] > x
                mid = (lo + hi) // 2
                if C[g, mid] > x:
                    hi = mid
                else:
                    lo = mid + 1
            j = lo if lo < J else 0
            e = d
            while e > 0 and at[i, e - 1] > j:  # keep the draws so far in table order
                at[i, e] = at[i, e - 1]
                e -= 1
            at[i, e] = j
        d = 0
        while d < m:
            e = d + 1
            while e < m and at[i, e] == at[i, d]:
                e += 1
            counts[i, d] = e - d
            prob[i, d] = Q[g, at[i, d]]
            for f in range(d + 1, e):
                at[i, f], counts[i, f], prob[i, f] = 0, 0, 0.0
            d = e
        for d in range(m, size):
            at[i, d], counts[i, d], prob[i, d] = 0, 0, 0.0
