"""What a run still holds when it ends, by owner: python retained.py DATA HOUSEHOLDS [1%]

The choice log is streamed to disk, as `choicegraph run` does. The number that matters
is the growth per household: it caps how many households one process can hold."""

import gc
import sys
import time

from common import Sampler, footprint_mb, open_mtc

data, n, reasons = sys.argv[1], int(sys.argv[2]), (sys.argv[3] if len(sys.argv) > 3 else None)
p = open_mtc(data, households=n, reasons=reasons)
p.log.stream_to(f"{data}/run/log")
start = footprint_mb()
s = Sampler()
s.start()
t = time.perf_counter()
p.simulate()
gc.collect()
end = footprint_mb()
print(f"{time.perf_counter() - t:.1f} s")
print(f"{n} households: opened {start:.0f} MB, ended {end:.0f} MB, peak {s.peak:.0f} MB")
results = sum(v.nbytes for r in p.results.values() for v in vars(r).values() if hasattr(v, "nbytes")) / 2**20
print(f"  arrays directly on results {results:.0f} MB ({len(p.results)} results)")
for name in ("results", "_views", "_extra", "_timetables", "_chains", "_matrices", "_models"):
    before = footprint_mb()
    getattr(p, name).clear()
    gc.collect()
    print(f"  freed by dropping {name:12s} {before - footprint_mb():7.0f} MB")
before = footprint_mb()
rows = sum(v.height for v in vars(p.world).get("tables", {}).values() if hasattr(v, "height"))
p.log = None
gc.collect()
print(f"  freed by dropping log          {before - footprint_mb():7.0f} MB")
before = footprint_mb()
p.world = None
del p
gc.collect()
print(f"  freed by dropping world        {before - footprint_mb():7.0f} MB; left {footprint_mb():.0f} MB")
