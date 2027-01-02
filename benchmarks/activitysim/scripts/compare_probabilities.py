"""Compare stmchoice and ActivitySim probabilities. usage: compare_probabilities.py ASIM.parquet STM.parquet"""

import json
import sys

import numpy as np
import polars as pl

a, s = pl.read_parquet(sys.argv[1]), pl.read_parquet(sys.argv[2])
alts = [c for c in a.columns if c != "tour_id"]
m = a.join(s, on="tour_id", suffix="_s", how="inner")
d = np.abs(np.column_stack([m[c] - m[c + "_s"] for c in alts]))
print(
    json.dumps(
        {
            "asim_rows": a.height,
            "stm_rows": s.height,
            "matched": m.height,
            "max_abs_diff": float(d.max()),
            "mean_abs_diff": float(d.mean()),
            "rows_over_1e-6": int((d.max(1) > 1e-6).sum()),
            "zero_pattern_mismatch": int(sum(((m[c] == 0) != (m[c + "_s"] == 0)).sum() for c in alts)),
            "mean_share_asim": {c: round(float(m[c].mean()), 4) for c in alts},
            "mean_share_stm": {c: round(float(m[c + "_s"].mean()), 4) for c in alts},
        }
    )
)
