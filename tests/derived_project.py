"""A tiny project of four persons with derived columns, and steps that read them."""

import choicegraph
from projects import write_project

ENTITIES = """
entities:
  persons:
    key: person_id
    attrs: [age]
    derived: {adult: "age >= 18", senior: "age >= 65", young: "age < 30", elder: "senior and adult"}
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [10, 25, 40, 70]}))
"""

STEPS = """
GOT = {}


def everyone(step):
    step.table("persons")  # the whole table: no column of it is named


def some(step):
    GOT["columns"] = step.table("persons").columns
    GOT["senior"] = step.table("persons")["senior"].to_list()


def too_much(step):
    step.table("persons").select("young")  # not under reads:


def by_table(persons):
    GOT["table_step"] = persons.columns
    return {}
"""

MODEL = """
model: {name}
unit: persons
filter: chooser.{column}
alternatives: [go, stay]
utilities: [p.asc]
coefficients: coef.csv
"""


def project(tmp_path, steps: list[str]):
    """The project opened, with one step per name: a model whose filter reads that derived column of persons,
    or `*`, a python step that takes the whole table (`python:STEP:READS`: the step and what it says it reads)."""
    again = [f"\n\ndef everyone_{k}(step):\n    everyone(step)\n" for k in range(len(steps))]  # a label is one step's
    models = {"coef.csv": "name,value\nasc,0\n"}
    body = ""
    for k, column in enumerate(steps):
        if column == "*":
            name = "everyone" if "everyone" not in body else f"everyone_{k}"
            body += f"  - python: steps.{name}\n    reads: [persons]\n    writes: []\n"
        elif column.startswith("python:"):
            _, target, reads = column.split(":")
            body += f"  - python: steps.{target}\n    reads: [{reads}]\n    writes: []\n"
        else:
            models[f"m{k}.yaml"] = MODEL.format(name=f"m{k}", column=column)
            body += f"  - model: models/m{k}.yaml\n"
    return choicegraph.open(
        write_project(tmp_path, DATA, ENTITIES, body, models, code=STEPS + "".join(again), package="p")
    )
