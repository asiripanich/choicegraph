"""world.sample: a run on some of an input table's rows, and od_matrices scaled back up."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.project import load
from choicegraph.errors import DataError, SpecError
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: []}
  households: {key: household_id, attrs: []}
  persons:
    key: person_id
    attrs: []
    links: {household: {to: households}}
  trips:
    key: trip_id
    attrs: [origin, destination]
    links: {person: {to: persons}}
  trucks: {key: truck_id, attrs: [origin, destination]}
"""
DATA = """
import numpy as np
import polars as pl
from choicegraph.data import Skims

N = 400

def build(world, households=None, flip=False, **_):
    world.use_skims(Skims(np.array([1, 2]), {"T": np.ones((2, 2))}))
    world.add("zones", pl.DataFrame({"zone_id": [1, 2]}))
    hh = pl.DataFrame({"household_id": np.arange(1, N + 1)})
    hh = world.sample("households", hh.reverse() if flip else hh, households)
    ids = hh["household_id"].to_numpy()
    world.add("households", hh)
    world.add("persons", pl.DataFrame({"person_id": ids}))
    world.link("persons.household", ids, ids)
    world.add("trips", pl.DataFrame({"trip_id": ids, "origin": 1, "destination": 2}))
    world.link("trips.person", ids, ids)
    world.add("trucks", pl.DataFrame({"truck_id": [1, 2, 3], "origin": 1, "destination": 2}))
"""
OD = "{name: %s, from: %s, origin: origin, destination: destination, classes: {all: {}}%s}"


def project(tmp_path, seed=1, expand=""):
    matrices = [OD % ("people", "trips", expand), OD % ("freight", "trucks", "")]
    steps = "".join(f"  - od_matrices: {s}\n" for s in matrices)
    return write_project(tmp_path, DATA, ENTITIES, steps, project=f"seed: {seed}\n", package="base")


def ids(cg):
    return set(cg.view("households")["household_id"].to_list())


def test_a_sample_is_random_follows_the_seed_and_grows(tmp_path):
    proj = project(tmp_path)
    some = ids(choicegraph.open(proj, options={"households": 40}))
    assert len(some) == 40 and some != set(range(1, 41))
    assert some == ids(
        choicegraph.open(proj, options={"households": 40, "flip": True})
    )  # the file's order doesn't matter
    assert some < ids(choicegraph.open(proj, options={"households": "25%"}))
    assert some != ids(choicegraph.open(project(tmp_path, seed=2), options={"households": 40}))


def test_every_row_has_the_same_chance(tmp_path):
    proj = project(tmp_path)
    hits = np.zeros(401)
    for seed in range(60):
        hits[list(ids(choicegraph.open(project(tmp_path, seed=seed), options={"households": 100})))] += 1
    assert proj and hits[0] == 0
    halves = hits[1:201].sum(), hits[201:].sum()  # 3000 each, give or take 4 standard errors
    assert abs(halves[0] - 3000) < 4 * np.sqrt(6000 * 0.25)


def test_matrices_of_linked_tables_are_scaled_up(tmp_path):
    cg = choicegraph.open(project(tmp_path), options={"households": 40})
    cg.run_package("base")
    assert cg.sample_rate("trips") == 0.1 and cg.sample_rate("trucks") == 1
    assert cg._matrices["people"].total() == pytest.approx(400)
    assert cg._matrices["freight"].total() == 3  # trucks have no household
    assert load(cg.save(tmp_path / "out")).sample_rate("trips") == 0.1


@pytest.mark.parametrize(
    "households, expand, trips", [(40, ", expand: false", 40), (None, "", 400), ("[7, 9]", "", 2), (1000, "", 400)]
)
def test_what_is_not_scaled(tmp_path, households, expand, trips):
    cg = choicegraph.open(project(tmp_path, expand=expand), options={"households": households})
    cg.run_package("base")
    assert cg._matrices["people"].total() == trips


def test_ids_are_the_rows_asked_for(tmp_path):
    assert ids(choicegraph.open(project(tmp_path), options={"households": [9, 7]})) == {7, 9}


def test_the_runs_sample_is_drawn_for_a_data_function_that_knows_nothing_of_it(tmp_path):
    proj = project(tmp_path)
    cg = choicegraph.open(proj, sample=40)
    assert ids(cg) == ids(choicegraph.open(proj, options={"households": 40}))
    assert cg.view("persons").height == cg.view("trips").height == 40 and cg.sample_rate("trips") == 0.1
    both = choicegraph.open(proj, sample="50%", options={"households": 40})  # half of what the function kept
    assert len(ids(both)) == 20 and ids(both) < ids(cg) and both.sample_rate("trips") == 0.05
    assert ids(choicegraph.open(proj, sample=[9, 7])) == {7, 9}
    assert len(ids(choicegraph.open(proj, sample="all"))) == 400


@pytest.mark.parametrize("bad", [0, -5, True, "0%", "200%", "a few", [], [1.5], 2.5])
def test_settings_that_are_not_a_sample_are_refused(tmp_path, bad):
    with pytest.raises(DataError, match="sample of households"):
        choicegraph.open(project(tmp_path), options={"households": bad})


def test_an_unknown_id_is_refused(tmp_path):
    with pytest.raises(DataError, match=r"no household_id \[999\]"):
        choicegraph.open(project(tmp_path), options={"households": [1, 999]})


def test_expand_is_true_or_false(tmp_path):
    with pytest.raises(SpecError, match="expand: is true or false"):
        choicegraph.open(project(tmp_path, expand=", expand: 10"))


def test_keys_need_not_be_sorted_or_start_at_one():
    from choicegraph.core.packages.decl import Declarations, EntityDecl
    from choicegraph.core.world.store import World

    world = World(Declarations(entities={"households": EntityDecl("households", "hh")}))
    df = pl.DataFrame({"hh": [900, 5, 70, 41]})
    got = world.sample("households", df, 3)["hh"].to_list()
    assert len(got) == 3 and got == [k for k in df["hh"].to_list() if k in got]  # in the order of df
