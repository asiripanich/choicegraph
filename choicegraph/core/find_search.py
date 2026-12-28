"""The search behind `choicegraph find`: which value of one number brings a result to a goal. No run is made here: `after` says
what to try next from the points there are, so a search that was stopped goes on from its finished runs.

      result
        │ o base
        │    o            the first three go together, evenly spread
    goal├ ─ ─ ─ x─ ─ ─    then one at a time, on the line between the two points that hold the goal
        │         o
        └──────────────── value

**When it stops.** A point has met the goal when it is within the tolerance. One that the search aimed at has also met it when
the goal lies in the range that chance leaves its result in: from there on another run would follow the luck of the draws. The
answer is a value that was run, never one read off a line.

**The range of the answer.** The slope between the points around the answer turns the range of the result into one of the
value: all values that would give the goal if the result were anywhere in its range.

**What has no answer.** `short`: every result is on one side of the goal. `several`: the results cross the goal more than once,
so more than one value would do, and choosing is not the search's to do. `jumps`: the result goes from one side to the other
between two values that are as near as values are told apart. `tired`: the runs are used up.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

FIRST = 3  # runs that go together at the start
MOST = 10  # runs of a search, unless it is told otherwise
FINE = 1000  # values are told apart to about a thousandth of the search's width
SHARE = 0.01  # the tolerance, as a share of the way from the base to the goal, unless it is told otherwise

MET, SHORT, SEVERAL, JUMPS, TIRED = "met", "short", "several", "jumps", "tired"  # how a search ends


@dataclass(frozen=True)
class Point:
    """What one value gave."""

    x: float
    y: float
    low: float | None = None  # the range that chance leaves y in, None where that is not known
    high: float | None = None
    own: bool = False  # the project as it is: no run of the search


@dataclass(frozen=True)
class Goal:
    """What is looked for, and where."""

    y: float
    tolerance: float
    lowest: float  # the values to look between
    highest: float
    most: int = MOST

    def gap(self, p: Point) -> float:
        return p.y - self.y

    def met(self, p: Point) -> bool:
        return abs(self.gap(p)) <= self.tolerance

    def by_chance(self, p: Point) -> bool:
        """Whether the goal is in the range of the point's result."""
        return p.low is not None and p.high is not None and p.low <= self.y <= p.high

    @property
    def step(self) -> float:
        """The least that two values differ by: a power of ten, so that they are short to write."""
        return 10.0 ** math.floor(math.log10((self.highest - self.lowest) / FINE) + 1e-9)

    def tidy(self, x: float) -> float:
        """x to the nearest step, and never out of the search's limits."""
        digits = max(0, -round(math.log10(self.step)))
        return min(max(round(round(x / self.step) * self.step, digits), self.lowest), self.highest)


@dataclass(frozen=True)
class Crossing:
    """Two points beside each other on the two sides of the goal."""

    before: Point
    after: Point

    def at(self, y: float) -> float:
        """Where the line between them is at y."""
        a, b = self.before, self.after
        return a.x + (y - a.y) / (b.y - a.y) * (b.x - a.x)


@dataclass(frozen=True)
class End:
    """How a search ended."""

    how: str
    best: Point | None  # of `met` the answer, else the nearest there is
    low: float | None = None  # the range of the answer
    high: float | None = None
    crossings: tuple[Crossing, ...] = ()  # of `several`, `jumps` and `tired`: where the goal lies


def after(points: Sequence[Point], goal: Goal) -> list[float] | End:
    """The values to run next, or how the search ended. points: in the order that they were made, the project's own with them
    when its value is known. Of those outside the limits, which an earlier search left, only their number counts: where enough are
    known and the goal lies between two of those inside, the search aims at once."""
    there = sum(not p.own for p in points)
    points = [p for p in points if goal.lowest <= p.x <= goal.highest]
    made = [p for p in points if not p.own]
    if made and goal.met(best := min(made, key=lambda p: abs(goal.gap(p)))):
        return _found(best, points, goal)
    crossings = _crossings(points, goal)
    if there < FIRST or not crossings:  # also the limits, for a search that others were made for
        if first := spread([p.x for p in points], goal, FIRST - there):
            return first
    aimed = made[FIRST:]
    if aimed and goal.by_chance(aimed[-1]):
        return _found(aimed[-1], points, goal)
    if not crossings:
        return End(SHORT, best)
    if len(crossings) > 1:
        return End(SEVERAL, best, crossings=tuple(crossings))
    if len(made) >= goal.most:
        return End(TIRED, best, crossings=tuple(crossings))
    (a, b), near = (crossings[0].before, crossings[0].after), goal.step / 2
    for x in (_aim(crossings[0], aimed, points, goal), (a.x + b.x) / 2):
        x = goal.tidy(x)
        if not any(abs(x - p.x) < near for p in points):
            return [x]
    return End(JUMPS, best, crossings=tuple(crossings))


def spread(known: Sequence[float], goal: Goal, n: int = FIRST) -> list[float]:
    """n values that leave the smallest gaps between them and the known ones. The lowest and the highest are always among them,
    or known, however small n is."""
    near = goal.step / 2
    ends = [x for x in (goal.lowest, goal.highest) if not any(abs(x - k) < near for k in known)]
    marks = sorted([*known, *ends])
    inside = [0] * (len(marks) - 1)
    for _ in range(n - len(ends)):
        i = max(range(len(inside)), key=lambda k: (marks[k + 1] - marks[k]) / (inside[k] + 1))
        inside[i] += 1
    between = [
        goal.tidy(a + (b - a) * j / (k + 1)) for (a, b), k in zip(pairwise(marks), inside) for j in range(1, k + 1)
    ]
    return sorted({*ends, *between})


def _crossings(points: Sequence[Point], goal: Goal) -> list[Crossing]:
    """Where the results go from one side of the goal to the other. When they do so more than once, a point that may be on
    either side by chance does not count, so that luck alone makes no second answer."""

    def of(some: Sequence[Point]) -> list[Crossing]:
        line = sorted(some, key=lambda p: p.x)
        return [Crossing(a, b) for a, b in pairwise(line) if (goal.gap(a) > 0) != (goal.gap(b) > 0)]

    found = of(points)
    if len(found) < 2:
        return found
    return of([p for p in points if not goal.by_chance(p)]) or found[:1]


def _aim(crossing: Crossing, aimed: Sequence[Point], points: Sequence[Point], goal: Goal) -> float:
    """Where to try next between the two points: where the curve through them and the point beside them meets the goal, else the
    line between them. When that lands on one side of the goal each time, the far end stays where it is; so after two on one side
    the far end counts for half as far off, after three for a quarter (the Illinois rule), and the next goes past the goal."""
    a, b = crossing.before, crossing.after
    side = goal.gap(aimed[-1]) > 0 if aimed else False
    same = 0
    for p in reversed(aimed):
        if (goal.gap(p) > 0) != side:
            break
        same += 1
    if same < 2 and (x := _on_the_curve(crossing, points, goal)) is not None:
        return x
    less = 0.5 ** max(0, same - 1)
    ga, gb = goal.gap(a), goal.gap(b)
    if (ga > 0) != side:
        ga *= less
    else:
        gb *= less
    return a.x - ga / (gb - ga) * (b.x - a.x)


def _on_the_curve(crossing: Crossing, points: Sequence[Point], goal: Goal) -> float | None:
    """Where the parabola, the value by the result, through the two points and the nearest one beside them is at the goal. None
    where the three don't rise or fall all the way, or it leaves the two points."""
    a, b = crossing.before, crossing.after
    for c in sorted(points, key=lambda p: min(abs(p.x - a.x), abs(p.x - b.x))):
        three = sorted((a, b, c), key=lambda p: p.x)
        up = [q.y - p.y for p, q in pairwise(three)]
        if c in (a, b) or up[0] * up[1] <= 0:
            continue
        x = 0.0
        for p in three:
            others = [q.y for q in three if q is not p]
            x += p.x * math.prod((goal.y - y) / (p.y - y) for y in others)
        return x if a.x < x < b.x else None
    return None


def _found(best: Point, points: Sequence[Point], goal: Goal) -> End:
    low, high = value_range(best, points, goal)
    return End(MET, best, low, high)


def value_range(best: Point, points: Sequence[Point], goal: Goal) -> tuple[float | None, float | None]:
    """The values that would give the goal if the result of `best` were anywhere in its range; None where the range is not known,
    or the result does not move there. Of a number that is searched from 0 up, such as a fare, none is below 0."""
    if best.low is None or best.high is None:
        return None, None
    line = sorted({p.x: p for p in points}.values(), key=lambda p: p.x)
    at = next(i for i, p in enumerate(line) if p.x == best.x)
    left, right = line[max(0, at - 1)], line[min(len(line) - 1, at + 1)]
    if right.x == left.x or right.y == left.y:
        return None, None
    slope = (right.y - left.y) / (right.x - left.x)
    ends = [best.x + (goal.y - y) / slope for y in (best.low, best.high)]
    low, high = min(best.x, *ends), max(best.x, *ends)
    return (max(low, 0.0) if goal.lowest >= 0 else low), high
