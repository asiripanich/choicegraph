"""A model step prepares its choosers (prepare: formulas, a value read through a link, a python
function, a probabilities: lookup with a filter) one chunk at a time, and the choices are the same
for any chunk size."""

import sys

import polars as pl
import pytest

import choicegraph
from choicegraph.core import choice, extensions
from choicegraph.core.store import KeyIndex

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [cars]}
  persons:    {key: person_id, attrs: [age], links: {household: {to: households}}}
"""

GO = """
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
attributes:
  go: {is_go: 1}
utilities:
  - is_go * p.big * (chooser.lucky_adult + chooser.hh_cars - 1.5)
  - is_go * p.small * chooser.age
coefficients: coef.csv
"""

PURPOSE = """
model: purpose
unit: persons
prepare:
  derived:
    adult: age >= 18
probabilities:
  table: purpose.csv
  match: [adult]
  between: {age: [age_from, age_to]}
filter: chooser.age >= 18
"""

STEPS = '''
from pathlib import Path

import polars as pl

def luck(step, persons):
    """Odd person ids are lucky; writes down how many rows it was given."""
    with open(Path(__file__).with_name("calls.txt"), "a") as f:
        f.write(f"{persons.height}\\n")
    return persons.select("person_id", lucky=(pl.col("person_id") % 2).cast(pl.Int64))
'''

DATA = """
import polars as pl

def build(world, **_):
    n = 300
    world.add("households", pl.DataFrame({"hh_id": list(range(1, 61)), "cars": [i % 3 for i in range(60)]}))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1)), "age": [3 + i % 70 for i in range(n)]}))
    world.link("persons.household", list(range(1, n + 1)), [1 + i % 60 for i in range(n)])
"""

KINDS = """
import polars as pl
from choicegraph.core.extensions import Kind, never

SEEN = []


def keeping(step, model, compiled):
    result = step.run(model, compiled, keep=["lucky_adult", "hh_cars"])
    SEEN.append(result.kept)
    return result


def binding(step, model, compiled):
    for bound in step.model_chunks(compiled, model):
        SEEN.append(bound.choosers)
        bound.utilities()
    return step.run(model, compiled)


def handle(step, model, compiled):
    prepared = step.prepare(model)
    whole = prepared.run(compiled)
    again = prepared.run(compiled)  # a handle runs as often as a kind needs
    some = prepared.only([3, 4, 5, 77, 123]).run(compiled)
    pairs = lambda r: dict(zip(r.keys.tolist(), r.options.tolist(), strict=True))  # noqa: E731
    older = pl.DataFrame({"person_id": [1, 2, 3, 4, 5], "age": [90, 91, 92, 93, 94]})
    chunks = list(prepared.with_rows(prepared.rows.head(5)).row_chunks(1.0, replace=older))
    SEEN.append((pairs(whole), pairs(again), pairs(some), [c for c, _ in chunks], [d for _, d in chunks]))
    return whole


KINDS = {n: Kind(run=f, meets=never) for n, f in (("keeping", keeping), ("binding", binding), ("handle", handle))}
"""


def make(tmp_path, chunk=None, kind=None):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("data: data.py:build\nrun: [travel]\n")
    (tmp_path / "local.yaml").write_text("" if chunk is None else f"chunk_mb: {chunk}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "steps.py").write_text(STEPS)
    go = "  - model: models/go.yaml\n    as: going\n" + ("" if kind is None else f"    kind: prep.{kind}\n")
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n" + go + "  - model: models/purpose.yaml\n    as: purpose\n"
    )
    (pkg / "models" / "go.yaml").write_text(GO)
    (pkg / "models" / "purpose.yaml").write_text(PURPOSE)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nbig,*,2,\nsmall,*,-0.05,\n")
    (pkg / "models" / "purpose.csv").write_text("adult,age_from,age_to,work,shop\nTrue,18,40,3,1\nTrue,41,120,1,3\n")
    return tmp_path


def _run(root):
    cg = choicegraph.open(root)
    cg.run_package("travel")
    return cg


def _chunks(monkeypatch):
    seen: list[int] = []
    concat = choice._concat_results
    monkeypatch.setattr(choice, "_concat_results", lambda parts: (seen.append(len(parts)), concat(parts))[1])
    return seen


def test_choices_do_not_depend_on_chunk_size(tmp_path, monkeypatch):
    whole = _run(make(tmp_path / "whole")).view("persons").sort("person_id")
    seen = _chunks(monkeypatch)
    cg = _run(make(tmp_path / "small", chunk=0.003))
    small = cg.view("persons").sort("person_id")
    assert seen and min(seen) > 10  # both models ran in many chunks
    assert small.equals(whole)
    assert whole["going"].n_unique() == 2 and whole["purpose"].n_unique() == 3  # stay/go; work, shop and no row
    # the python function ran once per step, for every row, whatever the chunks
    assert (tmp_path / "small" / "packages" / "travel" / "calls.txt").read_text().split() == ["300"]


@pytest.fixture
def kinds(tmp_path, monkeypatch):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "prep_kinds.py").write_text(KINDS)
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(extensions, "modules", lambda: {"prep": "prep_kinds"})
    yield
    sys.modules.pop("prep_kinds", None)


def test_a_kind_keeps_prepare_columns_and_binds_prepared_chunks(tmp_path, kinds):
    cg = _run(make(tmp_path, chunk=0.003, kind="keeping"))
    kept = sys.modules["prep_kinds"].SEEN[-1]
    assert isinstance(kept, pl.DataFrame) and kept.columns == ["person_id", "lucky_adult", "hh_cars"]
    persons = cg.view("persons").sort("person_id")
    assert kept["person_id"].to_list() == persons["person_id"].to_list()
    adult = persons["age"] >= 18
    lucky = persons["person_id"] % 2
    assert kept["lucky_adult"].to_list() == (lucky * adult.cast(pl.Int64)).to_list()
    assert kept["hh_cars"].to_list() == [(i % 60) % 3 for i in range(300)]

    sys.modules["prep_kinds"].SEEN.clear()
    _run(make(tmp_path / "again", chunk=0.003, kind="binding"))
    chunks = sys.modules["prep_kinds"].SEEN
    assert len(chunks) > 10 and sum(c.height for c in chunks) == 300
    assert all({"lucky", "adult", "hh_cars", "lucky_adult"} <= set(c.columns) for c in chunks)


@pytest.mark.parametrize(
    "ids", [[5, 3, 4, 1, 2], [10, 5_000_000, 70, 3, 99]]
)  # near-consecutive: an array; sparse: a search
def test_a_key_index_gives_what_a_left_join_gives(ids):
    table = pl.DataFrame({"id": ids, "v": [1, 2, 3, 4, 5], "label": ["a", "b", "c", "d", "e"]})
    keys = pl.Series("k", [ids[2], None, 12345678, ids[0], ids[2], -1], dtype=pl.Int64)
    index = KeyIndex(table, "id")
    joined = pl.DataFrame({"id": keys}).join(table, on="id", how="left", maintain_order="left")
    assert index.values(table["v"], keys).to_list() == joined["v"].to_list()
    assert index.values(table["label"], keys).to_list() == joined["label"].to_list()
    assert index.values(table["v"], keys.slice(1, 1)).to_list() == [None]  # nothing found


def test_a_handle_runs_often_on_all_rows_or_some_and_replaces_a_prepared_column(tmp_path, kinds):
    _run(make(tmp_path, chunk=0.003, kind="handle"))
    whole, again, some, chunks, contexts = sys.modules["prep_kinds"].SEEN[-1]
    assert len(whole) == 300 and again == whole
    assert sorted(some) == [3, 4, 5, 77, 123] and all(whole[k] == v for k, v in some.items())  # draws are keyed
    got = pl.concat(chunks).sort("person_id")  # five rows in chunks, a column replaced after prepare:
    assert got["person_id"].to_list() == [1, 2, 3, 4, 5]
    assert got["age"].to_list() == [90, 91, 92, 93, 94]
    assert got["adult"].to_list() == [False] * 5  # derived from the ages of 3 to 7, before the replacement
    assert all(c.table("persons").height == h.height for c, h in zip(contexts, chunks, strict=True))


PATHS_ENTITIES = """
entities:
  households: {key: hh_id, attrs: [cars, income]}
  persons:    {key: person_id, attrs: [age, works], links: {household: {to: households}}}
  tours:      {key: tour_id, attrs: [stops], links: {person: {to: persons}}}
"""

PATHS_DATA = """
import polars as pl

def build(world, **_):
    hh = [7, 900_000_000, 12, 55]  # far apart: found by a search, not read off an array
    people = [10, 4_000_000_000, 30, 77, 5]
    world.add("households", pl.DataFrame({"hh_id": hh, "cars": [0, 1, 2, 3], "income": [1.5, 2.5, None, 4.5]}))
    world.add("persons", pl.DataFrame({"person_id": people, "age": [30, 40, 50, 60, 70], "works": [True, False] * 2 + [True]}))
    world.add("tours", pl.DataFrame({"tour_id": list(range(1, 9)), "stops": [0, 1, 2, 3, 0, 1, 2, 3]}))
    world.link("persons.household", people[:4], [55, 7, 7, 900_000_000])  # the last person has no household
    world.link("tours.person", [1, 2, 3, 4, 5, 6], [77, 5, 10, 10, 4_000_000_000, 30])  # two tours have no person
"""


def test_several_link_paths_of_a_chunk_are_what_each_gives_alone(tmp_path, monkeypatch):
    pkg = tmp_path / "packages" / "travel"
    pkg.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("run: [travel]\ndata: data.py:build\n")
    (tmp_path / "data.py").write_text(PATHS_DATA)
    (pkg / "entities.yaml").write_text(PATHS_ENTITIES)
    (pkg / "package.yaml").write_text("package: travel\nsteps: []\n")
    snap = choicegraph.open(tmp_path).world.snapshot()
    df = snap.columns("tours", {"stops"}).sort("tour_id", descending=True).slice(1, 6)  # a chunk, in its own order
    paths = ["person.age", "person.household.income", "person.works", "person.household.cars", "stops"]
    searched = []
    positions = KeyIndex.positions
    monkeypatch.setattr(KeyIndex, "positions", lambda self, keys: (searched.append(self), positions(self, keys))[1])
    got = snap.paths_values("tours", df, paths, None, {})
    assert len(searched) == 3  # the tours' own rows, their persons and those persons' households: once each
    assert [s.name for s in got] == paths
    for path, series in zip(paths, got, strict=True):
        alone = snap.path_values("tours", df, path)  # by joins
        assert series.dtype == alone.dtype and series.to_list() == alone.to_list(), path
        assert series.to_list() == snap.path_values("tours", df, path, None, {}).to_list(), path
    # tours 7 to 2: no person, persons 30, 4,000,000,000, 10 and 10, and person 5, who has no household
    assert got[1].to_list() == [None, 1.5, 1.5, 4.5, 4.5, None]
