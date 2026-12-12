"""Numba kernel behind rng.pick and rng.pick_counts for large problems.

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
            for j in range(J):                      # sequential, as np.cumsum
                c += P[i, j]
                buf[j] = c
            for j in range(J):
                buf[j] /= c
            for d in range(k):
                x = U[i, d]
                lo, hi = 0, J
                while lo < hi:                      # first j with buf[j] > x
                    mid = (lo + hi) // 2
                    if buf[mid] > x:
                        hi = mid
                    else:
                        lo = mid + 1
                out[i, d] = lo if lo < J else 0     # 0 when none passes, as argmax does
