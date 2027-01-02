"""choicegraph where Numba does not exist, such as in a browser tab: NumPy computes everything, and the choices are the same."""

import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import day_project
from choicegraph.errors import DataError
from choicegraph.kernels import engine_used, when_to_use

# A Python that has no Numba, and in which nothing is too small for a kernel: a place that does not ask whether there is one fails
BLOCKED = """
import sys
sys.modules["numba"] = None
from choicegraph import data, destination_sampling, engine, random_draws, two_zone_skims
from choicegraph.cli import main
from choicegraph.core.result_tables import counting
data.PARALLEL_GATHER_MIN = two_zone_skims.PARALLEL_GATHER_MIN = engine.KERNEL_MIN_PAIRS = engine.UTILITY_KERNEL_MIN_CELLS = 0
random_draws.PARALLEL_PICK_MIN = destination_sampling.PARALLEL_PICK_MIN = counting.FEW = 0
sys.exit(main(sys.argv[1:]))
"""


def without_numba(*argv: object) -> str:
    """What a command prints there."""
    command = [sys.executable, "-c", BLOCKED, *map(str, argv)]
    done = subprocess.run(command, capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout + done.stderr


def choices(run: Path) -> dict[str, pl.DataFrame]:
    """The log of the choices, by model."""
    return {
        f.parent.name: pl.read_parquet(f).drop("run") for f in (run / "state" / "log" / "choices").rglob("*.parquet")
    }


@pytest.mark.slow
@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_a_run_without_numba_makes_the_same_choices(tmp_path, method):
    root = day_project.make(tmp_path, project=f"method: {method}\n")
    mine = day_project.run(root)
    said = without_numba("run", root, "--name", "plain")
    assert when_to_use.WITHOUT.split(",")[0] in said
    assert "kernel" not in pl.read_csv(root / "runs" / "plain" / "steps.csv")["engine"].drop_nulls().to_list()
    before, after = choices(mine), choices(root / "runs" / "plain")
    assert before and before.keys() == after.keys()
    for model, rows in before.items():
        assert_frame_equal(after[model], rows, rel_tol=1e-6)  # exact but for the last digits of a probability or logsum
    assert "plain beside base" in without_numba("compare", "plain", root)


def test_kernels_that_are_required_need_numba(monkeypatch):
    monkeypatch.setattr(engine_used, "NUMBA", False)
    with pytest.raises(DataError, match="Numba is not installed"), engine_used.collecting(require=True):
        pass
