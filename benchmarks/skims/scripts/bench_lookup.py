"""Engine-style skim lookups: 12 measures for N tours over 3 periods, through
SkimStore.lookup with periods grouped once (as BoundModel does).

usage: python bench_lookup.py STORE_FOLDER [N]
Prints seconds for numpy on one core and for the parallel gather."""
import sys, time
import numpy as np
from choicegraph import SkimStore
from choicegraph import data as cgdata
from choicegraph.data import PeriodGroups

store = SkimStore(sys.argv[1])
n = int(sys.argv[2]) if len(sys.argv) > 2 else 1_000_000
rng = np.random.default_rng(7)
z = store.zone_ids
o, d = rng.choice(z, n), rng.choice(z, n)
labels = np.array(["AM", "IP", "PM"])
groups = PeriodGroups(labels, rng.integers(0, 3, n))
names = sorted(store.names())[:12]
store.prefetch(names, set(labels))   # read up front, as binding does


def run():
    t = time.perf_counter()
    out = [store.lookup(m, o, d, groups) for m in names]
    return time.perf_counter() - t, out


cgdata.PARALLEL_GATHER_MIN = 10**12          # force numpy
t_np, a = run()
cgdata.PARALLEL_GATHER_MIN = 200_000
run()                                         # compile / load the cached kernel
t_par, b = run()
assert all(np.array_equal(x, y) for x, y in zip(a, b))
print(f"{n:,} tours x {len(names)} skims: numpy {t_np:.2f} s, parallel {t_par:.2f} s")
