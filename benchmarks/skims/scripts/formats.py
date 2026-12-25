"""One reader per candidate format, all with the same small interface:
open(path)            -> handle (lazy: reads only metadata)
names(h)              -> matrix names
full(h, name, out)    -> fill a float32 (Z, Z) buffer with the whole matrix
view(h, name)         -> something indexable as [o, d] or [rows]; may be lazy (mmap)
                         or may force a full read for formats that cannot do random access
"""

import json
import os

import numpy as np

DATA = os.environ.get("SKIM_DATA", os.environ.get("SKIM_DATA", "data"))


class H5:
    """OMX via h5py (openmatrix 0.4 reads this way)."""

    lazy = False

    def __init__(self, path):
        import h5py

        self.f = h5py.File(path, "r")
        self.d = self.f["data"]

    def names(self):
        return sorted(self.d.keys())

    def full(self, name, out):
        out[:] = self.d[name][:]  # same as ActivitySim: a[:] = omx_file[key][:]

    def view(self, name):
        return self.d[name][:].astype(np.float32, copy=False)


class Tables(H5):
    """OMX via PyTables (openmatrix 0.3.x, which ActivitySim 1.6 pins)."""

    def __init__(self, path):
        import tables

        self.f = tables.open_file(path, "r")
        self.d = self.f.root.data

    def names(self):
        return sorted(self.d._v_children)

    def full(self, name, out):
        out[:] = self.d._f_get_child(name)[:]

    def view(self, name):
        return self.d._f_get_child(name)[:].astype(np.float32, copy=False)


class H5Contig(H5):
    """Contiguous HDF5 dataset memory-mapped straight from the file."""

    lazy = True

    def __init__(self, path):
        super().__init__(path)
        self.path = path

    def view(self, name):
        ds = self.d[name]
        return np.memmap(self.path, dtype=ds.dtype, mode="r", offset=ds.id.get_offset(), shape=ds.shape)

    def full(self, name, out):
        np.copyto(out, self.view(name))


class Npy:
    lazy = True

    def __init__(self, path):
        self.path = path
        self._names = json.load(open(f"{path}/_names.json"))

    def names(self):
        return self._names

    def view(self, name):
        return np.load(f"{self.path}/{name}.npy", mmap_mode="r")

    def full(self, name, out):
        np.copyto(out, self.view(name))


class Zarr:
    lazy = False

    def __init__(self, path):
        import zarr

        self.g = zarr.open_group(path, mode="r")

    def names(self):
        return sorted(self.g.array_keys())

    def full(self, name, out):
        out[:] = self.g[name][:]

    def view(self, name):
        return self.g[name][:]


class Feather:
    """Wide Arrow IPC: one column per matrix, row = o*Z + d. Uncompressed maps zero-copy."""

    def __init__(self, path):
        import pyarrow as pa
        import pyarrow.ipc as ipc

        self.lazy = "lz4" not in path
        self.path = path
        src = pa.memory_map(path, "r") if self.lazy else pa.OSFile(path, "r")
        self.r = ipc.open_file(src)
        self.Z = None
        self._t = self.r.read_all() if self.lazy else None  # zero-copy when uncompressed

    def names(self):
        return self.r.schema.names

    def _col(self, name):
        if self._t is not None:
            col = self._t.column(name)
        else:
            import pyarrow.feather as pf

            col = pf.read_table(self.path, columns=[name], memory_map=False).column(0)
        a = col.to_numpy() if col.num_chunks == 1 else np.concatenate([c.to_numpy() for c in col.chunks])
        Z = int(round(len(a) ** 0.5))
        return a.reshape(Z, Z)

    def view(self, name):
        return self._col(name)

    def full(self, name, out):
        np.copyto(out, self._col(name))


class Parquet:
    lazy = False

    def __init__(self, path):
        import pyarrow.parquet as pq

        self.pf = pq.ParquetFile(path)

    def names(self):
        return self.pf.schema_arrow.names

    def view(self, name):
        a = self.pf.read(columns=[name]).column(0).to_numpy()
        Z = int(round(len(a) ** 0.5))
        return a.reshape(Z, Z)

    def full(self, name, out):
        np.copyto(out, self.view(name))


FORMATS = {
    "omx_default": (H5, "omx_default.omx"),
    "omx_default_pytables": (Tables, "omx_default.omx"),
    "omx_f32_gzip": (H5, "omx_f32_gzip.omx"),
    "omx_f32_raw": (H5, "omx_f32_raw.omx"),
    "omx_f32_contig": (H5Contig, "omx_f32_contig.omx"),
    "npy": (Npy, "npy"),
    "zarr_lz4": (Zarr, "zarr_lz4.zarr"),
    "zarr_zstd": (Zarr, "zarr_zstd.zarr"),
    "feather": (Feather, "wide.feather"),
    "feather_lz4": (Feather, "wide_lz4.feather"),
    "parquet": (Parquet, "wide.parquet"),
}


def open_format(fmt, data=DATA):
    cls, rel = FORMATS[fmt]
    return cls(os.path.join(data, rel))


def files_of(fmt, data=DATA):
    p = os.path.join(data, FORMATS[fmt][1])
    if os.path.isdir(p):
        return [os.path.join(dp, f) for dp, _, fs in os.walk(p) for f in fs]
    return [p]
