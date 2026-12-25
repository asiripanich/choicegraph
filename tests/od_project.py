"""A tiny project of the kinds activitysim.start_end and activitysim.od: each tour's hours, then its origin and destination
chosen together."""

import numpy as np
import polars as pl

import choicegraph
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [poe, bonus, x, size]}
  households:
    key: household_id
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    links: {household: {to: households}}
  tours:
    key: tour_id
    attrs: [tour_type, purpose_id, start, end, duration]
    links: {person: {to: persons}, origin: {to: zones}, destination: {to: zones}}
"""

ZONES = {
    "zone_id": [1, 2, 3, 4, 5, 6],
    "poe": [1, 1, 0, 0, 0, 0],
    "bonus": [0.0, 0.7, 0, 0, 0, 0],
    "x": [0.0, 4.0, 1.0, 2.0, 3.0, 5.0],
    "size": [0.0, 2.0, 5.0, 1.0, 3.0, 0.0],
}

# the origin's own pull, distance and the destination's size; a zone with no size is closed
OD = """
model: tour_od_choice
type: mnl
unit: tours
alternatives_from: zones
od: {orig: chooser.origin}
alternatives: [zone]
utilities:
  - orig.bonus
  - -0.6 * abs(orig.x - dest.x)
  - log(1 + dest.size)
availability:
  zone: dest.size > 0
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame(ZONES))
    n = 3000
    world.add("households", pl.DataFrame({"household_id": list(range(1, n + 1))}))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1))}))
    world.link("persons.household", list(range(1, n + 1)), list(range(1, n + 1)))
    # one tour per household, and household 1 has a second
    tours = list(range(1, n + 2))
    world.add("tours", pl.DataFrame({"tour_id": tours, "tour_type": ["work"] * (n + 1),
        "purpose_id": [t % 2 for t in tours], "start": [0] * (n + 1), "end": [0] * (n + 1),
        "duration": [0] * (n + 1)}))
    world.link("tours.person", tours, list(range(1, n + 1)) + [1])
"""

PROBS = "purpose_id,1_1,1_3,2_5,4_4\n0,0.5,0.5,0,0\n1,0.1,0,0.6,0.3\n"

SCHEDULE = """
model: tour_scheduling_probabilistic
unit: tours
probabilities: {table: probs.csv, match: [purpose_id]}
"""

STEPS = """\
  - model: models/schedule.yaml
    kind: activitysim.start_end
  - model: models/od.yaml
    kind: activitysim.od
    with: {with_}
"""


def make(
    tmp_path, od=OD, with_="{origins: poe, home: home_zone}", probs=PROBS, seed=1, sample=None, sampler=OD, extra=""
):
    models = {"probs.csv": probs, "schedule.yaml": SCHEDULE}
    if sample:
        od += f"sample: {{size: {sample}, spec: od_sample.yaml}}\n"
        models["od_sample.yaml"] = sampler.replace("tour_od_choice", "tour_od_choice_sample")
    models["od.yaml"] = od
    data = f"ZONES = {ZONES!r}\n" + DATA
    return write_project(tmp_path, data, ENTITIES, STEPS.format(with_=with_), models, project=f"seed: {seed}\n{extra}")


def run(proj):
    cg = choicegraph.open(proj)
    cg.simulate()
    return cg, cg.view("tours").sort("tour_id")


def expected() -> dict[tuple[int, int], float]:
    z = ZONES
    U = {}
    for i, o in enumerate(z["zone_id"]):
        if not z["poe"][i]:
            continue
        for j, d in enumerate(z["zone_id"]):
            if z["size"][j] > 0:
                U[(o, d)] = z["bonus"][i] - 0.6 * abs(z["x"][i] - z["x"][j]) + np.log1p(z["size"][j])
    total = sum(np.exp(u) for u in U.values())
    return {k: float(np.exp(u) / total) for k, u in U.items()}


def shares(tours: pl.DataFrame) -> dict[tuple[int, int], float]:
    n = tours.height
    counts = tours.group_by("origin", "destination").len()
    return {(o, d): c / n for o, d, c in counts.iter_rows()}
