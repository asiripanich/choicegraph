"""Run one test on one format in this (fresh) process and print a JSON line.
usage: bench.py FORMAT TEST cold|warm
Tests
  open      open every matrix lazily (metadata only)
  full_all  load all matrices into one float32 RAM block (ActivitySim's legacy loader)
  gather_1m mode choice pattern: 1,000,000 tours, 12 measures at each tour's period
  gather_10k same with 10,000 tours (a small run or one chunk)
  rows_100  destination choice pattern: 100 origins x all destinations x 12 measures, one period
"""

import json
import os
import re
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from formats import files_of, open_format

fmt, test, mode = sys.argv[1], sys.argv[2], sys.argv[3]
MEASURES = [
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
PERIODS = ["AM", "IP", "PM", "EV", "NT"]


def drop_cache():
    os.sync()
    open("/proc/sys/vm/drop_caches", "w").write("3\n")


def mem():
    s = open("/proc/self/status").read()
    g = lambda k: int(re.search(rf"{k}:\s+(\d+)", s).group(1)) / 1024
    pss = int(re.search(r"Pss:\s+(\d+)", open("/proc/self/smaps_rollup").read()).group(1)) / 1024
    return {"peak_rss_mb": g("VmHWM"), "anon_mb": g("RssAnon"), "file_mb": g("RssFile"), "pss_mb": pss}


rng = np.random.default_rng(7)
Z = 5000
if test.startswith("gather"):
    n = 1_000_000 if test == "gather_1m" else 10_000
    o, d = rng.integers(0, Z, n), rng.integers(0, Z, n)
    per = rng.integers(0, len(PERIODS), n)

if mode == "cold":
    drop_cache()
base = mem()
t0 = time.perf_counter()
h = open_format(fmt)
names = h.names()
keep = None
if test == "open":
    views = [h.view(nm) for nm in names] if h.lazy else names
elif test == "full_all":
    keep = np.empty((len(names), Z, Z), np.float32)
    for i, nm in enumerate(names):
        h.full(nm, keep[i])
elif test.startswith("gather"):
    out = np.empty((len(MEASURES), len(o)), np.float32)
    for p, pn in enumerate(PERIODS):
        sel = np.flatnonzero(per == p)
        for k, m in enumerate(MEASURES):
            v = h.view(f"{m}__{pn}")
            out[k, sel] = v[o[sel], d[sel]]
            del v
    keep = out
elif test == "rows_100":
    rows = np.sort(rng.choice(Z, 100, replace=False))
    out = np.empty((len(MEASURES), 100, Z), np.float32)
    for k, m in enumerate(MEASURES):
        ds = getattr(h, "d", None)
        if fmt.startswith("omx") and not h.lazy:  # HDF5 can read selected rows without the rest
            out[k] = ds[f"{m}__AM"][rows, :] if fmt != "omx_default_pytables" else ds._f_get_child(f"{m}__AM")[rows, :]
        elif fmt.startswith("zarr"):
            out[k] = h.g[f"{m}__AM"].oindex[rows, :]
        else:
            out[k] = h.view(f"{m}__AM")[rows, :]
    keep = out
elapsed = time.perf_counter() - t0
m = mem()
size = sum(os.path.getsize(p) for p in files_of(fmt))
print(
    json.dumps(
        {
            "format": fmt,
            "test": test,
            "mode": mode,
            "seconds": round(elapsed, 3),
            "disk_gb": round(size / 1e9, 2),
            **{k: round(v) for k, v in m.items()},
            "checksum": float(np.nansum(keep[..., :50]) if keep is not None and test != "open" else 0),
        }
    )
)
