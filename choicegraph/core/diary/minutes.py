"""Where inside its hour a trip leaves.

A run gives every trip an hour, and no minute. To draw a day, each trip gets one here: late enough to come after the trip
before it, with its travel time and a few minutes in between, and early enough to leave room for those that follow in the
same hour. Within what is left the place comes from the trip's own number, so that a household looks the same each
time it is opened, and not everybody leaves on the hour. Trips that are made in one car, the driver's and those of who rides
along, leave and arrive at the same minute.

Trips that do not fit in their hour spill into the next, and are marked late.
"""

from __future__ import annotations

from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass

STAY = 4  # minutes at a place, at the least
LAST = 3  # minutes before the end of its hour that a trip leaves at the latest
NOMINAL = 10.0  # minutes that a trip is drawn with where the project says no travel time


@dataclass(frozen=True)
class Leg:
    """A trip to be placed: `start` is the minute of the day at which its hour begins, `slot` how many minutes that hour has
    (30 where the run counts in half hours), `takes` its travel time (None: not known)."""

    start: int
    takes: float | None = None
    slot: int = 60


@dataclass(frozen=True)
class Placed:
    leave: int  # minutes after midnight
    arrive: int
    late: bool = False  # it leaves after its hour is over


def placed(
    legs: Mapping[int, Leg], days: Collection[Sequence[int]], together: Iterable[Sequence[int]] = ()
) -> dict[int, Placed]:
    """Each leg's minutes. days: the legs of each person, in the order they are made; one made together is in several.
    together: legs that are apart in the run and made in one car, all from the same hour."""
    one = _as_one(legs, days, together)
    its = {
        key: max((legs[k] for k in legs if one[k] == key), key=lambda leg: leg.takes or 0) for key in {*one.values()}
    }
    at = _placed(its, [[one[key] for key in day] for day in days])
    return {key: at[one[key]] for key in legs}


def _placed(legs: Mapping[int, Leg], days: Collection[Sequence[int]]) -> dict[int, Placed]:
    takes = {key: leg.takes for key, leg in legs.items() if leg.takes is not None}
    takes = {**_nominal(legs, days), **takes}
    pairs = list(dict.fromkeys((a, b) for day in days for a, b in zip(day, day[1:])))
    first: dict[int, float] = {key: leg.start for key, leg in legs.items()}
    last: dict[int, float] = {key: leg.start + leg.slot - LAST for key, leg in legs.items()}
    for _ in legs:  # each pass moves a leg behind the one before it; a day of n legs needs at most n
        was = (dict(first), dict(last))
        for a, b in pairs:
            first[b] = max(first[b], first[a] + takes[a] + STAY)
            last[a] = min(last[a], last[b] - takes[a] - STAY)
        if was == (first, last):
            break
    before: dict[int, list[int]] = {}
    for a, b in pairs:
        before.setdefault(b, []).append(a)
    out: dict[int, Placed] = {}
    for key in sorted(legs, key=lambda k: (first[k], k)):
        leg = legs[key]
        done = [out[a].arrive + STAY for a in before.get(key, ()) if a in out]
        early = max([leg.start, *done])
        late = max(early, last[key])
        leave = round(early + (late - early) * (0.2 + 0.55 * _part(key)))
        out[key] = Placed(leave, max(leave + 1, round(leave + takes[key])), early > leg.start + leg.slot - 1)
    return out


def _as_one(legs: Iterable[int], days: Collection[Sequence[int]], together: Iterable[Sequence[int]]) -> dict[int, int]:
    """Each leg -> the one that stands for all that are made with it. Two stay apart where somebody makes a leg after the one
    and before the other, as nobody can do that in one car."""
    one = {key: key for key in legs}

    def comes_after(a: int, b: int) -> bool:
        todo, seen = [a], {a}
        while todo:
            key = todo.pop()
            then = {one[y] for day in days for x, y in zip(day, day[1:]) if one[x] == key} - seen
            seen |= then
            todo += then
        return b in seen

    for first, *others in together:
        for other in others:
            a, b = sorted((one[first], one[other]))
            if not comes_after(a, b) and not comes_after(b, a):
                one = {key: a if its == b else its for key, its in one.items()}
    return one


def _nominal(legs: Mapping[int, Leg], days: Collection[Sequence[int]]) -> dict[int, float]:
    """The minutes of each leg where none are known: short enough for all that a person makes in one hour to fit in it."""
    out: dict[int, float] = dict.fromkeys(legs, NOMINAL)
    for day in days:
        hours: dict[Hashable, list[int]] = {}
        for key in day:
            hours.setdefault(legs[key].start, []).append(key)
        for same in hours.values():
            for key in same:
                out[key] = min(out[key], max(1.0, (legs[key].slot - LAST - 1) / len(same) - STAY))
    return out


def _part(key: int) -> float:
    """A number from 0 to 1 that belongs to the key."""
    return (key * 2654435761 % 2**32) / 2**32
