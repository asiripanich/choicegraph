"""Aggregates over related rows in entity derived columns: count, sum, any, mean."""

import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError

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

def build(world, **_):
    world.add("households", pl.DataFrame({"hh_id": [1, 2, 3], "cars": [2, 0, 1]}))
    world.add("persons", pl.DataFrame({"person_id": [11, 12, 13, 21], "age": [40, 38, 9, 70],
                                       "worker": [1, 1, 0, 0]}))
    world.link("persons.household", [11, 12, 13, 21], [1, 1, 1, 2])
    world.add("tours", pl.DataFrame({"tour_id": [100, 200, 300], "purpose": ["shop", "eat", "none"]}))
    world.link("tours.participants", [100, 100, 200, 200], [11, 13, 12, 21])
"""


def make(tmp_path, entities=ENTITIES):
    pkg = tmp_path / "packages" / "travel"
    pkg.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("run: [travel]\ndata: data.py:build\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(entities)
    (pkg / "package.yaml").write_text("package: travel\nsteps: []\n")
    return tmp_path


def test_aggregates_over_back_and_many_links(tmp_path):
    snap = choicegraph.open(make(tmp_path)).world.snapshot()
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
    snap = choicegraph.open(make(tmp_path, both_ways)).world.snapshot()
    p = snap.table("persons").sort("person_id")
    assert p["other_workers"].to_list() == [1, 1, 2, 0]
    assert p["household_cars"].to_list() == [2, 2, 2, 0]
    assert snap.table("households").sort("hh_id")["has_child"].to_list() == [True, False, False]


def test_aggregates_over_the_same_rows_are_worked_out_together(tmp_path, monkeypatch):
    """A household's aggregates of its members join and group the persons once, the one that reads a person
    column not worked out yet (child) with them when the table asks for every column; asked for one column
    alone, no column is worked out early: the aggregate that reads child waits."""
    with_child = ENTITIES.replace(
        "    attrs: [age, worker]\n", "    attrs: [age, worker]\n    derived: {child: age < 18}\n"
    )
    with_child = with_child.replace(
        "      n_people: count(members)", "      n_children: count(members, child)\n      n_people: count(members)"
    )
    snap = choicegraph.open(make(tmp_path, with_child)).world.snapshot()
    asked = []
    real = type(snap)._aggregates
    monkeypatch.setattr(
        type(snap),
        "_aggregates",
        lambda self, name, df, aggs: asked.append((name, len(aggs))) or real(self, name, df, aggs),
    )
    snap.columns("households", {"n_people"})
    assert asked == [("households", 4)] and "child" not in snap.columns("persons", set()).columns
    asked.clear()
    hh = snap.table("households").sort("hh_id")
    assert asked == [("households", 1)]  # n_children, once child is worked out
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
    with pytest.raises(choicegraph.DataError, match="households.n_people: .* in a loop: .*n_people -> persons.busy"):
        choicegraph.open(make(tmp_path, loop))
    problems = describe(tmp_path).problems
    assert any("households.n_people -> persons.busy -> households.n_people" in str(p) for p in problems)


def test_columns_of_two_tables_may_read_each_other_in_turn(tmp_path):
    """Households count persons by a person column that reads another household column: no column reads itself."""
    turns = ENTITIES.replace(
        "    attrs: [age, worker]\n",
        "    attrs: [age, worker]\n    derived: {busy: household.n_people > 2, two: household.few}\n",
    ).replace("      n_people: count(members)", "      few: count(members, busy) < 2\n      n_people: count(members)")
    snap = choicegraph.open(make(tmp_path, turns)).world.snapshot()
    assert snap.table("persons").sort("person_id")["two"].to_list() == [False, False, False, True]
    assert snap.table("households").sort("hh_id")["few"].to_list() == [False, True, True]


def test_float_sum_and_mean_do_not_depend_on_row_order(tmp_path):
    # 1e16 + 1 + (-1e16) is 0 in one order and 1 in another: only a fixed order gives one answer
    ages = [1e16, 1.0, -1e16, 1.0, 3.0, 0.1, 0.2, 0.3]
    ids = list(range(1, len(ages) + 1))
    answers = []
    for order in (ids, ids[::-1], [3, 1, 8, 5, 2, 7, 4, 6]):
        root = tmp_path / f"order{len(answers)}"
        (root / "packages" / "travel").mkdir(parents=True)
        (root / "project.yaml").write_text("run: [travel]\ndata: data.py:build\n")
        (root / "data.py").write_text(
            "import polars as pl\n"
            "def build(world, **_):\n"
            '    world.add("households", pl.DataFrame({"hh_id": [1]}))\n'
            f"    ids, ages = {order!r}, dict(zip({ids!r}, {ages!r}))\n"
            '    world.add("persons", pl.DataFrame({"person_id": ids, "age": [ages[i] for i in ids]}))\n'
            '    world.link("persons.household", ids, [1] * len(ids))\n'
        )
        (root / "packages" / "travel" / "entities.yaml").write_text(
            "entities:\n  households:\n    key: hh_id\n    attrs: []\n"
            "    derived: {total: 'sum(members, age)', avg: 'mean(members, age)'}\n"
            "  persons:\n    key: person_id\n    attrs: [age]\n"
            "    links: {household: {to: households, back: members}}\n"
        )
        (root / "packages" / "travel" / "package.yaml").write_text("package: travel\nsteps: []\n")
        hh = choicegraph.open(root).world.snapshot().table("households")
        answers.append((hh["total"][0], hh["avg"][0]))
    assert answers[0] == answers[1] == answers[2]


def test_batch_size_does_not_change_aggregates(tmp_path, monkeypatch):
    """Batches of one aggregate give the same columns as the default batch."""
    from choicegraph.core.world import snapshot

    def run(batch):
        monkeypatch.setattr(snapshot, "AGGREGATE_BATCH", batch)
        folder = tmp_path / str(batch)
        folder.mkdir()
        snap = choicegraph.open(make(folder, ENTITIES)).world.snapshot()
        return snap.table("households").sort("hh_id")

    assert run(1).equals(run(8))


ROUNDS = """
entities:
  households:
    key: hh_id
    attrs: [cars]
    derived:
      zebra: n_workers + 1
      apple: cars * 2
      n_workers: count(members, worker)
      one: 1
  persons:
    key: person_id
    attrs: [age, worker]
    links: {household: {to: households, back: members}}
    derived:
      hh_cars: household.cars
      hh_apple: household.apple
      hh_zebra: household.zebra
      older: age + hh_cars
  tours:
    key: tour_id
    attrs: [purpose]
    links: {participants: {to: persons, many: true}}
"""


def test_derived_columns_are_worked_out_in_rounds_and_keep_the_order_of_one_at_a_time(tmp_path):
    """Columns that read no column still to work out are worked out together; a column after those it reads, the
    ones asked for in turn (as a column at a time adds them); a constant has one value per row; paths that end
    at one table take one join."""
    snap = choicegraph.open(make(tmp_path, ROUNDS)).world.snapshot()
    hh = snap.columns("households", {"zebra", "apple", "one"})
    assert hh.columns[-4:] == ["apple", "one", "n_workers", "zebra"]  # asked in turn, a column after those it reads
    assert hh.sort("hh_id")["zebra"].to_list() == [3, 1, 1] and hh["one"].to_list() == [1, 1, 1]
    snap = choicegraph.open(tmp_path).world.snapshot()
    p = snap.table("persons").sort("person_id")
    assert p.columns[-4:] == ["hh_cars", "hh_apple", "hh_zebra", "older"]  # table(): as declared
    assert p["hh_cars"].to_list() == [2, 2, 2, 0] and p["hh_apple"].to_list() == [4, 4, 4, 0]
    assert p["hh_zebra"].to_list() == [3, 3, 3, 1] and p["older"].to_list() == [42, 40, 11, 70]


NESTED = """
entities:
  households:
    key: hh_id
    attrs: [cars]
    derived:
      x: sum(members, c)
  persons:
    key: person_id
    attrs: [age, worker]
    links: {household: {to: households, back: members}}
    derived:
      a: household.x
      b: age + 1
      c: b * 2
  tours:
    key: tour_id
    attrs: [purpose]
    links: {participants: {to: persons, many: true}}
"""


def test_columns_that_a_nested_call_worked_out_are_not_worked_out_again(tmp_path):
    """a reads a household column that sums c, which reads b: working out a works out b and c on the way, so the
    round that follows has nothing left to do."""
    p = choicegraph.open(make(tmp_path, NESTED)).world.snapshot().table("persons").sort("person_id")
    assert p["b"].to_list() == [41, 39, 10, 71] and p["c"].to_list() == [82, 78, 20, 142]
    assert p["a"].to_list() == [180, 180, 180, 142]


def test_two_columns_of_one_table_that_read_each_other_are_a_loop(tmp_path):
    loop = ENTITIES.replace(
        "    attrs: [age, worker]\n", "    attrs: [age, worker]\n    derived: {p: q + 1, q: p + 1}\n"
    )
    with pytest.raises(choicegraph.DataError, match="persons.p: .* in a loop: persons.p -> persons.q -> persons.p"):
        choicegraph.open(make(tmp_path, loop))
