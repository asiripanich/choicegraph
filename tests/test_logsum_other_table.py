"""A model's logsum used by a destination model whose choosers are another table
(tour mode, a tours model, as the logsum of a persons location model)."""
import numpy as np

import choicegraph

ENTITIES = """
entities:
  zones:   {key: zone_id, attrs: [jobs, fare]}
  persons: {key: person_id, attrs: [age]}
  tours:   {key: tour_id, attrs: []}
links:
  work_zone: {from: persons, to: zones}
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
  zone: log(dest.jobs) + p.theta * logsum.mode
coefficients: coef.csv
"""

MODE = """
model: mode
unit: tours
od: {dest: chooser.destination}
alternatives: [walk, bus]
utilities:
  walk: 0
  bus: p.b_fare * dest.fare
coefficients: mode.csv
"""

DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2], "jobs": [10.0, 10.0], "fare": [0.0, 3.0]}), year)
    world.add("persons", pl.DataFrame({"person_id": list(range(1, 2001)), "age": [30] * 2000}), year)
'''


def test_tours_logsum_inside_a_persons_location_model(tmp_path):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\ndata: data.py:build\n"
                                           "run: {base: [travel]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "work_place.yaml").write_text(PLACE)
    (pkg / "models" / "mode.yaml").write_text(MODE)
    (pkg / "models" / "coef.csv").write_text("name,value\ntheta,1.0\n")
    (pkg / "models" / "mode.csv").write_text("name,value\nb_fare,-1.0\n")
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n  - model: models/work_place.yaml\n"
                                      "    link: work_zone\n")
    cg = choicegraph.open(tmp_path)
    cg.run("travel", 2025)
    frame = cg.log.frame.filter(cg.log.frame["model"] == "work_place")
    # zone 1's mode logsum is log(1 + 1) = 0.69, zone 2's log(1 + e^-3) = 0.05
    share = float((frame["option"].to_numpy() == 1).mean())
    expected = 2 / (2 + (1 + np.exp(-3)))
    assert abs(share - expected) < 0.04
    assert np.allclose(frame["logsum"].to_numpy(), np.log(10 * 2 + 10 * (1 + np.exp(-3))))
