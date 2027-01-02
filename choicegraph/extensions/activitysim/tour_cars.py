"""Which tours get their home's cars, with no car in two places at once.

It knows nothing of modes or of people: only when each tour takes a car and brings it back, and how much more it is worth
with one. Every home is worked out at the same time, its tours one after the other. So the arrays hold the tours home by
home, those of a home in the order in which they leave, and of those that leave together the soonest back first. A car that
is back in an hour can leave again in that hour.
"""

from __future__ import annotations

import numpy as np


def number_cars(home: np.ndarray, cars: np.ndarray, leave: np.ndarray, back: np.ndarray) -> np.ndarray:
    """Which car each tour takes, from 1: the first that is there when it leaves, and 0 where none is. A home where a tour
    gets 0 has too few cars for all of them, however they are shared.

    home: the home of each tour. cars: how many cars that home has. leave, back: when the tour takes one and brings it back."""
    first, size = _homes(home)
    most, got = int(size.max(initial=0)), np.zeros(home.size, np.int64)
    until = _all_there(cars[first], most)
    for t in range(most):
        of = np.flatnonzero(size > t)  # the homes that have one more tour
        tour = first[of] + t
        there = until[of] <= leave[tour, None]
        car = there.argmax(axis=1)
        has = there[np.arange(of.size), car]
        got[tour[has]] = car[has] + 1
        until[of[has], car[has]] = back[tour[has]]
    return got


def share_cars(home: np.ndarray, cars: np.ndarray, leave: np.ndarray, back: np.ndarray, gain: np.ndarray) -> np.ndarray:
    """Which tours get a car: those that together gain the most that the home can.

    gain: how much more each tour is worth with a car than without. One that gains nothing by it gets none."""
    first, size = _homes(home)
    got = np.zeros(home.size, bool)
    for tours in np.unique(size):  # the homes with as many tours together
        of = first[size == tours]
        at = of[:, None] + np.arange(tours)
        got[at] = _share(cars[of], leave[at], back[at], gain[at])
    return got


def _share(cars: np.ndarray, leave: np.ndarray, back: np.ndarray, gain: np.ndarray) -> np.ndarray:
    """share_cars() for homes with as many tours: a row for each home, a column for each tour.

    What a home can still do depends only on when each of its cars is back. So it goes from tour to tour, with a car and
    without one, and of the ways that leave the cars the same it keeps the one that gained the most: few, as a home has few
    cars."""
    homes, tours = leave.shape
    home, until, total = np.arange(homes), _all_there(cars, tours), np.zeros(homes)  # of each way
    steps = []
    for t in range(tours):
        until[until <= leave[home, t, None]] = -np.inf  # there is no telling apart the cars that are at home
        can = np.flatnonzero((until == -np.inf).any(axis=1) & (gain[home, t] > 0))
        came = np.append(np.arange(home.size), can)  # each way goes on without a car for the tour, and these with one
        took = np.arange(came.size) >= home.size
        home, until, total = home[came], until[came], total[came]
        until[took, until[took].argmin(axis=1)] = back[home[took], t]
        until.sort(axis=1)
        total[took] += gain[home[took], t]
        keep = _most(total, *until.T, home)
        home, until, total = home[keep], until[keep], total[keep]
        steps.append((came[keep], took[keep]))
    way, got = _most(total, home), np.zeros((homes, tours), bool)
    for t in reversed(range(tours)):
        came, took = steps[t]
        got[:, t], way = took[way], came[way]
    return got


def _most(total: np.ndarray, *same: np.ndarray) -> np.ndarray:
    """Where the largest total is among the rows that are the same in these columns, in the order of the last column."""
    order = np.lexsort((-total, *same))
    return order[np.append(True, np.any([c[order[1:]] != c[order[:-1]] for c in same], axis=0))]


def _homes(home: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where the tours of each home start, and how many it has."""
    first = np.flatnonzero(np.append(True, home[1:] != home[:-1])[: home.size])
    return first, np.diff(np.append(first, home.size))


def _all_there(cars: np.ndarray, tours: int) -> np.ndarray:
    """When each car of these homes is back: all of them are there, and one that a home doesn't have never is. Nobody needs
    more cars than tours."""
    most = max(1, min(tours, int(cars.max(initial=0))))
    return np.where(np.arange(most) < cars[:, None], -np.inf, np.inf)
