"""SkimStore lookups, cold. usage: bench_store.py N"""

import json
import os
import re
import sys
import time

import numpy as np

from choicegraph import SkimStore

n = int(sys.argv[1])
os.sync()
open("/proc/sys/vm/drop_caches", "w").write("3\n")
rng = np.random.default_rng(7)
zones = np.arange(1001, 6001)
o, d = rng.choice(zones, n), rng.choice(zones, n)
per = np.array(["AM", "IP", "PM", "EV", "NT"])[rng.integers(0, 5, n)]
M = [
    "CAR_TIME",
    "CAR_DIST",
    "CAR_TOLL",
    "PT_IVT",
    "PT_WAIT",
    "PT_ACC",
    "PT_EGR",
    "PT_FARE",
    "PT_XFERS",
    "PT_GENCOST",
    "WALK_TIME",
    "BIKE_TIME",
]
t = time.perf_counter()
s = SkimStore(os.path.join(os.environ.get("SKIM_DATA", "data"), "store"))
out = [s.lookup(m, o, d, per) for m in M]
el = time.perf_counter() - t
st = open("/proc/self/status").read()
print(
    json.dumps(
        {
            "n": n,
            "seconds": round(el, 2),
            "anon_mb": int(re.search(r"RssAnon:\s+(\d+)", st).group(1)) // 1024,
        }
    )
)
