"""A tiny project of a model with a prepare: block: which of four persons go."""

from projects import write_project

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [cars]}
  persons:    {key: person_id, attrs: [age], links: {household: {to: households}}}
"""

MODEL = """
model: go
unit: persons
alternatives: [stay, go]
prepare:
  derived:
    lucky_adult: lucky * adult        # reads python's adds:
    adult: age >= 18
    hh_cars: household.cars
  python: steps.luck
  adds: [lucky]
attributes:
  go: {is_go: 1}
utilities:
  - is_go * p.big * (chooser.lucky_adult + chooser.hh_cars - 1.5)
coefficients: coef.csv
"""

STEPS = '''
import polars as pl

def luck(step, persons):
    """Odd person ids are lucky."""
    return persons.select("person_id", lucky=(pl.col("person_id") % 2).cast(pl.Int64))
'''

DATA = """
import polars as pl

def build(world, **_):
    world.add("households", pl.DataFrame({"hh_id": [1, 2], "cars": [1, 0]}))
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [40, 41, 9, 30]}))
    world.link("persons.household", [1, 2, 3, 4], [1, 1, 1, 2])
"""


def make(tmp_path, model=MODEL, steps=STEPS):
    models = {"go.yaml": model, "coef.csv": "name,index,value,note\nbig,*,50,\n"}
    return write_project(tmp_path, DATA, ENTITIES, "  - model: models/go.yaml\n    as: going\n", models, code=steps)
