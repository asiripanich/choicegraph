"""Do the split runs log the same choices as a whole run? python check_split.py DATA HOUSEHOLDS MODE WORKERS"""

import sys

import polars as pl

if __name__ == "__main__":
    import executors
    from common import choices, open_mtc

    from choicegraph.core.extensions import find_kind

    data, n, mode, w = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    executors.MIN_ROWS = 20
    p = open_mtc(data, households=n, reasons="10%")
    for s in p.declarations.packages["activitysim"].steps:
        if "kind" in s.options:
            find_kind(s.options["kind"])
    import choicegraph.extensions.activitysim.trips  # noqa: F401

    p.simulate()
    if mode == "threads":
        executors.use_threads(w)
    else:
        executors.use_processes(w, f"{data}/skims")
    q = open_mtc(data, households=n, reasons="10%")
    q.simulate()
    order = ["model", "key", "option", "term"]
    print(
        mode,
        w,
        "choices identical:",
        choices(p).equals(choices(q)),
        "reasons identical:",
        p.log.reasons.sort(order).equals(q.log.reasons.sort(order)),
        choices(p).height,
        executors.stats,
    )
    j = choices(p).join(choices(q), on=["model", "key"], how="full", suffix="_q", coalesce=True)
    for c in ("option", "prob", "logsum"):
        b = j.filter(
            ~pl.col(c).eq_missing(pl.col(c + "_q"))
            & ~(pl.col(c).cast(float).is_nan() & pl.col(c + "_q").cast(float).is_nan())
        )
        if b.height:
            print(
                c,
                "differs:",
                b.group_by("model", maintain_order=True)
                .agg(pl.len(), (pl.col(c) - pl.col(c + "_q")).abs().max().alias("most"))
                .rows(),
            )
    sys.stdout.flush()
    import os

    os._exit(0)
