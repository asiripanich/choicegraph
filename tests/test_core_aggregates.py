"""Aggregates over related rows in entity derived columns: count, sum, any, mean."""

import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  households:
    key: hh_id
    attrs: [cars]
    derived:
      n_people: count(members)
      n_workers: count(members, worker)
      has_child: any(members, age < 18)
      total_age: sum(members, age)
      workers_per_car: n_workers / where(cars > 0, cars, 1)
  persons:
    key: person_id
    attrs: [age, worker]
    links: {household: {to: households, back: members}}
  tours:
    key: tour_id
    attrs: [purpose]
    links: {participants: {to: persons, many: true}}
    derived:
      n_participants: count(participants)
      mean_age: mean(participants, age)
      with_car_owners: count(participants, household.cars > 0)
"""

DATA = """
import polars as pl

def build(world, year, **_):
    world.add("households", pl.DataFrame({"hh_id": [1, 2, 3], "cars": [2, 0, 1]}), year)
    world.add("persons", pl.DataFrame({"person_id": [11, 12, 13, 21], "age": [40, 38, 9, 70],
                                       "worker": [1, 1, 0, 0]}), year)
    world.link("persons.household", [11, 12, 13, 21], [1, 1, 1, 2], year)
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300], "purpose": ["shop", "eat", "none"]}), year)
    world.link("tours.participants", [100, 100, 200, 200], [11, 13, 12, 21], year)
"""


def make(tmp_path, entities=ENTITIES):
    pkg = tmp_path / "packages" / "travel"
    pkg.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [travel]\nbase_year: 2025\ndata: data.py:build\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(entities)
    (pkg / "package.yaml").write_text("package: travel\nsteps: []\n")
    return tmp_path


def test_aggregates_over_back_and_many_links(tmp_path):
    snap = choicegraph.open(make(tmp_path)).world.snapshot(2025)
    hh = snap.table("households").sort("hh_id")
    assert hh["n_people"].to_list() == [3, 1, 0]
    assert hh["n_workers"].to_list() == [2, 0, 0]
    assert hh["has_child"].to_list() == [True, False, False]
    assert hh["total_age"].to_list() == [87, 70, 0]
    assert hh["workers_per_car"].to_list() == [1.0, 0.0, 0.0]
    t = snap.table("tours").sort("tour_id")
    assert t["n_participants"].to_list() == [2, 2, 0]
    assert t["mean_age"].to_list() == [24.5, 54.0, None]
    assert t["with_car_owners"].to_list() == [2, 1, 0]


def test_lint_checks_rows_and_their_columns(tmp_path):
    assert not describe(make(tmp_path)).problems
    bad = ENTITIES.replace("count(members, worker)", "count(members, works)").replace(
        "count(participants)", "count(people)"
    )
    problems = describe(make(tmp_path / "bad", bad)).problems
    assert any("members rows read 'works'" in p for p in problems)
    assert any("'people' is neither" in p for p in problems)


@pytest.mark.parametrize("bad", ["count(1, worker)", "sum(members)", "count(members, sum(members, age))"])
def test_aggregate_syntax(tmp_path, bad):
    with pytest.raises(SpecError):
        make(tmp_path, ENTITIES.replace("count(members, worker)", bad))
        choicegraph.open(tmp_path)


def test_households_count_persons_while_persons_read_household_columns(tmp_path):
    both_ways = ENTITIES.replace(
        "    attrs: [age, worker]\n",
        """    attrs: [age, worker]
    derived:
      child: age < 18
      other_workers: household.n_workers - worker
      household_cars: household.cars
""",
    ).replace("      has_child: any(members, age < 18)", "      has_child: any(members, child)")
    snap = choicegraph.open(make(tmp_path, both_ways)).world.snapshot(2025)
    p = snap.table("persons").sort("person_id")
    assert p["other_workers"].to_list() == [1, 1, 2, 0]
    assert p["household_cars"].to_list() == [2, 2, 2, 0]
    assert snap.table("households").sort("hh_id")["has_child"].to_list() == [True, False, False]


def test_aggregates_over_the_same_rows_are_worked_out_together(tmp_path, monkeypatch):
    """A household's four aggregates of its members join and group the persons once. One
    that reads a person column not worked out yet (child) waits for its own turn."""
    with_child = ENTITIES.replace(
        "    attrs: [age, worker]\n", "    attrs: [age, worker]\n    derived: {child: age < 18}\n"
    )
    with_child = with_child.replace(
        "      n_people: count(members)", "      n_children: count(members, child)\n      n_people: count(members)"
    )
    snap = choicegraph.open(make(tmp_path, with_child)).world.snapshot(2025)
    asked = []
    real = type(snap)._aggregates
    monkeypatch.setattr(
        type(snap),
        "_aggregates",
        lambda self, name, df, aggs: asked.append((name, len(aggs))) or real(self, name, df, aggs),
    )
    hh = snap.table("households").sort("hh_id")
    assert asked == [("households", 4), ("households", 1)]  # four at once, then n_children alone
    assert hh["n_children"].to_list() == [1, 0, 0] and hh["n_people"].to_list() == [3, 1, 0]
    assert hh["n_workers"].to_list() == [2, 0, 0] and hh["has_child"].to_list() == [True, False, False]
    assert hh["total_age"].to_list() == [87, 70, 0] and hh["workers_per_car"].to_list() == [1.0, 0.0, 0.0]


def test_a_column_that_reads_itself_through_another_table_is_a_loop(tmp_path):
    loop = ENTITIES.replace(
        "    attrs: [age, worker]\n",
        """    attrs: [age, worker]
    derived:
      busy: household.n_people > 2
""",
    ).replace("      n_people: count(members)", "      n_people: count(members, busy)")
    snap = choicegraph.open(make(tmp_path, loop)).world.snapshot(2025)
    with pytest.raises(choicegraph.DataError, match="n_people.*loop"):
        snap.table("households")
