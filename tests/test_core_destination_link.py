"""A destination model (alternatives_from: zones) logs the chosen zone's key, so link: can move the chooser."""
import polars as pl

import choicegraph

ENTITIES = """
entities:
  zones:   {key: zone_id, attrs: [jobs]}
  persons: {key: person_id, attrs: [age]}
links:
  work_zone: {from: persons, to: zones}
"""

MODEL = """
model: work_place
unit: persons
alternatives_from: zones
alternatives: [zone]
utilities:
  zone: p.b_jobs * dest.jobs
coefficients: coef.csv
"""

DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("zones", pl.DataFrame({"zone_id": [11, 12, 13], "jobs": [0.0, 1.0, 50.0]}), year)
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [40, 41, 9, 30]}), year)
'''


def make(tmp_path, step):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\ndata: data.py:build\n"
                                           "run: {base: [travel]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "work_place.yaml").write_text(MODEL)
    (pkg / "models" / "coef.csv").write_text("name,value\nb_jobs,1.0\n")
    (pkg / "package.yaml").write_text(f"package: travel\nsteps:\n  - model: models/work_place.yaml\n{step}")
    return tmp_path


def test_link_moves_each_chooser_to_the_chosen_zone(tmp_path):
    cg = choicegraph.open(make(tmp_path, "    link: work_zone\n"))
    cg.run("travel", 2025)
    zones = cg.world.snapshot(2025).table("persons").sort("person_id")["work_zone"].to_list()
    assert zones == [13, 13, 13, 13]                 # 50 jobs outweigh 1: every draw lands in zone 13
    frame = cg.log.frame.filter(pl.col("model") == "work_place")
    assert frame["option"].to_list() == [13, 13, 13, 13]


def test_as_names_a_column_of_zone_keys(tmp_path):
    cg = choicegraph.open(make(tmp_path, "    as: work_zone_id\n"))
    cg.run("travel", 2025)
    assert cg.view("persons", 2025)["work_zone_id"].to_list() == [13, 13, 13, 13]
