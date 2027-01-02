"""ActivitySim parity: tour mode choice probabilities match ActivitySim's to 2.5e-7.

Measured on the 9,103 tours of ``x1`` (2026-12-15): the largest difference is 1.8e-7 with
the skims in a float32 skim store and also in a float64 one, so float32 storage costs
nothing here. The README reports up to 2.3e-7 on the larger populations.

Needs the benchmark inputs, which are not in the repository (see
benchmarks/activitysim/README.md, "Getting the data"). Point CHOICEGRAPH_BENCH_DATA at
the folder holding ``x1/`` and ``skims_stm/`` (a skim store, made by
``scripts/make_skim_store.py``) and run with ``--runbenchmark``.
"""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

pytestmark = pytest.mark.benchmark

BENCH = Path(__file__).resolve().parents[1] / "benchmarks" / "activitysim"


def test_tour_mode_probabilities_match_activitysim(tmp_path):
    data = os.environ.get("CHOICEGRAPH_BENCH_DATA")
    if not data or not (Path(data) / "x1" / "asim_probs.parquet").exists():
        pytest.skip("set CHOICEGRAPH_BENCH_DATA to the folder with x1/ and skims_stm/")
    data = Path(data)
    out = tmp_path / "probs.parquet"
    subprocess.run(
        [
            sys.executable,
            str(BENCH / "scripts" / "run_lite_choicegraph.py"),
            str(data / "x1"),
            str(data / "skims_stm"),
            str(BENCH / "choicegraph_spec" / "tour_mode_mtc_lite.yaml"),
            "--probs",
            str(out),
        ],
        check=True,
        cwd=BENCH,
        capture_output=True,
    )
    asim, ours = pl.read_parquet(data / "x1" / "asim_probs.parquet"), pl.read_parquet(out)
    alts = [c for c in asim.columns if c != "tour_id"]
    m = asim.join(ours, on="tour_id", suffix="_cg", how="inner")
    assert m.height == asim.height == ours.height
    diff = np.abs(np.column_stack([m[c] - m[c + "_cg"] for c in alts]))
    assert diff.max() < 2.5e-7, f"max abs difference {diff.max():.2e}"
