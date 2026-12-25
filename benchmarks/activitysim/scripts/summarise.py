"""Collect ActivitySim and stmchoice timings into results/summary.csv (medians of 3 reps)."""

import csv
import json
import statistics as st
from collections import defaultdict

N = {"x1": 9103, "x10": 90590, "x40": 363103}
rows = []
g = defaultdict(list)
for line in open("results/asim_runs.jsonl"):
    r = json.loads(line)
    if r["result"].get("rc", 0) == 0:
        g[(f"ActivitySim {r['model']} {r['mode']}", r["scale"])].append(
            (r["result"]["step_s"], r["result"]["wall_s"], r["result"]["peak_rss_mb"])
        )
for line in open("results/stm_runs.jsonl"):
    r = json.loads(line)
    g[(f"stmchoice lite {r['variant']}", r["scale"])].append(
        (r["res"]["step_s"], r["res"]["total_s"] + r["res"]["import_s"], r["res"]["peak_rss_mb"])
    )
for (who, scale), v in sorted(g.items()):
    rows.append(
        {
            "setup": who,
            "scale": scale,
            "tours": N[scale],
            "reps": len(v),
            "step_s_median": round(st.median(x[0] for x in v), 2),
            "step_s_min": round(min(x[0] for x in v), 2),
            "step_s_max": round(max(x[0] for x in v), 2),
            "process_wall_s_median": round(st.median(x[1] for x in v), 2),
            "peak_rss_mb_max": round(max(x[2] for x in v)),
        }
    )
with open("results/summary.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(r)
