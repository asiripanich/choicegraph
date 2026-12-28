"""Who gets the household's cars: the tours that make the most of them together, with no car in two places at once.

It knows nothing of modes, people or files, only of tours and what a car is worth to each."""

from __future__ import annotations

import numpy as np
from numba import njit

STATES = 2048  # how many ways of having shared the cars so far are kept in mind


@njit(cache=True, nogil=True)
def share_cars(first: np.ndarray, cars: np.ndarray, leave: np.ndarray, back: np.ndarray, gain: np.ndarray):
    """(which car each tour gets, from 1, or 0 for none; in how many homes STATES was too few to be sure of the best).

    first: where each home's tours start in the other arrays, and the end of the last.
    cars: how many cars each home has.
    leave, back: when each tour takes its car and brings it back. A car is free again for a tour that leaves at that moment.
    gain: how much more the tour is worth with a car than without. One column when a home's cars are alike, else a column for
        each car. A tour gets no car that it gains 0 or less by. One that can't be made without a car has a very large gain.

    The tours that get a car have the largest total gain that the home can have. When there is a car for every tour that gains by
    one, that is all of them. Otherwise it goes through the tours in order of leaving and keeps, for each set of times at which
    the cars are back, the best total so far."""
    got, unsure = np.zeros(leave.size, np.int8), 0
    alike = gain.shape[1] == 1
    for h in range(first.size - 1):
        a, b, n = first[h], first[h + 1], cars[h]
        if n > 0 and b > a:
            order = a + np.argsort(back[a:b], kind="mergesort")
            order = order[
                np.argsort(leave[order], kind="mergesort")
            ]  # of those that leave together, the soonest back goes first
            if not (alike and _enough(n, order, leave, back, gain, got)):
                unsure += not _best(n, alike, order, leave, back, gain, got)
    return got, unsure


@njit(cache=True, nogil=True)
def _enough(n, order, leave, back, gain, got) -> bool:
    """Give each tour that gains by a car the first free one. False, and nothing given, when one of them finds none."""
    until = np.full(n, -np.inf)
    for i in order:
        if gain[i, 0] > 0:
            for c in range(n):
                if until[c] <= leave[i]:
                    until[c], got[i] = back[i], c + 1
                    break
            else:
                got[order] = 0
                return False
    return True


@njit(cache=True, nogil=True)
def _best(n, alike, order, leave, back, gain, got) -> bool:
    """Dynamic programming over the tours: a state is when each car is back, and only those still out when a tour leaves count.
    False when there were more states than are kept."""
    until, total, here, sure = np.full((STATES, n), -np.inf), np.zeros(STATES), 1, True
    next_until, next_total = np.empty((STATES, n)), np.empty(STATES)
    came, took = np.empty((order.size, STATES), np.int32), np.empty((order.size, STATES), np.int8)
    row = np.empty(n)
    for t, i in enumerate(order):
        there = 0
        for s in range(here):
            for c in range(-1, n):
                worth = gain[i, 0 if alike else c] if c >= 0 else 0.0
                if c >= 0 and (until[s, c] > leave[i] or not worth > 0):
                    continue
                for k in range(n):
                    row[k] = until[s, k] if until[s, k] > leave[i] else -np.inf
                if c >= 0:
                    row[c] = back[i]
                if alike:
                    row.sort()
                at = 0
                while at < there and not _same(next_until[at], row):
                    at += 1
                if at == STATES:
                    sure = False
                elif at == there or next_total[at] < total[s] + worth:
                    next_until[at], next_total[at], came[t, at], took[t, at] = row, total[s] + worth, s, c + 1
                    there = max(there, at + 1)
                if alike and c >= 0:
                    break  # the free cars are all the same
        until, next_until, total, next_total, here = next_until, until, next_total, total, there
    s = int(np.argmax(total[:here]))
    for t in range(order.size - 1, -1, -1):
        got[order[t]], s = took[t, s], came[t, s]
    if alike:  # the states were sorted, so the numbers of the cars say nothing yet
        out = np.full(n, -np.inf)
        for i in order:
            if got[i] > 0:
                got[i] = 1 + np.argmax(out <= leave[i])
                out[got[i] - 1] = back[i]
    return sure


@njit(cache=True, nogil=True)
def _same(a, b) -> bool:
    for k in range(a.size):
        if a[k] != b[k]:
            return False
    return True
