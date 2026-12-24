"""A model step is given the derived columns its spec reads, and no others; describe lists them."""

from dataclasses import replace

import sys

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.packages.contract import Contract
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.lint.graph import describe
from choicegraph.errors import DataError, SpecError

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
    """A project with one step per name: a model whose filter reads that derived column of persons,
    or `everyone`, a python step that takes the whole table."""
    pkg = tmp_path / "packages" / "p"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [p]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    again = [f"\n\ndef everyone_{k}(step):\n    everyone(step)\n" for k in range(len(steps))]  # a label is one step's
    (pkg / "steps.py").write_text(STEPS + "".join(again))
    (pkg / "models" / "coef.csv").write_text("name,value\nasc,0\n")
    body = ""
    for k, column in enumerate(steps):
        if column == "*":
            name = "everyone" if "everyone" not in body else f"everyone_{k}"
            body += f"  - python: steps.{name}\n    reads: [persons]\n    writes: []\n"
            continue
        if column.startswith("python:"):  # python:STEP:READS
            _, target, reads = column.split(":")
            body += f"  - python: steps.{target}\n    reads: [{reads}]\n    writes: []\n"
            continue
        (pkg / "models" / f"m{k}.yaml").write_text(MODEL.format(name=f"m{k}", column=column))
        body += f"  - model: models/m{k}.yaml\n"
    (pkg / "package.yaml").write_text("package: p\nsteps:\n" + body)
    return choicegraph.open(tmp_path)


def test_a_model_step_is_given_only_the_derived_columns_it_reads(tmp_path):
    cg = project(tmp_path, ["senior"])
    ctx = StepContext(cg, cg.declarations.packages["p"], cg.declarations.packages["p"].steps[0], "micro")
    assert {"senior", "adult"}.isdisjoint(set(ctx.table("persons").columns) - {"senior"})
    assert "senior" in ctx.table("persons").columns
    assert "young" not in ctx.table("persons").columns
    assert "young" in replace(ctx, whole=True).table("persons").columns


def test_a_derived_column_the_step_was_not_given_is_named_with_its_step_and_table(tmp_path):
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    left = cg._step_reads.left_out(pkg.steps[0], DataError("chooser.young: no column 'young' on the chooser table"))
    assert isinstance(left, DataError)
    assert "p.m0: persons.young" in str(left) and "declare the read" in str(left)
    other = DataError("no column 'nobody' on persons")  # not a derived column: left as it was
    assert cg._step_reads.left_out(pkg.steps[0], other) is other


def test_a_column_that_an_error_says_is_there_is_not_the_one_the_step_lacks(tmp_path):
    """Polars lists the columns of the frame it looked in, and another table can have one of the same name."""
    cg = project(tmp_path, ["senior"])
    with pytest.raises(pl.exceptions.ColumnNotFoundError, match="valid columns.*young") as e:
        pl.DataFrame({"trip_id": [1], "young": [True]}).select("nobody")
    assert cg._step_reads.left_out(cg.declarations.packages["p"].steps[0], e.value) is e.value


def test_a_spec_reads_a_derived_column_of_a_linked_table_by_the_links_name(tmp_path):
    """household.big, from a person, goes by the link persons.household: describe lists the read."""
    pkg = tmp_path / "packages" / "p"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [p]\n")
    (tmp_path / "data.py").write_text(
        "import polars as pl\n\ndef build(world, **_):\n"
        '    world.add("households", pl.DataFrame({"hh_id": [1, 2], "size": [1, 4]}))\n'
        '    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3]}))\n'
        '    world.link("persons.household", [1, 2, 3], [1, 2, 2])\n'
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


def test_a_python_step_that_names_columns_is_given_those_columns_and_no_others(tmp_path):
    cg = project(tmp_path, ["python:some:persons.senior"])
    cg.run_package("p")
    got = _got(tmp_path)
    assert sorted(got["columns"]) == ["age", "person_id", "senior", "weight"]  # senior is worked out from age
    assert got["senior"] == [False, False, False, True]


def test_a_table_read_whole_gives_every_column_even_beside_a_named_column(tmp_path):
    cg = project(tmp_path, ["python:some:persons"])
    cg.run_package("p")
    assert {"age", "adult", "senior", "young", "elder"} <= set(_got(tmp_path)["columns"])
    cg2 = project(tmp_path / "again", ["python:some:persons, persons.senior"])
    cg2.run_package("p")
    assert {"age", "young"} <= set(_got(tmp_path / "again")["columns"])


def test_a_python_step_that_uses_a_column_it_did_not_name_fails_naming_it(tmp_path):
    cg = project(tmp_path, ["python:too_much:persons.senior"])
    with pytest.raises(Exception, match=r"persons\.young is a column the step is not given.*reads:"):
        cg.run_package("p")


def test_a_table_step_is_given_only_the_columns_its_reads_name(tmp_path):
    cg = project(tmp_path, ["python:by_table:persons.age"])
    cg.run_package("p")
    assert sorted(_got(tmp_path)["table_step"]) == ["age", "person_id", "weight"]


def test_lint_names_a_column_read_that_nothing_declares(tmp_path):
    project(tmp_path, ["python:some:persons.nobody"])
    problems = describe(tmp_path).problems
    assert any("persons.nobody" in p and "does not declare" in p for p in problems), problems


def test_a_column_read_is_a_read_of_that_column_in_the_run_order(tmp_path):
    project(tmp_path, ["python:some:persons.senior"])
    g = describe(tmp_path)
    assert ("persons", "senior") in g.touched[0].reads and ("persons", "*") not in g.touched[0].reads


def test_a_hooks_cut_is_not_kept_as_its_models(tmp_path):
    """A hook shares its model step's kept tables: the tables are kept by the columns each reads."""
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    ctx = StepContext(cg, pkg, pkg.steps[0], "micro")
    ctx.table("persons")
    hook = replace(
        ctx, contract=Contract("hook", reads=frozenset({"persons"}), read_columns={"persons": frozenset({"adult"})})
    )
    hook.table("persons")
    assert {key[2] for key in ctx._tables} == {None, frozenset({"adult"})}


def test_a_step_that_names_columns_as_it_reads_gets_those_of_the_ones_it_is_given(tmp_path):
    cg = project(tmp_path, ["python:some:persons", "senior"])
    pkg = cg.declarations.packages["p"]
    whole, model = (StepContext(cg, pkg, step, "micro") for step in pkg.steps)
    assert sorted(whole.table("persons", {"age", "young"}).columns) == ["age", "person_id", "weight", "young"]
    assert {column for _, column in cg.world._derived} == {"young"}  # no other derived column was worked out
    assert sorted(model.table("persons", {"senior", "young"}).columns) == ["person_id", "senior", "weight"]
    assert model.table("persons", ["senior"])["person_id"].dtype == pl.Int64
    by_column = replace(whole, contract=Contract("s", reads=frozenset({"persons"}), read_columns={"persons": {"age"}}))
    with pytest.raises(Exception, match="zones"):
        by_column.table("zones", {"zone_id"})  # not under reads:


def test_a_column_kept_for_some_rows_leaves_the_others_what_they_had(tmp_path):
    cg = project(tmp_path, ["senior"])
    cg._held.fill("persons", pl.DataFrame({"person_id": [1, 2], "start": [8, 9]}))
    cg._held.fill("persons", pl.DataFrame({"person_id": [2, 3], "start": [10, 7], "end": [17, 18]}))  # one more column
    persons = cg.view("persons")
    assert persons["start"].to_list() == [8, 10, 7, None] and persons["end"].to_list() == [None, 17, 18, None]


def test_a_step_runs_another_with_draws_of_its_own_and_logs_it_itself(tmp_path):
    cg = project(tmp_path, ["python:some:persons", "senior"])
    pkg = cg.declarations.packages["p"]
    ctx = StepContext(cg, pkg, pkg.steps[0], "micro")
    rows = pl.DataFrame({"person_id": range(1, 201), "senior": True, "weight": 1.0})
    other, model, compiled = ctx.other_step("m1")
    first = other.run(model, compiled, rows)
    again, *_ = ctx.other_step("p.m1", stream="retry1")
    second = again.run(model, compiled, rows)
    assert np.array_equal(first.keys, second.keys) and not np.array_equal(first.options, second.options)
    assert np.array_equal(again.draw("x", [1, 2]), cg.streams.step("p.x#retry1").uniform([1, 2])[:, 0])
    assert cg.log.frame.height == 0
    with pytest.raises(SpecError, match="no step called 'm7'"):
        ctx.other_step("m7")


def test_a_sandbox_computes_with_the_models_on_made_up_rows_and_leaves_the_run_alone(tmp_path):
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    sandbox = StepContext(cg, pkg, pkg.steps[0], "micro").sandbox()
    sandbox.world.add("persons", pl.DataFrame({"person_id": [7, 8], "age": [80, 20]}))
    assert set(sandbox.model("m0").probabilities()["key"]) == {7}
    assert cg.view("persons")["person_id"].to_list() == [1, 2, 3, 4]


def test_a_step_is_told_the_declarations_its_keys_and_where_its_files_go(tmp_path):
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    step = StepContext(cg, pkg, pkg.steps[0], "micro")
    assert step.declarations is cg.declarations and step.key("persons") == "person_id"
    assert step.outputs == cg.run_dir / "outputs" / "p" and step.outputs.is_dir()


def test_the_derived_columns_that_read_a_changed_one_are_worked_out_again(tmp_path):
    cg = project(tmp_path, ["senior"])
    pkg = cg.declarations.packages["p"]
    step = StepContext(cg, pkg, pkg.steps[0], "micro")
    rows = cg.view("persons").select("person_id", "elder", age=pl.lit(80))  # elder reads age through two others
    assert not rows["elder"][0]
    assert step.rederive("persons", rows.columns, {"age"}, "here")(rows)["elder"].to_list() == [True] * 4
    assert step.rederive("persons", rows.columns, {"person_id"}, "here")(rows).equals(rows)


def _got(root):
    """What the python steps of the project saw, from its steps module (they ran in this process)."""

    for module in list(sys.modules.values()):
        if getattr(module, "__file__", None) == str(root / "packages" / "p" / "steps.py"):
            return module.GOT
    raise AssertionError("steps module not loaded")
