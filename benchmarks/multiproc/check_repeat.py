"""Does the same run, unsplit, log the same bits twice? python check_repeat.py DATA HOUSEHOLDS TIMES"""

import sys

import polars as pl

from common import choices, open_mtc

data, n, times = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
want = None
for k in range(times):
    p = open_mtc(data, households=n, reasons="none")
    p.simulate()
    got = choices(p)
    if want is None:
        want = got
        continue
    j = want.join(got, on=["model", "key"], how="full", suffix="_q", coalesce=True)
    out = []
    for c in ("option", "prob", "logsum"):
        b = j.filter(~pl.col(c).eq_missing(pl.col(c + "_q")))
        if b.height:
            out.append(
                (
                    c,
                    b.group_by("model", maintain_order=True)
                    .agg(pl.len(), (pl.col(c) - pl.col(c + "_q")).abs().max().alias("most"))
                    .rows(),
                )
            )
    print(k, "identical" if got.equals(want) else out, flush=True)
