"""A model step prepares its choosers (prepare: formulas, a value read through a link, a python
function, a probabilities: lookup with a filter) one chunk at a time, and the choices are the same
for any chunk size."""

import sys

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.packages import extensions
from choicegraph.data import DataContext
from citydata import chunk_counts
from projects import write_project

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
from choicegraph.core.packages.extensions import Kind, never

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
    go = "  - model: models/go.yaml\n    as: going\n" + ("" if kind is None else f"    kind: prep.{kind}\n")
    models = {
        "go.yaml": GO,
        "purpose.yaml": PURPOSE,
        "coef.csv": "name,index,value,note\nbig,*,2,\nsmall,*,-0.05,\n",
        "purpose.csv": "adult,age_from,age_to,work,shop\nTrue,18,40,3,1\nTrue,41,120,1,3\n",
    }
    steps = go + "  - model: models/purpose.yaml\n    as: purpose\n"
    write_project(tmp_path, DATA, ENTITIES, steps, models, code=STEPS)
    (tmp_path / "local.yaml").write_text("" if chunk is None else f"chunk_mb: {chunk}\n")
    return tmp_path


def _run(root):
    cg = choicegraph.open(root)
    cg.run_package("travel")
    return cg


def test_choices_do_not_depend_on_chunk_size(tmp_path, monkeypatch):
    whole = _run(make(tmp_path / "whole")).view("persons").sort("person_id")
    seen = chunk_counts(monkeypatch)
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
  persons:    {key: person_id, attrs: [age, works], links: {household: {to: households, missing: ok}}}
  tours:      {key: tour_id, attrs: [stops], links: {person: {to: persons, missing: ok}}}
"""

PATHS_DATA = """
import polars as pl

def build(world, **_):
    hh, people = {ids}
    world.add("households", pl.DataFrame({{"hh_id": hh, "cars": [0, 1, 2, 3], "income": [1.5, 2.5, None, 4.5]}}))
    world.add("persons", pl.DataFrame({{"person_id": people, "age": [30, 40, 50, 60, 70], "works": [True, False] * 2 + [True]}}))
    world.add("tours", pl.DataFrame({{"tour_id": list(range(1, 9)), "stops": [0, 1, 2, 3, 0, 1, 2, 3]}}))
    a, b, c, d, e = people  # the last person has no household, and tours 7 and 8 have no person
    world.link("persons.household", [a, b, c, d], [hh[3], hh[0], hh[0], hh[1]])
    world.link("tours.person", [1, 2, 3, 4, 5, 6], [d, e, a, a, b, c])
"""


@pytest.mark.parametrize(
    "ids", ["[7, 9, 12, 5], [10, 4, 30, 7, 5]", "[7, 900_000_000, 12, 55], [10, 4_000_000_000, 30, 77, 5]"]
)  # near each other: read off an array; far apart: found by a search
def test_link_paths_of_a_chunk_of_rows_in_their_own_order(tmp_path, ids):
    write_project(tmp_path, PATHS_DATA.format(ids=ids), PATHS_ENTITIES)
    snap = choicegraph.open(tmp_path).world.snapshot()
    df = snap.columns("tours", {"stops"}).sort("tour_id", descending=True).slice(1, 6)  # tours 7 to 2
    want = {
        "person.age": [None, 50, 40, 30, 30, 70],
        "person.household.income": [None, 1.5, 1.5, 4.5, 4.5, None],
        "person.works": [None, True, False, True, True, True],
        "person.household.cars": [None, 0, 0, 3, 3, None],
        "stops": [2, 1, 0, 3, 2, 1],
    }
    got = snap.path_values("tours", df, want)
    assert {path: series.to_list() for path, series in got.items()} == want
    assert [series.name for series in got.values()] == list(want)
    assert got["person.household.cars"].dtype == snap.table("households")["cars"].dtype

    for rows in (slice(2, None), slice(None, None, -1), slice(None)):

        def table(name, rows=rows):  # as a step hands it in: with a column of its own, and maybe other rows
            return snap.table(name).with_columns(half=pl.col("age") / 2)[rows]

        there = set(table("persons")["person_id"])
        halves = snap.path_values("tours", df, ["person.half", "person.age"], table)
        ages = [age if person in there else None for person, age in zip(df["person"], want["person.age"], strict=True)]
        assert halves["person.half"].to_list() == [None if age is None else age / 2 for age in ages]
        assert halves["person.age"].to_list() == want["person.age"]


# ------------------------------------------------------------------ links and zones that lead back to the choosers' table
FRIENDS_DATA = """
import numpy as np
import polars as pl

def build(world, **_):
    k = np.arange(1, 301)
    world.add("persons", pl.DataFrame({"person_id": k, "age": k * 37 % 80}))
    world.link("persons.friend", k, k % 300 + 1)
"""
FRIENDS_ENTITIES = """
entities:
  persons: {key: person_id, attrs: [age], links: {friend: {to: persons}}, derived: {friend_age: friend.age}}
"""
VISIT = """
model: visit
unit: persons
filter: chooser.age > 9
coefficients: c.csv
alternatives: [yes_, no_]
attributes: {yes_: {is_y: 1}}
utilities:
  - is_y * p.b * (AGE > 40)
"""
TWINS_DATA = """
import numpy as np
import polars as pl

def build(world, **_):
    k = np.arange(1, 301)
    world.add("zones", pl.DataFrame({"zone_id": k, "jobs": (k * 37 % 101).astype(float)}))
"""
TWINS = """
model: twin
unit: zones
coefficients: c.csv
alternatives: [zone]
alternatives_from: zones
prepare: {derived: {half: jobs / 2}}
utilities:
  - p.b * dest.half
"""


def _open(root, data, entities, spec, chunk_mb):
    """One model run on a tiny project, in chunks of at most chunk_mb."""
    models = {"m.yaml": spec, "c.csv": "name,index,value\nb,,0.1\n"}
    write_project(root, data, entities, "  - model: models/m.yaml\n", models)
    (root / "local.yaml").write_text(f"chunk_mb: {chunk_mb}\n")
    cg = choicegraph.open(root)
    cg.run_package("travel")
    return cg


@pytest.mark.parametrize("chunk_mb", [100, 0.005])
def test_a_link_back_to_the_choosers_table_finds_every_row(tmp_path, chunk_mb):
    """A person's friend is seldom in the person's chunk, or passes the filter."""
    stored = _open(tmp_path / "a", FRIENDS_DATA, FRIENDS_ENTITIES, VISIT.replace("AGE", "chooser.friend_age"), 100)
    linked = _open(tmp_path / "b", FRIENDS_DATA, FRIENDS_ENTITIES, VISIT.replace("AGE", "friend.age"), chunk_mb)
    want, got = (cg.log.choices().sort("key").drop("run") for cg in (stored, linked))
    assert 200 < got.height < 300 and got.equals(want)
    who = got["key"][100]
    terms = [cg.explain("visit", key=who).terms for cg in (stored, linked)]  # binds that person alone
    assert terms[0].height and terms[1].equals(terms[0])


@pytest.mark.parametrize("chunk_mb", [100, 0.05])
def test_zones_that_choose_among_the_zones_see_them_all_in_every_chunk(tmp_path, chunk_mb):
    cg = _open(tmp_path, TWINS_DATA, "entities:\n  zones: {key: zone_id, attrs: [jobs]}\n", TWINS, chunk_mb)
    jobs = cg.view("zones")["jobs"].to_numpy()
    logsums = cg.log.choices()["logsum"].to_numpy()
    assert len(logsums) == 300 and np.allclose(logsums, np.log(np.exp(0.05 * jobs).sum()), rtol=1e-5)


def test_other_rows_of_the_choosers_leave_what_their_links_lead_to():
    persons = pl.DataFrame({"id": [1, 2, 3], "friend": [3, 1, 2], "age": [10, 20, 30]})
    zones = pl.DataFrame({"zone": [1, 2]})
    ctx = DataContext(
        {"persons": persons[:1], "zones": zones},
        {"persons": "id", "zones": "zone"},
        {"friend": ("persons", "friend")},
        whole={"persons": persons},
    )
    other = ctx.with_choosers("persons", persons[1:])
    assert other.table("persons").height == 2 and other.related(persons[1:], "friend", "age").tolist() == [10, 20]
    old = persons.with_columns(pl.col("age") + 50)  # a table put in its place is what the links lead to from then on
    assert ctx.with_table("persons", old).related(persons, "friend", "age").tolist() == [80, 60, 70]
