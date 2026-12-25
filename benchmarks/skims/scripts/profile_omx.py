"""Where does a full OMX matrix read spend its time? Splits one read into
disk I/O, decompression, HDF5 per-chunk work and the float64 -> float32 cast.
usage: profile_omx.py  (uses $SKIM_DATA, default ./data)"""

import json
import os
import time
import zlib

import h5py
import numpy as np

D = os.environ.get("SKIM_DATA", "data")


def drop():
    os.sync()
    open("/proc/sys/vm/drop_caches", "w").write("3\n")


def unshuffle(buf, itemsize):
    a = np.frombuffer(buf, np.uint8)
    return a.reshape(itemsize, -1).T.copy()


out = []
for fname, mat in [
    ("omx_default.omx", "CAR_TIME__AM"),
    ("omx_default.omx", "PT_WAIT__AM"),
    ("omx_f32_gzip.omx", "CAR_TIME__AM"),
]:
    path = f"{D}/{fname}"
    r = {"file": fname, "matrix": mat}
    drop()
    with h5py.File(path, "r") as f:
        ds = f["data"][mat]
        r.update(
            dtype=ds.dtype.name,
            chunks=ds.chunks,
            n_chunks=ds.id.get_num_chunks(),
            stored_mb=round(ds.id.get_storage_size() / 1e6, 1),
            raw_mb=round(ds.nbytes / 1e6, 1),
        )
        t = time.perf_counter()
        a = ds[:]
        r["full_read_s"] = round(time.perf_counter() - t, 3)
    drop()
    with h5py.File(path, "r") as f:
        ds = f["data"][mat]
        t = time.perf_counter()
        raw = [ds.id.read_direct_chunk(ds.id.get_chunk_info(i).chunk_offset)[1] for i in range(ds.id.get_num_chunks())]
        r["io_only_s"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    for b in raw:
        unshuffle(zlib.decompress(b), a.dtype.itemsize)
    r["decompress_s"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    a.astype(np.float32)
    r["cast_s"] = round(time.perf_counter() - t, 3)
    r["hdf5_overhead_s"] = round(r["full_read_s"] - r["io_only_s"] - r["decompress_s"], 3)
    r["transient_peak_mb"] = round((a.nbytes + a.nbytes / a.dtype.itemsize * 4) / 1e6)  # f64 copy + f32 target
    out.append(r)
    print(json.dumps(r), flush=True)

# same matrix, float32 .npy, cold: whole file and one mapped read
drop()
t = time.perf_counter()
a = np.load(f"{D}/npy/CAR_TIME__AM.npy")
s = time.perf_counter() - t
print(
    json.dumps(
        {"file": "npy", "matrix": "CAR_TIME__AM", "full_read_s": round(s, 3), "raw_mb": round(a.nbytes / 1e6, 1)}
    )
)

# raw sequential disk speed over each whole file set
for label, paths in [
    ("omx_default.omx", [f"{D}/omx_default.omx"]),
    ("npy", [f"{D}/npy/{x}" for x in os.listdir(f"{D}/npy") if x.endswith(".npy")]),
]:
    drop()
    t = time.perf_counter()
    n = 0
    buf = bytearray(16 << 20)
    for p in paths:
        with open(p, "rb", buffering=0) as fh:
            while k := fh.readinto(buf):
                n += k
    s = time.perf_counter() - t
    print(
        json.dumps(
            {
                "sequential_read": label,
                "gb": round(n / 1e9, 2),
                "seconds": round(s, 2),
                "gb_per_s": round(n / 1e9 / s, 2),
            }
        )
    )
