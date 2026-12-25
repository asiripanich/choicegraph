"""Run ActivitySim resuming after non_mandatory_tour_scheduling, so that only
tour_mode_choice_simulate executes. Optionally capture the leaf probabilities
ActivitySim computes (for cross-checking against stmchoice).

usage: python run_asim_step.py OUT_DIR CAPTURE(0/1) -- <activitysim run args>
Prints one JSON line with timings and peak RSS."""

import json
import os
import resource
import sys
import time

# same single-thread environment the activitysim CLI sets before importing numpy/numba
for _v in [
    "MKL_NUM_THREADS",
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMBA_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
]:
    os.environ[_v] = "1"
out_dir, capture = sys.argv[1], sys.argv[2] == "1"
asim_args = sys.argv[sys.argv.index("--") + 1 :]
t0 = time.perf_counter()
import pandas as pd
from activitysim.core import simulate

captured = []
if capture:
    _orig = simulate.compute_base_probabilities

    def _cap(nested_probabilities, nest_spec, spec):
        bp = _orig(nested_probabilities, nest_spec, spec)
        captured.append(bp.copy())
        return bp

    simulate.compute_base_probabilities = _cap
    _orig_eu = simulate.eval_utilities
    choosers_cap = []

    def _cap_eu(state, spec, choosers, *a, **k):
        choosers_cap.append(choosers.copy())
        return _orig_eu(state, spec, choosers, *a, **k)

    simulate.eval_utilities = _cap_eu
step_time = {}
from activitysim.core.workflow import runner  # noqa: F401  (kept: imported for its side effects)

_orig_run_model = None
from activitysim.cli.main import main

t_import = time.perf_counter() - t0
sys.argv = ["activitysim", "run"] + asim_args
rc = 0
try:
    main()
except SystemExit as e:
    rc = e.code or 0
wall = time.perf_counter() - t0
# step time from ActivitySim's own log
log = open(os.path.join(out_dir, "activitysim.log")).read().splitlines()
st = [l for l in log if "time to execute run.tour_mode_choice_simulate" in l]
step = float(st[-1].split(":")[-1].split()[0]) if st else None
if capture and captured:
    probs = pd.concat(captured)
    probs.to_parquet(os.path.join(out_dir, "asim_probs.parquet"))
    ch = pd.concat(choosers_cap)
    ch = ch[[c for c in ch.columns if ch[c].dtype != object or c == "tour_type"]]
    ch.to_parquet(os.path.join(out_dir, "asim_choosers.parquet"))
print(
    json.dumps(
        {
            "rc": rc,
            "wall_s": round(wall, 3),
            "import_s": round(t_import, 3),
            "step_s": step,
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            "n_prob_rows": sum(len(c) for c in captured),
        }
    )
)
