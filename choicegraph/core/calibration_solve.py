"""The solve of a calibration: the shift values that bring every matched value to its target at once.

`f(x)` gives the matched values at shift values `x` (it costs seconds, so the solve counts every call). The values
are near to linear in a small move and not in a large one, so the solve is a damped Gauss-Newton least squares:

1. Learn how each value answers each shift, one call for each shift (`table`, the sensitivity table).
2. Take the move that table says closes all the gaps at once, held back by a damping term and by each shift's limits.
3. Call f at the move. If the gaps shrank, keep it, damp less, and correct the table with what the call showed
   (Broyden's update), which costs no call. If they grew, damp more and try a shorter move.
4. Stop when every value is well inside its tolerance, when moves no longer help, or when the calls run out.

A gap counts by `weight / tolerance`, so a value with a tight tolerance pulls harder. Shifts that only move together
(one constant too many in a set of shares) are held near where they started by the damping. Plain numpy, no scipy.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

STEP = 0.1  # the nudge that measures how a value answers a shift
WELL_INSIDE = 0.25  # stop when every gap is within this share of its tolerance
DAMP = 1e-3  # the damping a solve starts from, as a share of the table's own size
SMALL = 1e-4  # a move no shift takes further than this is no move


@dataclass
class Solved:
    x: np.ndarray  # the shift values
    values: np.ndarray  # f(x)
    table: np.ndarray  # how each value answers each shift near x (values x shifts)
    calls: int  # of f
    reason: str  # why it stopped
    trace: list[tuple[int, float]] = field(default_factory=list)  # (calls so far, the furthest gap in tolerances)


def measure(f: Callable[[np.ndarray], np.ndarray], x: np.ndarray, at: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """The sensitivity table at x, where f is `at`: one call for each shift, nudged up (down at its upper limit)."""
    table = np.zeros((at.size, x.size))
    for k in range(x.size):
        h = STEP if x[k] + STEP <= hi[k] else -STEP
        nudged = x.copy()
        nudged[k] += h
        table[:, k] = (f(nudged) - at) / h
    return table


def _move(table: np.ndarray, gaps: np.ndarray, scale: np.ndarray, damp: float, x, lo, hi) -> np.ndarray:
    """The damped least-squares move from x within the limits: a shift at a limit that the move would push further
    out is held there and the others are solved again."""
    A = table * scale[:, None]
    b = -gaps * scale
    free = np.ones(x.size, bool)
    move = np.zeros(x.size)
    for _ in range(x.size + 1):
        move[:] = 0.0
        if not free.any():
            break
        a = A[:, free]
        normal = a.T @ a
        size = max(float(np.trace(normal)) / max(int(free.sum()), 1), 1e-12)
        move[free] = np.linalg.solve(normal + damp * size * np.eye(int(free.sum())), a.T @ b)
        out = free & (((x <= lo + 1e-12) & (move < 0)) | ((x >= hi - 1e-12) & (move > 0)))
        if not out.any():
            break
        free &= ~out
    return np.clip(x + move, lo, hi) - x


def solve(
    f: Callable[[np.ndarray], np.ndarray],
    x0,
    lo,
    hi,
    target,
    tolerance,
    weight=None,
    table: np.ndarray | None = None,
    max_calls: int = 60,
    at: np.ndarray | None = None,
) -> Solved:
    """The shift values, from x0 within [lo, hi], at which f is nearest its target. tolerance and weight are per
    value; table: a sensitivity table to start from (none: measured, one call for each shift); at: f(x0) when the
    caller has it."""
    x = np.asarray(x0, float).copy()
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    target, tolerance = np.asarray(target, float), np.asarray(tolerance, float)
    scale = np.sqrt(np.ones(target.size) if weight is None else np.asarray(weight, float)) / tolerance
    calls = 0

    def call(point: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        return np.asarray(f(point), float)

    values = call(x) if at is None else np.asarray(at, float)
    far = lambda v: float(np.abs((v - target) / tolerance).max())  # noqa: E731
    cost = lambda v: float((((v - target) * scale) ** 2).sum())  # noqa: E731
    trace = [(calls, far(values))]
    if far(values) <= WELL_INSIDE:
        return Solved(x, values, np.zeros((target.size, x.size)) if table is None else table, calls, "inside", trace)
    if table is None:
        table = measure(call, x, values, hi)
        trace.append((calls, far(values)))
    else:
        table = table.copy()
    damp, reason, stalled = DAMP, "calls", 0
    while calls < max_calls:
        move = _move(table, values - target, scale, damp, x, lo, hi)
        if np.abs(move).max(initial=0.0) < SMALL:
            reason = "limits" if ((x <= lo + 1e-12) | (x >= hi - 1e-12)).any() else "settled"
            break
        tried = call(x + move)
        # what the call showed of how the values answer this move, whether the move is kept or not
        table += np.outer(tried - values - table @ move, move) / float(move @ move)
        if cost(tried) < cost(values):
            gain = 1 - cost(tried) / cost(values)
            x, values, damp = x + move, tried, max(damp / 3, 1e-9)
            trace.append((calls, far(values)))
            if far(values) <= WELL_INSIDE:
                reason = "inside"
                break
            stalled = stalled + 1 if gain < 1e-3 else 0
            if stalled >= 2:
                reason = "settled"
                break
        else:
            damp *= 4
            if damp > 1e6:
                reason = "settled"
                break
    if reason == "settled" and ((x <= lo + 1e-12) | (x >= hi - 1e-12)).any():
        reason = "limits"
    return Solved(x, values, table, calls, reason, trace)
