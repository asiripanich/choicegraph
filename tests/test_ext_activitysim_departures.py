"""The activitysim.departures kind: the hour each trip leaves (trip_scheduling)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.extensions.activitysim.departures import _neighbours, schedule
from choicegraph.rng import RandomStreams
from choicegraph.errors import SpecError

ENTITIES = """
entities:
  tours:
    key: tour_id
    attrs: [tour_category, tour_num, tour_count, start, end]
    links: {parent_tour: {to: tours}}
  trips:
    key: trip_id
    attrs: [outbound, trip_num, trip_count, depart]
    links: {tour: {to: tours}}
"""

# one column per hour from 8 on; the share of hour h is the same for every trip
SPEC = """
model: trip_scheduling
unit: trips
filter: >
  tour.tour_category != 'atwork'
  and ((chooser.outbound and chooser.trip_num > 1)
       or (not chooser.outbound and chooser.trip_num < chooser.trip_count))
prepare:
  derived:
    kind: "'any'"
probabilities:
  table: probs.csv
  match: [kind]
"""

PROBS = "kind,h8,h9,h10,h11,h12,h13,h14\nany,1,1,1,1,1,1,1\n"

DATA = """
import polars as pl

def build(world, **_):
    # tour 1: 8 to 14 with an at-work subtour (2) from 10 to 12; tour 3: 9 to 9
    world.add("tours", pl.DataFrame({"tour_id": [1, 2, 3], "tour_category": ["mandatory", "atwork", "x"],
                                     "tour_num": [1, 1, 1], "tour_count": [1, 1, 1],
                                     "start": [8, 10, 9], "end": [14, 12, 9]}))
    world.link("tours.parent_tour", [2], [1])
    ids = [11, 12, 13, 14, 15, 21, 22, 31, 32]
    world.add("trips", pl.DataFrame({"trip_id": ids,
        "outbound": [True, True, False, False, False, True, False, True, False],
        "trip_num": [1, 2, 1, 2, 3, 1, 1, 1, 1], "trip_count": [2, 2, 3, 3, 3, 1, 1, 1, 1],
        "depart": [None] * 9}))
    world.link("trips.tour", ids, [1, 1, 1, 1, 1, 2, 2, 3, 3])
"""


def make(tmp_path, with_="{first_hour: 8, max_iterations: 5}", seed=3):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(f"seed: {seed}\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/ts.yaml\n    kind: activitysim.departures\n"
        f"    as: depart\n    with: {with_}\n"
    )
    (pkg / "models" / "ts.yaml").write_text(SPEC)
    (pkg / "models" / "probs.csv").write_text(PROBS)
    return tmp_path


def test_trips_leave_in_order_within_the_tour_and_around_its_subtour(tmp_path):
    for seed in range(5):
        cg = choicegraph.open(make(tmp_path / str(seed), seed=seed))
        cg.simulate()
        d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
        assert d[11] == 8 and d[15] == 14  # the first trip out and the last trip back
        assert d[21] == 10 and d[22] == 12  # the subtour's trips: its start and end
        assert d[31] == d[32] == 9
        assert 8 <= d[12] <= 10  # out before the subtour starts
        assert d[12] <= d[13] <= d[14] <= 14  # back after the last trip out, in order


def test_a_trip_with_no_share_in_its_window_makes_its_direction_draw_again():
    # one direction out: trip 2 draws first (scaled to its window), trip 3 keeps only the
    # shares at or after trip 2's hour, and fails with the rest
    trips = pl.DataFrame(
        {
            "trip_id": [1, 2, 3],
            "tour": [7, 7, 7],
            "outbound": [True] * 3,
            "trip_num": [1, 2, 3],
            "trip_count": [3, 3, 3],
            "tour_hour": [5, 5, 5],
            "earliest": [5, 5, 5],
            "latest": [6, 6, 6],
            "fixed": [True, False, False],
        }
    )
    hours = np.array([5, 6])
    P = np.array([[0.5, 0.5], [1.0, 0.0]])  # trip 3 only ever leaves at 5
    rows = np.array([-1, 0, 1])
    got = schedule(trips, P, rows, hours, 200, RandomStreams(1), "ts")[0]
    assert got[1] == 5 and got[2] == 5  # trip 2 at 6 would leave trip 3 no hour
    one = schedule(trips, P, rows, hours, 1, RandomStreams(4), "ts")[0]
    assert one[2] in (5, one[1])  # last try: a failed trip leaves at its earliest hour


def _tours(count: int, legs: int = 2, latest_out: int = 10) -> pl.DataFrame:
    """Tours from 5 to 10, each with `legs` trips out and as many back: the first out and the last back are fixed."""
    rows = []
    for tour in range(count):
        for out in (True, False):
            for num in range(1, legs + 1):
                fixed = num == (1 if out else legs)
                rows.append((len(rows), tour, out, num, legs, 5 if out else 10, 5, latest_out if out else 10, fixed))
    names = ["trip_id", "tour", "outbound", "trip_num", "trip_count", "tour_hour", "earliest", "latest", "fixed"]
    return pl.DataFrame(rows, schema=names, orient="row")


HOURS = np.arange(5, 11)
EVEN = np.full(6, 1 / 6)


def _hours(trips: pl.DataFrame, P: list, max_iterations: int = 1) -> pl.DataFrame:
    """The hours of `_tours`: P's first row is for the trips out that draw, its second for the trips back."""
    rows = np.where(trips["fixed"], -1, np.where(trips["outbound"], 0, 1))
    drawn = schedule(trips, np.array(P), rows, HOURS, max_iterations, RandomStreams(1), "ts")[0]
    return trips.select("trip_id", "tour", "outbound", "fixed", hour=pl.Series(drawn))


def test_a_trip_back_leaves_no_earlier_than_the_last_trip_out():
    got = _hours(_tours(300), [[0, 0, 0, 1, 0, 0], EVEN]).filter(~pl.col("fixed"))  # every last trip out leaves at 8
    assert set(got.filter("outbound")["hour"]) == {8}
    assert set(got.filter(~pl.col("outbound"))["hour"]) == {8, 9, 10}


def test_a_trip_may_leave_in_the_first_and_in_the_last_hour_of_its_window():
    got = _hours(_tours(300, latest_out=7), [EVEN, EVEN]).filter(~pl.col("fixed"))
    assert set(got.filter("outbound")["hour"]) == {5, 6, 7}
    assert set(got.filter(~pl.col("outbound"))["hour"]) == {5, 6, 7, 8, 9, 10}


def test_the_hours_of_a_tour_do_not_depend_on_the_others_in_the_run():
    """So a block of households gives the hours of the whole run. A trip back that fails draws again after its trips
    out are done, whether or not another tour still has one to place."""
    trips, shares = _tours(40, legs=3), [EVEN, EVEN]
    whole = _hours(trips, shares, max_iterations=6)
    alone = [_hours(trips.filter(pl.col("tour") == tour), shares, max_iterations=6) for tour in range(40)]
    assert whole.equals(pl.concat(alone))


def test_the_filter_must_pick_the_trips_that_draw(tmp_path):
    proj = make(tmp_path)
    spec = proj / "packages" / "travel" / "models" / "ts.yaml"
    spec.write_text(SPEC.replace("chooser.trip_num > 1", "chooser.trip_num > 0"))
    with pytest.raises(SpecError, match="filter: must pick the trips that draw"):
        choicegraph.open(proj).simulate()


def test_with_takes_first_hour_and_max_iterations(tmp_path):
    with pytest.raises(SpecError, match="with: takes first_hour"):
        choicegraph.open(make(tmp_path, with_="{first: 8}")).simulate()


# relative mode: an offset from the trip before; the row depends on the half hours left
RELATIVE = SPEC.replace("    kind: \"'any'\"", "    left: min(latest - earliest, 2)").replace(
    "probabilities:\n  table: probs.csv\n  match: [kind]",
    'alternatives: ["0", "1", "2"]\nprobabilities:\n  table: rel.csv\n  match: [outbound, left]',
)
REL = "outbound,left,0,1,2\nTrue,0,1,0,0\nTrue,1,0,1,0\nTrue,2,0,1,0\nFalse,0,1,0,0\nFalse,1,0,1,0\nFalse,2,0,0,1\n"


def test_relative_mode_draws_how_long_after_the_trip_before(tmp_path):
    proj = make(tmp_path, with_="{first_hour: 0, relative: true}")
    models = proj / "packages" / "travel" / "models"
    (models / "ts.yaml").write_text(RELATIVE)
    (models / "rel.csv").write_text(REL)
    cg = choicegraph.open(proj)
    cg.simulate()
    d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
    # out: 11 leaves at the tour's start (8); 12 has 8 to the subtour's start (10), 2 left: +1
    assert (d[11], d[12]) == (8, 9)
    # back: from the last trip out (9, in place of the subtour's end), 5 left: +2, then +2
    assert (d[13], d[14], d[15]) == (11, 13, 14)
    assert (d[21], d[22], d[31], d[32]) == (10, 12, 9, 9)


def test_neighbours_are_the_trip_after_out_and_before_back():
    # tour 1 has three trips out and two back (listed out of order); tour 2 has one out and one back
    tour = np.array([2, 1, 1, 1, 1, 1, 2])
    out = np.array([False, True, True, False, True, False, True])
    num = np.array([1, 3, 1, 2, 2, 1, 1])
    assert _neighbours(tour, out, num).tolist() == [-1, -1, 4, 5, 1, -1, -1]
