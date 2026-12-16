"""Engine-style skim lookups: 12 measures for N tours over 3 periods, through
SkimStore.lookup with periods grouped once (as BoundModel does).

usage: python bench_lookup.py STORE_FOLDER [KIND] [N ...] [--runs R] [--json OUT] [--pick-from STORE]

KIND picks the 12 measures (as many as the store has whose three periods are all of that kind):
any (the first 12 names, the default), float (a float32 matrix), uint8 or uint16 (a coded one).
--pick-from takes the measures from another store's manifest (the compact store's, to time the very
same measures as float32 in the float store). N is the number of tours, 1,000,000 by default; give several to time each.
Prints the median seconds of R runs (3) for numpy on one core and for the parallel gather."""

import argparse
import json
import statistics
import sys
import time

import numpy as np

from choicegraph import SkimStore
from choicegraph import data as cgdata
from choicegraph.data import PeriodGroups

cli = argparse.ArgumentParser()
cli.add_argument("store")
cli.add_argument("kind", nargs="?", default="any", choices=["any", "float", "uint8", "uint16"])
cli.add_argument("n", nargs="*", type=int, default=[1_000_000])
cli.add_argument("--runs", type=int, default=3)
cli.add_argument("--json")
cli.add_argument("--pick-from")
args = cli.parse_args()

store = SkimStore(args.store)
labels = np.array([p for p in ("AM", "MD", "PM") if p in store.periods()] or ["AM", "IP", "PM"])
picker = SkimStore(args.pick_from) if args.pick_from else store
kind_of = {(e["name"], e["period"]): e.get("codes", "float") for e in picker.manifest["matrices"]}


def of_kind(name: str) -> bool:
    return args.kind == "any" or all(kind_of.get((name, p), kind_of.get((name, "ALL"))) == args.kind for p in labels)


names = [n for n in sorted(picker.names()) if of_kind(n) and n in store.names()][:12]
if len(names) < 12 and args.kind != "any":
    print(f"only {len(names)} measures of kind {args.kind}", file=sys.stderr)
store.prefetch(names, set(labels))  # read up front, as binding does
rng = np.random.default_rng(7)
z = store.zone_ids
results = []
for n in args.n:
    o, d = rng.choice(z, n), rng.choice(z, n)
    groups = PeriodGroups(labels, rng.integers(0, len(labels), n))

    def run(o=o, d=d, groups=groups):
        t = time.perf_counter()
        out = [store.lookup(m, o, d, groups) for m in names]
        return time.perf_counter() - t, out

    cgdata.PARALLEL_GATHER_MIN = 10**12  # force numpy
    run()  # pages in the matrices
    numpy_runs = [run() for _ in range(args.runs)]
    cgdata.PARALLEL_GATHER_MIN = 200_000
    run()  # compile / load the cached kernel
    par_runs = [run() for _ in range(args.runs)]
    assert all(np.array_equal(x, y) for x, y in zip(numpy_runs[0][1], par_runs[0][1]))
    t_np, t_par = (statistics.median(r[0] for r in rs) for rs in (numpy_runs, par_runs))
    print(
        f"{n:,} tours x {len(names)} {args.kind} skims: numpy {t_np:.2f} s, parallel {t_par:.2f} s (medians of {args.runs})"
    )
    results.append({"kind": args.kind, "tours": n, "measures": len(names), "numpy_s": t_np, "parallel_s": t_par})
if args.json:
    json.dump(results, open(args.json, "w"), indent=1)
