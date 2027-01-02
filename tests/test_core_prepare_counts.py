"""Counts and sums of other rows in a model's prepare: block: they are those of the same formula in entities.yaml."""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import plan_of
from choicegraph.core.check.graph import describe
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.world.table_views import Snapshot
from choicegraph.errors import SpecError
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [centre]}
  households:
    key: hh_id
    attrs: [cars]
    links: {home: {to: zones, back: residents}}
    derived: {}
  persons:
    key: person_id
    attrs: [age, hours]
    derived: {adult: age >= 18}
    links: {household: {to: households, back: members}}
"""

DATA = """
import polars as pl

N = 200

def build(world, **_):
    ids = list(range(1, N + 1))
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3], "centre": [1, 0, 0]}))
    world.add("households", pl.DataFrame({"hh_id": ids, "cars": [i % 3 for i in ids]}))
    world.link("households.home", ids, [1 + i % 3 for i in ids])
    persons = [(10 * h + k, h, 5 + (h * 7 + k * 23) % 70, 0.1 * h + k) for h in ids for k in range(h % 5)]
    keys, owners, ages, hours = map(list, zip(*reversed(persons)))
    world.add("persons", pl.DataFrame({"person_id": keys, "age": ages, "hours": hours}))
    world.link("persons.household", keys, owners)
"""

COUNTS = {
    "n_adults": "count(members, age >= 18)",
    "n_people": "count(members)",
    "has_old": "any(members, age > c.old)",
    "mean_age": "mean(members, age)",
    "all_hours": "sum(members, hours)",
    "in_centre": "count(members, adult and household.home.centre == 1)",
    "cars_per_adult": "cars / max(n_adults, 1)",
    "kids": "n_people - count(members, adult) + 0 * home.centre",
}

MODEL = """
model: go
unit: households
alternatives: [stay, go]
utilities:
  - p.b[alt] * (chooser.n_adults + chooser.has_old + chooser.all_hours / 50 + chooser.in_centre)
  - p.b[alt] * (chooser.cars_per_adult + chooser.kids)
  - p.b[alt] * where(isnull(chooser.mean_age), 0, chooser.mean_age / 50)
coefficients: coef.csv
"""

STEP = "  - model: models/go.yaml\n    as: going\n"


def block(columns, indent=""):
    return "".join(f"{indent}    {name}: {text}\n" for name, text in columns.items())


def make(root, columns=COUNTS, model=MODEL, chunk=None, entities=ENTITIES, steps=STEP, code=""):
    """The model with the columns in its own prepare: block."""
    model = model.replace("alternatives:", f"prepare:\n  derived:\n{block(columns)}alternatives:", 1)
    models = {"go.yaml": model, "coef.csv": "name,index,value,go\nb,,,0.1\n"}
    write_project(root, DATA, entities, steps, models, code=code)
    (root / "constants.yaml").write_text("old: 60\n")
    (root / "local.yaml").write_text("" if chunk is None else f"chunk_mb: {chunk}\n")
    return root


def chances(root):
    return choicegraph.open(root).model("go").probabilities().sort("key", "alternative")


def test_they_are_those_of_the_same_formula_in_entities_yaml(tmp_path, monkeypatch):
    derived = ENTITIES.replace("    derived: {}\n", "    derived:\n" + block(COUNTS, "  "))
    declared = make(tmp_path / "declared", {"unused": "cars"}, entities=derived)
    prepared = make(tmp_path / "prepared", chunk=0.003)
    assert not describe(prepared).problems
    want = chances(declared)
    assert want["prob"].n_unique() > 100
    assert_frame_equal(chances(prepared), want)

    grouped = []
    real = Snapshot._owners
    monkeypatch.setattr(Snapshot, "_owners", lambda *a: grouped.append(a[1]) or real(*a))
    project = choicegraph.open(prepared)
    project.simulate()
    assert grouped == ["households"]  # once for the step, however many chunks it has
    other = choicegraph.open(declared)
    other.simulate()
    made = [p.view("households").sort("hh_id")["going"] for p in (project, other)]
    assert made[0].to_list() == made[1].to_list() and made[0].n_unique() == 2
    assert "n_adults" not in project.view("households").columns


def test_a_step_before_can_make_the_column_that_is_counted(tmp_path):
    code = '''
import polars as pl

def drivers(step):
    """Who drives."""
    persons = step.table("persons")
    step.attach("persons", persons.select("person_id", drives=pl.col("age") >= 18))
'''
    drivers = "  - python: steps.drivers\n    reads: [persons]\n    writes: [persons.drives]\n"
    columns = {**COUNTS, "n_adults": "count(members, drives)"}
    root = make(tmp_path / "city", columns, steps=drivers + STEP, code=code)
    assert not describe(root).problems
    project = choicegraph.open(root)
    project.simulate()
    got = project.model("go").probabilities().sort("key", "alternative")
    assert_frame_equal(got, chances(make(tmp_path / "plain")))


@pytest.mark.parametrize(
    "wrong, told",
    [
        ("count(member)", "prepare n_adults: 'member' is neither a link to many rows from households"),
        ("count(members, years > 18)", "prepare n_adults: members rows read 'years', which persons does not declare"),
        ("count(members, household.home.middle)", "members rows read 'household.home.middle'"),
        ("count(members, n_people > 1)", "members rows read 'n_people', which persons does not declare"),
    ],
)
def test_check_names_rows_and_columns_that_are_not_there(tmp_path, wrong, told):
    root = make(tmp_path, {**COUNTS, "n_adults": wrong})
    assert any(told in p for p in describe(root).problems), describe(root).problems


def test_the_step_reads_the_rows_it_counts(tmp_path):
    """So an edit or a step that writes them makes the step stale."""
    [touched] = describe(make(tmp_path)).touched
    assert {("persons", "age"), ("persons", "household"), ("households", "home"), ("zones", "centre")} <= touched.reads


def test_a_table_that_changed_after_prepare_is_refused(tmp_path):
    project = choicegraph.open(make(tmp_path))
    step = project._step("go")
    ctx = StepContext(project, *step, "micro")
    model, _ = project._compiled(step[1])
    rows = ctx.prepare(model)
    persons = project.view("persons")
    project.world.update("persons", persons.select("person_id", age=pl.col("age") + 1))
    with pytest.raises(SpecError, match="persons.age has changed since the step called prepare"):
        rows.ready()


def test_zones_that_count_households_do_not_run_in_blocks(tmp_path):
    zones = "model: go\nunit: zones\nalternatives: [stay, go]\nutilities:\n  - p.b[alt] * chooser.n\ncoefficients: coef.csv\n"
    root = make(tmp_path, {"n": "count(residents)"}, model=zones)
    assert not describe(root).problems
    found = chances(root)
    assert found.height == 6
    [problem] = plan_of(root).problems
    assert "travel.go counts or sums households in its prepare:, which blocks divide between them" in problem
    file = root / "packages" / "travel" / "package.yaml"
    file.write_text(file.read_text().rstrip() + "\n    blocks: 1\n")
    assert not plan_of(root).problems  # every household is there
