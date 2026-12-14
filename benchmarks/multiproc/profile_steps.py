"""Where a run's time and memory go, step by step: python profile_steps.py DATA OUT.json [chunk_mb]"""

import json
import sys
import time

from common import Sampler, footprint_mb, open_mtc, time_steps

data, out = sys.argv[1:3]
mb = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != "none" else None
p = open_mtc(data, chunk_mb=mb)
p.log.stream_to(f"{data}/run/log")
import choicegraph.extensions.activitysim  # noqa

sampler = Sampler()
sampler.start()
rows: list = []
time_steps(rows, sampler)
for label in range(2 if "--warm" in sys.argv else 1):  # the second pass has Numba and file caches warm
    rows.clear()
    t = time.perf_counter()
    if label:
        p = open_mtc(data, chunk_mb=mb)
        p.log.stream_to(f"{data}/run/log")
    p.simulate()
    total = time.perf_counter() - t
json.dump({"total": total, "chunk_mb": mb, "rows": rows}, open(out, "w"), indent=1)
print(f"total {total:.1f} s, in run_named {sum(r['in_run_named'] for r in rows):.1f} s, now {footprint_mb():.0f} MB")
for r in sorted(rows, key=lambda r: -r["s"])[:16]:
    print(
        f"{r['s']:7.2f} s  {r['in_run_named']:7.2f} in run_named  +{r['peak_mb'] - r['before_mb']:7.0f} MB  {r['rows']:8d}  {r['step']} ({r['kind']})"
    )
