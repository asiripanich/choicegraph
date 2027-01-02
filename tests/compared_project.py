"""A project of two models, and the output folder that ActivitySim would have made of it.

`make` writes the project, `write_run` the run: its tables after each step, with the choices that the numbers of
ActivitySim's own code give (`uniforms`). `drawn` and `save` make other runs.
"""

import numpy as np
import polars as pl

from choicegraph.extensions.activitysim.compare.activitysim_draws import uniforms
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: [size]
    links: {home_zone_id: {to: zones}}
    derived: {urban: home_zone_id.area < 3}
  persons:
    key: person_id
    attrs: [age]
    links: {household: {to: households}, workplace_zone_id: {to: zones}}
    derived: {works_in_town: workplace_zone_id.area < 3}
"""
STEPS = """
  - {model: models/auto_ownership.yaml, as: cars}
  - {model: models/free_parking.yaml, as: {pass: free}}
"""
CARS = """
model: auto_ownership
unit: households
alternatives: [0, 1, 2]
utilities:
  - p.b_size[alt] * chooser.size
  - p.b_urban[alt] * chooser.urban
coefficients: coef.csv
"""
PARKING = """
model: free_parking
unit: persons
alternatives: [free, pay]
utilities:
  - p.b_free[alt]
  - p.b_town[alt] * chooser.works_in_town
coefficients: coef.csv
"""
COEFFICIENTS = """name,0,1,2,free,pay
b_size,0,0.3,0.5,,
b_urban,0,-0.4,-0.9,,
b_free,,,,0.2,0
b_town,,,,-1.0,0
"""
N = 120  # households, each of two persons


DATA = f"""
import polars as pl

def build(world, **_):
    zones = [11, 12, 13, 14]
    world.add("zones", pl.DataFrame({{"zone_id": zones, "area": [1, 2, 3, 4]}}))
    ids = list(range(1, {N} + 1))
    world.add("households", pl.DataFrame({{"household_id": ids, "size": [i % 4 + 1 for i in ids]}}))
    world.link("households.home_zone_id", ids, [zones[i % 4] for i in ids])
    people = list(range(1, 2 * {N} + 1))
    world.add("persons", pl.DataFrame({{"person_id": people, "age": [20 + i % 50 for i in people]}}))
    world.link("persons.household", people, [(i + 1) // 2 for i in people])
    world.link("persons.workplace_zone_id", people, [zones[i % 3] for i in people])
"""


def make(folder, coefficients=COEFFICIENTS):
    models = {"auto_ownership.yaml": CARS, "free_parking.yaml": PARKING, "coef.csv": coefficients}
    return write_project(folder, DATA, ENTITIES, STEPS, models, project="seed: 1\n")


CHOOSERS = {"auto_ownership_simulate": N, "free_parking": 2 * N}


def write_run(folder, log=None, steps=None, choosers=CHOOSERS):
    """The run ActivitySim would have made of the project: its zones counted from 0, a file per table and step. steps:
    its last steps, in place of those of the same names. log, choosers: as `save` takes them."""
    ids = np.arange(1, N + 1)
    urban = ids % 4 < 2
    size = ids % 4 + 1
    U = np.stack([0 * size, 0.3 * size - 0.4 * urban, 0.5 * size - 0.9 * urban], axis=1)
    cars = drawn(U, uniforms(0, "households", "auto_ownership_simulate", ids, 1)[:, 0])
    people = np.arange(1, 2 * N + 1)
    town = people % 3 < 2
    V = np.stack([0.2 - 1.0 * town, 0 * town], axis=1)
    free = drawn(V, uniforms(0, "persons", "free_parking", people, 1)[:, 0]) == 0
    land = pl.DataFrame({"zone_id": range(4), "_original_zone_id": [11, 12, 13, 14], "area": [1, 2, 3, 4]})
    households = pl.DataFrame({"household_id": ids, "size": size, "home_zone_id": ids % 4, "urban": urban})
    persons = {"person_id": people, "age": 20 + people % 50, "household_id": (people + 1) // 2}
    persons = pl.DataFrame({**persons, "workplace_zone_id": people % 3, "works_in_town": town})
    made = {
        "initialize_landuse": {"land_use": land},
        "initialize_households": {"households": households, "persons": persons},
        "auto_ownership_simulate": {"households": households.with_columns(cars=cars)},
        "free_parking": {"persons": persons.with_columns(pl.Series("pass", free))},
    }
    steps = steps or {}
    return save(folder, {**{k: v for k, v in made.items() if k not in steps}, **steps}, log, choosers)


def drawn(U, u):
    P = np.exp(U) / np.exp(U).sum(axis=1, keepdims=True)
    return (P.cumsum(axis=1) < u[:, None]).sum(axis=1)


def save(folder, made: dict[str, dict[str, pl.DataFrame]], log: str | None = None, choosers=None):
    """The output folder of a run with these tables after each step. log: its log, in place of one that names the steps
    and, of those in `choosers`, how many chose."""
    held: dict[str, str] = {}
    checkpoints = []
    for step, tables in made.items():
        for name, df in tables.items():
            (folder / "pipeline.parquetpipeline" / name).mkdir(parents=True, exist_ok=True)
            df.write_parquet(folder / "pipeline.parquetpipeline" / name / f"{step}.parquet")
            held[name] = step
        checkpoints.append({"checkpoint_name": step, "timestamp": "", **held})
    names = {t for row in checkpoints for t in row}
    rows = [{**dict.fromkeys(sorted(names), ""), **row} for row in checkpoints]
    pl.DataFrame(rows).write_parquet(folder / "pipeline.parquetpipeline" / "checkpoints.parquet")
    if log is None:
        choosers = choosers or {}
        lines = ["SETTING multiprocess: False", "SETTING use_explicit_error_terms: False"]
        for step in made:
            lines.append(f"#run_model running step {step}")
            lines += [f"Running {step} with {choosers[step]} choosers"] if step in choosers else []
        log = "\n".join(lines)
    (folder / "activitysim.log").write_text(log, encoding="utf-8")
    return folder
