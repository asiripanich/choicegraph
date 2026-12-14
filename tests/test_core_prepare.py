"""prepare: columns one model makes on its choosers, for that run only."""

import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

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
utilities:
  stay:
    - 0
  go:
    - p.big * (chooser.lucky_adult + chooser.hh_cars - 1.5)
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

def build(world, year, **_):
    world.add("households", pl.DataFrame({"hh_id": [1, 2], "cars": [1, 0]}), year)
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [40, 41, 9, 30]}), year)
    world.link("persons.household", [1, 2, 3, 4], [1, 1, 1, 2], year)
"""


def make(tmp_path, model=MODEL, steps=STEPS):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\ndata: data.py:build\nrun: {base: [travel]}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "steps.py").write_text(steps)
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n  - model: models/go.yaml\n    as: going\n")
    (pkg / "models" / "go.yaml").write_text(model)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nbig,*,50,\n")
    return tmp_path


def test_prepare_columns_reach_the_model_and_are_not_saved(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    persons = cg.view("persons", 2025).sort("person_id")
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


def test_prepare_only_adds_columns(tmp_path):
    clash = MODEL.replace("    adult: age >= 18", "    adult: age >= 18\n    age: age + 1")
    with pytest.raises(SpecError, match="already exist on persons"):
        choicegraph.open(make(tmp_path, clash)).simulate()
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
    model = MODEL.split("prepare:")[0] + block + "\nutilities:\n  stay:\n    - 0\n  go:\n    - 0\n"
    with pytest.raises(SpecError, match=message):
        choicegraph.open(make(tmp_path, model)).simulate()


def test_a_link_path_can_end_at_a_column_a_step_attached_this_year(tmp_path):
    # a python step attaches households.garage for the year; the model's prepare: reads it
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
    assert cg.view("persons", 2025).sort("person_id")["going"].to_list() == ["go", "stay", "stay", "stay"]
