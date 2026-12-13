"""Run ActivitySim's parking_location step alone and keep its probabilities.

    python asim_parking_probs.py OUT_DIR -- <activitysim run args, with resume_after>

Each parking segment's choice runs every eligible trip against every parking zone, so
the probabilities' columns are the parking zones in land use order. OUT_DIR gets
asim_parking_probs.parquet: trip_id, segment, then one column per parking zone."""

import os
import sys

for _v in ["MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS"]:
    os.environ[_v] = "1"

import pandas as pd
from activitysim.core import logit

out_dir = sys.argv[1]
captured = []
_orig = logit.utils_to_probs


def _cap(state, utils, trace_label=None, *a, **k):
    out = _orig(state, utils, trace_label, *a, **k)
    if trace_label and "parking_location" in trace_label:
        probs = out[0] if isinstance(out, tuple) else out
        segment = trace_label.split(".")[1] if "." in trace_label else ""
        captured.append(probs.assign(segment=segment))
    return out


logit.utils_to_probs = _cap
from activitysim.cli.main import main  # noqa: E402

sys.argv = ["activitysim", "run"] + sys.argv[sys.argv.index("--") + 1 :]
try:
    main()
except SystemExit:
    pass
if captured:
    probs = pd.concat(captured)
    probs.columns = [str(c) for c in probs.columns]
    probs.reset_index().to_parquet(os.path.join(out_dir, "asim_parking_probs.parquet"))
    print(len(probs), "trips captured")
else:
    print("nothing captured")
