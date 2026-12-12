"""The ActivitySim prototype_mtc example in examples/activitysim_mtc.

Default tier: a few of the committed specs parse and compile (under a second).
slow: every committed spec compiles (about 5 s).
benchmark: needs ActivitySim's example data (examples/activitysim_mtc/fetch_activitysim.sh,
or ASIM_EXAMPLE pointing at a prototype_mtc folder). Rebuilding the specs from ActivitySim's
configs gives the committed specs, and the whole chain runs on a 200-household sample
(about 10 s). The full parity check is a script, not a test: see the example's README.
"""

import os
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest

from choicegraph import compile_model, load_spec
from choicegraph.joint import compile_joint, load_joint_spec

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "activitysim_mtc"
SPECS = EXAMPLE / "specs"
JOINT = {"cdap": ("cdap_indiv", "cdap_extra"), "joint_tour_participation_joint": ("joint_tour_participation", None)}


def _compile(name):
    if name in JOINT:
        member, overflow = JOINT[name]
        return compile_joint(
            load_joint_spec(SPECS / f"{name}.yaml"),
            compile_model(load_spec(SPECS / f"{member}.yaml")),
            **({"overflow": compile_model(load_spec(SPECS / f"{overflow}.yaml"))} if overflow else {}),
        )
    return compile_model(load_spec(SPECS / f"{name}.yaml"))


@pytest.mark.parametrize("name", ["auto_ownership", "free_parking", "cdap"])
def test_some_example_specs_compile(name):
    _compile(name)


@pytest.mark.slow
def test_every_example_spec_compiles():
    names = sorted(p.stem for p in SPECS.glob("*.yaml"))
    assert len(names) > 40
    for name in names:
        _compile(name)


def _asim_example() -> Path:
    ex = Path(os.environ.get("ASIM_EXAMPLE", EXAMPLE / "activitysim" / "prototype_mtc"))
    if not (ex / "configs").is_dir():
        pytest.skip("ActivitySim prototype_mtc not found: run examples/activitysim_mtc/fetch_activitysim.sh")
    return ex


def _env(**extra):
    path = os.pathsep.join([str(EXAMPLE), str(EXAMPLE.parents[1]), os.environ.get("PYTHONPATH", "")])
    return {**os.environ, "PYTHONPATH": path, "ASIM_EXAMPLE": str(_asim_example()), **extra}


@pytest.mark.benchmark
def test_rebuilt_specs_match_committed(tmp_path):
    subprocess.run(
        [sys.executable, "-m", "asim_mtc.chain", "build"],
        check=True,
        capture_output=True,
        env=_env(PORT_SPECS=str(tmp_path)),
    )
    committed = sorted(p.relative_to(SPECS) for p in SPECS.rglob("*") if p.is_file())
    rebuilt = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert rebuilt == committed
    changed = [str(p) for p in committed if (SPECS / p).read_bytes() != (tmp_path / p).read_bytes()]
    assert not changed, f"rebuilt specs differ: {changed}"


@pytest.mark.benchmark
def test_chain_runs_on_household_sample(tmp_path):
    subprocess.run(
        [sys.executable, "-m", "asim_mtc.chain", "run", "1", str(tmp_path), "--households", "200"],
        check=True,
        capture_output=True,
        env=_env(),
    )
    hh = pl.read_parquet(tmp_path / "final_households.parquet")
    persons = pl.read_parquet(tmp_path / "final_persons.parquet")
    tours = pl.read_parquet(tmp_path / "final_tours.parquet")
    trips = pl.read_parquet(tmp_path / "final_trips.parquet")
    assert hh.height == 200
    assert persons["household_id"].is_in(hh["household_id"].implode()).all()
    assert tours.height > 200 and trips.height > 2 * tours.height * 0.9
    assert trips["tour_id"].is_in(tours["tour_id"].implode()).all()
    assert tours["tour_id"].is_in(trips["tour_id"].implode()).all()
    assert trips["trip_mode"].null_count() == 0 and tours["tour_mode"].null_count() == 0
