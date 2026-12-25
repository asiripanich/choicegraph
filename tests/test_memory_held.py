"""Memory a run holds per household stays under a ceiling.

Runs the MTC starter project on prototype_mtc's 5,000 households with no choice reasons
logged and the log streamed to disk (what a large run does), then adds up every Polars
column and NumPy array the project holds (benchmarks/memory/measure.py counts each buffer
once). The holders besides the trip matrices and the compiled models must stay under
CEILING_BYTES_PER_HOUSEHOLD, and the trip matrices under CEILING_MATRICES_BYTES.

The ceilings are about 10% above what a run held when they were last set. Each memory fix lowers them
in the same PR: run this test with the fix, and set them again 10% above the new figures.

Needs ActivitySim's example data, which is not in the repository (benchmarks/memory/README.md):
set CHOICEGRAPH_BENCH_DATA to the folder that holds ``prototype_mtc/`` (the one
`activitysim create -e prototype_mtc -d FOLDER` makes) and run with ``--runbenchmark``.
It takes about 100 seconds. CI does not run the benchmark tier, so a memory PR runs it.
"""

import importlib.util
import os
from pathlib import Path

import pytest

import choicegraph

pytestmark = pytest.mark.benchmark

MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
MEASURE = Path(__file__).resolve().parents[1] / "benchmarks" / "memory" / "measure.py"

# Bytes per household at prototype_mtc's 5,000 households, set 2026-12-16 on main (794e94b, after
# the results were trimmed (#232) and the trip matrices made sparse (#234)): held 7,259 B per
# household without the trip matrices and the compiled models, 58,616 B in matrices (was 8,331
# and 220,200 on 10ef41a). PR E (derived cache released) then held 6,722 B per household, PR F (a
# step's view copies no stored column) 5,342, and the one-state store (links as columns, no history
# or validity years) 4,678, and narrow stored types (integers in the smallest type that fits, no weight
# column of 1.0) 3,288, and labels as Enums 1,919. Since 2026-12-25 mapped skims are not counted and nothing is viewed
# before the count (3,447 that way), and a step's snapshot goes when the step ends: 903.
CEILING_BYTES_PER_HOUSEHOLD = 1_000
CEILING_MATRICES_BYTES = 64_500


def _load_measure():
    spec = importlib.util.spec_from_file_location("memory_measure", MEASURE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_memory_held_per_household_is_under_its_ceiling(tmp_path):
    data = os.environ.get("CHOICEGRAPH_BENCH_DATA")
    mtc_data = Path(data) / "prototype_mtc" / "data" if data else None
    if not mtc_data or not (mtc_data / "households.csv").exists():
        pytest.skip(
            "set CHOICEGRAPH_BENCH_DATA to the folder holding prototype_mtc/ (activitysim create -e prototype_mtc)"
        )
    measure = _load_measure()
    project = measure.make_project(
        MTC, tmp_path / "run", {"inputs_dir": str(mtc_data), "skims_dir": str(tmp_path / "skims")}
    )
    project.log._stream_to(str(tmp_path / "log"))
    project.simulate(mode="micro")
    held = measure.held(project)  # before anything is read: a view works out every derived column and keeps it
    households = project.view("households").height
    assert households == 5000
    per_household = sum(v for k, v in held.items() if k not in ("matrices", "models")) / households
    print(f"held, bytes: {held}; {per_household:,.0f} per household without matrices and models")
    assert per_household < CEILING_BYTES_PER_HOUSEHOLD, f"{per_household:,.0f} B per household: {held}"
    assert held["matrices"] < CEILING_MATRICES_BYTES, f"trip matrices hold {held['matrices']:,} B"
