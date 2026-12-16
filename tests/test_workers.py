"""A run on worker processes: each worker has its share of the households, and the run is the run of
one process (core.team, core.workers, core.merge)."""

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.core import workers
from choicegraph.core.matrices import Cells, OdMatrices
from choicegraph.core.merge import stack_frames
from choicegraph.core.project import load
from choicegraph.core.team import ALONE, Job, resolve, run_team
from choicegraph.core.store import World
from choicegraph.data import DataError
from citydata import copy_city

# ------------------------------------------------------------------ a tiny project with shadow prices
ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  households: {key: household_id}
  persons:
    key: person_id
    attrs: [seg]
    links:
      household: {to: households}
      work_zone: {to: zones}
"""

DATA = """
import polars as pl

def build(world, households=None, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}))
    n = 1000
    hh = pl.DataFrame({"household_id": list(range(1, n // 2 + 1))})
    hh = world.sample("households", hh, households)
    world.add("households", hh)
    persons = pl.DataFrame({"person_id": list(range(1, n + 1)), "seg": [1] * 600 + [2] * 400,
        "household_id": [(i + 1) // 2 for i in range(1, n + 1)]})
    persons = persons.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    world.add("persons", persons.drop("household_id"))
    world.link("persons.household", persons["person_id"], persons["household_id"])
"""

TARGET = "where(chooser.seg == 1, dest.jobs1, dest.jobs2)"
SPEC = f"""
model: workplace_location
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
sample: {{size: 4, spec: workplace_location_sample.yaml}}
shadow_price:
  segment: chooser.seg
  target: {TARGET}
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""
SAMPLE = SPEC.split("sample:")[0] + "alternatives: [zone]" + SPEC.split("alternatives: [zone]")[1]
SAMPLE = SAMPLE.replace("model: workplace_location\n", "model: workplace_location_sample\n").replace(
    "shadow_price:\n  segment: chooser.seg\n  target: " + TARGET + "\n", ""
)


def shadow_project(tmp_path, method):
    pkg = tmp_path / "packages" / "work"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [work]\nseed: 3\ndata: data.py:build\nrun: [work]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "workplace_location.yaml").write_text(SPEC)
    (pkg / "models" / "workplace_location_sample.yaml").write_text(SAMPLE)
    (pkg / "models" / "workplace_location.csv").write_text("name,index,value\npull,,1.5\n")
    step = "  - use: activitysim.workplace_location\n    spec: models/workplace_location.yaml\n"
    step += f"    with: {{shadow_pricing: {{method: {method}, max_iterations: 8, target_threshold: 0}}}}\n"
    (pkg / "package.yaml").write_text(f"package: work\nsteps:\n{step}")
    return tmp_path


def whole_run(project, out, **options):
    """The run of one process, saved to out."""
    cg = choicegraph.open(project, **options)
    cg.log.stream_to(out / "log")
    cg.simulate()
    cg.save(out)
    return load(out)


# ------------------------------------------------------------------ splitting the households
def test_every_household_goes_to_one_worker_and_the_shares_are_even():
    keys = np.arange(1, 10_001)
    worlds = []
    for rank in range(4):
        w = World.__new__(World)
        w.slice, w._streams = (rank, 4), choicegraph.core.store.RandomStreams(7)
        worlds.append(w.in_slice(keys))
    owners = np.sum(worlds, axis=0)
    assert (owners == 1).all()
    assert min(w.sum() for w in worlds) > 2300 and max(w.sum() for w in worlds) < 2700


def test_a_world_that_holds_everything_has_every_household():
    w = World.__new__(World)
    w.slice = None
    assert w.in_slice([5, 6, 7]).all()


# ------------------------------------------------------------------ putting parts together
def test_matrices_add_cell_by_cell():
    zones = np.array([1, 2, 3])
    a = OdMatrices("m", zones, {("car", "AM"): Cells(np.array([0, 4]), np.array([1.0, 2.0]))})
    b = OdMatrices(
        "m",
        zones,
        {
            ("car", "AM"): Cells(np.array([4, 8]), np.array([3.0, 4.0])),
            ("bus", "AM"): Cells(np.array([1]), np.array([5.0])),
        },
    )
    got = a.added([b])
    assert got.keys() == [("bus", "AM"), ("car", "AM")]
    assert got.sparse[("car", "AM")].cell.tolist() == [0, 4, 8]
    assert got.sparse[("car", "AM")].trips.tolist() == [1.0, 5.0, 4.0]
    assert got.total() == 15.0


def test_tables_stack_with_one_type_per_column():
    a = pl.DataFrame(
        {"id": [1, 2], "n": pl.Series([1, 2], dtype=pl.Int8), "label": pl.Series(["x", "y"], dtype=pl.Enum(["x", "y"]))}
    )
    b = pl.DataFrame(
        {
            "id": [3],
            "n": pl.Series([300], dtype=pl.Int16),
            "label": pl.Series(["z"], dtype=pl.Enum(["z"])),
            "weight": [2.0],
        }
    )
    got = stack_frames([a, b])
    assert got["n"].to_list() == [1, 2, 300] and got["n"].dtype == pl.Int16
    assert got["label"].to_list() == ["x", "y", "z"] and got["label"].dtype == pl.Enum(["x", "y", "z"])
    assert got["weight"].to_list() == [1.0, 1.0, 2.0]


def test_the_number_of_workers():
    assert resolve(None) == 1 and resolve("3") == 3 and resolve(2) == 2
    assert 1 <= resolve("auto") <= 4096
    assert resolve("auto", available=1) == 1
    with pytest.raises(DataError, match="a number or auto"):
        resolve("many")
    with pytest.raises(DataError, match="at least 1"):
        resolve(0)
    assert ALONE.sum("x", 4) == 4 and ALONE.gather("x", 4) == [4] and ALONE.once("x", lambda: 5) == 5


# ------------------------------------------------------------------ the team
def _talk(rank, size, job, team):
    total = team.sum("ranks", np.array([rank, 1.0]))
    everyone = team.gather("ranks", rank * 10)
    first = team.once("who", lambda: f"worker {rank} ran it")
    return total.tolist(), everyone, first, team.add_skipped(rank + 1)


def _odd_one_out(rank, size, job, team):
    team.sum("same" if rank else "different", 1)


def _stops(rank, size, job, team):
    if rank == 1:
        raise DataError("worker 1 found no work")
    team.sum("never", 1)


@pytest.mark.slow
def test_workers_share_sums_lists_and_one_workers_work(tmp_path):
    job = Job("p", None, "run", "micro", {}, str(tmp_path), None)
    got = run_team(3, job, _talk)
    assert [g[0] for g in got] == [[3.0, 3.0]] * 3
    assert [g[1] for g in got] == [[0, 10, 20]] * 3
    assert [g[2] for g in got] == ["worker 0 ran it"] * 3
    assert max(g[3] for g in got) == 6


@pytest.mark.slow
def test_a_failing_worker_stops_the_others_with_its_own_error(tmp_path):
    job = Job("p", None, "run", "micro", {}, str(tmp_path), None)
    with pytest.raises(DataError, match="worker 1 found no work"):
        run_team(3, job, _stops)


@pytest.mark.slow
def test_workers_that_make_different_calls_are_stopped(tmp_path):
    job = Job("p", None, "run", "micro", {}, str(tmp_path), None)
    with pytest.raises(RuntimeError, match="different calls"):
        run_team(2, job, _odd_one_out)


# ------------------------------------------------------------------ a run on workers is the run of one
@pytest.mark.slow
@pytest.mark.parametrize("method", ["ctramp", "daysim", "simulation"])
def test_shadow_prices_balance_over_every_workers_choosers(tmp_path, method):
    project = shadow_project(tmp_path / "project", method)
    one = whole_run(project, tmp_path / "one")
    outcome = workers.run(project, None, 3, out=tmp_path / "many", quiet=True)
    many = load(tmp_path / "many")
    assert outcome.rows == one.log.count() == 1000
    key = ["person_id"]
    assert_frame_equal(one.view("persons").sort(key), many.view("persons").sort(key))
    assert_frame_equal(
        one.log.choices("workplace_location").sort("key"), many.log.choices("workplace_location").sort("key")
    )
    # the prices are the whole run's: one table, the same
    prices = pl.read_parquet(tmp_path / "one" / "shadow_prices" / "workplace_location.parquet")
    got = pl.read_parquet(tmp_path / "many" / "shadow_prices" / "workplace_location.parquet")
    assert_frame_equal(prices, got)
