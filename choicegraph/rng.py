"""Keyed random streams.

Every draw is a pure function of (seed, step name, agent id, draw index).
Consequences:

* results do not depend on chunk size, process count or row order;
* the same agent gets the same draws in a base and a project run
  (common random numbers), so differences reflect the scenario, not noise;
* no generator state is carried between steps.

The hash is splitmix64, vectorised over numpy uint64 arrays.

``pick_with_errors`` chooses with explicit error terms: each chooser takes the
alternative with the highest utility plus a Gumbel error keyed by the chooser and the
alternative. ``pick`` and ``pick_counts`` turn draws into choices: each draw picks the first
alternative whose running share of the row's probabilities passes it (inverse
CDF). Large problems run that search on all cores, one binary search per draw.
"""

from __future__ import annotations

import hashlib

import numpy as np

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)


def _mix(x: np.ndarray) -> np.ndarray:
    with np.errstate(over="ignore"):
        x = x + _GOLDEN
        x = (x ^ (x >> np.uint64(30))) * _M1
        x = (x ^ (x >> np.uint64(27))) * _M2
        return x ^ (x >> np.uint64(31))


def _key(*parts: object) -> np.uint64:
    digest = hashlib.blake2b("|".join(map(str, parts)).encode(), digest_size=8).digest()
    return np.uint64(int.from_bytes(digest, "little"))


class RandomStreams:
    """Entry point: one per model run."""

    def __init__(self, seed: int):
        self.seed = int(seed)

    def step(self, name: str) -> "StepStream":
        return StepStream(_key(self.seed, name))


class StepStream:
    def __init__(self, key: np.uint64):
        self.key = key

    def uniform(self, ids, k: int | np.ndarray = 1) -> np.ndarray:
        """Uniform(0,1) draws, shape (len(ids), k); row i depends only on ids[i].

        k is a count (draws 0 to k - 1) or an array of draw keys, one per column:
        column j then depends only on ids[i] and k[j], not on its place or on the other
        columns (alt_keys names alternatives this way)."""
        ids = np.asarray(ids).astype(np.uint64)
        draws = np.arange(k, dtype=np.uint64) if isinstance(k, (int, np.integer)) else np.asarray(k, dtype=np.uint64)
        with np.errstate(over="ignore"):
            x = _mix(ids[:, None] * _GOLDEN ^ self.key) + draws[None, :] * _M1
        bits = _mix(x) >> np.uint64(11)  # top 53 bits
        return (bits.astype(np.float64) + 0.5) / float(1 << 53)

    def gumbel(self, ids, k: int | np.ndarray) -> np.ndarray:
        """Standard Gumbel draws for explicit error terms; k as in uniform."""
        return -np.log(-np.log(self.uniform(ids, k)))


def alt_keys(alternatives) -> np.ndarray:
    """The draw key of each alternative, for an error term that belongs to the chooser
    and the alternative and to nothing else. An alternative that is a row of a table
    (a zone) is keyed by its id, a named one (drive, walk) by a hash of its name. So a
    chooser's error term for zone 17 is the same whichever zones are in the sample, and
    for walk the same whichever modes the spec lists beside it."""
    a = np.asarray(alternatives)
    if a.dtype.kind in "iu":
        return a.astype(np.uint64)
    return np.array([_key("alternative", x) for x in a.tolist()], dtype=np.uint64)


# ---------------------------------------------------------------- draws into choices
PARALLEL_PICK_MIN = 1_000_000  # cells (rows x alternatives); below this numpy is quicker than starting threads


def pick(P: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Column chosen in each row of P (n, J) by its uniform draw u (n,): the first
    column whose running share of the row passes the draw."""
    return _inverse_cdf(P, np.asarray(u, dtype=np.float64).reshape(-1, 1))[:, 0]


def pick_counts(P: np.ndarray, U: np.ndarray) -> np.ndarray:
    """Times each column of P (n, J) is picked by the k draws in each row of U (n, k)."""
    n, J = P.shape
    idx = _inverse_cdf(P, np.asarray(U, dtype=np.float64))
    flat = (np.arange(n, dtype=np.int64)[:, None] * J + idx).ravel()
    return np.bincount(flat, minlength=n * J).reshape(n, J)


def _inverse_cdf(P: np.ndarray, U: np.ndarray) -> np.ndarray:
    n, J = P.shape
    if P.size < PARALLEL_PICK_MIN:
        cum = np.cumsum(P, axis=1)
        with np.errstate(invalid="ignore"):  # a row with nothing available picks column 0
            cum /= cum[:, -1:]
        return np.stack([np.argmax(cum > U[:, d : d + 1], axis=1) for d in range(U.shape[1])], axis=1)
    import numba
    from ._pick import inverse_cdf  # imported only for large problems

    out = np.empty(U.shape, dtype=np.int64)
    inverse_cdf(
        np.ascontiguousarray(P, dtype=np.float64), np.ascontiguousarray(U), out, min(n, numba.get_num_threads() * 8)
    )
    return out


def pick_with_errors(U: np.ndarray, ids, keys: np.ndarray, stream: StepStream) -> tuple[np.ndarray, np.ndarray]:
    """Column with the highest utility plus error in each row of U (n, J), and the margin
    it won by (the runner-up's total below the winner's; inf with one alternative).

    The error of row i and column j is a standard Gumbel draw that depends only on the
    stream, ids[i] and keys[j] (alt_keys). A column at -inf is never chosen and costs no
    draw. Large problems run in a compiled loop on all cores that keeps nothing of size
    (n, J) besides U; it and the numpy branch below make the same draws, and could differ
    only where two totals are equal to the last bit of a logarithm."""
    n, J = U.shape
    ids = np.asarray(ids).astype(np.uint64)
    keys = np.asarray(keys, dtype=np.uint64)
    if U.size < PARALLEL_PICK_MIN:
        if not U.size:
            return np.zeros(n, dtype=np.int64), np.full(n, np.inf)
        T = U + stream.gumbel(ids, keys)
        idx = np.argmax(T, axis=1)
        if J == 1:
            return idx, np.full(n, np.inf)
        top = np.partition(T, J - 2, axis=1)[:, J - 2 :]
        with np.errstate(invalid="ignore"):  # a row with nothing available has no margin
            return idx, top[:, 1] - top[:, 0]
    from ._eet import argmax_with_errors  # imported only for large problems

    out, margin = np.empty(n, dtype=np.int64), np.empty(n)
    argmax_with_errors(np.ascontiguousarray(U, dtype=np.float64), ids, keys, stream.key, out, margin)
    return out, margin
