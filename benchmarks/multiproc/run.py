"""One timed MTC run: python run.py DATA OUT.json MODE WORKERS [--repeat 2] [--reasons 1%]

MODE is whole, threads or processes. The second pass is the one to read: Numba's compiled
kernels and the skim pages are warm, as in the later rounds of a demand and supply loop."""

import argparse
import json
import sys
import time

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("out")
    ap.add_argument("mode", choices=["whole", "threads", "processes"])
    ap.add_argument("workers", type=int)
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--reasons", default=None)
    ap.add_argument("--save")
    ap.add_argument("--chunk-mb", type=float, default=None)
    ap.add_argument("--households", type=int, default=None)  # a sample, to time one household shard
    a = ap.parse_args()
    import executors
    from common import Sampler, choices, open_mtc, time_steps

    first = open_mtc(a.data, chunk_mb=a.chunk_mb, households=a.households, reasons=a.reasons)
    import choicegraph.extensions.activitysim.pnr  # noqa: F401 - so its run_named is patched too
    import choicegraph.extensions.activitysim.trips  # noqa: F401

    for s in first.declarations.packages["activitysim"].steps:
        if "kind" in s.options:
            from choicegraph.core.extensions import find_kind

            find_kind(s.options["kind"])
    started = 0.0
    if a.mode == "threads":
        executors.use_threads(a.workers)
    elif a.mode == "processes":
        first.world.skims_for(2025)
        started = executors.use_processes(a.workers, f"{a.data}/skims")["started"]
    sampler = Sampler()
    sampler.start()
    rows: list = []
    time_steps(rows, sampler)
    totals = []
    for k in range(a.repeat):
        rows.clear()
        executors.stats.update(dict.fromkeys(executors.stats, 0))
        p = first if k == 0 else open_mtc(a.data, chunk_mb=a.chunk_mb, households=a.households, reasons=a.reasons)
        t = time.perf_counter()
        p.simulate()
        totals.append(time.perf_counter() - t)
    if a.save:
        choices(p).write_parquet(a.save)
    json.dump(
        dict(mode=a.mode, workers=a.workers, totals=totals, started=started, stats=executors.stats, rows=rows),
        open(a.out, "w"),
        indent=1,
    )
    print(
        a.mode,
        a.workers,
        [round(x, 2) for x in totals],
        "start",
        round(started, 2),
        {k: round(v, 2) for k, v in executors.stats.items()},
        "in run_named",
        round(sum(r["in_run_named"] for r in rows), 2),
    )
    sys.stdout.flush()
    import os

    os._exit(0)
