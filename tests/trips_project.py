"""A tiny project of the kind activitysim.trip_purpose_and_destination: legs whose stops found no zone try again."""

from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [open]}
  trips:
    key: trip_id
    attrs: [tour, outbound, trip_num, trip_count, purpose, failed]
    links: {origin: {to: zones}, destination: {to: zones}}
"""

# half the stops are for work, half for shopping
PURPOSE = """
model: trip_purpose
type: mnl
unit: trips
filter: chooser.trip_num < chooser.trip_count
alternatives: [work, shopping]
utilities:
  - 0 * chooser.trip_num
"""

# a work stop goes to any open zone but the one it starts from; a shopping stop finds none
DEST = """
model: trip_destination
type: mnl
unit: trips
alternatives_from: zones
filter: chooser.trip_num < chooser.trip_count
alternatives: [zone]
utilities:
  - 0 * alt.zone_id
availability:
  zone: chooser.purpose == 'work' and alt.zone_id != chooser.origin and dest.open
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4], "open": [True, True, True, True]}))
    # 40 tours from zone 1 to zone 4 and back, with two stops out and one back
    ids, tour, outbound, num, count = [], [], [], [], []
    for t in range(1, 41):
        for d, n, c in ((True, 1, 3), (True, 2, 3), (True, 3, 3), (False, 1, 2), (False, 2, 2)):
            ids.append(t * 10 + len([i for i in ids if i // 10 == t]))
            tour.append(t); outbound.append(d); num.append(n); count.append(c)
    world.add("trips", pl.DataFrame({"trip_id": ids, "tour": tour, "outbound": outbound, "trip_num": num,
        "trip_count": count, "purpose": [None] * len(ids), "failed": [False] * len(ids)}))
    origin = [1 if (d and n == 1) else 4 if (not d and n == 1) else 1 for d, n in zip(outbound, num)]
    dest = [4 if (d and n == c) else 1 for d, n, c in zip(outbound, num, count)]
    world.link("trips.origin", ids, origin)
    world.link("trips.destination", ids, dest)
"""

STEPS = """\
  - model: models/purpose.yaml
    as: purpose
  - model: models/dest.yaml
    kind: activitysim.stops
    link: destination
    with: {{round: trip_num, leg: [tour, outbound], next: origin}}
  - use: activitysim.trip_purpose_and_destination
    with: {{purpose: purpose, destination: dest, max_iterations: {tries}}}
"""


def make(tmp_path, tries=8, steps=STEPS, seed=1):
    models = {"purpose.yaml": PURPOSE, "dest.yaml": DEST}
    return write_project(tmp_path, DATA, ENTITIES, steps.format(tries=tries), models, project=f"seed: {seed}\n")
