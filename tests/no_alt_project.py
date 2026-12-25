"""A small project whose tours with bad=1 have no available alternative (with blank=True: blank
utilities, a term reads x, which is null for them): ten households of one
person and one tour each, tours 3 and 7 are the bad ones. The model step is `choose`, then a
second step `after` reads tours (a choice among the same two alternatives, for every tour)."""

from pathlib import Path

from projects import write_project

DATA = """
import polars as pl

def build(world, **_):
    n = 10
    ids = list(range(1, n + 1))
    world.add("households", pl.DataFrame({"hh_id": ids, "size": [1] * n}))
    world.add("persons", pl.DataFrame({"person_id": ids}))
    # x is blank (null) where bad: a model that reads it has blank utilities there
    world.add(
        "tours",
        pl.DataFrame({"tour_id": ids, "bad": [1 if i in BAD else 0 for i in ids], "x": [None if i in BAD else 1.0 for i in ids]}),
    )
    world.link("persons.household", ids, ids)
    world.link("tours.person", ids, ids)

BAD = {3, 7}
"""

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [size]}
  persons:
    key: person_id
    attrs: []
    links: {household: {to: households, back: members}}
  tours:
    key: tour_id
    attrs: [bad, x]
    links: {person: {to: persons, back: tours}}
"""

SPEC = """
model: {name}
unit: tours
alternatives: [a, b]
coefficients: {name}.csv
utilities:
  - p.k * 1
availability:
  a: chooser.bad == 0 and chooser.bad < 5
  b: chooser.bad == 0
"""

# the same two alternatives, all available, with a term that reads x: blank for the bad tours
BLANK_SPEC = """
model: {name}
unit: tours
alternatives: [a, b]
coefficients: {name}.csv
utilities:
  - p.k * chooser.x
"""


def make(tmp_path: Path, extra_project: str = "", loop: bool = False, blank: bool = False) -> Path:
    models, steps = {}, ""
    for name in ("choose", "after"):
        models[f"{name}.yaml"] = (BLANK_SPEC if blank else SPEC).format(name=name)
        models[f"{name}.csv"] = "name,index,value\nk,,1.0\n"
        steps += f"  - model: models/{name}.yaml\n"
    write_project(tmp_path, DATA, ENTITIES, steps, models, project=f"seed: 1\n{extra_project}", package="t")
    if loop:  # both steps in a loop of two iterations: each one starts from the tables as they were before it
        text = (tmp_path / "project.yaml").read_text()
        run = "run:\n  - loop: {name: l, max_iterations: 2, steps: [t]}\n"
        (tmp_path / "project.yaml").write_text(text.replace("run: [t]\n", run))
    return tmp_path
