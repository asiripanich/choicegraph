"""Do choices stay the same when a run is chunked? python check_chunks.py DATA HOUSEHOLDS MB [MB ...]"""

import sys

import polars as pl

from common import choices, open_mtc

data, n, budgets = sys.argv[1], int(sys.argv[2]), [float(x) for x in sys.argv[3:]]
whole = open_mtc(data, households=n, reasons="none")
whole.simulate()
want = choices(whole)
print(f"whole: {want.height:,} choices")
for mb in budgets:
    p = open_mtc(data, households=n, chunk_mb=mb, reasons="none")
    try:
        p.simulate()
    except Exception as e:  # noqa: BLE001 - reported
        print(f"chunk_mb {mb}: stopped with {type(e).__name__}: {str(e)[:200]}")
        done = set(p.log.models)
        got = choices(p)
        print(
            "   same up to there:",
            got.equals(want.filter(pl.col("model").is_in(list(done)))),
            "last:",
            list(p.log.models)[-1],
        )
        continue
    got = choices(p)
    if got.equals(want):
        print(f"chunk_mb {mb}: identical")
        continue
    j = want.join(got, on=["model", "key"], how="full", suffix="_c", coalesce=True)
    bad = j.filter(~pl.col("option").eq_missing(pl.col("option_c")))
    fl = j.filter((pl.col("prob") - pl.col("prob_c")).abs() > 0)
    print(f"chunk_mb {mb}: {bad.height} choices differ; {fl.height} probabilities differ in some bit")
    first = [m for m in p.log.models if m in set(bad["model"])][:4]
    print("   first models that differ:", [(m, bad.filter(pl.col("model") == m).height) for m in first])
