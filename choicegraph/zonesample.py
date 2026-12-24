"""Draw a sample of small zones without computing utilities for each of them for each chooser.

When every term of the sample model reads either skims between large zones or columns of
the destination, and never both, the utility of small zone j in large zone T is

    A(chooser, T) + B(group, j)

where a group is the choosers who share the few values B's terms read. The sample model's
own probability of j is then P(T) x P(j | T), with

    P(T) ~ exp(A) x S(group, T),   P(j | T) = exp(B) / S(group, T),   S = sum of exp(B) over T.

It is the same probability, not an approximation, worked out from one number per large
zone (docs/two-zone.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from .rng import tally
from .spec import ChoiceModel
from .spec_tree import SKIM_NS, Expr, Ref
from .twozone import TwoZoneSkims

if TYPE_CHECKING:
    from .engine import BoundModel, CompiledModel

BLOCK_MB = 64  # working memory of one block of choosers
_PLACE = ("dest", "alt")  # columns of a small zone


@dataclass
class Split:
    """The sample model's terms as (coefficient key, data), and its availability: by
    large zone, and by small zone."""

    large: list[tuple[str | None, Expr]]
    small: list[tuple[str | None, Expr]]
    large_available: Expr | None
    small_available: Expr | None


@dataclass
class Drawn:
    """Each chooser's draws, in the order of the alternatives table: a zone drawn several
    times holds one column with its count, and the spare columns have count 0."""

    at: np.ndarray  # (choosers, size) rows of the alternatives table
    counts: np.ndarray
    prob: np.ndarray  # the zone's probability in the sample model


def split(spec: ChoiceModel, skims: TwoZoneSkims) -> Split | str:
    """The sample model's terms by zone level, or why they can't be told apart."""

    def side(expr: Expr) -> str | None:
        large = [r for r in expr.refs if r.ns in SKIM_NS]
        small = [r for r in expr.refs if r.ns in _PLACE]
        pairs = [r for r in large if r.skim in skims.small.pairs]
        if pairs:
            return f"{pairs[0]} is a skim between pairs of small zones"
        if large and small:
            return f"{expr.source!r} mixes {large[0]} with {small[0]}"
        return "small" if small else "large"

    alt = spec.alternatives[0]
    out = Split([], [], None, None)
    for t in alt.terms:
        s = side(t.expr)
        if s not in ("large", "small"):
            return str(s)
        (out.large if s == "large" else out.small).append((t.coef, t.expr))
    if alt.available is not None:
        s = side(alt.available)
        if s == "large":
            out.large_available = alt.available
        elif s == "small":
            out.small_available = alt.available
        else:
            return str(s)
    other = {r.ns for r in spec.requires()} & {"logsum"}
    return "it reads a logsum" if other else out


def draw(parts: Split, sampler: CompiledModel, main: BoundModel, uniform, shadow=None) -> Drawn:
    """Draws for the choosers of `main`, the model the sample is for. uniform(ids, k):
    the stream's draws. shadow: the model's shadow prices, which the sample draws with."""
    skims = main.ctx.skims
    assert isinstance(skims, TwoZoneSkims) and main.spec.sample is not None
    size = min(main.J, main.spec.sample.size)
    at_large = skims.large_at[skims.positions(main.alt_ids)]
    _, first, inverse = np.unique(at_large, return_index=True, return_inverse=True)
    rank = np.argsort(np.argsort(first))[inverse.ravel()]  # large zones in the order the table meets them
    order = np.argsort(rank, kind="stable")
    first = np.sort(first)  # a small zone of each large one: all read the same large-zone skims
    starts = np.searchsorted(rank[order], np.arange(len(first) + 1))
    prices = None if shadow is None else shadow.aligned(main.alt_ids)[:, order]
    segment = None if shadow is None else main._price_rows(shadow)
    step = max(int(BLOCK_MB * 2**20 // (8 * 6 * len(first))), 1)
    out = [np.empty((main.n, size), t) for t in (np.int64, np.int64, np.float64)]
    for lo in range(0, main.n, step):
        rows = slice(lo, min(lo + step, main.n))
        A, B, group, open_large, seats, top = _utilities(
            parts, sampler, main, rows, first, order, starts, prices, segment
        )
        main._stop_drawing(sampler, np.arange(main.n)[rows], ~(top < np.inf), np.isneginf(top))
        count = np.einsum("nt,nt->n", open_large, np.add.reduceat(seats, starts[:-1], axis=1)[group], dtype=np.int64)
        drawn = np.where(count > 0, count if main.spec.sample.cap_at_available else main.J, 1).clip(max=size)
        found = _pick(A, B, group, starts, uniform(main.ids[rows], size))
        for a, b in zip(out, tally(order[found[0]], found[1], drawn, main.J), strict=True):
            a[rows] = b
    return Drawn(*out)


def _utilities(parts: Split, sampler, main, rows, first, order, starts, prices, segment):
    """(A by chooser and large zone, B by group and small zone in `order`, each chooser's
    group, the large zones available to each chooser, the small ones to each group, each chooser's largest
    utility before the prices); -inf where unavailable."""
    from .engine import BoundModel

    def total(bound, terms, available, J):
        U = np.zeros((bound.n, J))
        for coef, expr in terms:
            x = np.asarray(bound._eval(expr.tree, True), dtype=float)
            if coef is not None:
                b = np.asarray(bound._eval(sampler.spec.effective[coef].tree, False), dtype=float)
                x = x * np.broadcast_to(b, (bound.n,))[:, None]
            U += x
        ok = np.ones(U.shape, dtype=bool)
        if available is not None:
            bound._check_availability()
            ok &= np.asarray(bound._eval(available.tree, True), dtype=bool)
        return np.where(ok, U, -np.inf), ok

    choosers = main.choosers[rows]
    by_large = BoundModel(sampler, main.ctx, choosers, build=False, unit=main.unit)
    by_large.alt_ids, by_large.J = main.alt_ids[first], len(first)
    with np.errstate(invalid="ignore", divide="ignore"):
        A, open_large = total(by_large, parts.large, parts.large_available, len(first))
    # the choosers who share every value the small-zone terms read get the same utilities for every zone
    refs: set[Ref] = set()
    for coef, expr in parts.small:
        refs |= expr.refs | (sampler.spec.effective[coef].refs if coef is not None else frozenset())
    refs |= parts.small_available.refs if parts.small_available is not None else frozenset()
    codes = [by_large._factor(r)[1] for r in sorted(refs, key=str) if r.ns not in _PLACE]
    if segment is not None:
        codes.append(segment[rows])
    codes.append(np.zeros(choosers.height, np.int64))
    _, one, group = np.unique(np.stack(codes, axis=1), axis=0, return_index=True, return_inverse=True)
    by_small = BoundModel(sampler, main.ctx, choosers[one], build=False, unit=main.unit)
    with np.errstate(invalid="ignore", divide="ignore"):
        B, seats = (a[:, order] for a in total(by_small, parts.small, parts.small_available, main.J))
    group = group.ravel()
    with np.errstate(invalid="ignore"):
        U = A + np.maximum.reduceat(B, starts[:-1], axis=1)[group]  # of the best small zone in each large one
    top = U.max(axis=1)
    if not (top < np.inf).all():  # a blank in one level is none where the other closes the zone
        shut = ~(open_large & np.logical_or.reduceat(seats, starts[:-1], axis=1)[group])
        top = np.where(shut, -np.inf, U).max(axis=1)
        A[shut], B[~(B < np.inf)] = -np.inf, -np.inf
    if prices is not None:
        B = B + prices[segment[rows][one]]
    return A, B, group, open_large, seats, top


def _first_above(c: np.ndarray, row: np.ndarray, lo: np.ndarray, hi: np.ndarray, x: np.ndarray) -> np.ndarray:
    """The first column in [lo, hi) of c[row], which rises along it, with a value above x."""
    while (looking := lo < hi).any():
        mid = (lo + hi) >> 1
        up = c[row, np.minimum(mid, c.shape[1] - 1)] > x
        lo, hi = np.where(looking & ~up, mid + 1, lo), np.where(looking & up, mid, hi)
    return lo


def _pick(A, B, group, starts, U) -> tuple[np.ndarray, np.ndarray]:
    """Each draw's small zone, as a column of B, and that zone's probability. A draw
    picks the large zone, and what is left of it picks the small zone inside."""
    width = np.diff(starts)
    top = np.maximum.reduceat(B, starts[:-1], axis=1)
    shift = np.where(np.isfinite(top), top, 0.0)
    E = np.exp(B - np.repeat(shift, width, axis=1))
    S = np.add.reduceat(E, starts[:-1], axis=1)
    with np.errstate(divide="ignore"):
        V = A + (shift + np.log(S))[group]
    best = V.max(axis=1, keepdims=True)
    P = np.exp(V - np.where(np.isfinite(best), best, 0.0))
    within = np.concatenate([np.zeros((len(E), 1)), np.cumsum(E, axis=1)], axis=1)
    across = np.concatenate([np.zeros((len(P), 1)), np.cumsum(P, axis=1)], axis=1)
    total = across[:, -1]

    n, T = P.shape
    row = np.broadcast_to(np.arange(n)[:, None], U.shape)
    none = total == 0  # nothing available: the first column, as one zone level draws
    x = np.minimum(U * total[:, None], np.nextafter(total, 0.0)[:, None])
    t = _first_above(across, row, np.ones(U.shape, np.int64), np.full(U.shape, T + 1), x) - 1
    t[none] = 0
    g = np.broadcast_to(group[:, None], U.shape)
    before, s = within[g, starts[t]], S[g, t]
    with np.errstate(divide="ignore", invalid="ignore"):
        left = np.where(none[:, None], 0.0, (x - across[row, t]) / P[row, t])
        y = np.minimum(before + left * s, np.nextafter(within[g, starts[t + 1]], -np.inf))
        j = _first_above(within, g, starts[t] + 1, starts[t + 1] + 1, np.maximum(y, before)) - 1
        j = np.minimum(j, len(B[0]) - 1)
        prob = np.where(none[:, None], 0.0, P[row, t] / total[:, None] * E[g, j] / s)
    j[none] = 0
    return j, prob
