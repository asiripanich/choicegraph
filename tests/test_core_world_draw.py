"""world.draw: keyed random numbers for an input adapter, set by the project's seed."""
import numpy as np

import choicegraph

DATA = '''
import polars as pl

def build(world, year, keys=(1, 2, 3, 4), **_):
    keys = list(keys)
    world.add("persons", pl.DataFrame({"person_id": keys, "luck": world.draw("luck", keys)}), year)
'''


def make(tmp_path, seed):
    pkg = tmp_path / "packages" / "base"
    pkg.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(f"packages: [base]\nbase_year: 2025\nseed: {seed}\n"
                                           "data: data.py:build\nrun: {base: [base]}\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text("entities:\n  persons: {key: person_id, attrs: [luck]}\n")
    (pkg / "package.yaml").write_text("package: base\nsteps: []\n")
    return tmp_path


def luck(project):
    return dict(project.world.snapshot(2025).table("persons").select("person_id", "luck").iter_rows())


def test_draws_follow_the_seed_and_each_key(tmp_path):
    a = luck(choicegraph.open(make(tmp_path / "a", 1)))
    again = luck(choicegraph.open(make(tmp_path / "b", 1)))
    other = luck(choicegraph.open(make(tmp_path / "c", 2)))
    fewer = luck(choicegraph.open(make(tmp_path / "d", 1), keys=(2, 4)))
    assert a == again
    assert all(a[k] != other[k] for k in a)
    assert fewer == {2: a[2], 4: a[4]}                # other rows do not move anyone's draw
    assert all(0 < v < 1 for v in a.values()) and len(set(np.round(list(a.values()), 12))) == 4
