"""How much of a change each of its parts did, when several things change at once.

Effects do not simply add up: free transit takes more people out of their cars where driving is dear as well. A part's share is
what it changes on average over the orders in which the parts could come: first with none of the others there, last with all of them, or
between (the Shapley value). The shares add up to the whole change, and no part has an advantage by its place.

That takes a run of every combination: 4 of 2 parts, 8 of 3. Of more parts `runs` has each part alone and each left out, 2k + 2
runs, and a share is the mean of what the part does alone and what it does as the last. That is the same number as long as no three
parts act on each other; what then is missing to the whole is `rest`, which no part has for
itself.

Every share is a sum of the runs' changes, each times a number (`weights`), so the range of chance of a share is worked out as that of any
change: from what the lots of households changed, added up with the same numbers (core.compare_results.rows.Column.weights).
"""

from __future__ import annotations

from collections.abc import Collection
from itertools import combinations
from math import factorial

ALL = 3  # parts: of up to so many every combination is run

Those = frozenset[int]  # the parts that a run has, by their number
Weights = dict[Those, float]  # a run -> the number that its change is taken times


def runs(k: int) -> list[Those]:
    """The runs that tell k parts apart: the base (no part) first, then those with few parts, and all of them last."""
    every = range(k)
    sizes = range(k + 1) if k <= ALL else (0, 1, k - 1, k)
    return [frozenset(those) for size in sizes for those in combinations(every, size)]


def weights(k: int) -> list[Weights]:
    """What each run counts for in the share of each part. The base changes nothing, so it is in none of them."""
    return [_exact(k, i) if k <= ALL else _mean(k, i) for i in range(k)]


def _exact(k: int, i: int) -> Weights:
    out = Weights()
    for those in runs(k):
        n = len(those)
        if i in those:
            out[those] = factorial(n - 1) * factorial(k - n) / factorial(k)
        elif those:
            out[those] = -factorial(n) * factorial(k - n - 1) / factorial(k)
    return out


def _mean(k: int, i: int) -> Weights:
    whole = frozenset(range(k))
    return {frozenset([i]): 0.5, whole: 0.5, whole - {i}: -0.5}


def rest(k: int) -> Weights | None:
    """The whole change without the shares; None where they always add up to it."""
    if k <= ALL:
        return None
    out = {frozenset(range(k)): 1.0}
    for of in weights(k):
        for those, x in of.items():
            out[those] = out.get(those, 0.0) - x
    return out


def alone(k: int) -> Weights:
    """What the parts change one at a time, added up."""
    return {frozenset([i]): 1.0 for i in range(k)}


def named(names: Collection[str], those: Those) -> list[str]:
    """The names of the parts that a run has."""
    return [name for i, name in enumerate(names) if i in those]
