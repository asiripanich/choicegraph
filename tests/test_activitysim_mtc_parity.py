"""Parity tooling of the ActivitySim example (examples/activitysim_mtc/asim_mtc).

Default tier: the pass rule and the segmenting on tiny tables. The full parity run is
`python -m asim_mtc.parity` (about 2 minutes plus ActivitySim's reference runs); the test
that runs it on 3 seeds needs both --runslow and --runbenchmark.
"""

import os
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "activitysim_mtc"
sys.path.insert(0, str(EXAMPLE))

from asim_mtc import compare, fractional  # noqa: E402


def _runs(values, kind="share", source="x"):
    return pl.DataFrame(
        {
            "section": "s",
            "metric": "m",
            "kind": kind,
            "value": values,
            "run": list(range(len(values))),
            "source": source,
        }
    )


def test_noise_level_difference_passes():
    res = compare.compare(_runs([0.50, 0.52, 0.48]), _runs([0.51, 0.49, 0.50, 0.52]))
    assert res["verdict"].to_list() == ["pass"]


def test_significant_but_small_share_difference_passes_on_tolerance():
    res = compare.compare(_runs([0.300, 0.301, 0.302]), _runs([0.305, 0.306, 0.307]))
    assert abs(res["z"][0]) > 3 and res["within_tol"][0] and res["verdict"][0] == "pass"


def test_significant_large_difference_differs():
    res = compare.compare(_runs([0.30, 0.31, 0.30]), _runs([0.35, 0.36, 0.35]))
    assert res["verdict"][0] == "differs"


def test_rate_tolerance_is_relative():
    res = compare.compare(_runs([10.0, 10.01, 10.02], kind="rate"), _runs([10.15, 10.16, 10.17], kind="rate"))
    assert res["tolerance"][0] == pytest.approx(0.2032, rel=1e-3) and res["verdict"][0] == "pass"


def test_segments_keep_categories_and_average_the_rest():
    ch = pl.DataFrame(
        {"zone": [1, 1, 2, 2, 2], "mode_pref": ["a", "a", "a", "b", "b"], "income": [10.0, 30.0, 20.0, 40.0, 60.0]}
    )
    seg, keys, means = fractional.segment(ch, {"zone", "mode_pref", "income"}, {})
    assert set(keys) == {"zone", "mode_pref"} and means == ["income"]
    got = {(r["zone"], r["mode_pref"]): (r["weight"], r["income"]) for r in seg.iter_rows(named=True)}
    assert got == {(1, "a"): (2.0, 20.0), (2, "a"): (1.0, 20.0), (2, "b"): (2.0, 50.0)}
    assert seg["weight"].sum() == ch.height


@pytest.mark.slow
@pytest.mark.benchmark
def test_parity_on_three_seeds(tmp_path):
    runs = Path(os.environ.get("ASIM_RUNS", EXAMPLE / "activitysim" / "runs"))
    ex = Path(os.environ.get("ASIM_EXAMPLE", EXAMPLE / "activitysim" / "prototype_mtc"))
    if not (ex / "configs").is_dir() or not list(runs.glob("ind*/final_trips.csv")):
        pytest.skip("needs the example data and ActivitySim's chain runs (run_activitysim.sh chain)")
    env = {
        **os.environ,
        "ASIM_EXAMPLE": str(ex),
        "ASIM_RUNS": str(runs),
        "PORT_RESULTS": str(tmp_path),
        "PORT_OURS_RUNS": str(tmp_path / "runs"),
        "PYTHONPATH": os.pathsep.join([str(EXAMPLE), str(EXAMPLE.parents[1]), os.environ.get("PYTHONPATH", "")]),
    }
    subprocess.run(
        [sys.executable, "-m", "asim_mtc.parity", "--seeds", "3"],
        check=True,
        env=env,
        capture_output=True,
        cwd=tmp_path,
    )
    for name in ("chain_parity", "fractional_parity"):
        res = pl.read_csv(tmp_path / f"{name}.csv")
        assert (res["verdict"] == "pass").mean() >= 0.97, name
