"""The activitysim.departures kind: the hour each trip leaves (trip_scheduling)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.extensions.activitysim.departures import schedule
from choicegraph.rng import RandomStreams
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  tours:
    key: tour_id
    attrs: [tour_category, tour_num, tour_count, start, end]
    links: {parent_tour: {to: tours}}
  trips:
    key: trip_id
    attrs: [direction, trip_num, trip_count, depart]
    links: {tour: {to: tours}}
"""

# one column per hour from 8 on; the share of hour h is the same for every trip
SPEC = """
model: trip_scheduling
unit: trips
filter: >
  tour.tour_category != 'atwork'
  and ((chooser.direction == 'out' and chooser.trip_num > 1)
       or (chooser.direction == 'in' and chooser.trip_num < chooser.trip_count))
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

def build(world, year, **_):
    # tour 1: 8 to 14 with an at-work subtour (2) from 10 to 12; tour 3: 9 to 9
    world.add("tours", pl.DataFrame({"tour_id": [1, 2, 3], "tour_category": ["mandatory", "atwork", "x"],
                                     "tour_num": [1, 1, 1], "tour_count": [1, 1, 1],
                                     "start": [8, 10, 9], "end": [14, 12, 9]}), year)
    world.link("tours.parent_tour", [2], [1], year)
    ids = [11, 12, 13, 14, 15, 21, 22, 31, 32]
    world.add("trips", pl.DataFrame({"trip_id": ids,
        "direction": ["out", "out", "in", "in", "in", "out", "in", "out", "in"],
        "trip_num": [1, 2, 1, 2, 3, 1, 1, 1, 1], "trip_count": [2, 2, 3, 3, 3, 1, 1, 1, 1],
        "depart": [None] * 9}), year)
    world.link("trips.tour", ids, [1, 1, 1, 1, 1, 2, 2, 3, 3], year)
"""


def make(tmp_path, with_="{first_hour: 8, max_iterations: 5}", seed=3):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        f"packages: [travel]\nbase_year: 2025\nseed: {seed}\ndata: data.py:build\nrun: {{base: [travel]}}\n"
    )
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
        d = dict(cg.view("trips", 2025).select("trip_id", "depart").iter_rows())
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
    got = schedule(trips, P, {2: 0, 3: 1}, hours, 200, RandomStreams(1), "ts", 2025)
    assert got[2][0] == 5 and got[3][0] == 5  # trip 2 at 6 would leave trip 3 no hour
    one = schedule(trips, P, {2: 0, 3: 1}, hours, 1, RandomStreams(4), "ts", 2025)
    assert one[3][0] in (5, one[2][0])  # last try: a failed trip leaves at its earliest hour


def test_the_filter_must_pick_the_trips_that_draw(tmp_path):
    proj = make(tmp_path)
    spec = proj / "packages" / "travel" / "models" / "ts.yaml"
    spec.write_text(SPEC.replace("chooser.trip_num > 1", "chooser.trip_num > 0"))
    with pytest.raises(SpecError, match="filter: must pick the trips that draw"):
        choicegraph.open(proj).simulate()


def test_with_takes_first_hour_and_max_iterations(tmp_path):
    with pytest.raises(SpecError, match="with: takes first_hour"):
        choicegraph.open(make(tmp_path, with_="{first: 8}")).simulate()
