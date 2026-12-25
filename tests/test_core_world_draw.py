"""world.draw: keyed random numbers for an input adapter, set by the project's seed."""

import numpy as np

import choicegraph
from projects import write_project

DATA = """
import polars as pl

def build(world, keys=(1, 2, 3, 4), **_):
    keys = list(keys)
    world.add("persons", pl.DataFrame({"person_id": keys, "luck": world.draw("luck", keys)}))
"""


def make(tmp_path, seed):
    entities = "entities:\n  persons: {key: person_id, attrs: [luck]}\n"
    return write_project(tmp_path, DATA, entities, project=f"seed: {seed}\n")


def luck(project):
    return dict(project.world.snapshot().table("persons").select("person_id", "luck").iter_rows())


def test_draws_follow_the_seed_and_each_key(tmp_path):
    a = luck(choicegraph.open(make(tmp_path / "a", 1)))
    again = luck(choicegraph.open(make(tmp_path / "b", 1)))
    other = luck(choicegraph.open(make(tmp_path / "c", 2)))
    fewer = luck(choicegraph.open(make(tmp_path / "d", 1), options={"keys": (2, 4)}))
    assert a == again
    assert all(a[k] != other[k] for k in a)
    assert fewer == {2: a[2], 4: a[4]}  # other rows do not move anyone's draw
    assert all(0 < v < 1 for v in a.values()) and len(set(np.round(list(a.values()), 12))) == 4
