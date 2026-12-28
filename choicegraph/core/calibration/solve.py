"""The solve of a calibration: the shift values that bring every matched value to its target at once.

`f(x)` gives the matched values at shift values `x` (it costs seconds, so the solve counts every call). The values
are near to linear in a small move and not in a large one, so the solve is a damped Gauss-Newton least squares:

1. Learn how each value answers each shift, one call for each shift (`table`, the sensitivity table).
2. Take the move that table says closes all the gaps at once, held back by a damping term and by each shift's limits.
3. Call f at the move. If the gaps shrank, keep it, damp less, and correct the table with what the call showed
   (Broyden's update), which costs no call. If they grew, damp more and try a shorter move.
4. When moves no longer help and a value is still outside its tolerance, learn the table again where the shifts now
   are, and go on from it. The corrected table has the slopes of the moves tried, and may be wrong across them, so a
   move that does help can be hidden from it.
5. Stop when every value is well inside its tolerance, when moves no longer help and all are inside or the table was
   just learned, or when the calls run out.
6. The nearest shifts on the whole may leave a value just outside its tolerance while others leave none. Then the
   nearest of those are taken: the table says where to look, or, without a call, that it sees none.

A gap counts by `weight / tolerance`, so a value with a tight tolerance pulls harder. Shifts that only move together
(one constant too many in a set of shares) are held near where they started by the damping. Plain numpy, no scipy.

A value's loss is its squared gap, or with `absolute` its gap's size (`loss` below): a value far from its target
then pulls no harder than a near one. The least squares takes an absolute value by weighing its squared gap by one
over the gap's size as it stands (reweighted least squares), never by more than a gap of FLOOR tolerances would.

`spsa` is a second method, for comparison (method: {use: spsa}): simultaneous perturbation stochastic approximation
(Spall 1998). It learns no table. Each iteration nudges every shift at once, up or down at random, calls f at the
two nudged points, and steps each shift against the difference of the two losses. Two calls an iteration however
many shifts there are, but many iterations.

`log_ratio` is a third (method: {use: log_ratio}), the adjustment ActivitySim's and most hand calibrations make:
each shift follows the target rows it is linked to and moves by `damping * ln(target / model)` of their sums, again
and again, one call an iteration. It needs no table and solves nothing together: a shift never learns what the
other shifts do to its rows, and a value no shift is linked to is not calibrated.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

# The nudge that measures how a value answers a shift. The values come from probabilities, with no drawing noise, so it
# can be small: 0.1 is a small move of a constant, and a large one of a coefficient of minutes or metres.
STEP = 0.001
AGAIN = 0.01  # the table is learned again once the loss has fallen by this share since it was last learned
WELL_INSIDE = 0.25  # stop when every gap is within this share of its tolerance
DAMP = 1e-3  # the damping a solve starts from, as a share of the table's own size
EDGE = 0.95  # the share of its tolerance that a value is brought within when the nearest shifts leave one outside
INSIDE_CALLS = 5  # the calls that may take
ROUNDS = 200  # of the search in the table before each, which costs none
SMALL = 1e-4  # a move no shift takes further than this is no move
FLOOR = 0.25  # an absolute loss is weighed as a squared one by 1 / its gap, and no gap counts as smaller than this
GAIN_SPREAD = 0.1  # spsa with a scale for each shift: no shift moves more than 1 / this times the one that does most


@dataclass
class Solved:
    x: np.ndarray  # the shift values
    values: np.ndarray  # f(x)
    table: np.ndarray | None  # how each value answers each shift near x (values x shifts); None: not learned
    calls: int  # of f
    reason: str  # why it stopped
    trace: list[tuple[int, float]] = field(default_factory=list)  # (calls so far, the furthest gap in tolerances)


def loss(gaps: np.ndarray, tolerance: np.ndarray, weight: np.ndarray, absolute: np.ndarray | None = None) -> float:
    """What a solve lowers: each value's gap in tolerances, squared (or its size, for an absolute value), by weight."""
    far = np.abs(gaps / tolerance)
    each = far**2 if absolute is None else np.where(absolute, far, far**2)
    return float((weight * each).sum())


def _scale(gaps: np.ndarray, tolerance: np.ndarray, weight: np.ndarray, absolute: np.ndarray | None) -> np.ndarray:
    """What the least squares multiplies each gap by, so that its squared sum is `loss` near these gaps."""
    scale = np.sqrt(weight) / tolerance
    if absolute is not None and absolute.any():
        far = np.maximum(np.abs(gaps / tolerance), FLOOR)
        scale = np.where(absolute, scale / np.sqrt(far), scale)
    return scale


def measure(
    f: Callable[[np.ndarray], np.ndarray], x: np.ndarray, at: np.ndarray, lo: np.ndarray, hi: np.ndarray
) -> np.ndarray:
    """The sensitivity table at x, where f is `at`: one call for each shift, nudged up, or down where its limit is
    nearer than the nudge. A shift with less room than that both ways is nudged by the room it has, and one that cannot
    move gets no call and a slope of 0."""
    table = np.zeros((at.size, x.size))
    for k in range(x.size):
        up, down = hi[k] - x[k], x[k] - lo[k]
        h = STEP if up >= STEP else -STEP if down >= STEP else up if up >= down else -down
        if h == 0:
            continue
        nudged = x.copy()
        nudged[k] += h
        table[:, k] = (f(nudged) - at) / h
    return table


def leeway(table: np.ndarray, tolerance: np.ndarray, used: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """How far each shift may go, the others following it as well as they can, before the values used are one tolerance
    further from where they are (the root of the sum of their squared moves, in tolerances): what the targets leave open
    of it. The others follow within about the whole way between their own limits. The shift goes at most the whole way
    between its own, which is what one gets that no value answers, and each of two that do the same. Near x, as the
    table is."""
    half = np.maximum(hi - lo, 1e-12) / 2
    effect = np.where(used, 1 / tolerance, 0.0)[:, None] * table * half  # of a shift moved half its range
    hold = 0.25  # what keeps each of the others to its range: a tolerance for a move of twice `half`
    # one over the square of how far each goes, the others following; less the hold on itself, which is no target's
    held = 1 / np.diag(np.linalg.inv(effect.T @ effect + hold * np.eye(half.size))) - hold
    return np.minimum(half / np.sqrt(np.maximum(held, 1e-9)), hi - lo)


def _move(table: np.ndarray, gaps: np.ndarray, scale: np.ndarray, damp: float, x, lo, hi) -> np.ndarray:
    """The damped least-squares move from x within the limits: the shifts are solved together, the first that meets a
    limit on the way is held there and the others are solved again, and a held shift is let go when the others, where
    they end, would have it back inside (the active set method)."""
    A = table * scale[:, None]
    normal = A.T @ A
    size = max(float(np.trace(normal)) / max(x.size, 1), 1e-12)
    normal = normal + damp * size * np.eye(x.size)
    pull = A.T @ (-gaps * scale)
    low, high = lo - x, hi - x
    move = np.zeros(x.size)
    # 1 at its upper limit, -1 at its lower one; a shift that stands at the one it is pulled to starts there
    held = np.where((high <= 0) & (pull > 0), 1.0, np.where((low >= 0) & (pull < 0), -1.0, 0.0))
    for _ in range(20 + 5 * x.size):
        free = held == 0
        way = np.zeros(x.size)
        if free.any():
            left = pull[free] - normal[np.ix_(free, ~free)] @ move[~free]  # less what the held shifts close
            way[free] = np.linalg.solve(normal[np.ix_(free, free)], left) - move[free]
        room = np.where(way > 0, high - move, move - low)
        reach = np.divide(room, np.abs(way), out=np.full(x.size, np.inf), where=way != 0)
        first = int(np.argmin(reach))
        if reach[first] < 1:
            move = move + reach[first] * way
            held[first] = np.sign(way[first])
            move[first] = high[first] if held[first] > 0 else low[first]
            continue
        move = move + way
        back = held * (normal @ move - pull)  # above 0: the sum falls as the shift leaves its limit
        worst = int(np.argmax(back))
        if back[worst] <= 1e-12 * max(1.0, float(np.abs(pull).max())):
            break
        held[worst] = 0
    return np.clip(x + move, lo, hi) - x


def _all_inside(table: np.ndarray, gaps: np.ndarray, scale: np.ndarray, x, lo, hi) -> np.ndarray | None:
    """The move from x within the limits that by the table leaves every gap inside, and of such moves the one with the
    lowest sum of squares; None when the table shows none. gaps: in tolerances, like the table.

    An augmented Lagrangian: a least squares in which each gap past EDGE counts once more, as much as all the values
    together, and pulls harder every round that leaves it there (`pull`)."""
    move, pull = np.zeros(x.size), np.zeros(gaps.size)
    best: tuple[float, np.ndarray | None] = (1.0, None)
    used = scale > 0
    scales = np.concatenate([scale, np.where(used, np.sqrt(float(scale @ scale)), 0.0)])
    for _ in range(ROUNDS):
        for _ in range(3):  # which gaps are past the edge changes with the move
            now = gaps + table @ move
            past = np.where(used, np.maximum(np.abs(now) - EDGE + pull, 0.0), 0.0) * np.sign(now)
            both = np.vstack([table, table * (past != 0)[:, None]])
            step = _move(both, np.concatenate([now, past]), scales, 1e-6, x + move, lo, hi)
            move = move + step
        now = np.where(used, np.abs(gaps + table @ move), 0.0)
        if now.max() <= max(best[0], EDGE + 0.01):  # as good as at the edge, and later rounds are nearer on the whole
            best = (float(now.max()), move)
        turned = np.where(used, np.maximum(pull + now - EDGE, 0.0), 0.0)
        if np.abs(turned - pull).max() < 1e-4:
            break
        pull = turned
    return best[1]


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
    absolute: np.ndarray | None = None,
) -> Solved:
    """The shift values, from x0 within [lo, hi], at which f is nearest its target. tolerance and weight are per
    value; table: a sensitivity table to start from (none: measured, one call for each shift); max_calls: the calls
    the moves may take, those that measure a table apart, so that many shifts leave as many moves as few; at: f(x0) when the caller has it; absolute: the values whose loss is the gap's size and not its square."""
    x = np.asarray(x0, float).copy()
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    target, tolerance = np.asarray(target, float), np.asarray(tolerance, float)
    weight = np.ones(target.size) if weight is None else np.asarray(weight, float)
    absolute = None if absolute is None else np.asarray(absolute, bool)
    calls = 0

    def call(point: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        return np.asarray(f(point), float)

    values = call(x) if at is None else np.asarray(at, float)
    far = lambda v: float(np.where(weight > 0, np.abs((v - target) / tolerance), 0.0).max())
    cost = lambda v: loss(v - target, tolerance, weight, absolute)
    trace = [(calls, far(values))]
    if far(values) <= WELL_INSIDE:
        return Solved(x, values, np.zeros((target.size, x.size)) if table is None else table, calls, "inside", trace)
    if table is None:
        table = measure(call, x, values, lo, hi)
        trace.append((calls, far(values)))
        learned = cost(values)  # the loss where the table was last measured
    else:
        table, learned = table.copy(), np.inf
    damp, reason, stalled, measured = DAMP, "calls", 0, calls
    while calls - measured < max_calls:
        scale = _scale(values - target, tolerance, weight, absolute)
        move = _move(table, values - target, scale, damp, x, lo, hi)
        done = np.abs(move).max(initial=0.0) < SMALL
        if not done:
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
                done = stalled >= 2
            else:
                damp *= 4
                done = damp > 1e6
        if done and (far(values) <= 1 or cost(values) > (1 - AGAIN) * learned):
            reason = "settled"
            break
        if done:  # by a table corrected along the way: look again from here before saying that nothing helps
            before = calls
            table = measure(call, x, values, lo, hi)
            measured += calls - before
            damp, stalled, learned = DAMP, 0, cost(values)
    if reason == "settled" and far(values) > 1:
        near, there = x, values
        for _ in range(min(INSIDE_CALLS, max_calls - (calls - measured))):
            move_in = _all_inside(
                table / tolerance[:, None], (there - target) / tolerance, np.sqrt(weight), near, lo, hi
            )
            if move_in is None or np.abs(move_in).max(initial=0.0) < SMALL:
                break
            tried = call(near + move_in)
            table += np.outer(tried - there - table @ move_in, move_in) / float(move_in @ move_in)
            near, there = near + move_in, tried
            if far(there) <= 1:
                x, values, reason = near, there, "inside"
                trace.append((calls, far(values)))
                break
    if reason == "settled" and ((x <= lo + 1e-12) | (x >= hi - 1e-12)).any():
        reason = "limits"
    return Solved(x, values, table, calls, reason, trace)


@dataclass
class SpsaState:
    """What SPSA carries from one solve of a calibration to its next: the iterations done (the gains shrink with
    them), the step gain the warm-up tuned, the scale of each shift, and the random nudges."""

    rng: np.random.Generator
    k: int = 0
    gain: float | None = None
    scale: np.ndarray | None = None  # what a nudge and a step of each shift are multiplied by

    @classmethod
    def start(cls, seed: int = 0) -> SpsaState:
        return cls(np.random.default_rng(int(seed)))


def spsa(
    f: Callable[[np.ndarray], np.ndarray],
    x0,
    lo,
    hi,
    target,
    tolerance,
    weight=None,
    at: np.ndarray | None = None,
    state: SpsaState | None = None,
    iterations: int = 100,
    a: float | None = None,
    c: float = 0.1,
    A: float | None = None,
    alpha: float = 0.602,
    gamma: float = 0.101,
    warm_up: int = 5,
    first_step: float = 0.1,
    per_parameter: bool = False,
    seed: int = 0,
    absolute: np.ndarray | None = None,
) -> Solved:
    """The shift values, from x0 within [lo, hi], at which f is nearest its target, by SPSA. The loss is the one
    `solve` lowers (`loss`): the sum of the squared gaps, or of the sizes of the absolute ones, in tolerances by weight. Iteration k steps by
    a / (k + 1 + A) ** alpha against a gradient estimated from two calls c / (k + 1) ** gamma apart. With no a, the
    warm-up estimates the gradient at x0 a few times and sets a so that the first steps move a shift by about
    first_step. With per_parameter each shift is first nudged alone (one call a shift), and a shift that does less
    to the values is nudged and moved by more, up to 1 / GAIN_SPREAD times. Returns the best point it called f at."""
    x = np.asarray(x0, float).copy()
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    target, tolerance = np.asarray(target, float), np.asarray(tolerance, float)
    weight = np.ones(target.size) if weight is None else np.asarray(weight, float)
    absolute = None if absolute is None else np.asarray(absolute, bool)
    scale = np.sqrt(weight) / tolerance
    state = SpsaState.start(seed) if state is None else state
    iterations = int(iterations)
    steady = 0.1 * iterations if A is None else float(A)
    calls = 0
    far = lambda v: float(np.where(weight > 0, np.abs((v - target) / tolerance), 0.0).max())
    loss_at = lambda v: loss(v - target, tolerance, weight, absolute)
    best: list = [np.inf, x, None]
    trace: list[tuple[int, float]] = []

    def values_at(point: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        values = np.asarray(f(point), float)
        if loss_at(values) < best[0]:
            best[:] = [loss_at(values), point.copy(), values]
            trace.append((calls, far(values)))
        return values

    def call(point: np.ndarray) -> float:
        return loss_at(values_at(point))

    if at is None:
        call(x)
    else:
        best[:] = [loss_at(np.asarray(at, float)), x.copy(), np.asarray(at, float)]
        trace.append((0, far(best[2])))
    inside = lambda: far(best[2]) <= WELL_INSIDE

    if not inside() and state.scale is None:
        state.scale = np.ones(x.size)
        if per_parameter:  # each shift nudged alone: a shift that does less to the values is nudged and moved more
            start = np.asarray(best[2], float)
            does = np.zeros(x.size)
            for i in range(x.size):
                there = x.copy()
                there[i] = x[i] + c if x[i] + c <= hi[i] else x[i] - c
                if lo[i] <= there[i] <= hi[i]:
                    does[i] = float(np.linalg.norm((values_at(there) - start) * scale)) / c
            most = float(np.max(does, initial=0.0))
            if most > 0:
                state.scale = most / np.maximum(does, GAIN_SPREAD * most)
    spread = state.scale if state.scale is not None else np.ones(x.size)

    def gradient(point: np.ndarray, nudge: float) -> np.ndarray:
        """An estimate of the loss's slope along each shift, in the shift's own scale."""
        sign = state.rng.choice(np.array([-1.0, 1.0]), size=point.size)
        up, down = np.clip(point + nudge * spread * sign, lo, hi), np.clip(point - nudge * spread * sign, lo, hi)
        apart = (up - down) / spread  # less than two nudges for a shift at a limit, 0 for one whose limits meet
        change = call(up) - call(down)
        return np.divide(change, apart, out=np.zeros(point.size), where=apart != 0)

    if not inside() and state.gain is None:
        if a is not None:
            state.gain = float(a)
        else:  # the first steps move a shift by about first_step: a from the size of the gradient at the start
            size = float(np.mean([np.abs(gradient(x, c)).mean() for _ in range(max(int(warm_up), 1))]))
            state.gain = first_step * (steady + 1) ** alpha / size if size > 0 else 0.0
    for _ in range(iterations):
        if inside():
            break
        assert state.gain is not None
        step = state.gain / (state.k + 1 + steady) ** alpha
        x = np.clip(x - step * spread * gradient(x, c / (state.k + 1) ** gamma), lo, hi)
        state.k += 1
    if not inside():
        call(x)  # where the steps ended, which no call has been at yet
    return Solved(best[1], best[2], None, calls, "inside" if inside() else "calls", trace)


def log_ratio(
    f: Callable[[np.ndarray], np.ndarray],
    x0,
    lo,
    hi,
    target,
    tolerance,
    links,
    down=None,
    weight=None,
    at: np.ndarray | None = None,
    damping=1.0,
    iterations: int = 20,
    absolute: np.ndarray | None = None,
) -> Solved:
    """The shift values, from x0 within [lo, hi], by the log-ratio adjustment. links (shifts x values, true or
    false): the values each shift follows; down: the shifts that lower their values when they rise; damping: one
    number, or one for each shift. An iteration moves every shift by damping * ln(target / model), target and model
    each summed over the shift's linked values, and calls f once. A shift
    whose linked target or model sum is not above 0 has no ratio and stays. It stops when every value is well
    inside its tolerance, when no shift moves any more, when the loss has not fallen for three iterations, or at
    `iterations`. Returns the point with the lowest loss (`loss`, the one the other methods lower)."""
    x = np.asarray(x0, float).copy()
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    target, tolerance = np.asarray(target, float), np.asarray(tolerance, float)
    weight = np.ones(target.size) if weight is None else np.asarray(weight, float)
    absolute = None if absolute is None else np.asarray(absolute, bool)
    links = np.asarray(links, float)
    damping = np.broadcast_to(np.asarray(damping, float), x.shape)
    sign = np.where(np.zeros(x.size, bool) if down is None else np.asarray(down, bool), -1.0, 1.0)
    far = lambda v: float(np.where(weight > 0, np.abs((v - target) / tolerance), 0.0).max())
    cost = lambda v: loss(v - target, tolerance, weight, absolute)
    calls = 0
    if at is None:
        calls += 1
        values = np.asarray(f(x), float)
    else:
        values = np.asarray(at, float)
    best = (cost(values), x.copy(), values)
    trace = [(calls, far(values))]
    wanted = links @ target
    reason, stalled = "calls", 0
    for _ in range(int(iterations)):
        if far(best[2]) <= WELL_INSIDE:
            reason = "inside"
            break
        model = links @ values
        has = (wanted > 0) & (model > 0)
        ratio = np.log(np.divide(wanted, model, out=np.ones(x.size), where=has))
        there = np.clip(x + damping * sign * ratio, lo, hi)
        if np.abs(there - x).max(initial=0.0) < SMALL:
            held = np.abs(ratio) * damping >= SMALL  # a shift that would move, were it not at its limit
            reason = "limits" if held.any() else "settled"
            break
        x = there
        calls += 1
        values = np.asarray(f(x), float)
        if cost(values) < best[0]:
            stalled = 0 if cost(values) < best[0] * (1 - 1e-3) else stalled + 1
            best = (cost(values), x.copy(), values)
            trace.append((calls, far(values)))
        else:
            stalled += 1
        if stalled >= 3:
            reason = "settled"
            break
    if far(best[2]) <= WELL_INSIDE:
        reason = "inside"
    return Solved(best[1], best[2], None, calls, reason, trace)


def reason_text(reason: str) -> str:
    """A reason the solve stopped (Solved.reason), in words."""
    return {
        "inside": "every calibrated target row is inside its tolerance",
        "passes": "stopped at the passes allowed",
        "limits": "a shift is at its limit and the others can do no more",
        "little": "a shift taken to its limit would hardly bring the values nearer, so none was moved further",
        "settled": "no move of the shifts brings the values nearer",
        "calls": "the solve used up the model calls its method: allows",
        "worse": "two passes in a row got no nearer; the best one is kept",
    }.get(reason, reason)
