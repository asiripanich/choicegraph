"""A tiny project of a workplace choice with shadow prices: 1000 workers in two segments, five zones, and a pull toward
zone 5 that the jobs do not share."""

import numpy as np

import choicegraph
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  persons:
    key: person_id
    attrs: [seg]
    links:
      workplace_zone_id: {to: zones}
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}))
    n = 1000
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)),
        "seg": [1] * 600 + [2] * 400}))
"""

TARGET = "where(chooser.seg == 1, dest.jobs1, dest.jobs2)"

SPEC = f"""
model: workplace_location
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
sample: {{size: 4, spec: workplace_location_sample.yaml}}
shadow_pricing:
  segment: chooser.seg
  supply: {TARGET}
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""

SAMPLE = f"""
model: workplace_location_sample
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""


# a model whose logsum differs by zone and by person, for a spec that reads logsum.mode
MODE = """
model: mode
unit: persons
od: {orig: chooser.home, dest: chooser.destination}
coefficients: workplace_location.csv
alternatives: [bus, car]
utilities:
  - is_car * p.pull * dest.pull * chooser.seg
attributes:
  car: {is_car: 1}
"""


def solved(spec, solve):
    """The spec with how its shadow prices are found: "method: ctramp, max_iterations: 15" in its shadow_pricing: block."""
    lines = "".join(f"  {line}\n" for line in solve.split(", ")) if solve else ""
    return spec.replace("shadow_pricing:\n", "shadow_pricing:\n" + lines)


def make(tmp_path, solve="", with_=None):
    """The choice as a step of the activitysim extension, its prices found the way `solve` says."""
    steps = "  - use: activitysim.workplace_location\n    spec: models/workplace_location.yaml\n"
    if with_ is not None:
        steps += f"    with: {with_}\n"
    models = {
        "workplace_location.yaml": solved(SPEC, solve),
        "workplace_location_sample.yaml": SAMPLE,
        "workplace_location.csv": "name,index,value\npull,,1.5\n",
    }
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project="seed: 3\n", package="work")


def counts(proj):
    """The workers of each segment (rows) in each zone after a run, and the run."""
    cg = choicegraph.open(proj)
    cg.simulate()
    p = cg.view("persons")
    got = p.group_by("seg", "workplace_zone_id").len().sort("seg", "workplace_zone_id")
    out = np.zeros((2, 5))
    for seg, z, n in got.iter_rows():
        out[seg - 1, z - 1] = n
    return out, cg


TARGETS = np.array([[100, 150, 200, 50, 100], [40, 60, 100, 150, 50]], float)


def core(tmp_path, solve="method: expected", sample=True):
    """The project with a core step (no kind) that links each worker to the zone chosen."""
    proj = make(tmp_path, solve)
    pkg = proj / "packages" / "work"
    step = "  - model: models/workplace_location.yaml\n    link: workplace_zone_id\n"
    (pkg / "package.yaml").write_text(f"package: work\nsteps:\n{step}")
    if not sample:
        spec = pkg / "models" / "workplace_location.yaml"
        spec.write_text("\n".join(l for l in spec.read_text().splitlines() if not l.startswith("sample:")) + "\n")
    return proj
