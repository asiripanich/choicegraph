"""Reads over a network filesystem (this project's shared folder is a FUSE
mount of remote storage). One matrix, OMX (float64 gzip) vs .npy (float32):
full read, 10,000 scattered OD lookups through a memory map, and
sequential prefetch then lookups.
usage: net_test.py NETDIR   (writes two files there and deletes them after)"""

import json
import os
import shutil
import sys
import time

import h5py
import numpy as np

net = sys.argv[1]
os.makedirs(net, exist_ok=True)
D = os.environ.get("SKIM_DATA", "data")
omx_p, npy_p = f"{net}/one.omx", f"{net}/one.npy"
with h5py.File(f"{D}/omx_default.omx", "r") as f, h5py.File(omx_p, "w") as g:
    src = f["data/CAR_TIME__AM"]
    g.create_dataset(
        "data/CAR_TIME__AM", data=src[:], chunks=src.chunks, compression="gzip", compression_opts=1, shuffle=True
    )
shutil.copyfile(f"{D}/npy/CAR_TIME__AM.npy", npy_p)
time.sleep(5)


def drop():
    os.sync()
    open("/proc/sys/vm/drop_caches", "w").write("3\n")


rng = np.random.default_rng(3)
o, d = rng.integers(0, 5000, 10_000), rng.integers(0, 5000, 10_000)
res = {"omx_mb": round(os.path.getsize(omx_p) / 1e6), "npy_mb": round(os.path.getsize(npy_p) / 1e6)}
for rep in range(2):
    drop()
    t = time.perf_counter()
    with h5py.File(omx_p, "r") as f:
        f["data/CAR_TIME__AM"][:]
    res.setdefault("omx_full_s", []).append(round(time.perf_counter() - t, 2))
    drop()
    t = time.perf_counter()
    np.load(npy_p)
    res.setdefault("npy_full_s", []).append(round(time.perf_counter() - t, 2))
    drop()
    t = time.perf_counter()
    m = np.load(npy_p, mmap_mode="r")
    m[o, d]
    res.setdefault("npy_mmap_10k_scattered_s", []).append(round(time.perf_counter() - t, 2))
    drop()
    t = time.perf_counter()
    with open(npy_p, "rb", buffering=0) as fh:
        buf = bytearray(16 << 20)
        while fh.readinto(buf):
            pass
    m = np.load(npy_p, mmap_mode="r")
    m[o, d]
    res.setdefault("npy_prefetch_then_10k_s", []).append(round(time.perf_counter() - t, 2))
os.remove(omx_p)
os.remove(npy_p)
print(json.dumps(res))
