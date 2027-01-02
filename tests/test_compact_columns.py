"""Store narrow, compute wide: columns are stored in the smallest integer type that fits, and every
place that computes with them gets 64-bit values (Int8 * 100 wraps around silently in Polars and NumPy)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.compact_columns import label_type, narrow, narrow_frame, wide_numpy, widen
from choicegraph.core.choices.choice_rounds import Chain
from choicegraph.core.packages.declarations import Declarations
from choicegraph.core.result_tables.columns import _joined
from choicegraph.core.steps.package_files import load_package
from choicegraph.core.tables.join_parquet import stack_files
from choicegraph.core.world.run_tables import World
from projects import write_project


# ===================================================================== narrow
def test_an_integer_column_takes_the_smallest_type_that_holds_twice_its_range():
    assert narrow(pl.Series([1, 2, 60])).dtype == pl.Int8
    assert narrow(pl.Series([1, 2, 70])).dtype == pl.Int16  # 140 does not fit an Int8
    assert narrow(pl.Series([-5, 20000])).dtype == pl.Int32
    assert narrow(pl.Series([0, 2**40])).dtype == pl.Int64
    assert narrow(pl.Series([1.0, 2.0])).dtype == pl.Float64  # real values stay as they are
    assert narrow(pl.Series([None, None], dtype=pl.Int64)).dtype == pl.Int64  # no values yet


def test_an_unsigned_column_is_stored_and_computed_signed():
    s = pl.Series("n", [1, 2, 300], dtype=pl.UInt64)
    assert narrow(s).dtype == pl.Int16 and narrow(pl.Series([2**40], dtype=pl.UInt64)).dtype == pl.Int64
    assert (wide_numpy(s) - wide_numpy(s)[::-1]).tolist() == [-299, 0, 299]  # not 2**64 - 299
    past = pl.Series([1, 2**63], dtype=pl.UInt64)  # an id that no signed integer holds
    assert narrow(past).dtype == pl.UInt64 and wide_numpy(past).tolist() == [1, 2**63]
    assert narrow(past.clear(2)).dtype == pl.Int64  # no values: the type that the column's other parts have
    assert narrow(past.cast(pl.Int128)).dtype == pl.UInt64
    assert narrow(pl.Series([-1, 2**63], dtype=pl.Int128)).dtype == pl.Float64


def test_widen_gives_int64_and_shares_the_other_columns():
    df = pl.DataFrame({"a": pl.Series([1, 2], dtype=pl.Int8), "b": [1.5, 2.5]})
    out = widen(df)
    assert out["a"].dtype == pl.Int64 and out["b"].dtype == pl.Float64
    assert widen(out) is out  # nothing narrow: nothing copied


def test_a_text_column_with_few_labels_is_an_enum_and_widens_to_text():
    s = narrow(pl.Series(["car", "bus", None, "car"]))
    assert s.dtype == pl.Enum(["bus", "car"]) and s.to_list() == ["car", "bus", None, "car"]
    assert narrow(pl.Series([str(i) for i in range(300)])).dtype == pl.String  # too many labels for so few rows
    assert narrow(pl.Series([None, None], dtype=pl.String)).dtype == pl.String  # no labels yet
    assert widen(pl.DataFrame({"m": s}))["m"].dtype == pl.String
    assert wide_numpy(s).tolist() == ["car", "bus", None, "car"]
    assert label_type(s.dtype, pl.Series(["car", "rail", "air"])) == pl.Enum(
        ["bus", "car", "air", "rail"]
    )  # old codes stay
    assert label_type(pl.String, pl.Series(["car"])) is None  # neither is an Enum


# ===================================================================== the world
@pytest.fixture
def world(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "package.yaml").write_text(
        "package: p\nentities:\n  things: {key: thing_id, attrs: [n, x, tag], derived: {n100: n * 100}}\n"
    )
    decl = Declarations()
    decl.add(load_package(root))
    w = World(decl)
    w.add("things", pl.DataFrame({"thing_id": [1, 2, 3], "n": [1, 2, 3], "x": [0.5, 1.5, 2.5], "tag": ["a", "b", "c"]}))
    return w


def test_a_stored_column_is_narrow_and_its_derived_formula_computes_wide(world):
    assert world._rows["things"]["n"].dtype == pl.Int8
    assert world._rows["things"]["thing_id"].dtype == pl.Int64  # keys stay wide
    assert world._rows["things"]["x"].dtype == pl.Float64
    n100 = world.snapshot().table("things")["n100"]
    assert n100.to_list() == [100, 200, 300]  # an Int8 would give 100, -56, 44
    assert n100.dtype == pl.Int16  # and the derived column is stored narrow too


def test_a_difference_of_unsigned_columns_may_be_below_0(world):
    world.decl.entities["things"].derived["gap"] = "n - x"
    counts = pl.DataFrame({"n": [1, 2, 3], "x": [3, 2, 1]}, schema={"n": pl.UInt64, "x": pl.UInt64})
    fresh = World(world.decl)
    fresh.add("things", counts.with_columns(thing_id=pl.col("n"), tag=pl.lit("a")))
    assert fresh.snapshot().table("things")["gap"].to_list() == [-2, 0, 2]


PAST = 2**63 + 5  # an id that no signed integer holds


@pytest.mark.parametrize(
    "first, second, dtype",
    [([2, 1], [None, None], pl.Int64), ([7, None], [PAST, 8], pl.UInt64), ([PAST, 8], [None, 7], pl.UInt64)],
)
def test_the_parts_of_an_unsigned_column_make_one_that_numpy_reads(world, tmp_path, first, second, dtype):
    """Polars stacks a signed column and one of UInt64 as 128-bit integers, which NumPy cannot read, or as real numbers."""
    fresh, files = World(world.decl), []
    for k, values in enumerate((first, second)):
        n = pl.Series("n", values, dtype=pl.UInt64)
        fresh.add(
            "things", pl.DataFrame({"thing_id": [2 * k + 1, 2 * k + 2], "n": n, "x": [0.5, 1.5], "tag": ["a", "b"]})
        )
        files.append(tmp_path / f"{k}.parquet")
        narrow_frame(n.to_frame()).write_parquet(files[-1])
    stored = fresh._rows["things"]["n"]
    assert stored.dtype == dtype and stored.to_list() == [*first, *second]
    assert len(stored.to_numpy()) == 4
    stack_files(files, tmp_path / "things.parquet")  # the blocks of a run in blocks
    assert pl.read_parquet(tmp_path / "things.parquet")["n"].equals(stored)
    assert _joined([pl.read_parquet(f)["n"] for f in files]).equals(stored)  # a column of the Compare page


def test_an_update_beside_an_id_past_the_largest_signed_number_keeps_every_id(world):
    ids = lambda *n: pl.Series(n, dtype=pl.UInt64)
    world.update("things", pl.DataFrame({"thing_id": [1, 2, 3], "n": ids(PAST, 2**62 + 1, 7)}))
    world.update("things", pl.DataFrame({"thing_id": [2], "n": ids(2**62 + 9)}))
    stored = world._rows["things"]["n"]
    assert stored.dtype == pl.UInt64 and stored.to_numpy().tolist() == [PAST, 2**62 + 9, 7]
    world.update("things", pl.DataFrame({"thing_id": [3], "n": [-1]}))  # no type of whole numbers holds both
    assert world._rows["things"]["n"].dtype == pl.Float64
    world.update("things", pl.DataFrame({"thing_id": [1, 2], "n": [1, 2]}))
    world.update("things", pl.DataFrame({"thing_id": [1], "n": ids(PAST)}))
    assert world._rows["things"]["n"].to_numpy().tolist() == [float(PAST), 2.0, -1.0]


def test_a_column_widens_when_a_later_update_needs_it_and_never_truncates(world):
    world.update("things", pl.DataFrame({"thing_id": [2], "n": [50_000]}))
    assert world._rows["things"]["n"].dtype == pl.Int32
    assert world._rows["things"]["n"].to_list() == [1, 50_000, 3]
    world.update("things", pl.DataFrame({"thing_id": [1], "n": [2]}))  # a small value does not narrow it again
    assert world._rows["things"]["n"].dtype == pl.Int32
    world.update("things", pl.DataFrame({"thing_id": [3], "n": [2**40]}))
    assert world._rows["things"]["n"].dtype == pl.Int64
    assert world._rows["things"]["n"].to_list() == [2, 50_000, 2**40]


def test_a_label_column_is_an_enum_and_a_new_label_extends_it(world):
    tag = world._rows["things"]["tag"]
    assert tag.dtype == pl.Enum(["a", "b", "c"])
    world.update("things", pl.DataFrame({"thing_id": [2], "tag": ["z"]}))  # a label the column does not list
    assert world._rows["things"]["tag"].dtype == pl.Enum(["a", "b", "c", "z"])
    assert world._rows["things"]["tag"].to_list() == ["a", "z", "c"]
    world.add("things", pl.DataFrame({"thing_id": [9], "n": [9], "x": [0.0], "tag": ["q"]}))  # and so does a new row
    assert world._rows["things"]["tag"].to_list() == ["a", "z", "c", "q"]
    assert world._rows["things"]["tag"].dtype == pl.Enum(["a", "b", "c", "z", "q"])


def test_a_derived_label_is_an_enum_too_and_labels_compare_as_text(world):
    world.decl.entities["things"].derived["kind"] = "where(n > 1, 'many', 'one')"
    kind = world.snapshot().table("things")["kind"]
    assert kind.dtype == pl.Enum(["many", "one"]) and kind.to_list() == ["one", "many", "many"]


def test_a_column_with_no_values_yet_takes_its_type_from_its_first_values(world):
    world.add("things", pl.DataFrame({"thing_id": [4, 5], "n": [None, None], "x": [1.0, 2.0], "tag": ["a", "b"]}))
    world.update("things", pl.DataFrame({"thing_id": [4], "n": [7]}))
    assert world._rows["things"]["n"].dtype == pl.Int8


def test_a_weight_of_one_everywhere_is_not_stored_and_another_weight_is(world):
    assert "weight" not in world._rows["things"].columns
    assert world.snapshot().raw("things")["weight"].to_list() == [1.0, 1.0, 1.0]  # made where it is read
    world.add("things", pl.DataFrame({"thing_id": [4], "n": [4], "x": [0.0], "tag": ["d"], "weight": [2.5]}))
    assert world._rows["things"]["weight"].to_list() == [1.0, 1.0, 1.0, 2.5]  # one real column, for every row
    world.update("things", pl.DataFrame({"thing_id": [1], "weight": [3.0]}))
    assert world._rows["things"]["weight"].to_list() == [3.0, 1.0, 1.0, 2.5]


def test_save_and_load_round_trip_the_stored_types(world, tmp_path):
    world.save(tmp_path / "w")
    back = World.load(tmp_path / "w", world.decl)
    assert back._rows["things"].equals(world._rows["things"])
    assert back._rows["things"]["n"].dtype == pl.Int8
    assert back._rows["things"]["tag"].dtype == pl.Enum(["a", "b", "c"])


# ===================================================================== a chain
def test_a_chain_keeps_the_last_position_of_each_key():
    c = Chain()
    assert c.get([5, 9]).tolist() == [0, 0]
    c.update([9, 5, 7], [1, 2, 3], [90, 50, 70])
    c.update([5, 5], [8, 6], [51, 52])  # a key twice: the last stands
    assert c.choosers.tolist() == [52, 70, 90]  # who made each last choice, by the chain's key
    assert c.get([5, 7, 9, 11]).tolist() == [6, 3, 1, 0]
    assert c.copy() == c and len(c) == 3
    c.clear()
    assert len(c) == 0


# ===================================================================== a project
ENTITIES = """
entities:
  persons: {key: person_id, attrs: [age], derived: {age100: age * 100}}
"""

MODEL = """
model: go
unit: persons
alternatives: [stay, go]
prepare:
  derived:
    a100: age * 100
  python: steps.double
  adds: [d100]
attributes:
  go: {is_go: 1}
utilities:
  - is_go * (chooser.age * 100 - 3500)
coefficients: coef.csv
"""

STEPS = '''
import polars as pl

def double(step, persons):
    """A python step does arithmetic on what it is given."""
    assert persons["age"].dtype == pl.Int64
    return persons.select("person_id", d100=pl.col("age") * 100)
'''

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "age": [40, 41, 9, 30]}))
"""


def test_a_spec_term_a_derived_formula_a_prepare_formula_and_a_python_step_compute_in_64_bits(tmp_path):
    models = {"go.yaml": MODEL, "coef.csv": "name,index,value,note\n"}
    write_project(tmp_path, DATA, ENTITIES, "  - model: models/go.yaml\n    as: going\n", models, code=STEPS)
    cg = choicegraph.open(tmp_path)
    assert cg.world._rows["persons"]["age"].dtype == pl.Int8
    cg.simulate()
    persons = cg.view("persons").sort("person_id")
    assert persons["age"].dtype == pl.Int64  # a step is given 64-bit columns
    assert persons["age100"].to_list() == [4000, 4100, 900, 3000]
    # age * 100 - 3500 is above 0 for the first two, which an Int8 would wrap around
    assert persons["going"].to_list() == ["go", "go", "stay", "stay"]
    assert not np.isin(["a100", "d100"], persons.columns).any()


def test_a_formula_of_a_large_unsigned_id_and_a_count_is_read(tmp_path):
    data = f"""
import polars as pl

def build(world, **_):
    ids = pl.Series([{PAST}, 2**62 + 1, 7], dtype=pl.UInt64)
    world.add("persons", pl.DataFrame({{"person_id": [1, 2, 3], "cell": ids, "n": [1, 2, 3]}}))
"""
    entities = "entities:\n  persons: {key: person_id, attrs: [cell, n], derived: {next: cell + n}}\n"
    spec = """
model: go
unit: persons
alternatives: [stay, go]
coefficients: coef.csv
prepare: {derived: {after: cell + n, least: "min(cell, n)"}}
utilities:
  - p.b[alt] * (chooser.after == chooser.next) * (chooser.least - 2.5)
"""
    models = {"go.yaml": spec, "coef.csv": "name,index,value,stay,go\nb,,,,100\n"}
    write_project(tmp_path, data, entities, "  - model: models/go.yaml\n    as: going\n", models)
    cg = choicegraph.open(tmp_path)
    cg.simulate()
    persons = cg.view("persons")
    assert persons["next"].to_numpy()[2] == 10
    assert persons["going"].to_list() == ["stay", "stay", "go"]
