"""Joint tour participation under chunking: its redraw needs a whole party in one chunk.
python check_parties.py DATA HOUSEHOLDS MB [MB ...]"""

import sys

import polars as pl

from common import open_mtc

data, n = sys.argv[1], int(sys.argv[2])
end = 1 + next(
    i
    for i, s in enumerate(open_mtc(data, build=False).declarations.packages["activitysim"].steps)
    if s.label == "joint_tour_participation"
)


def run(mb):
    p = open_mtc(data, households=n, reasons="none", steps=end)
    s = p.declarations.packages["activitysim"].steps[end - 1]
    s.options["chunk_mb"] = mb
    p.simulate()
    return p.log.choices("joint_tour_participation").select("key", "option").sort("key")


want = run(None)
tours = want.with_columns(tour=pl.col("key") // 100)
print(f"whole: {want.height} candidates in {tours['tour'].n_unique()} parties")
for mb in map(float, sys.argv[3:]):
    try:
        got = run(mb)
    except Exception as e:  # noqa: BLE001 - reported
        print(f"chunk_mb {mb}: stopped with {type(e).__name__}: {str(e)[:220]}")
        continue
    bad = want.join(got, on="key", suffix="_c").filter(pl.col("option") != pl.col("option_c"))
    print(f"chunk_mb {mb}: {bad.height} candidates choose differently")
