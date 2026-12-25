"""A model's logsum used by a destination model whose choosers are another table
(tour mode, a tours model, as the logsum of a persons location model)."""

import numpy as np

import choicegraph
from projects import write_project

ENTITIES = """
entities:
  zones:   {key: zone_id, attrs: [jobs, fare]}
  persons: {key: person_id, attrs: [age], links: {work_zone: {to: zones}}}
  tours:   {key: tour_id, attrs: []}
"""

PLACE = """
model: work_place
unit: persons
alternatives_from: zones
logsums: {mode: mode.yaml}
prepare:
  derived:
    destination: 0            # each zone in turn, for the mode logsum
alternatives: [zone]
utilities:
  - log(dest.jobs)
  - p.theta * logsum.mode
coefficients: coef.csv
"""

MODE = """
model: mode
unit: tours
od: {dest: chooser.destination}
alternatives: [walk, bus]
attributes:
  bus: {is_bus: 1}
utilities:
  - is_bus * p.b_fare * dest.fare
coefficients: mode.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2], "jobs": [10.0, 10.0], "fare": [0.0, 3.0]}))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, 2001)), "age": [30] * 2000}))
"""


def test_tours_logsum_inside_a_persons_location_model(tmp_path):
    models = {
        "work_place.yaml": PLACE,
        "mode.yaml": MODE,
        "coef.csv": "name,value\ntheta,1.0\n",
        "mode.csv": "name,value\nb_fare,-1.0\n",
    }
    write_project(tmp_path, DATA, ENTITIES, "  - model: models/work_place.yaml\n    link: work_zone\n", models)
    cg = choicegraph.open(tmp_path)
    cg.run_package("travel")
    frame = cg.log.frame.filter(cg.log.frame["model"] == "work_place")
    # zone 1's mode logsum is log(1 + 1) = 0.69, zone 2's log(1 + e^-3) = 0.05
    share = float((frame["option"].to_numpy() == 1).mean())
    expected = 2 / (2 + (1 + np.exp(-3)))
    assert abs(share - expected) < 0.04
    assert np.allclose(frame["logsum"].to_numpy(), np.log(10 * 2 + 10 * (1 + np.exp(-3))))
