"""Convert the source OMX into every candidate format, timing each writer.
usage: convert_all.py SRC.omx OUTDIR [formats,...]
All outputs hold float32 (the source is float64)."""

import json
import os
import shutil
import sys
import time

import h5py
import numpy as np

src, outdir = sys.argv[1], sys.argv[2]
want = sys.argv[3].split(",") if len(sys.argv) > 3 else None
os.makedirs(outdir, exist_ok=True)
f = h5py.File(src, "r")
names = sorted(f["data"].keys())
zones = np.asarray(f["lookup/zone_number"])
Z = len(zones)
times = {}


def on(fmt):
    return want is None or fmt in want


# 1. npy folder (also the source for the rest)
npy = f"{outdir}/npy"
if on("npy") or not os.path.exists(npy):
    t = time.time()
    os.makedirs(npy, exist_ok=True)
    for n in names:
        a = np.empty((Z, Z), np.float32)
        f["data"][n].read_direct(a)  # h5py casts f64 -> f32 while reading
        np.save(f"{npy}/{n}.npy", a)
    np.save(f"{npy}/_zones.npy", zones)
    json.dump(names, open(f"{npy}/_names.json", "w"))
    times["npy"] = time.time() - t
mats = {n: np.load(f"{npy}/{n}.npy", mmap_mode="r") for n in names}


def omx_variant(path, **kw):
    t = time.time()
    with h5py.File(path, "w") as g:
        g.attrs["OMX_VERSION"] = np.bytes_("0.2")
        g.attrs["SHAPE"] = np.array([Z, Z], np.int32)
        g.create_group("lookup").create_dataset("zone_number", data=zones)
        d = g.create_group("data")
        for n in names:
            d.create_dataset(n, data=mats[n], **kw)
    return time.time() - t


if on("omx_f32_gzip"):  # conforming OMX: chunked + gzip, row-band chunks
    times["omx_f32_gzip"] = omx_variant(
        f"{outdir}/omx_f32_gzip.omx", chunks=(64, Z), compression="gzip", compression_opts=1, shuffle=True
    )
if on("omx_f32_raw"):  # conforming OMX: chunked, no compression
    times["omx_f32_raw"] = omx_variant(f"{outdir}/omx_f32_raw.omx", chunks=(64, Z))
if on("omx_f32_contig"):  # contiguous: fails OMX validator check 6, but every HDF5 reader opens it
    times["omx_f32_contig"] = omx_variant(f"{outdir}/omx_f32_contig.omx")

if on("zarr_lz4") or on("zarr_zstd"):
    import zarr
    from zarr.codecs import BloscCodec

    for fmt, codec in (
        ("zarr_lz4", BloscCodec(cname="lz4", clevel=5, shuffle="shuffle")),
        ("zarr_zstd", BloscCodec(cname="zstd", clevel=3, shuffle="shuffle")),
    ):
        if not on(fmt):
            continue
        t = time.time()
        path = f"{outdir}/{fmt}.zarr"
        shutil.rmtree(path, ignore_errors=True)
        g = zarr.open_group(path, mode="w")
        g.attrs["zones"] = zones.tolist()
        for n in names:
            a = g.create_array(n, shape=(Z, Z), dtype="f4", chunks=(100, Z), compressors=[codec])
            a[:] = np.asarray(mats[n])
        times[fmt] = time.time() - t

if on("feather") or on("feather_lz4") or on("parquet"):
    import pyarrow as pa
    import pyarrow.feather as pf
    import pyarrow.parquet as pq

    tab = pa.table({n: pa.array(np.asarray(mats[n]).ravel()) for n in names})
    if on("feather"):
        t = time.time()
        pf.write_feather(tab, f"{outdir}/wide.feather", compression="uncompressed")
        times["feather"] = time.time() - t
    if on("feather_lz4"):
        t = time.time()
        pf.write_feather(tab, f"{outdir}/wide_lz4.feather", compression="lz4")
        times["feather_lz4"] = time.time() - t
    if on("parquet"):
        t = time.time()
        pq.write_table(tab, f"{outdir}/wide.parquet", compression="zstd", row_group_size=1 << 20)
        times["parquet"] = time.time() - t

old = json.load(open(f"{outdir}/_convert_times.json")) if os.path.exists(f"{outdir}/_convert_times.json") else {}
old.update(times)
json.dump(old, open(f"{outdir}/_convert_times.json", "w"), indent=1)
print(json.dumps(times, indent=1))
