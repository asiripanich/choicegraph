"""The search of `choicegraph find` (core.find_search), on curves instead of runs."""

import math

import pytest

from choicegraph.core import find_search as s
from choicegraph.core.find_search import Goal, Point


def search(curve, goal, own=None, half=None, cut=None):
    """Follow the search over a curve: how it ended, and the points it made. cut: forget what the search said last after so
    many points, as when it was stopped and starts again from those that finished."""
    points = [] if own is None else [Point(own, curve(own), own=True)]
    asked = []
    for _ in range(50):
        nxt = s.after(points, goal)
        if isinstance(nxt, s.End):
            return nxt, [p for p in points if not p.own], asked
        asked.append(nxt)
        for x in nxt[:cut] if cut and len(asked) == 1 else nxt:
            y = curve(x)
            points.append(Point(x, y, *(() if half is None else (y - half, y + half))))
    raise AssertionError("the search never ends")


def bay(x):
    """Car trips beside the base, in percent, as four runs of 50,000 Bay Area households gave them."""
    known = [(18.29, 0.0), (33.32, -5.01), (36.58, -6.09), (54.87, -12.11), (73.16, -17.84)]
    for (a, ya), (b, yb) in zip(known, known[1:]):
        if a <= x <= b:
            return ya + (yb - ya) * (x - a) / (b - a)
    raise AssertionError(x)


def test_the_measured_search():
    end, made, asked = search(bay, Goal(-5, 0.05, 18.29, 73.16), own=18.29, half=0.15)
    assert asked == [[36.58, 54.87, 73.16], [33.29]]  # the first three together, then on the line
    assert end.how == s.MET and end.best.x == 33.29
    assert (end.low, end.high) == pytest.approx((32.85, 33.75), abs=0.02)


def test_the_first_values_are_evenly_spread_whether_the_projects_own_is_among_them_or_not():
    goal = Goal(0, 1, 0, 8)
    assert s.spread([], goal) == [0, 4, 8]
    assert s.spread([0], goal, 4) == [2, 4, 6, 8]
    assert s.spread([4], goal) in ([0, 2, 8], [0, 6, 8])


@pytest.mark.parametrize(
    "curve", [lambda x: x**3, lambda x: math.exp(5 * x), lambda x: 1 / (0.05 + x), lambda x: -math.sqrt(x)]
)
@pytest.mark.parametrize("at", [0.07, 0.5, 0.93])
def test_a_bent_curve_takes_few_runs(curve, at):
    goal = Goal(curve(at), 0.01 * abs(curve(1) - curve(0)), 0, 1)
    end, made, _ = search(curve, goal)
    assert end.how == s.MET and abs(end.best.y - goal.y) <= goal.tolerance
    assert len(made) <= 8


def test_a_goal_out_of_reach_says_how_near_it_came():
    end, made, _ = search(lambda x: x, Goal(20, 0.1, 0, 10), own=2)
    assert (end.how, end.best.x, len(made)) == (s.SHORT, 10, 3)


def test_a_result_that_turns_has_several_answers_and_none_is_chosen():
    end, _, _ = search(lambda x: (x - 5) ** 2, Goal(9, 0.1, 0, 10))
    assert end.how == s.SEVERAL
    assert [(c.before.x, c.after.x) for c in end.crossings] == [(0, 5), (5, 10)]
    assert 0 < end.crossings[0].at(9) < 5 < end.crossings[1].at(9) < 10


def test_luck_alone_makes_no_second_answer():
    points = [Point(x, y, y - 1, y + 1) for x, y in ((0, -5), (4, 0.2), (5, -0.2), (10, 5))]
    assert isinstance(s.after(points[:1] + points[3:] + points[1:3], Goal(0, 0.1, 0, 10)), s.End | list)
    (one,) = s._crossings(points, Goal(0, 0.1, 0, 10))
    assert (one.before.x, one.after.x) == (0, 10)


def test_a_result_that_jumps_over_the_goal_is_said_to():
    end, _, _ = search(lambda x: float(x > 3.21), Goal(0.5, 0.01, 0, 10, most=40))
    assert end.how == s.JUMPS
    assert end.crossings[0].before.x <= 3.21 < end.crossings[0].after.x


def test_it_stops_at_the_most_runs():
    end, made, _ = search(lambda x: float(x > 3.21), Goal(0.5, 0.01, 0, 10, most=5))
    assert (end.how, len(made)) == (s.TIRED, 5)


def test_a_value_it_aimed_at_is_near_enough_once_chance_matters_more_than_the_gap():
    goal, bent = Goal(-5, 0.0001, 0, 10), lambda x: -0.1 * x**2
    exact, few = search(bent, goal), search(bent, goal, half=0.2)
    assert few[0].how == s.MET and len(few[1]) < len(exact[1])
    assert few[0].best in few[1][s.FIRST :]  # never one of the first three, which nobody aimed at the goal
    assert few[0].low < few[0].best.x < few[0].high


def test_a_search_that_was_stopped_goes_on_as_if_it_had_not_been():
    goal = Goal(-5, 0.05, 18.29, 73.16)
    whole = search(bay, goal, own=18.29)
    assert sorted(p.x for p in search(bay, goal, own=18.29, cut=1)[1]) == sorted(p.x for p in whole[1])


def test_what_an_earlier_search_ran_is_used_and_new_limits_are_run():
    curve, first = (lambda x: x), Goal(3, 0.1, 0, 10)
    _, made, _ = search(curve, first)
    assert isinstance(s.after(made, first), s.End)
    assert s.after(made, Goal(3.2, 0.1, 0, 10)) == [3.2]  # another goal: aimed at once
    assert s.after(made, Goal(14, 0.1, 0, 20)) == [20]  # another limit


def test_values_are_short_to_write():
    assert Goal(0, 1, 18.29, 73.16).tidy(33.31517) == 33.32
    assert Goal(0, 1, 0, 2).tidy(1.23456) == 1.235
    assert Goal(0, 1, 100, 5000).tidy(1234.4) == 1234


def test_without_a_range_of_the_result_the_answer_has_none():
    end, _, _ = search(lambda x: x, Goal(3, 0.1, 0, 10))
    assert end.how == s.MET and end.low is None


@pytest.mark.parametrize(("lowest", "low"), [(0, 0), (-1, pytest.approx(-0.5))])
def test_chance_puts_no_value_below_0_where_none_was_looked_for(lowest, low):
    points = [Point(lowest, lowest), Point(0.5, 0.5, -0.5, 1.5), Point(1, 1)]
    assert s.value_range(points[1], points, Goal(0.5, 0.01, lowest, 1)) == (low, pytest.approx(1.5))
