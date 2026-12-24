"""ARC's two-stage trip timing: trip_scheduling_choice picks the hours each tour spends on
its stops out and back, then the leg_departures kind splits each leg's hours among its
stops and gives every trip its hour (trip_departure_choice)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.data import DataError
from choicegraph.extensions.activitysim.leg_departures import _departs, splits
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  schedule_alts:
    key: alt
    attrs: [outbound_duration, inbound_duration]
  tours:
    key: tour_id
    attrs: [start, end, duration]
    links: {leg_schedule: {to: schedule_alts}}
    derived:
      num_outbound_stops: count(trips, outbound) - 1
      num_inbound_stops: count(trips, not outbound) - 1
      outbound_duration: where(isnull(leg_schedule.outbound_duration), 0, leg_schedule.outbound_duration)
      inbound_duration: where(isnull(leg_schedule.inbound_duration), 0, leg_schedule.inbound_duration)
  trips:
    key: trip_id
    attrs: [outbound, trip_num, trip_count, depart]
    links: {tour: {to: tours, back: trips}}
"""

# stage one: fewer hours on the stops is better, never more than the tour has
TSC = """
model: trip_scheduling_choice
type: mnl
unit: tours
filter: chooser.num_outbound_stops + chooser.num_inbound_stops > 0
alternatives_from: schedule_alts
alternatives: [alt]
availability:
  alt: >
    alt.outbound_duration + alt.inbound_duration <= chooser.duration
    and (alt.outbound_duration == 0 or chooser.num_outbound_stops > 0)
    and (alt.inbound_duration == 0 or chooser.num_inbound_stops > 0)
utilities:
  - -0.3 * (alt.outbound_duration + alt.inbound_duration)
"""

# stage two: every number of hours at a stop is as good as any other
TDC = """
model: trip_departure_choice
type: mnl
unit: trips
filter: chooser.trip_num > 1 and chooser.trip_num < chooser.trip_count
alternatives_from:
  grid: {stop_time_duration: 0..23}
prepare:
  derived:
    leg_duration: where(outbound, tour.outbound_duration, tour.inbound_duration)
alternatives: [stop]
availability:
  stop: alt.stop_time_duration <= chooser.leg_duration
utilities:
  - 0 * alt.stop_time_duration
"""

DATA = """
import polars as pl

def build(world, **_):
    alts = [(o, i) for o in range(10) for i in range(10)]
    world.add("schedule_alts", pl.DataFrame({"alt": list(range(len(alts))),
        "outbound_duration": [a[0] for a in alts], "inbound_duration": [a[1] for a in alts]}))
    # tour 1: 8 to 16, two stops out and one back; tour 2: 9 to 12, no stops
    world.add("tours", pl.DataFrame({"tour_id": [1, 2], "start": [8, 9], "end": [16, 12], "duration": [8, 3]}))
    ids = [11, 12, 13, 14, 15, 21, 22]
    world.add("trips", pl.DataFrame({"trip_id": ids,
        "outbound": [True, True, True, False, False, True, False],
        "trip_num": [1, 2, 3, 1, 2, 1, 1], "trip_count": [3, 3, 3, 2, 2, 1, 1],
        "depart": [None] * 7}))
    world.link("trips.tour", ids, [1, 1, 1, 1, 1, 2, 2])
"""


def make(tmp_path, seed=3, tdc=TDC):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(f"seed: {seed}\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n"
        "  - model: models/tsc.yaml\n    choosers: tours\n    link: leg_schedule\n"
        "  - model: models/tdc.yaml\n    kind: activitysim.leg_departures\n    as: depart\n"
    )
    (pkg / "models" / "tsc.yaml").write_text(TSC)
    (pkg / "models" / "tdc.yaml").write_text(tdc)
    return tmp_path


def test_splits_cover_every_way_in_activitysims_order():
    assert splits(2, 2).tolist() == [[0, 2], [1, 1], [2, 0]]
    sp = splits(3, 10)
    assert len(sp) == 66 and (sp.sum(axis=1) == 10).all() and len({tuple(r) for r in sp.tolist()}) == 66
    names = ["_".join(map(str, r)) for r in sp.tolist()]
    assert names == sorted(names)  # by name, so 0_10_0 comes before 0_1_9
    assert names.index("0_10_0") < names.index("0_1_9")


def test_trips_leave_from_the_tours_ends_and_after_the_stops_before_them():
    trips = pl.DataFrame(
        {
            "trip_id": [1, 2, 3, 4, 5],
            "tour": [7] * 5,
            "outbound": [True, True, True, False, False],
            "trip_num": [1, 2, 3, 1, 2],
            "trip_count": [3, 3, 3, 2, 2],
            "leg_duration": [4, 4, 4, 2, 2],
            "start": [8] * 5,
            "end": [18] * 5,
        }
    )
    # trip 2 leaves after 3 hours at the first stop; the last trip out when the 4 are spent
    assert _departs(trips, np.array([0, 3, 0, 0, 0])).tolist() == [8, 11, 12, 16, 18]


def test_both_stages_give_every_trip_an_hour_in_its_tours_legs(tmp_path):
    for seed in range(4):
        cg = choicegraph.open(make(tmp_path / str(seed), seed=seed))
        cg.simulate()
        tours = {r["tour_id"]: r for r in cg.view("tours").iter_rows(named=True)}
        d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
        ob, ib = tours[1]["outbound_duration"], tours[1]["inbound_duration"]
        assert ob + ib <= 8 and tours[2]["leg_schedule"] is None
        assert d[11] == 8 and d[12] <= d[13] == 8 + ob  # out: the tour's start, then the stops
        assert d[14] == 16 - ib and d[15] == 16  # back: the hours back end at the tour's end
        assert d[21] == 9 and d[22] == 12  # no stops: the tour's start and end


def test_a_trip_whose_leg_has_no_hours_stops_the_run(tmp_path):
    entities = make(tmp_path) / "packages" / "travel" / "entities.yaml"
    filled = "where(isnull(leg_schedule.inbound_duration), 0, leg_schedule.inbound_duration)"
    entities.write_text(ENTITIES.replace(filled, "leg_schedule.inbound_duration"))
    with pytest.raises(DataError, match=r"1 trips have no leg_duration, so they get no hour, e.g. trip_id \[22\]"):
        choicegraph.open(tmp_path).simulate()


def test_the_filter_must_pick_the_trips_in_between(tmp_path):
    proj = make(tmp_path, tdc=TDC.replace("chooser.trip_num > 1", "chooser.trip_num > 0"))
    with pytest.raises(SpecError, match="filter: must pick the trips in between"):
        choicegraph.open(proj).simulate()


def test_the_trips_need_their_legs_hours(tmp_path):
    proj = make(tmp_path, tdc=TDC.replace("    leg_duration:", "    leg_hours:"))
    with pytest.raises(SpecError, match="leg_duration"):
        choicegraph.open(proj).simulate()


def test_each_leg_splits_its_hours_as_the_spec_computes_them(tmp_path):
    # the hours before trip 2 count for (or against) it: it leaves as late (or early) as it can
    for sign, late in (("10", True), ("-10", False)):
        cg = choicegraph.open(make(tmp_path / sign, tdc=TDC.replace("0 * alt", f"{sign} * alt")))
        cg.simulate()
        ob = cg.view("tours").filter(pl.col("tour_id") == 1)["outbound_duration"][0]
        d = dict(cg.view("trips").select("trip_id", "depart").iter_rows())
        assert d[12] == (8 + ob if late else 8)
