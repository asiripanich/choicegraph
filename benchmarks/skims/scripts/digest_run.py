"""The order-free digest of a saved run's result tables (see benchmarks/memory/README.md).

    python digest_run.py RUN [RUN ...]

For households, persons, tours and trips of each run folder (`choicegraph run --out RUN`): the
height and a hash of the rows, taken with the rows in key order and the columns sorted by name,
so that the order of derived columns does not matter. Two runs that made the same choices
print the same line."""

import json
import sys
from pathlib import Path

import polars as pl

for run in sys.argv[1:]:
    out = {}
    for name in ("households", "persons", "tours", "trips"):
        t = pl.read_parquet(Path(run) / "world" / "entity" / f"{name}.parquet")
        t = t.sort(t.columns[0]).select(sorted(t.columns))
        out[name] = [t.height, str(t.select(pl.all().exclude(pl.Null)).hash_rows(seed=7).sum())]
    print(run, json.dumps(out))
