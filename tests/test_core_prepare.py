"""prepare: columns one model makes on its choosers, for that run only."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.packages.depends import StepReads
from choicegraph.errors import SpecError
from prepare_project import MODEL, STEPS, make


def test_prepare_columns_reach_the_model_and_are_not_saved(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    persons = cg.view("persons").sort("person_id")
    # go when lucky adult (1) + household cars (1 or 0) beats 1.5: only person 1
    assert persons["going"].to_list() == ["go", "stay", "stay", "stay"]
    assert not {"adult", "hh_cars", "lucky", "lucky_adult"} & set(persons.columns)


def test_lint_reads_prepare(tmp_path):
    assert not describe(make(tmp_path)).problems
    bad = (
        MODEL.replace("age >= 18", "years >= 18")
        .replace("household.cars", "household.vans")
        .replace("steps.luck", "steps.nope")
    )
    problems = describe(make(tmp_path / "bad", bad)).problems
    assert any("prepare adult reads 'years'" in p for p in problems)
    assert any("'household.vans' does not resolve" in p for p in problems)
    assert any("'steps.nope' not found" in p for p in problems)
    unknown = MODEL.replace("chooser.hh_cars", "chooser.hh_vans")
    assert any("chooser.hh_vans" in p for p in describe(make(tmp_path / "unknown", unknown)).problems)


COLUMN = {"derived": "attrs: [age], derived: {adult: age > 40}", "stored": "attrs: [age, adult]"}


@pytest.mark.parametrize("has", COLUMN)
def test_a_prepare_column_hides_the_one_of_that_name_that_the_table_has(tmp_path, has):
    """The run, a call and the saved run agree, whether the step is given the table's column or, as with a graph that has
    problems, all of them."""
    root = make(tmp_path / "city")
    file, data = root / "packages" / "travel" / "entities.yaml", root / "data.py"
    file.write_text(file.read_text().replace("attrs: [age]", COLUMN[has]))
    if has == "stored":
        ages = '"age": [40, 41, 9, 30]'
        data.write_text(data.read_text().replace(ages, f'{ages}, "adult": [0, 1, 0, 0]'))
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    assert cg.view("persons").sort("person_id")["going"].to_list() == ["go", "stay", "stay", "stay"]
    saved = choicegraph.load(cg.save(tmp_path / "out"))
    unclear = choicegraph.load(tmp_path / "out")
    unclear._step_reads_made = StepReads(unclear.declarations)  # every column is given
    for project in (cg, saved, unclear):
        sure = project.model("go").probabilities().filter(pl.col("prob") > 0.5)
        assert sure.sort("key")["alternative"].to_list() == ["go", "stay", "stay", "stay"]


def test_what_prepare_may_not_make(tmp_path):
    for line, told in (
        ("age: age + 1", "prepare age reads itself"),
        ("household: age", "prepare: makes household, the name of the key, a link or the weight of persons"),
    ):
        root = make(tmp_path / line[:3], MODEL.replace("    adult: age >= 18", f"    adult: age >= 18\n    {line}"))
        assert any(told in problem for problem in describe(root).problems)
        with pytest.raises(SpecError, match="read each other in a loop|makes household"):
            choicegraph.open(root).simulate()
    wrong = STEPS.replace('lucky=(pl.col("person_id") % 2).cast(pl.Int64)', "lucky=pl.lit(1), age=pl.lit(5)")
    with pytest.raises(SpecError, match="must return person_id and"):
        choicegraph.open(make(tmp_path / "wrong", steps=wrong)).simulate()


@pytest.mark.parametrize(
    "block, message",
    [
        ("prepare: {python: steps.luck}", "go together"),
        ("prepare: {derived: {x: '1 +'}}", "derived.x"),
        ("prepare: {columns: {x: 1}}", "unknown keys"),
    ],
)
def test_prepare_syntax(tmp_path, block, message):
    model = MODEL.split("prepare:")[0] + block + "\nutilities:\n  - 0\n"
    with pytest.raises(SpecError, match=message):
        choicegraph.open(make(tmp_path, model)).simulate()


def test_a_link_path_can_end_at_a_column_a_step_attached_this_year(tmp_path):
    # a python step attaches households.garage; the model's prepare: reads it
    # through the person's household, as non-mandatory tour frequency reads zone accessibility
    root = make(tmp_path, MODEL.replace("household.cars", "household.garage"))
    pkg = root / "packages" / "travel"
    (pkg / "steps.py").write_text(
        STEPS
        + '''

def garages(step):
    """Each household has as many garage spaces as cars."""
    hh = step.table("households")
    step.attach("households", hh.select("hh_id", pl.col("cars").alias("garage")))
'''
    )
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - python: steps.garages\n    reads: [households]\n    writes: [households.garage]\n"
        "  - model: models/go.yaml\n    as: going\n"
    )
    assert not describe(root).problems
    cg = choicegraph.open(root)
    cg.simulate()
    assert cg.view("persons").sort("person_id")["going"].to_list() == ["go", "stay", "stay", "stay"]
