"""A model step is given the derived columns its spec reads, and no others; describe lists them."""

from dataclasses import replace

import choicegraph
from choicegraph.core.project import StepContext
from choicegraph.core.graph import describe
from choicegraph.data import DataError

ENTITIES = """
entities:
  persons:
    key: person_id
    attrs: [age]
    derived: {adult: "age >= 18", senior: "age >= 65", young: "age < 30", elder: "senior and adult"}
"""

DATA = """
import polars as pl

def build(world, year, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [10, 25, 40, 70]}), year)
"""

STEPS = """
def everyone(step):
    step.table("persons")  # the whole table: no column of it is named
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
    """A project with one step per name: a model whose filter reads that derived column of persons,
    or `everyone`, a python step that takes the whole table."""
    pkg = tmp_path / "packages" / "p"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [p]\nbase_year: 2025\ndata: data.py:build\nrun: {base: [p]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "steps.py").write_text(STEPS)
    (pkg / "models" / "coef.csv").write_text("name,value\nasc,0\n")
    body = ""
    for k, column in enumerate(steps):
        if column == "*":
            body += "  - python: steps.everyone\n    reads: [persons]\n    writes: []\n"
            continue
        (pkg / "models" / f"m{k}.yaml").write_text(MODEL.format(name=f"m{k}", column=column))
        body += f"  - model: models/m{k}.yaml\n"
    (pkg / "package.yaml").write_text("package: p\nsteps:\n" + body)
    return choicegraph.open(tmp_path)


def test_a_model_step_is_given_only_the_derived_columns_it_reads(tmp_path):
    cg = project(tmp_path, ["senior"])
    ctx = StepContext(cg, cg.declarations.packages["p"], cg.declarations.packages["p"].steps[0], 2025, "micro")
    assert {"senior", "adult"}.isdisjoint(set(ctx.table("persons").columns) - {"senior"})
    assert "senior" in ctx.table("persons").columns
    assert "young" not in ctx.table("persons").columns
    assert "young" in replace(ctx, whole=True).table("persons").columns


def test_a_derived_column_the_step_was_not_given_is_named_with_its_step_and_table(tmp_path):
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    left = cg._left_out(pkg, pkg.steps[0], DataError("chooser.young: no column 'young' on the chooser table"))
    assert isinstance(left, DataError)
    assert "p.m0: persons.young" in str(left) and "declare the read" in str(left)
    other = DataError("no column 'nobody' on persons")  # not a derived column: left as it was
    assert cg._left_out(pkg, pkg.steps[0], other) is other


def test_a_spec_reads_a_derived_column_of_a_linked_table_by_the_links_name(tmp_path):
    """household.big, from a person, goes by the link persons.household: describe lists the read."""
    pkg = tmp_path / "packages" / "p"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [p]\nbase_year: 2025\ndata: data.py:build\nrun: {base: [p]}\n")
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\ndef build(world, year, **_):\n"
        '    world.add("households", pl.DataFrame({"hh_id": [1, 2], "size": [1, 4]}), year)\n'
        '    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3]}), year)\n'
        '    world.link("persons.household", [1, 2, 3], [1, 2, 2], year)\n'
    )
    (pkg / "entities.yaml").write_text(
        "entities:\n"
        "  households: {key: hh_id, attrs: [size], derived: {big: 'size > 2'}}\n"
        "  persons: {key: person_id, links: {household: {to: households}}}\n"
    )
    (pkg / "models" / "m.yaml").write_text(
        "model: m\nunit: persons\nalternatives: [go, stay]\nutilities: [p.asc * household.big]\ncoefficients: coef.csv\n"
    )
    (pkg / "models" / "coef.csv").write_text("name,value\nasc,1\n")
    (pkg / "package.yaml").write_text("package: p\nsteps:\n  - model: models/m.yaml\n")
    g = describe(tmp_path)
    assert g.problems == []
    assert ("households", "big") in g.touched[0].reads
    cg = choicegraph.open(tmp_path)
    cg.simulate()  # the step was given households.big, so it ran
    assert cg.log.frame.height == 3
