"""Roads in equilibrium: the classes' trips loaded together until no driver could save time on another path.

A link's time grows with its volume, the vehicles of every class together, each counted by its class's pce. A class pays
that time and a cost of its own on each link, and uses only the links that are open to it. The equilibrium is the volumes
that make the sum of (Beckmann, McGuire and Winsten, 1956)

    over the links, the area under the link's time from no volume to its volume
    over the classes and the links, pce x cost x vehicles

the least that the trips can. Bi-conjugate Frank-Wolfe (Mitradjieva and Lindberg, 2013) walks down that sum. In each
iteration it loads every trip on a path that is cheapest at the times now, heads for those volumes, turned so that the step
does not undo what the last two gained, and goes as far as the sum falls. It stops at the gap: the share of all they pay
that the drivers would save if each took a path that is cheapest now.

The volumes are a mean of such loads: a share of every trip is on a path that was cheapest in the first iteration, a share
on one that was cheapest in the second, and so on. Those shares, and the times that the paths were found at, are enough to
find the paths again.

A loop's trips change less from pass to pass, so a pass can start from the volumes that the last one ended with (Start).
Between two zones with more trips now, the new ones take the paths of the loads with the greatest shares, by those shares.
Between two with fewer, those that are gone come off the same paths, and as long as they are no greater part of the trips
than these loads have, each path had them to give. So the volumes are near the new equilibrium, and the trips can make
them. When more are gone, the volumes shrink until no path has more of any trips than are left, and what is missing goes on
the paths that are cheapest at the last times.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import NamedTuple

import numpy as np

from choicegraph.extend import DataError

from .paths import Paths

KEPT = 0.8  # an equilibrium remembers its greatest loads, as many as have this share of the trips
# What the loads that change have at least, in times the trips that are gone: some must be left for the next pass.
SPARE = 2


@dataclass
class RoadClass:
    """One class of vehicles in one period, its arrays in the order of the links."""

    name: str
    demand: np.ndarray  # vehicles, zones x zones
    cost: np.ndarray  # minutes a link adds to its time
    closed: np.ndarray
    pce: float = 1.0

    def costs(self, time: np.ndarray) -> np.ndarray:
        """What each link costs a driver at the links' `time`, in minutes."""
        return np.where(self.closed, np.inf, time + self.cost)


@dataclass
class Roads:
    """The network in one period, one entry per link."""

    from_node: np.ndarray
    to_node: np.ndarray
    time: np.ndarray  # minutes with no traffic
    capacity: np.ndarray  # vehicles in the period
    alpha: np.ndarray
    beta: np.ndarray
    zones: np.ndarray  # the nodes where trips start and end, in the skims' order

    @cached_property
    def paths(self) -> Paths:
        """The least-cost paths between the zones. Making it takes a moment, and only links' ends and zones matter to it."""
        return Paths(self.from_node, self.to_node, self.zones)

    def delay(self, volume: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The links' minutes at their volume, time x (1 + alpha x (volume / capacity) ^ beta), and how many another
        vehicle would add."""
        full = volume / self.capacity
        grown = self.time * self.alpha * full ** (self.beta - 1)
        return self.time + grown * full, grown * self.beta / self.capacity


@dataclass
class Loaded:
    """What an assignment leaves on the links, in their order."""

    time: np.ndarray
    volumes: dict[str, np.ndarray] = field(default_factory=dict)  # by class, vehicles
    gap: float = 0.0
    iterations: int = 0
    loads: list[tuple[float, np.ndarray]] = field(default_factory=list)  # the greatest: share of the trips, links' time


class Start(NamedTuple):
    """An equilibrium of the same classes on the same roads, with other trips."""

    loaded: Loaded
    demand: Callable[[str], np.ndarray]  # a class's trips then, as RoadClass has them


class _Mix(NamedTuple):
    """Vehicles on the links: by class, and all of them, each counted by its pce."""

    by_class: np.ndarray  # classes x links
    volume: np.ndarray
    shares: np.ndarray  # of the trips, by the load that found their paths


def equilibrium(
    roads: Roads, classes: list[RoadClass], *, gap: float, max_iterations: int, start: Start | None = None
) -> Loaded:
    """Load the classes together until the gap is at most `gap`, or for `max_iterations`."""
    volumes = {c.name: np.zeros(len(roads.time)) for c in classes}
    driven = [c for c in classes if c.demand.any()]  # a class with no trips costs a path search each iteration
    if not driven:
        return Loaded(roads.time.copy(), volumes)
    pce = np.array([c.pce for c in driven])[:, None]
    own = pce * np.stack([np.where(c.closed, 0.0, c.cost) for c in driven])
    times: list[np.ndarray] = []  # of the links, for each load

    def mix(by_class: np.ndarray, shares: np.ndarray) -> _Mix:
        return _Mix(by_class, (pce * by_class).sum(axis=0), shares)

    def cheapest(time: np.ndarray) -> _Mix:
        """Every trip on a path that is cheapest at `time`."""
        found = roads.paths.load([(c.costs(time), c.demand) for c in driven])
        for c, (_, lost) in zip(driven, found, strict=True):
            if lost:
                raise _stranded(roads, c)
        times.append(time)
        return mix(np.stack([v for v, _ in found]), np.eye(len(times))[-1])

    if start is None:
        now = cheapest(roads.time)
    else:
        volumes_now, shares, found_at = _moved(roads.paths, driven, start)
        now = mix(volumes_now, shares)
        times += found_at
    aims: list[_Mix] = []  # what the last two steps headed for, the later one first
    step, iteration = 1.0, 0
    while True:
        iteration += 1
        time, slope = roads.delay(now.volume)
        best = cheapest(time)
        paid, least = (float((time * v.volume).sum() + (own * v.by_class).sum()) for v in (now, best))
        found = (paid - least) / paid if paid > 0 else 0.0
        if found <= gap or iteration >= max_iterations:
            break
        aim = mix(*_mean(_aim(now, best, aims, step, slope), [best, *aims]))
        step = _step(roads, now, aim, own)
        if step == 0.0:  # rounding, or the last steps' aims lead up: start again from the cheapest paths
            aim, aims = best, []
            step = _step(roads, now, aim, own)
        now = mix(*_mean((1 - step, step), [now, aim]))
        aims = [aim, *aims[:1]]
    volumes |= {c.name: v for c, v in zip(driven, now.by_class, strict=True)}
    loads = list(zip(now.shares.tolist(), times, strict=False))  # the last one was for the gap alone
    return Loaded(time, volumes, found, iteration, _greatest(loads, KEPT))


def _mean(weights: tuple[float, ...], of: list[_Mix]) -> tuple[np.ndarray, np.ndarray]:
    """The volumes and the shares of a mean of mixes, the later ones left out that have no weight."""
    by_class, shares = np.zeros_like(of[0].by_class), np.zeros(max(len(m.shares) for m in of))
    for weight, m in zip(weights, of, strict=False):
        by_class += weight * m.by_class
        shares[: len(m.shares)] += weight * m.shares
    return by_class, shares


def _aim(now: _Mix, best: _Mix, aims: list[_Mix], step: float, slope: np.ndarray) -> tuple[float, ...]:
    """What to head for: the weights of the cheapest paths and the last two aims in a mean, such that the way there and
    the last two ways are conjugate at the links' `slope`. `step` is how far the last step went to its aim."""

    def dot(a: np.ndarray, b: np.ndarray) -> float:
        return float((slope * a * b).sum())

    if not aims:
        return (1.0,)
    to_best, to_last = best.volume - now.volume, aims[0].volume - now.volume
    with np.errstate(divide="ignore", invalid="ignore"):
        if len(aims) == 1 or step == 1.0:
            last = min(max(np.float64(dot(to_last, to_best)) / dot(to_last, to_best - to_last), 0.0), 0.99999)
            weights = (1 - last, last, 0.0)
        else:
            to_first = aims[1].volume - now.volume
            before = step * to_last + (1 - step) * to_first  # the way of the step before the last
            first = max(0.0, -np.float64(dot(before, to_best)) / dot(before, to_first - to_last))
            last = max(0.0, -np.float64(dot(to_last, to_best)) / dot(to_last, to_last) + first * step / (1 - step))
            whole = 1 + first + last
            weights = (1 / whole, last / whole, first / whole)
    if not np.isfinite(weights).all():  # the last step went all the way, so that there is no way left to its aim
        return (1.0,)
    return weights


def _step(roads: Roads, now: _Mix, aim: _Mix, own: np.ndarray) -> float:
    """How far to go from `now` to `aim`, 0 to 1, for the sum that the equilibrium makes least to be least on the way."""
    way, fixed = aim.volume - now.volume, float((own * (aim.by_class - now.by_class)).sum())

    def fall(step: float) -> tuple[float, float]:
        """How fast the sum grows at the step, and how fast that grows."""
        time, slope = roads.delay((1 - step) * now.volume + step * aim.volume)
        return float((time * way).sum()) + fixed, float((slope * way * way).sum())

    if fall(1.0)[0] <= 0:
        return 1.0
    if fall(0.0)[0] >= 0:
        return 0.0
    low, high, step = 0.0, 1.0, 0.5
    for _ in range(60):
        grows, faster = fall(step)
        low, high = (step, high) if grows < 0 else (low, step)
        better = step - grows / faster if faster > 0 else -1.0
        if not low < better < high:
            better = (low + high) / 2
        near = abs(better - step) <= 1e-8 * step
        step = better
        if near:
            break
    return step


def _moved(paths: Paths, classes: list[RoadClass], start: Start) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """The volumes of `start` with the trips as they are now (see the module), each load's share of them, and its time."""
    volumes = np.stack([start.loaded.volumes[c.name] for c in classes])
    then = [start.demand(c.name) for c in classes]
    left = 1.0  # the least part of the trips between two zones that there still is
    for c, was in zip(classes, then, strict=True):
        some = was > 0
        left = float(np.min(c.demand[some] / was[some], initial=left))
    gone = 1 - left
    loads = _greatest(start.loaded.loads, SPARE * gone)
    whole = sum(share for share, _ in loads)
    # stays: how much of a load's share there is between the zones that lost the most
    if loads and gone <= whole:
        stays = (1 - gone / whole) / left if left > 0 else 1.0
    else:  # no load of before can give back what is gone
        volumes *= left
        then = [left * was for was in then]
        loads, whole, stays = [(1.0, start.loaded.time)], 1.0, float(left == 0)
    change = [c.demand - was for c, was in zip(classes, then, strict=True)]
    for share, time in loads:
        found = paths.load([(c.costs(time), trips) for c, trips in zip(classes, change, strict=True)])
        volumes += share / whole * np.stack([v for v, _ in found])
    return np.maximum(volumes, 0.0), np.array([stays * share for share, _ in loads]), [time for _, time in loads]


def _greatest(loads: list[tuple[float, np.ndarray]], part: float) -> list[tuple[float, np.ndarray]]:
    """The loads with the greatest shares, as many as have `part` of the trips, and one at least if there is one."""
    loads, has, n = sorted(loads, key=lambda load: -load[0]), 0.0, 0
    while n < len(loads) and loads[n][0] > 0 and (has < part or not n):
        has, n = has + loads[n][0], n + 1
    return loads[:n]


def _stranded(roads: Roads, c: RoadClass) -> DataError:
    least, _ = roads.paths.skim(c.costs(roads.time), {})
    stuck = np.isinf(least) & (c.demand > 0)
    pairs = [(int(roads.zones[o]), int(roads.zones[d])) for o, d in np.argwhere(stuck)[:5]]
    return DataError(f"class {c.name}: no open path for the trips of {int(stuck.sum())} zone pairs, such as {pairs}")
