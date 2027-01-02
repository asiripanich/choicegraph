"""Numba kernel behind random_draws.pick_with_errors for large problems.

Each chooser takes the alternative with the highest utility plus error term. The error
is drawn inside the loop from the chooser's and the alternative's keys (the hash of
random_draws.StepStream.uniform, one value at a time), so nothing of size (n, J) is made besides
the utilities, and an unavailable alternative costs no draw.

Nested logit uses error terms on the alternatives that give the nested logit shares
exactly. An alternative's error is its own Gumbel draw times its nest's scale, plus one
term for each nest above it that all the nest's alternatives share:

    scale(nest) * log S,   S positive stable with index scale(nest) / scale(parent)

(scales relative to the root, the root's being 1). The shared term is what makes the
alternatives of a nest alike in what the model does not see."""

import math

import numba
import numpy as np

from .every_core import every_core

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)
_INV53 = 1.0 / float(1 << 53)
_BELOW_ONE = 1.0 - 2.0**-53  # the largest draw, as in rng
_MAX_GUMBEL_BOUND = -math.log(-math.log(_BELOW_ONE)) + 1e-6  # safe ceiling for the largest possible Gumbel draw


@numba.njit(inline="always")
def _mix(x):
    x = x + _GOLDEN
    x = (x ^ (x >> np.uint64(30))) * _M1
    x = (x ^ (x >> np.uint64(27))) * _M2
    return x ^ (x >> np.uint64(31))


@numba.njit(inline="always")
def unit(row_key, alt_key):
    """Uniform(0,1) of one chooser and one alternative, as StepStream.uniform gives it."""
    return min((np.float64(_mix(row_key + alt_key * _M1) >> np.uint64(11)) + 0.5) * _INV53, _BELOW_ONE)


@numba.njit(inline="always")
def _gumbel_if_above(u, scale, second, row_key, alt_key):
    """Return u + scale * Gumbel(0, 1) if it can beat `second`, else -inf.

    Since u + scale * (-log(-log(r))) > second  <=>  -log(r) < exp((u - second) / scale)
    and -log(r) = -log(1 - (1 - r)) > 1 - r for r in (0, 1), draws with
    1 - r >= exp((u - second) / scale) cannot affect `best`, `second`, or `arg` and skip
    the two logarithms. Subtracting r from 1 avoids rounding away the margin near 1
    (1 - r is exact for r >= 0.5 by Sterbenz's lemma). When (u - second) / scale is below
    -_MAX_GUMBEL_BOUND, no draw can beat `second`, so unit() is skipped too.
    """
    if math.isfinite(second) and scale > 0.0:
        diff = (u - second) / scale
        if diff < -_MAX_GUMBEL_BOUND:
            return -np.inf
        r = unit(row_key, alt_key)
        if diff < 0.0 and 1.0 - r >= math.exp(diff) * (1.0 + 1e-12):
            return -np.inf
    else:
        r = unit(row_key, alt_key)
    return u - scale * math.log(-math.log(r))


@every_core
def argmax_with_errors(U, ids, keys, step_key, out, margin):
    n, J = U.shape
    for i in numba.prange(n):
        row = _mix(ids[i] * _GOLDEN ^ step_key)
        best, second, arg = -np.inf, -np.inf, 0
        for j in range(J):
            u = U[i, j]
            if u == -np.inf:
                continue
            t = _gumbel_if_above(u, 1.0, second, row, keys[j])
            if t > best:
                second, best, arg = best, t, j
            elif t > second:
                second = t
        out[i] = arg
        margin[i] = best - second


@numba.njit(inline="always")
def log_stable(alpha, a, b):
    """Log of a positive stable variate of index alpha (Laplace transform exp(-s^alpha))
    from two uniforms, in Kanter's form. At alpha 1 the variate is 1."""
    if alpha >= 1.0:
        return 0.0
    t = math.pi * a
    return (
        math.log(math.sin(alpha * t))
        - math.log(math.sin(t)) / alpha
        + ((1.0 - alpha) / alpha) * (math.log(math.sin((1.0 - alpha) * t)) - math.log(-math.log(b)))
    )


@every_core
def argmax_with_nested_errors(U, ids, keys, step_key, nest_parent, nest_mu, nest_keys, leaf_nest, out, margin):
    """Nests are numbered parents first: nest_parent[k] is -1 for a nest at the root.
    nest_mu[i, k] is chooser i's scale of nest k, leaf_nest[j] the nest holding column j
    (-1 at the root). A chooser costs a Gumbel per available column and two uniforms per
    nest."""
    n, J = U.shape
    K = len(nest_parent)
    for i in numba.prange(n):
        row = _mix(ids[i] * _GOLDEN ^ step_key)
        shared = np.empty(K)
        for k in range(K):
            p = nest_parent[k]
            mu = nest_mu[i, k]
            a = unit(row, nest_keys[k])
            b = unit(row, nest_keys[k] + np.uint64(1))
            if p < 0:
                shared[k] = mu * log_stable(mu, a, b)
            else:
                shared[k] = shared[p] + mu * log_stable(mu / nest_mu[i, p], a, b)
        best, second, arg = -np.inf, -np.inf, 0
        for j in range(J):
            u = U[i, j]
            if u == -np.inf:
                continue
            k = leaf_nest[j]
            if k < 0:
                t = _gumbel_if_above(u, 1.0, second, row, keys[j])
            else:
                t = _gumbel_if_above(u + shared[k], nest_mu[i, k], second, row, keys[j])
            if t > best:
                second, best, arg = best, t, j
            elif t > second:
                second = t
        out[i] = arg
        margin[i] = best - second


@every_core
def poisson_take(Q, k, ids, keys, step_key, take, q, empty):
    """Poisson sample of alternatives (zonesample) for large problems.
    q[i, j] = 1 - (1 - Q[i, j]) ** k[i] is the chance that alternative j is in chooser
    i's sample of k[i] (1 when Q is 1), and take[i, j] = 1 when i's own uniform for j
    (StepStream.uniform with j's key) falls below it. Row by row in parallel, so no
    (n, J) temporaries are made. empty[i] = 1 when chooser i took nothing though some
    alternative was possible. q can differ from NumPy's in the last bit."""
    n, J = Q.shape
    for i in numba.prange(n):
        row = _mix(ids[i] * _GOLDEN ^ step_key)
        size = float(k[i])
        took, possible = False, False
        for j in range(J):
            p = Q[i, j]
            c = 1.0 if p >= 1.0 else -math.expm1(size * math.log1p(-p))
            q[i, j] = c
            hit = unit(row, keys[j]) < c
            take[i, j] = 1 if hit else 0
            took |= hit
            possible |= p > 0.0
        empty[i] = 1 if possible and not took else 0
