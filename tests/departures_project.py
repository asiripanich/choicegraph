"""A tiny project of the kind activitysim.departures: when each trip of a tour leaves."""

from projects import write_project

ENTITIES = """
entities:
  tours:
    key: tour_id
    attrs: [tour_category, tour_num, tour_count, start, end]
    links: {parent_tour: {to: tours, missing: ok}}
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
    steps = f"  - model: models/ts.yaml\n    kind: activitysim.departures\n    as: depart\n    with: {with_}\n"
    models = {"ts.yaml": SPEC, "probs.csv": PROBS}
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project=f"seed: {seed}\n")


# relative mode: an offset from the trip before; the row depends on the half hours left
RELATIVE = SPEC.replace("    kind: \"'any'\"", "    left: min(latest - earliest, 2)").replace(
    "probabilities:\n  table: probs.csv\n  match: [kind]",
    'alternatives: ["0", "1", "2"]\nprobabilities:\n  table: rel.csv\n  match: [outbound, left]',
)

REL = "outbound,left,0,1,2\nTrue,0,1,0,0\nTrue,1,0,1,0\nTrue,2,0,1,0\nFalse,0,1,0,0\nFalse,1,0,1,0\nFalse,2,0,0,1\n"
