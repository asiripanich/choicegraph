"""A tiny project of the kind activitysim.leg_departures: how the hours of a tour's leg are split between its trips."""

from projects import write_project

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
    steps = (
        "  - model: models/tsc.yaml\n    link: leg_schedule\n"
        "  - model: models/tdc.yaml\n    kind: activitysim.leg_departures\n    as: depart\n"
    )
    models = {"tsc.yaml": TSC, "tdc.yaml": tdc}
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project=f"seed: {seed}\n")
