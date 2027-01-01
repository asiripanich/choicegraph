"""probabilities: a model that draws from a table of probabilities instead of a logit."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.errors import SpecError
from choicegraph.spec_files import load_spec
from projects import write_project

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [age, worker]}
"""

MODEL = """
model: purpose
unit: persons
prepare:
  derived:
    adult: age >= 18
probabilities:
  table: purpose.csv
  match: [adult, worker]
  between: {age: [age_from, age_to]}
"""

# rows that matter for the deterministic test have a single non-zero column;
# the last row is scaled to sum to 1 (2, 2, 0 -> 0.5, 0.5, 0)
TABLE = """adult,worker,age_from,age_to,work,shop,school
False,False,0,17,0,0,3
True,True,18,64,1,0,0
True,False,18,64,0,1,0
True,True,65,120,0,2,0
True,False,65,120,2,2,0
# lines starting with # are comments
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({
        "person_id": range(1, 2001),
        "age": [9, 40, 41, 70] + [80] * 1996,
        "worker": [False, True, False, True] + [False] * 1996,
    }))
"""


def make(tmp_path, model=MODEL, table=TABLE, step="  - model: models/purpose.yaml\n    as: purpose\n"):
    return write_project(tmp_path, DATA, ENTITIES, step, {"purpose.yaml": model, "purpose.csv": table})


def test_each_chooser_draws_from_its_row(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    persons = cg.view("persons").sort("person_id")
    assert persons["purpose"].head(4).to_list() == ["school", "work", "shop", "shop"]
    rest = persons["purpose"].slice(4)
    assert set(rest) == {"work", "shop"} and abs((rest == "work").mean() - 0.5) < 0.05
    assert not any(c.startswith("probability_") for c in persons.columns)
    # the log keeps each choice's probability, as for a logit
    probs = cg.log.view("purpose").sort("key")["prob"].to_numpy()
    assert np.allclose(probs[:4], 1) and np.allclose(probs[4:], 0.5)


@pytest.mark.parametrize(
    ("columns", "between"), [("", ""), ("age_from,age_to,", "  between: {age: [age_from, age_to]}\n")]
)
def test_the_shares_may_be_the_same_for_all(tmp_path, columns, between):
    rows = ["0,49,1,0", "50,120,0,1"] if between else ["1,1"]
    model = f"model: purpose\nunit: persons\nprobabilities:\n  table: purpose.csv\n  match: []\n{between}"
    cg = choicegraph.open(make(tmp_path, model, "\n".join([f"{columns}work,shop", *rows, ""])))
    cg.simulate()
    drawn = cg.view("persons").sort("person_id")["purpose"]
    if between:
        assert drawn[:3].to_list() == ["work"] * 3 and set(drawn[3:]) == {"shop"}
    else:
        assert abs((drawn == "work").mean() - 0.5) < 0.05


def test_fractional_mode_splits_by_the_table(tmp_path):
    cg = choicegraph.open(make(tmp_path, step="  - model: models/purpose.yaml\n"))
    cg.run_package("travel", mode="fractional")
    f = cg.log.frame
    assert np.allclose(f.group_by("key").agg(pl.col("prob").sum())["prob"], 1.0)
    late = f.filter(pl.col("key") > 4)
    assert np.allclose(late["prob"], 0.5) and late.height == 2 * 1996


def test_a_filter_leaves_out_choosers_with_no_row(tmp_path):
    # the table has no row for children over 5; the filter keeps them out of the draw
    table = TABLE.replace("0,17", "0,5")
    cg = choicegraph.open(make(tmp_path, MODEL + "filter: chooser.age >= 18\n", table))
    cg.simulate()
    persons = cg.view("persons").sort("person_id")
    assert persons["purpose"][0] is None and persons["purpose"][1] == "work"


def test_spec_reads_the_table(tmp_path):
    model = load_spec(make(tmp_path) / "packages/travel/models/purpose.yaml")
    assert model.kind == "probabilities"
    assert model.alternative_names == ("work", "shop", "school")
    lookup = model.prepare.lookup
    assert lookup.keys == ("adult", "worker", "age")
    assert model.prepare.columns == ("adult", "probability_work", "probability_shop", "probability_school")
    assert lookup.rows.row(4, named=True)["probability_work"] == 0.5
    listed = load_spec(
        make(tmp_path / "listed", MODEL + "alternatives: [school, work, shop]\n")
        / "packages/travel/models/purpose.yaml"
    )
    assert listed.alternative_names == ("school", "work", "shop")


def test_check_reads_the_lookup(tmp_path):
    g = describe(make(tmp_path))
    assert not g.problems
    assert any("draws from purpose.csv by adult, worker, age" in str(n.detail) for n in g.nodes.values())
    bad = describe(
        make(tmp_path / "bad", MODEL.replace("[adult, worker]", "[adult, retired]"), TABLE.replace("worker", "retired"))
    )
    assert any("probabilities match on 'retired'" in p for p in bad.problems)


def test_a_rows_total_is_added_in_column_order(tmp_path):
    # a threaded sum's last digit depends on how the columns were grouped (pl.sum_horizontal)
    shares = np.random.default_rng(0).random((200, 19))
    cols = [f"h{i}" for i in range(19)]
    table = pl.DataFrame(shares, schema=cols).with_columns(age=pl.int_range(200))
    table.write_csv(tmp_path / "hours.csv")
    (tmp_path / "hours.yaml").write_text(
        "model: hours\nunit: persons\nprobabilities: {table: hours.csv, match: [age]}\n"
    )
    total = np.zeros(200)
    for k in range(19):
        total += shares[:, k]
    rows = load_spec(tmp_path / "hours.yaml").prepare.lookup.rows
    assert np.array_equal(rows.select(f"probability_{c}" for c in cols).to_numpy(), shares / total[:, None])


@pytest.mark.parametrize(
    "table, message",
    [
        (TABLE.replace("0,17", "0,5"), "1 of 2000 persons do not match exactly one row.*age = 9.*matches no row"),
        (TABLE.replace("65,120,0,2,0", "18,120,0,2,0"), "do not match exactly one row.*matches 2 rows"),
    ],
)
def test_every_chooser_matches_one_row(tmp_path, table, message):
    with pytest.raises(SpecError, match=message):
        choicegraph.open(make(tmp_path, table=table)).simulate()


@pytest.mark.parametrize(
    "model, table, message",
    [
        (MODEL + "utilities: {work: [0]}\n", TABLE, "takes no \\['utilities'\\]"),
        (MODEL.replace("  match: [adult, worker]\n", ""), TABLE, "expected table:, match:"),
        (MODEL.replace("purpose.csv", "nope.csv"), TABLE, "nope.csv not found"),
        (MODEL.replace("age_to", "age_upto"), TABLE, "\\['age_upto'\\] are not columns"),
        (MODEL + "alternatives: [work, play]\n", TABLE, "alternatives \\['play'\\]"),
        (MODEL, TABLE.replace("0,0,3", "0,0,-3"), "column school .* 0 or more"),
        (MODEL, TABLE.replace("0,0,3", "0,0,0"), "row 2 of purpose.csv has no probability"),
        (MODEL.replace("[age_from, age_to]", "age_from"), TABLE, "low and high columns"),
    ],
)
def test_probabilities_syntax(tmp_path, model, table, message):
    with pytest.raises(SpecError, match=message):
        load_spec(make(tmp_path, model, table) / "packages/travel/models/purpose.yaml")


@pytest.mark.parametrize("place", ["inputs/purpose.csv", "../shared/purpose.csv", "/shared"])
def test_a_saved_run_has_a_table_that_lies_outside_the_package(tmp_path, place):
    root = make(tmp_path / "project")
    models = root / "packages" / "travel" / "models"
    file = tmp_path / "far" / "purpose.csv" if place == "/shared" else (root / place).resolve()
    named = file.as_posix() if place == "/shared" else f"../../../{place}"
    file.parent.mkdir(parents=True)
    (models / "purpose.csv").rename(file)
    (models / "purpose.yaml").write_text(MODEL.replace("table: purpose.csv", f"table: {named}   # from the survey"))
    cg = choicegraph.open(root)
    cg.simulate()
    out = cg.save(tmp_path / "out")
    file.unlink()
    saved = choicegraph.load(out)
    assert not saved.graph.problems
    assert saved.model("purpose").probabilities(keys=[4])["alternative"].to_list() == ["shop"]
    assert "Note:" not in saved.explain("purpose", key=4).text


def test_two_tables_of_one_name_outside_the_packages_are_both_saved(tmp_path):
    """A project and the one it extends each have an inputs/purpose.csv, which their own specs name alike."""
    outside = MODEL.replace("table: purpose.csv", "table: ../../../inputs/purpose.csv")
    parent = make(tmp_path / "parent", outside, step="  - model: models/purpose.yaml\n  - model: models/again.yaml\n")
    child = tmp_path / "child"
    own = Path("packages") / "travel" / "models"
    (child / own).mkdir(parents=True)
    (parent / own / "again.yaml").write_text("model: again\n")
    (child / own / "again.yaml").write_text(outside.replace("model: purpose", "model: again"))
    (child / "project.yaml").write_text(f"extends: {parent.as_posix()}\n")
    for root, table in ((parent, TABLE), (child, TABLE.replace("True,True,65,120,0,2,0", "True,True,65,120,0,0,1"))):
        (root / "inputs").mkdir()
        (root / "inputs" / "purpose.csv").write_text(table)
    cg = choicegraph.open(child)
    cg.simulate()
    saved = choicegraph.load(cg.save(tmp_path / "out"))
    took = [saved.model(m).probabilities(keys=[4])["alternative"].to_list() for m in ("purpose", "again")]
    assert took == [["shop"], ["school"]]
