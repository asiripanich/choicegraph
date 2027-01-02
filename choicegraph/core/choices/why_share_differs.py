"""Why the share of an alternative is another in one group of choosers than among everyone: what each part of the utility
(`labels:` of the spec) adds to it. The Explain screen shows it of a whole model (core.explain.whole_model).

    everyone                              9.7%
    Cars                                +31.2
    Walk time                            +6.0       a part adds what its difference from the average adds
    Income                               -1.4
    What was available                   +5.5       what is left once every part is at its average
    households without a car             51.0%

Every chooser starts with each part at its average for that alternative, and goes in a straight line to their own. On the way a
part adds dP/dU times its own difference, so the parts add up to the whole way exactly, in whatever order they are named
(Aumann and Shapley). A line is an alternative, or several that a reader takes for one.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from ...engine import BoundModel
from ...utility_labels import labelled

CLOSED = -50.0  # a term below this closes an alternative, as the -999 of some specs does
_X, _W = np.polynomial.legendre.leggauss(4)
STEPS = tuple(zip(((_X + 1) / 2).tolist(), (_W / 2).tolist()))  # where on the way dP/dU is taken, and its weight
SMALL = 1e-3  # how far a utility is moved to see what a nested logit makes of it


@dataclass(frozen=True)
class Weighed:
    """Some choosers of a model as the model was bound on them."""

    bound: BoundModel
    ids: np.ndarray
    utility: np.ndarray  # (choosers, alternatives): -inf where it was not available
    line: np.ndarray  # (choosers, alternatives): the line of each, -1 for none
    of: np.ndarray  # (choosers, alternatives): which average each goes by
    parts: dict[str, np.ndarray]  # label -> what it adds to each


@dataclass(frozen=True)
class Reasons:
    """Of one line, for each chooser: its probability, what it would be with every part at its average, and what each part adds
    on the way from there."""

    ids: np.ndarray
    start: np.ndarray
    now: np.ndarray
    parts: np.ndarray  # (choosers, labels)


def weighed(b: BoundModel, lines: Callable[[BoundModel], np.ndarray], by_option: bool) -> Weighed:
    """by_option: averages are of each alternative; else of each line, as where everybody has other zones to choose from."""
    U = b.utilities()
    has, shape = np.isfinite(U), U.shape
    line = np.broadcast_to(lines(b), shape)
    of = np.broadcast_to(np.arange(b.J), shape) if by_option else np.maximum(line, 0)
    parts = {}
    for label, adds in labelled(b, np.where(has, np.arange(b.J), -1)).items():
        has &= adds > CLOSED
        parts[label] = adds.astype(np.float32)
    return Weighed(b, b.ids.astype(np.int64), np.where(has, U, -np.inf), line, of, parts)


def averages(found: Sequence[Weighed], keys: np.ndarray) -> dict[str, np.ndarray]:
    """label -> what it adds to each alternative (or line) on average, among the choosers with these keys that had it."""
    size = max((int(w.of.max(initial=-1)) + 1 for w in found), default=0)
    n, total = np.zeros(size), {label: np.zeros(size) for label in labels(found)}
    for w in found:
        has = np.isfinite(w.utility) & np.isin(w.ids, keys)[:, None]
        at = w.of[has]
        n += np.bincount(at, minlength=size)
        for label, adds in w.parts.items():
            total[label] += np.bincount(at, weights=adds[has], minlength=size)
    return {label: t / np.maximum(n, 1) for label, t in total.items()}


def labels(found: Sequence[Weighed]) -> list[str]:
    return list(dict.fromkeys(label for w in found for label in w.parts))


def reasons(w: Weighed, means: Mapping[str, np.ndarray], line: int) -> Reasons:
    has, its = np.isfinite(w.utility), w.line == line
    apart = {
        label: np.where(has, w.parts.get(label, np.zeros((1, 1))) - mean[w.of], 0.0) for label, mean in means.items()
    }
    way = sum(apart.values(), np.zeros(has.shape))
    steep = np.zeros(has.shape)  # of the line's probability in each utility, along the way
    for x, weight in STEPS:
        steep += weight * _steep(w.bound, np.where(has, w.utility - (1 - x) * way, -np.inf), its)
    return Reasons(
        w.ids,
        _share(w.bound, np.where(has, w.utility - way, -np.inf), its),
        _share(w.bound, w.utility, its),
        np.stack([(steep * a).sum(axis=1) for a in apart.values()], axis=1) if apart else np.zeros((len(has), 0)),
    )


def shares(b: BoundModel, lines: Callable[[BoundModel], np.ndarray], n: int) -> tuple[np.ndarray, np.ndarray]:
    """The choosers, and the probability of each of n lines for them."""
    P = b.probabilities()
    line = np.broadcast_to(lines(b), P.shape)
    return b.ids.astype(np.int64), np.stack([np.where(line == k, P, 0.0).sum(axis=1) for k in range(n)], axis=1)


def _probabilities(b: BoundModel, U: np.ndarray) -> np.ndarray:
    """What the model makes of other utilities, its nests and all."""
    other = copy.copy(b)
    other._U0, other._sp_term = U, None
    return other.probabilities()


def _share(b: BoundModel, U: np.ndarray, its: np.ndarray) -> np.ndarray:
    return np.where(its, _probabilities(b, U), 0.0).sum(axis=1)


def _steep(b: BoundModel, U: np.ndarray, its: np.ndarray) -> np.ndarray:
    """How steeply the probability of the line (`its` alternatives) goes up with the utility of each alternative. Moving i does to j what
    moving j does to i, in nests too, so it is what each alternative gets when the line's own utilities move together."""
    if not b.spec.nests:
        P = _probabilities(b, U)
        return P * (its - np.where(its, P, 0.0).sum(axis=1, keepdims=True))
    up, down = (_probabilities(b, np.where(its, U + by, U)) for by in (SMALL, -SMALL))
    return (up - down) / (2 * SMALL)
