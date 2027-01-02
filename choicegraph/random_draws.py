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
alternative. ``pick``, ``pick_counts`` and ``sample_rows`` turn draws into choices: each draw picks the first
alternative whose running share of the row's probabilities passes it (inverse
CDF). Large problems run that search on all cores, one binary search per draw.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

import numpy as np
import polars as pl

from .kernels.when_to_use import pays

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)
_BELOW_ONE = 1.0 - 2.0**-53  # the largest draw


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
    """Entry point: one per model run. suffix: ends every name, for draws of the same steps that are others."""

    def __init__(self, seed: int, suffix: str = ""):
        self.seed, self.suffix = int(seed), suffix

    def step(self, name: str) -> "StepStream":
        return StepStream(_key(self.seed, name + self.suffix))

    def for_trips(self, name: str, ids: np.ndarray, trips: np.ndarray, rows: pl.DataFrame) -> np.ndarray:
        """A draw for each trip of the choosers `ids`, (rows, 1): it depends on the chooser and on `trips`, a number for
        the trip's two ends. rows: what else is known of the choosers, which the draw does not depend on."""
        return self.step(name).uniform(ids, trips[:, None])

    def apart(self, suffix: str) -> "RandomStreams":
        """The same streams with other draws: `suffix` ends their names."""
        return RandomStreams(self.seed, suffix)


class StepStream:
    def __init__(self, key: np.uint64):
        self.key = key

    def uniform(self, ids, k: int | np.ndarray = 1) -> np.ndarray:
        """Uniform(0,1) draws, shape (len(ids), k); row i depends only on ids[i].

        k is a count (draws 0 to k - 1) or an array of draw keys, one per column:
        column j then depends only on ids[i] and k[j], not on its place or on the other
        columns (alt_keys names alternatives this way). An array (len(ids), columns) of keys
        gives each row its own."""
        ids = np.asarray(ids).astype(np.uint64)
        draws = np.arange(k, dtype=np.uint64) if isinstance(k, (int, np.integer)) else np.asarray(k, dtype=np.uint64)
        with np.errstate(over="ignore"):
            x = _mix(ids[:, None] * _GOLDEN ^ self.key) + (draws if draws.ndim == 2 else draws[None, :]) * _M1
        bits = _mix(x) >> np.uint64(11)  # top 53 bits
        # the highest bits round to 1.0, whose error term would be infinite: keep below 1
        return np.minimum((bits.astype(np.float64) + 0.5) / float(1 << 53), _BELOW_ONE)

    def apart(self) -> "StepStream":
        """A second stream of the step, for the rows that draw once more."""
        return StepStream(self.key ^ np.uint64(0x5BD1E995))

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
    if not pays(P.size, PARALLEL_PICK_MIN):
        cum = np.cumsum(P, axis=1)
        with np.errstate(invalid="ignore"):  # a row with nothing available picks column 0
            cum /= cum[:, -1:]
        return np.stack([np.argmax(cum > U[:, d : d + 1], axis=1) for d in range(U.shape[1])], axis=1)
    import numba

    from .kernels.draw_choices import inverse_cdf  # imported only for large problems

    out = np.empty(U.shape, dtype=np.int64)
    inverse_cdf(
        np.ascontiguousarray(P, dtype=np.float64), np.ascontiguousarray(U), out, min(n, numba.get_num_threads() * 8)
    )
    return out


def tally(at: np.ndarray, prob: np.ndarray, drawn: np.ndarray, J: int):
    """Each chooser's first drawn[i] draws in table order, with repeats counted once."""
    n, k = at.shape
    at = np.where(np.arange(k)[None, :] < drawn[:, None], at, J)  # later draws go last, then out
    order = np.argsort(at, axis=1, kind="stable")
    at, prob = np.take_along_axis(at, order, axis=1), np.take_along_axis(prob, order, axis=1)
    new = np.ones((n, k), dtype=bool)
    new[:, 1:] = at[:, 1:] != at[:, :-1]
    run = np.cumsum(new.ravel()) - 1
    counts = np.where(new, np.bincount(run)[run].reshape(n, k), 0) if k and n else np.zeros((n, k), np.int64)
    counts[at == J] = 0
    return np.where(at == J, 0, at), counts, prob


def sample_rows(Q: np.ndarray, row: np.ndarray, U: np.ndarray, k: np.ndarray):
    """A sample for each chooser, drawn with replacement: chooser i makes the first k[i]
    of its draws U[i] from row row[i] of the probabilities Q (rows, J), as pick_counts
    would. Many choosers may share a row, and nothing of size (choosers, J) is made.

    Returns (at, counts, prob), each (choosers, draws): the columns of Q drawn, in table
    order, how many times each was drawn, and its probability. A column drawn several
    times is held once; the spare places have count 0 (and column 0, probability 0)."""
    n, size = U.shape
    cum = np.cumsum(Q, axis=1)
    with np.errstate(invalid="ignore"):  # a row with nothing available picks column 0
        cum /= cum[:, -1:]
    row, k = np.asarray(row, dtype=np.int64), np.asarray(k, dtype=np.int64)
    if pays(n * Q.shape[1], PARALLEL_PICK_MIN):
        from .kernels import draw_choices as _pick  # imported only for large problems

        out = np.empty((n, size), np.int64), np.empty((n, size), np.int64), np.empty((n, size))
        _pick.sample_rows(cum, np.ascontiguousarray(Q, dtype=np.float64), row, np.ascontiguousarray(U), k, *out)
        return out
    mine = cum[row]
    found = [np.argmax(mine > U[:, d : d + 1], axis=1) for d in range(size)]
    idx = np.stack(found, axis=1) if found else np.empty((n, 0), np.int64)
    at, counts, prob = tally(idx, Q[row[:, None], idx], k, Q.shape[1])
    return np.where(counts > 0, at, 0), counts, np.where(counts > 0, prob, 0.0)


class NestKeys:
    """The nests of a nested logit, as pick_with_errors reads them. Nests are numbered
    parents first.

    parent: each nest's parent nest, -1 at the root.
    mu:     (n, nests), each chooser's scale of each nest, relative to the root.
    keys:   each nest's draw key (nest_keys).
    leaf:   the nest holding each column of the utilities, -1 at the root."""

    def __init__(
        self, parent: Sequence[int] | np.ndarray, mu: np.ndarray, keys: np.ndarray, leaf: Sequence[int] | np.ndarray
    ):
        self.parent = np.asarray(parent, dtype=np.int64)
        self.mu = np.ascontiguousarray(mu, dtype=np.float64)
        self.keys = np.asarray(keys, dtype=np.uint64)
        self.leaf = np.asarray(leaf, dtype=np.int64)


def nest_keys(names: Iterable[str]) -> np.ndarray:
    """The draw key of each nest, a hash of its name. The key after it is the nest's too
    (a nest takes two draws), so nests and alternatives are hashed apart."""
    return np.array([_key("nest", x) for x in names], dtype=np.uint64)


def _log_stable(alpha: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """kernels.explicit_error_terms.log_stable for arrays."""
    one = alpha >= 1.0
    al = np.where(one, 0.5, alpha)
    t = np.pi * a
    out = (
        np.log(np.sin(al * t))
        - np.log(np.sin(t)) / al
        + ((1.0 - al) / al) * (np.log(np.sin((1.0 - al) * t)) - np.log(-np.log(b)))
    )
    return np.where(one, 0.0, out)


def error_terms(
    ids: np.ndarray | Sequence[int], keys: np.ndarray, stream: StepStream, nests: NestKeys | None = None
) -> np.ndarray:
    """The error term of every row and column, (n, J): what pick_with_errors adds to the
    utilities. For looking at a few choosers (explain); a pick of many never builds it."""
    ids = np.asarray(ids).astype(np.uint64)
    keys = np.asarray(keys, dtype=np.uint64)
    G = stream.gumbel(ids, keys)
    if nests is not None and len(nests.parent):
        with np.errstate(over="ignore"):
            a, b = stream.uniform(ids, nests.keys), stream.uniform(ids, nests.keys + np.uint64(1))
        shared = np.empty((len(ids), len(nests.parent)))
        for k, p in enumerate(nests.parent):
            mu = nests.mu[:, k]
            up = 0.0 if p < 0 else shared[:, p]
            shared[:, k] = up + mu * _log_stable(mu if p < 0 else mu / nests.mu[:, p], a[:, k], b[:, k])
        inside = nests.leaf >= 0
        at = nests.leaf[inside]
        G[:, inside] = shared[:, at] + nests.mu[:, at] * G[:, inside]
    return G


def pick_with_errors(
    U: np.ndarray, ids, keys: np.ndarray, stream: StepStream, nests: NestKeys | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Column with the highest utility plus error in each row of U (n, J), and the margin
    it won by (the runner-up's total below the winner's; inf with one alternative).

    The error of row i and column j is a standard Gumbel draw that depends only on the
    stream, ids[i] and keys[j] (alt_keys). A column at -inf is never chosen and costs no
    draw. With nests, a column in a nest scales its draw by the nest's scale and adds a
    term its nest shares for each nest above it, which gives the nested logit shares
    exactly (kernels.explicit_error_terms). Large problems run in a compiled loop on all cores that keeps nothing
    of size (n, J) besides U; it and the numpy branch below make the same draws, and could
    differ only where two totals are equal to the last bit of a logarithm."""
    n, J = U.shape  # keys may be (n, J) too, when each row holds alternatives of its own
    ids = np.asarray(ids).astype(np.uint64)
    keys = np.asarray(keys, dtype=np.uint64)
    if nests is not None and not len(nests.parent):
        nests = None
    if not pays(U.size, PARALLEL_PICK_MIN) or keys.ndim == 2:
        if not U.size:
            return np.zeros(n, dtype=np.int64), np.full(n, np.inf)
        T = U + error_terms(ids, keys, stream, nests)
        idx = np.argmax(T, axis=1)
        if J == 1:
            return idx, np.full(n, np.inf)
        top = np.partition(T, J - 2, axis=1)[:, J - 2 :]
        with np.errstate(invalid="ignore"):  # a row with nothing available has no margin
            return idx, top[:, 1] - top[:, 0]
    from .kernels import explicit_error_terms  # imported only for large problems

    out, margin = np.empty(n, dtype=np.int64), np.empty(n)
    U = np.ascontiguousarray(U, dtype=np.float64)
    if nests is None:
        explicit_error_terms.argmax_with_errors(U, ids, keys, stream.key, out, margin)
    else:
        explicit_error_terms.argmax_with_nested_errors(
            U, ids, keys, stream.key, nests.parent, nests.mu, nests.keys, nests.leaf, out, margin
        )
    return out, margin
