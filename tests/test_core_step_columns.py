"""A model step is given the derived columns its spec reads, and no others; describe lists them."""

import sys
import time
from dataclasses import replace

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.contract import Contract
from choicegraph.core.packages.depends import lacking
from choicegraph.core.steps.step_context import StepContext
from choicegraph.errors import DataError, SpecError
from derived_project import MODEL, project
from projects import write_project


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


POLARS_ERRORS = {
    "eager": lambda df, name: df.select(name),
    "one column": lambda df, name: df[name],
    "larger expression": lambda df, name: df.select(x=pl.col("young") & pl.col(name) & pl.col("trip_id")),
    "lazy": lambda df, name: df.lazy().with_columns(x=pl.col("young")).select(name).collect(),
}


@pytest.mark.parametrize("ask", POLARS_ERRORS.values(), ids=POLARS_ERRORS)
def test_a_column_that_a_polars_error_says_is_there_is_not_the_one_the_step_lacks(tmp_path, ask):
    """Polars names the columns of the frame it looked in, those of the formula and those of the query, and another
    table can have one of the same name."""
    cg = project(tmp_path, ["senior"])
    step = cg.declarations.packages["p"].steps[0]
    frame = pl.DataFrame({"trip_id": [1], "young": [True]})
    with pytest.raises(pl.exceptions.ColumnNotFoundError) as e:
        ask(frame, "nobody")
    assert cg._step_reads.left_out(step, e.value) is e.value
    with pytest.raises(pl.exceptions.ColumnNotFoundError) as e:
        ask(frame, "elder")
    assert "persons.elder is a column the step is not given" in str(cg._step_reads.left_out(step, e.value))


def test_a_skim_with_the_name_of_a_column_is_not_the_column_the_step_lacks(tmp_path):
    cg = project(tmp_path, ["senior"])
    lost = DataError("m0: data does not meet the spec:\n  od.young: no skim named 'young'")
    assert cg._step_reads.left_out(cg.declarations.packages["p"].steps[0], lost) is lost


def test_a_spec_reads_a_derived_column_of_a_linked_table_by_the_links_name(tmp_path):
    """household.big, from a person, goes by the link persons.household: describe lists the read."""
    data = (
        "import polars as pl\n\ndef build(world, **_):\n"
        '    world.add("households", pl.DataFrame({"hh_id": [1, 2], "size": [1, 4]}))\n'
        '    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3]}))\n'
        '    world.link("persons.household", [1, 2, 3], [1, 2, 2])\n'
    )
    entities = (
        "entities:\n"
        "  households: {key: hh_id, attrs: [size], derived: {big: 'size > 2'}}\n"
        "  persons: {key: person_id, links: {household: {to: households}}}\n"
    )
    model = "model: m\nunit: persons\nalternatives: [go, stay]\nutilities: [p.asc * household.big]\ncoefficients: coef.csv\n"
    models = {"m.yaml": model, "coef.csv": "name,value\nasc,1\n"}
    write_project(tmp_path, data, entities, "  - model: models/m.yaml\n", models)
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


DISTANCES = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2], "age": [10, 25], "income": [0.0, 9.0]}))
    world.add("tours", pl.DataFrame({"tour_id": [1, 2], "mode": [1, 2], "distance": [3.0, 4.0]}))
    world.link("tours.person", [1, 2], [1, 2])
    world.add("trips", pl.DataFrame({"trip_id": [1, 2], "distance": [1.5, 2.5]}))
"""
DISTANCES_ENTITIES = """
entities:
  persons: {key: person_id, attrs: [age, income]}
  tours: {key: tour_id, attrs: [mode, distance], links: {person: {to: persons}}}
  trips: {key: trip_id, attrs: [distance]}
"""
LACKS = {  # what a step does, what it says it reads, and what the error then says (None: the error as it was)
    "a column of one of the tables it reads": (
        "step.table('trips').select('distance')",
        "[persons.age, trips.trip_id]",
        "trips.distance is a column the step is not given, because reads: names trips.trip_id and not trips.distance",
    ),
    "a column of two of the tables it reads": (
        "step.table('trips').select('distance')",
        "[tours.mode, trips.trip_id]",
        "tours.distance or trips.distance is a column the step is not given, because reads: names tours.mode, "
        "trips.trip_id and not tours.distance or trips.distance",
    ),
    "a table added again": (
        "step.world.add('persons', step.table('persons'))",
        "[persons.age]",
        "persons.income is a column the step is not given, because reads: names persons.age and not persons.income",
    ),
    "a table it makes from another": (
        "step.world.add('trips', step.table('tours').select(trip_id='tour_id'))",
        "[tours.mode]",
        None,
    ),
    "a link, which it is given": ("step.table('tours').select('mode').select('person')", "[tours.mode]", None),
}


@pytest.mark.parametrize("hook", [False, True], ids=["python step", "hook"])
@pytest.mark.parametrize(("does", "reads", "says"), LACKS.values(), ids=LACKS)
def test_the_error_of_a_step_that_lacks_a_column_names_each_table_it_may_be_of(tmp_path, does, reads, says, hook):
    step = "  - model: models/m.yaml\n    then: steps.act\n" if hook else "  - python: steps.act\n"
    models = {"m.yaml": MODEL.format(name="m", column="age > 0"), "coef.csv": "name,value\nasc,0\n"}
    code = f"def act(step, result=None):\n    {does}\n"
    steps = f"{step}    reads: {reads}\n    writes: [persons, trips]\n"
    root = write_project(tmp_path, DISTANCES, DISTANCES_ENTITIES, steps, models, code=code)
    with pytest.raises((DataError, pl.exceptions.ColumnNotFoundError)) as e:
        choicegraph.open(root).run_package("travel")
    if says is None:
        assert "is a column the step is not given" not in str(e.value)
    else:
        where = "m then steps.act" if hook else "act"
        assert str(e.value).startswith(f"travel.steps[0] {where}: {says}; add ")


def test_a_kinds_undeclared_read_is_named_of_each_table_that_has_the_column(tmp_path):
    models = {"m.yaml": MODEL.format(name="m", column="age > 0"), "coef.csv": "name,value\nasc,0\n"}
    cg = choicegraph.open(write_project(tmp_path, DISTANCES, DISTANCES_ENTITIES, "  - model: models/m.yaml\n", models))
    step = cg.declarations.packages["travel"].steps[0]
    left = cg._step_reads.left_out(step, DataError("no column 'distance'"))
    assert str(left).startswith("travel.m: tours.distance or trips.distance is a column the step is not given")


def test_a_long_error_is_searched_for_a_missing_column_at_once():
    long = DataError("these keys are wrong: " + ", ".join(map(str, range(10_000))))
    start = time.perf_counter()
    assert lacking(long, {"persons": ["age"]}) == []
    assert time.perf_counter() - start < 1  # 0.002 s; 6 s when each character starts the search again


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
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2], "start": [8, 9]}))
    cg.attach("persons", pl.DataFrame({"person_id": [2, 3], "start": [10, 7], "end": [17, 18]}))  # one more column
    persons = cg.view("persons")
    assert persons["start"].to_list() == [8, 10, 7, None] and persons["end"].to_list() == [None, 17, 18, None]
    cg.attach("persons", pl.DataFrame({"person_id": [1, 4], "start": [None, 6]}))
    assert cg.view("persons")["start"].to_list() == [None, 10, 7, 6]


@pytest.mark.parametrize(
    ("held", "new", "message"),
    [
        ([3, 4], ["b", "c"], "persons.start holds numbers and these rows are text; give one of them another name"),
        ([[1], [2]], [3, 4], "persons.start holds lists and these rows are numbers; give one of them another name"),
    ],
)
def test_a_column_kept_for_some_rows_takes_values_of_one_sort(tmp_path, held, new, message):
    cg = project(tmp_path, ["senior"])
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2], "start": held}))
    with pytest.raises(DataError, match=message):
        cg.attach("persons", pl.DataFrame({"person_id": [2, 3], "start": new}))
    # rows with no value have no sort, and a table with every row that holds one replaces the column
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2], "start": pl.Series([None, None], dtype=pl.String)}))
    cg.attach("persons", pl.DataFrame({"person_id": [2, 3], "start": new}))
    assert cg.view("persons")["start"].to_list() == [None, *new, None]
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2, 3], "start": [True, False, True]}))
    assert cg.view("persons")["start"].to_list() == [True, False, True, None]


def test_a_row_that_left_the_table_does_not_hold_its_columns_to_one_sort_of_value(tmp_path):
    cg = project(tmp_path, ["senior"])
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "start": [3, 4, 5, 6]}))
    cg.world.remove("persons", [4])
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2, 3], "start": ["a", "b", "c"]}))
    assert cg.view("persons")["start"].to_list() == ["a", "b", "c"]
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2, 3], "end": [3, 4, 5]}))
    cg.world.remove("persons", [1, 2, 3])
    cg.attach("persons", pl.DataFrame({"person_id": [], "end": []}, schema={"person_id": int, "end": str}))
    assert cg._held._frames["persons"].filter(pl.col("end").is_not_null()).is_empty()  # as in a block with no row left


def test_labels_that_are_whole_numbers_go_with_another_models_labels(tmp_path):
    cg = project(tmp_path, ["senior"])
    for persons, cars, label in (([1, 2], [0, 1], None), ([3, 4], ["2", "3plus"], None)):
        made = pl.DataFrame({"person_id": persons, "cars": cars})
        cg._held.attach_choice("persons", "cars", made, "own", label, cg._keys)
    assert cg.view("persons")["cars"].to_list() == ["0", "1", "2", "3plus"]
    with pytest.raises(DataError, match="persons.cars holds text and these rows are numbers"):  # not a label
        cg.attach("persons", pl.DataFrame({"person_id": [1], "cars": [4]}))


@pytest.mark.parametrize("first", ["whole numbers", "text"])
def test_a_block_without_choosers_for_the_text_labels_holds_text_too(tmp_path, first):
    cg = project(tmp_path, ["senior"])
    made = [
        pl.DataFrame({"person_id": [1, 2], "cars": [0, 1]}),
        pl.DataFrame({"person_id": [], "cars": []}, schema={"person_id": int, "cars": str}),
    ]
    for frame in made if first == "whole numbers" else reversed(made):
        cg._held.attach_choice("persons", "cars", frame, "own", None, cg._keys)
    assert cg.view("persons")["cars"].to_list() == ["0", "1", None, None]


def test_text_can_take_the_place_of_a_flag_that_a_model_made(tmp_path):
    cg = project(tmp_path, ["senior"])
    cg._held.attach_choice(
        "persons", "goes", pl.DataFrame({"person_id": [1, 2], "goes": [True, False]}), "go", "go", cg._keys
    )
    assert cg.view("persons")["goes"].to_list() == [True, False, False, False]
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2], "goes": ["far", None]}))
    assert cg.view("persons")["goes"].to_list() == ["far", None, None, None]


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
