"""A tiny project of the kind activitysim.stops: where each stop of a tour is."""

from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [open]}
  trips:
    key: trip_id
    attrs: [tour, outbound, trip_num, trip_count, failed]
    links: {origin: {to: zones}, destination: {to: zones}}
"""

# every stop goes to the zone after the one it starts from, when that zone is open
SPEC = """
model: trip_destination
unit: trips
alternatives_from: zones
filter: chooser.trip_num < chooser.trip_count
alternatives: [zone]
utilities:
  - p.b * (alt.zone_id == chooser.origin + 1)
availability:
  zone: alt.zone_id == chooser.origin + 1 and dest.open
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5, 6],
                                     "open": [True, True, OPEN3, True, True, True]}))
    # tour 1 leaves zone 1 for zone 6 with two stops; tour 2 leaves zone 4 for zone 6 with one
    ids = [11, 12, 13, 21, 22]
    world.add("trips", pl.DataFrame({"trip_id": ids, "tour": [1, 1, 1, 2, 2], "outbound": [True] * 5,
                                     "trip_num": [1, 2, 3, 1, 2], "trip_count": [3, 3, 3, 2, 2]FAILED}))
    world.link("trips.origin", ids, [1, 6, 6, 4, 6])
    world.link("trips.destination", ids, [6, 6, 6, 6, 6])
"""

STEP = "{round: trip_num, leg: [tour, outbound], next: origin}"


def make(tmp_path, open3=True, with_=STEP, attrs="[tour, outbound, trip_num, trip_count, failed]"):
    failed = ', "failed": [False] * 5' if "failed" in attrs else ""
    data = DATA.replace("OPEN3", str(open3)).replace("FAILED", failed)
    entities = ENTITIES.replace("[tour, outbound, trip_num, trip_count, failed]", attrs)
    steps = f"  - model: models/td.yaml\n    kind: activitysim.stops\n    link: destination\n    with: {with_}\n"
    models = {"td.yaml": SPEC, "coef.csv": "name,index,value,note\nb,*,1.0,\n"}
    return write_project(tmp_path, data, entities, steps, models, project="seed: 3\n")
