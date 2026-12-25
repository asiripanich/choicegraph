"""Skim store: a folder of memory-mapped matrices, read on demand.

Why not OMX at run time
-----------------------
OMX is HDF5 with gzip, chunked, usually float64. Every read of any part of a
matrix decompresses whole chunks on one thread, and the usual loader reads
every matrix in full into each process's own memory before the model starts.
This store keeps OMX as the exchange format (convert once, export back when a
tool needs it) and gives the engine plain float32 arrays that the operating
system pages in only where they are touched and shares between processes.

Layout
------
    <store>/manifest.json   format, shape, dtype, zone mapping name, the data file, matrices, source
    <store>/zones.npy       zone ids, in matrix row order (from the OMX mapping)
    <store>/skims.bin       every matrix, back to back, each starting at a multiple of 16,384 bytes;
                            then every coded matrix's table of values (float32, 64-byte aligned)
    <store>/transposed/<NAME>__<PERIOD>.npy   a matrix with its axes swapped, made when a kernel first asks
    <store>/.lock           held by the process that is writing the store, so that two never do at once

One data file, so a run holds one file handle for the whole store however many matrices it reads
(Python's ``mmap`` keeps a handle for each map, and a store used to hold a file, and a handle, per
matrix: about 1,500 for the MTC region, more than a Mac Terminal allows). The manifest says where
each matrix is: ``offset`` and ``dtype`` of its cells; a coded one also ``values_offset`` and
``distinct``. The 16 KB alignment is Apple Silicon's page size (a multiple of the 4 KB pages
elsewhere): no page is shared by two matrices, so one matrix's region can be advised alone, and
every array starts aligned for its type. The padding costs under 0.5%. Read a matrix through
``SkimStore(folder).matrix(name, period)``, or ``choicegraph skims``, or ``export_omx``; it is no
longer a ``.npy`` that ``numpy.load`` opens alone.

A matrix with few distinct values is kept as integer codes (uint8 for at most 256 values,
uint16 for at most 65,536) and a table of its values: the manifest entry then has ``codes`` (the
code type), ``values_offset`` and ``distinct``, and the matrix's region holds the codes. A cell is
``values[codes[o, d]]``, bit for bit the float32 the plain store holds (``data.CodedMatrix``). Any
other matrix is float32. Skim versions a run writes are float32, one small ``skims.bin`` each.

Matrices without a period are stored under period "ALL" and are returned for
any period asked for.
"""

from __future__ import annotations

import hashlib
import json
import mmap
import os
import shutil
import tempfile
import time
import pickle
import subprocess
import sys
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import numpy as np

from . import _cores as _capped
from ._cache import lock_file
from ._limits import ensure_open_files
from .data import CodedMatrix, DataError, PeriodGroups, Skims

ALIGN = 16384  # each matrix starts at a multiple of this many bytes in skims.bin
VALUES_ALIGN = 64  # and each table of values at a multiple of this
MAX_CODES = 1 << 16  # distinct values a matrix may have to be kept as codes
ALL = "ALL"


# ------------------------------------------------------------------ reading
class IndexedSkims(Skims):
    """Skims that find zones in a table indexed by id, when ids are small integers
    (typical): O(1) and vectorised."""

    def __init__(self, zone_ids, matrices: dict[tuple[str, str], np.ndarray]):
        super().__init__(zone_ids, matrices)
        ids = self.zone_ids
        self._dense = None
        if ids.dtype.kind in "iu" and len(ids) and ids.min() >= 0 and ids.max() < 50 * len(ids) + 1_000_000:
            self._dense = np.full(int(ids.max()) + 1, -1, np.int64)
            self._dense[ids] = np.arange(len(ids))

    def positions(self, zones) -> np.ndarray:
        zones = np.asarray(zones)
        if self._dense is not None and zones.dtype.kind in "iu":
            flat = zones.ravel()
            if flat.size and (flat.min() < 0 or flat.max() >= len(self._dense)):
                raise DataError(_bad_zones(flat, self._dense))
            pos = self._dense[flat]
            if (pos < 0).any():
                raise DataError(_bad_zones(flat, self._dense))
            return pos.reshape(zones.shape)
        return super().positions(zones)


class SkimStore(IndexedSkims):
    """Lazy, read-only, shareable skims. Drop-in for ``Skims`` in a DataContext.

    Nothing is read when the store opens. ``matrix()`` maps the file the first
    time it is asked for; ``lookup()`` then touches only the pages holding the
    requested OD pairs. Every process that opens the same store shares one copy
    in the operating system's page cache.
    """

    def __init__(self, folder: str | Path, *, access: str = "normal", prefetch: str = "declared"):
        if prefetch not in ("declared", "off"):
            raise DataError(f"prefetch must be 'declared' or 'off', not {prefetch!r}")
        self.folder = Path(folder)
        self.prefetch_mode = prefetch
        self._warm: set[tuple[str, str]] = set()
        mf = self.folder / "manifest.json"
        if not mf.exists():
            raise DataError(f"{self.folder} is not a skim store (no manifest.json)")
        self.manifest = json.loads(mf.read_text())
        if "data" not in self.manifest:  # the layout before skims.bin: one .npy per matrix
            raise DataError(
                f"{mf}: this skim store has one file per matrix; rebuild it from its OMX file with convert_omx"
            )
        # The data file's map keeps one handle for the run, and so does each transposed matrix made later.
        ensure_open_files(8, f"the skim store {self.folder}")
        self.access = access
        self._entries = {(e["name"], e["period"]): e for e in self.manifest["matrices"]}
        self._open: dict[tuple[str, str], Any] = {}
        self._transposed: dict[tuple[str, str], Any] = {}
        super().__init__(np.load(self.folder / "zones.npy"), self._open)
        self.dtype = np.dtype(self.manifest["dtype"])
        self.shape = tuple(self.manifest["shape"])
        data = self.manifest["data"]
        self._data_path = self.folder / data["file"]
        size = self._data_path.stat().st_size
        if size != data["bytes"]:
            raise DataError(f"{self._data_path} is {size} bytes, its manifest says {data['bytes']}")
        self._map = _map_file(self._data_path) if data["bytes"] else None

    # -- Skims interface --------------------------------------------------
    def names(self) -> set[str]:
        return {n for n, _ in self._entries}

    @property
    def coding(self) -> dict[str, str]:
        """The skims kept as codes, by name: "uint8" or "uint16" (the type of the codes in every period)."""
        kinds: dict[str, set[str]] = {}
        for (name, _), e in self._entries.items():
            kinds.setdefault(name, set()).add(e.get("codes", "float32"))
        return {name: next(iter(k)) for name, k in kinds.items() if len(k) == 1 and next(iter(k)) != "float32"}

    def periods(self) -> list[str]:
        ps = sorted({p for _, p in self._entries if p != ALL})
        return ps or [ALL]

    def matrix(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        """The matrix, memory-mapped: a float32 array, or a `CodedMatrix` when the store keeps it as codes."""
        key = (name, period) if (name, period) in self._entries else (name, ALL)
        m = self._open.get(key)
        if m is None:
            e = self._entries.get(key)
            if e is None:
                have = sorted(p for n, p in self._entries if n == name)
                raise DataError(
                    f"skim {name!r} has no period {period!r}" + (f" (has {have})" if have else " (no such skim)")
                )
            m = self._view(e["offset"], np.dtype(e["dtype"]), self.shape)
            if self.access == "random":
                # no read-ahead. Measured slower for OD lookups at 5,000 zones (59 s vs 6 s for
                # 1M tours x 12 skims, cold), so only for very sparse use on slow storage
                _madvise(self._map, e["offset"], m.nbytes)
            if "codes" in e:
                m = CodedMatrix(m, self._view(e["values_offset"], np.dtype(np.float32), (e["distinct"],)))
            self._open[key] = m
        return m

    def _view(self, offset: int, dtype: np.dtype, shape: tuple[int, ...]) -> np.ndarray:
        """A read-only array over the data file's map: no read, no copy, no new file handle."""
        if self._map is None:
            raise DataError(f"{self._data_path} holds no matrices")
        return np.frombuffer(self._map, dtype=dtype, count=int(np.prod(shape)), offset=offset).reshape(shape)

    def transposed(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        """The matrix with its zone axes swapped (`Skims.transposed`), kept in its own file in
        the store's ``transposed`` folder, memory-mapped (a coded matrix's file holds its codes,
        and the table of values is the matrix's own). It is made the first time a kernel asks (by
        whichever process gets there first, under a temporary name and renamed whole), so
        every process and scenario on the store shares one copy in the page cache. A folder
        that cannot be written to gives a copy held by this object instead."""
        key = (name, period) if (name, period) in self._entries else (name, ALL)
        held = self._transposed
        if key not in held:
            matrix = self.matrix(*key)  # the error of a skim the store lacks
            source = matrix.codes if isinstance(matrix, CodedMatrix) else matrix
            path = self.folder / "transposed" / f"{key[0]}__{key[1]}.npy"
            try:
                if not _newer(path, self._data_path):
                    path.parent.mkdir(exist_ok=True)
                    _write_transposed(source, path)
                found = np.load(path, mmap_mode="r")
                if found.shape != source.shape[::-1]:
                    raise OSError(f"{path} is not the matrix's transpose")
            except OSError:
                found = np.ascontiguousarray(source.T)
                found.flags.writeable = False
            held[key] = CodedMatrix(found, matrix.values) if isinstance(matrix, CodedMatrix) else found
        return held[key]

    def gather(self, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
        if isinstance(period, PeriodGroups):  # periods factorised once per bind
            return super().gather(name, o, d, period)
        period = np.asarray(period)
        if period.ndim == 0:
            return self.matrix(name, str(period))[o, d].astype(float)
        period = np.broadcast_to(period, o.shape)
        labels, code = np.unique(period.ravel(), return_inverse=True)
        code = code.reshape(o.shape)
        out = np.empty(o.shape, dtype=float)
        for k, p in enumerate(labels):
            mask = code == k
            out[mask] = self.matrix(name, str(p))[o[mask], d[mask]]
        return out

    # -- run planning -----------------------------------------------------
    def keys_for(self, names=None, periods=None) -> list[tuple[str, str]]:
        names = set(self.names()) if names is None else set(names)
        missing = names - self.names()
        if missing:
            raise DataError(f"skims not in store: {sorted(missing)}")
        return [k for k in self._entries if k[0] in names and (periods is None or k[1] in periods or k[1] == ALL)]

    def memory_plan(self, names=None, periods=None) -> dict:
        """Bytes the run may touch. Shared by all processes on the machine,
        held in the page cache (not counted against each process)."""
        keys = self.keys_for(names, periods)
        nbytes = sum(self._nbytes(self._entries[k]) for k in keys)
        return {
            "matrices": len(keys),
            "bytes": nbytes,
            "gb": round(nbytes / 1e9, 2),
            "per_matrix_mb": round(float(np.prod(self.shape)) * self.dtype.itemsize / 1e6, 1),
        }

    def _nbytes(self, e: dict) -> int:
        """Bytes of the data file that hold one matrix: its cells (codes or float) and its table of values."""
        return int(np.prod(self.shape)) * np.dtype(e["dtype"]).itemsize + (4 * e["distinct"] if "codes" in e else 0)

    def prefetch(self, names=None, periods=None) -> float:
        """Read the chosen matrices once, sequentially, into the page cache.
        Turns thousands of small random reads into a few large ones: use it on
        network drives and before a run that will touch most of each matrix.
        Returns seconds taken."""
        return self._read(self.keys_for(names, periods))

    def warm(self, names, periods=None) -> float:
        """Prefetch the matrices a model step declares, once per process.

        Called by the engine when a model binds, with the skims its spec reads
        and the periods its choosers use. Matrices already read by this store
        are skipped. Cold scattered reads of a 5,000-zone store took 127 s for
        a 1M-tour step; reading the same 36 matrices sequentially first took
        1.8 s. Open the store with ``prefetch="off"`` to skip this, for example
        when a step reads a handful of cells straight off a network drive.
        Returns seconds taken."""
        return self.warm_keys(self.keys_for(names, periods))

    def serves(self, name: str, period: str) -> tuple[str, str] | None:
        """The stored key that answers (name, period), or None."""
        for key in ((name, period), (name, ALL)):
            if key in self._entries:
                return key
        return None

    def warm_keys(self, keys) -> float:
        """warm() for stored (name, period) keys, as a stack hands each layer its own."""
        if self.prefetch_mode == "off":
            return 0.0
        keys = [k for k in keys if k not in self._warm]
        if not keys:
            return 0.0
        t = self._read(keys)
        self._warm.update(keys)
        return t

    def _read(self, keys) -> float:
        """Read the byte ranges of these matrices from the data file once, in file order, merging
        ranges that touch (or sit a padding apart), so the pages are in the shared cache."""
        t = time.perf_counter()
        ranges = []
        for key in keys:
            e = self._entries[key]
            ranges.append((e["offset"], e["offset"] + int(np.prod(self.shape)) * np.dtype(e["dtype"]).itemsize))
            if "codes" in e:
                ranges.append((e["values_offset"], e["values_offset"] + 4 * e["distinct"]))
        merged: list[list[int]] = []
        for start, end in sorted(ranges):
            if merged and start - merged[-1][1] <= ALIGN:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        buf = bytearray(16 << 20)
        view = memoryview(buf)
        with open(self._data_path, "rb", buffering=0) as fh:
            for start, end in merged:
                fh.seek(start)
                left = end - start
                while left > 0:
                    got = fh.readinto(view[: min(left, len(buf))])
                    if not got:
                        break
                    left -= got
        return time.perf_counter() - t

    def release(self) -> None:
        """Drop the matrices and close the map (pages stay in the shared cache for other processes).
        A view still held elsewhere keeps the map open until it is let go."""
        self._open.clear()
        self._transposed.clear()
        if self._map is not None:
            try:
                self._map.close()
                self._map = None
            except BufferError:
                pass  # an array over it is still in use; the map closes when the last one goes

    def __repr__(self) -> str:
        z = self.shape[0]
        return (
            f"SkimStore({str(self.folder)!r}: {len(self._entries)} matrices, {z} zones, "
            f"{self.dtype}, {len(self.names())} names x {len(self.periods())} periods)"
        )

    # -- copies -----------------------------------------------------------
    @classmethod
    def open(
        cls,
        folder: str | Path,
        *,
        local_copy: str | Path | None = None,
        access: str = "normal",
        prefetch: str = "declared",
    ) -> "SkimStore":
        """Open a store. With ``local_copy``, first sync it to that folder (a
        local disk) and open the copy: the right thing when the store sits on
        a network drive, since every process on the machine then shares one
        local copy instead of pulling pages across the network."""
        if local_copy is not None:
            folder = sync_store(folder, local_copy)
        return cls(folder, access=access, prefetch=prefetch)


class SkimStack(Skims):
    """A skim version laid over a base store: each (name, period) reads the version
    when it holds that matrix, else the base. A loop's assignment writes a version
    holding only the matrices it changed (CAR_TIME and CAR_DIST, say); walk and
    transit skims keep coming from the base. Both share one zone system.

    Prefetching goes to the layer that serves each matrix, and each store keeps its
    own record of what it has read, so a new version is read afresh."""

    def __init__(self, base: Skims | None, version: SkimStore):
        if base is not None and not np.array_equal(np.asarray(base.zone_ids), version.zone_ids):
            raise DataError(f"skim version {version.folder} has other zone ids than the store it lies over")
        self.base, self.version = base, version
        self.layers: list[Skims] = [version] if base is None else [version, base]  # newest first
        super().__init__(version.zone_ids, {})

    def _layer(self, name: str, period: str) -> Skims:
        if self.version.serves(name, period) is not None or self.base is None:
            return self.version
        return self.base

    def names(self) -> set[str]:
        return set().union(*(layer.names() for layer in self.layers))

    def periods(self) -> list[str]:
        ps = sorted({p for layer in self.layers for p in layer.periods() if p != ALL})
        return ps or [ALL]

    def matrix(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        return self._layer(name, period).matrix(name, period)

    def transposed(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        return self._layer(name, period).transposed(name, period)

    def positions(self, zones) -> np.ndarray:
        return self.version.positions(zones)

    def warm(self, names, periods=None) -> float:
        periods = list(periods) if periods else self.periods()
        t = 0.0
        for layer in self.layers:
            if not isinstance(layer, SkimStore):
                continue
            keys = {
                key
                for n in names
                for p in [*periods, ALL]
                if self._layer(n, p) is layer and (key := layer.serves(n, p)) is not None
            }
            t += layer.warm_keys(sorted(keys))
        return t

    def __repr__(self) -> str:
        return f"SkimStack(version {str(self.version.folder)!r} over {self.base!r})"


def _map_file(path: Path) -> mmap.mmap:
    """The whole file, mapped read-only. The map keeps one file handle; the one opened here is closed."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        return mmap.mmap(fd, 0, access=mmap.ACCESS_READ)
    finally:
        os.close(fd)


def _newer(path: Path, than: Path) -> bool:
    """Whether `path` exists and was written after `than`."""
    try:
        return path.stat().st_mtime_ns >= than.stat().st_mtime_ns
    except OSError:
        return False


def _write_transposed(matrix: np.ndarray, path: Path) -> None:
    """The transpose of `matrix` as a .npy at `path`, whole or not at all, in strips so that
    no second copy of the matrix is held (a 5,000-zone matrix is 100 MB)."""
    handle, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # new, mode 0600
    os.close(handle)
    try:
        out = np.lib.format.open_memmap(scratch, mode="w+", dtype=matrix.dtype, shape=matrix.shape[::-1])
        step = max(1, (8 << 20) // max(1, matrix.shape[0] * matrix.dtype.itemsize))
        for first in range(0, matrix.shape[1], step):
            out[first : first + step] = matrix[:, first : first + step].T
        out.flush()
        del out
        os.chmod(scratch, 0o644)
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise


def _madvise(m: mmap.mmap | None, offset: int, length: int) -> None:
    """Tell the system a matrix's region is read at random. Advice only: where it is refused, it is skipped."""
    try:
        if m is not None:
            m.madvise(mmap.MADV_RANDOM, offset, length)
    except (AttributeError, OSError, ValueError):
        pass


def _bad_zones(flat, dense) -> str:
    ok = (flat >= 0) & (flat < len(dense))
    bad = ~ok
    bad[ok] = dense[flat[ok]] < 0
    vals = np.unique(flat[bad])
    rows = np.flatnonzero(bad)[:5]
    return (
        f"zone ids not in skim zone system: {vals[:10].tolist()}"
        f"{' ...' if len(vals) > 10 else ''} (first at positions {rows.tolist()})"
    )


@contextmanager
def writing(folder: str | Path) -> Iterator[None]:
    """Hold a store's folder while writing it, so that of several processes that want the same store one writes it
    and the others wait for it. Look again at what is there once inside: another may just have written it."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with lock_file(folder / ".lock", mode=0o666):  # everyone who may write the store may lock it
        yield


def sync_store(src: str | Path, dst: str | Path) -> Path:
    """Copy a store to ``dst`` unless an identical copy is already there
    (same manifest content). Copies the data first and the manifest last, so a
    half-finished copy is never mistaken for a good one."""
    src, dst = Path(src), Path(dst)
    want = (src / "manifest.json").read_bytes()

    def there() -> bool:
        return (dst / "manifest.json").exists() and (dst / "manifest.json").read_bytes() == want

    if there():
        return dst
    with writing(dst):
        if there():  # another process copied it meanwhile
            return dst
        (dst / "manifest.json").unlink(missing_ok=True)
        m = json.loads(want)
        # every file, whatever its size says: a store made again from new values has files as big as the old ones
        for f in m.get("files") or ["zones.npy", m["data"]["file"]]:  # a small zones folder lists its files
            tmp = dst / f"{f}.partial"
            shutil.copyfile(src / f, tmp)
            os.replace(tmp, dst / f)  # a copy cut short is never taken for the file
        (dst / "manifest.json").write_bytes(want)
    return dst


# ------------------------------------------------------------------ writing
@dataclass
class _Entry:
    name: str
    period: str
    file: str  # its scratch file until close() packs it into skims.bin
    source: str | None = None
    codes: str | None = None  # the type of a coded matrix's codes; the scratch file then holds them
    values: str | None = None  # and the scratch file of its distinct values
    distinct: int | None = None
    offset: int = 0  # where its cells start in skims.bin (set by close)
    dtype: str = ""
    values_offset: int = 0


class SkimStoreWriter:
    """Write a store one matrix at a time (never holds more than one in memory).

    with SkimStoreWriter("skims/2026_base", zone_ids) as w:
        w.add("CAR_TIME", "AM", array)

    Each matrix goes to a scratch file in ``<store>/.scratch`` as it is added (and a skim is
    recoded there by ``encode``); ``close()`` packs them one by one into ``skims.bin``, deleting
    each scratch file once it is in, then writes the manifest. The store is valid only when the
    manifest exists. Disk use peaks at the scratch matrices plus the pack, as the loose files did.
    """

    def __init__(
        self, folder: str | Path, zone_ids, *, dtype="float32", source: dict | None = None, overwrite: bool = False
    ):
        self.folder = Path(folder)
        if (self.folder / "manifest.json").exists() and not overwrite:
            raise FileExistsError(f"{self.folder} already holds a skim store (pass overwrite=True)")
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "manifest.json").unlink(missing_ok=True)
        for stale in ("skims.bin", "skims.bin.partial"):
            (self.folder / stale).unlink(missing_ok=True)
        shutil.rmtree(self.folder / ".scratch", ignore_errors=True)
        shutil.rmtree(self.folder / "transposed", ignore_errors=True)
        self.scratch = self.folder / ".scratch"
        self.scratch.mkdir()
        self.zone_ids = np.asarray(zone_ids)
        if len(np.unique(self.zone_ids)) != len(self.zone_ids):
            raise DataError("zone ids are not unique")
        self.dtype = np.dtype(dtype)
        self.source = source or {}
        self.entries: list[_Entry] = []
        self.notes: dict[str, dict] = {}
        Z = len(self.zone_ids)
        self.shape = (Z, Z)

    @classmethod
    def _part(cls, folder: Path, shape: tuple[int, int], dtype: np.dtype) -> "SkimStoreWriter":
        """A writer for some of the matrices of a store whose folder `convert_omx` has made: it keeps
        the entries and notes of the matrices it writes, and writes neither a manifest nor zones."""
        w = object.__new__(cls)
        w.folder, w.shape, w.dtype = Path(folder), shape, np.dtype(dtype)
        w.scratch = w.folder / ".scratch"  # made by the writer of the whole store
        w.zone_ids, w.source, w.entries, w.notes = np.empty(0), {}, [], {}
        return w

    def target(self, name: str, period: str | None, source: str | None = None) -> np.memmap:
        """A writable, file-backed (Z, Z) array to fill in place."""
        _check_name(name)
        period = period or ALL
        _check_name(period)
        if any(e.name == name and e.period == period for e in self.entries):
            raise DataError(f"skim {name}/{period} added twice")
        fname = f"{name}__{period}.npy"
        self.entries.append(_Entry(name, period, fname, source))
        return np.lib.format.open_memmap(self.scratch / fname, mode="w+", dtype=self.dtype, shape=self.shape)

    def add(self, name: str, period: str | None, array, source: str | None = None) -> None:
        array = np.asarray(array)
        if array.shape != self.shape:
            raise DataError(f"skim {name}/{period}: shape {array.shape}, store is {self.shape}")
        t = self.target(name, period, source)
        t[:] = array
        t.flush()
        del t

    def encode(self, name: str) -> bool:
        """Keep a skim's float32 matrices, all written (flushed and closed), as codes and a table of
        each one's values, when none has more than MAX_CODES distinct values: each file is replaced by
        its codes, whole or not at all, and checked to give back every cell bit for bit. False when
        one has more: the skim stays float32 in every period. The codes of all of a skim's periods
        have one width (uint8 when every period has at most 256 values), so that a kernel, which
        Numba compiles for the types of its arrays, is the same for every pair of periods."""
        if self.dtype != np.float32:
            raise DataError("only a float32 store can keep codes")
        entries = [e for e in self.entries if e.name == name]
        found = []
        for e in entries:
            values = _distinct_values(self.scratch / e.file)
            if values is None:
                return False
            found.append(values)
        kind = np.uint8 if max(len(v) for v in found) <= 256 else np.uint16
        for e, values in zip(entries, found):
            e.values = f"{e.name}__{e.period}__V.npy"
            _write_codes(self.scratch / e.file, self.scratch / e.values, values, kind)
            e.codes, e.distinct = np.dtype(kind).name, len(values)
        return True

    def close(self) -> Path:
        total = self._pack()
        manifest = {
            "shape": list(self.shape),
            "dtype": self.dtype.name,
            "zones": {"file": "zones.npy", "count": len(self.zone_ids), "mapping": self.source.get("mapping")},
            "data": {"file": "skims.bin", "bytes": total, "align": ALIGN},
            # to the microsecond: the manifest's digest names the store, so two made one after the other differ
            "created": datetime.now().astimezone().isoformat(),
            "source": self.source,
            "matrices": [
                {
                    "name": e.name,
                    "period": e.period,
                    "offset": e.offset,
                    "dtype": e.dtype,
                    **({"source_name": e.source} if e.source else {}),
                    **({"codes": e.codes, "values_offset": e.values_offset, "distinct": e.distinct} if e.codes else {}),
                    **({"note": self.notes[e.file]} if e.file in self.notes else {}),
                }
                for e in self.entries
            ],
        }
        np.save(self.folder / "zones.npy", self.zone_ids)
        tmp = self.folder / "manifest.json.tmp"
        tmp.write_text(json.dumps(manifest, indent=1))
        os.replace(tmp, self.folder / "manifest.json")  # store becomes valid only now
        return self.folder

    def _pack(self) -> int:
        """Append every scratch matrix to ``skims.bin.partial`` (each at a multiple of ALIGN, then
        deleted), then the tables of values (at a multiple of VALUES_ALIGN), and rename it to
        skims.bin. Returns the file's size."""
        partial = self.folder / "skims.bin.partial"
        tables: list[tuple[_Entry, np.ndarray]] = []
        pos = 0
        with open(partial, "wb") as out:
            for e in self.entries:
                path = self.scratch / e.file
                cells = np.load(path, mmap_mode="r")
                pos = _pad_to(out, pos, ALIGN)
                e.offset, e.dtype = pos, cells.dtype.name
                step = _band_rows(cells.shape, cells.dtype.itemsize)
                for first in range(0, cells.shape[0], step):
                    out.write(np.ascontiguousarray(cells[first : first + step]).data)
                pos += cells.nbytes
                del cells
                path.unlink()
                if e.values:
                    tables.append((e, np.load(self.scratch / e.values)))
                    (self.scratch / e.values).unlink()
            for e, table in tables:
                pos = _pad_to(out, pos, VALUES_ALIGN)
                e.values_offset = pos
                out.write(table.data)
                pos += table.nbytes
            out.flush()
            os.fsync(out.fileno())
        os.chmod(partial, 0o644)
        os.replace(partial, self.folder / "skims.bin")
        shutil.rmtree(self.scratch, ignore_errors=True)
        return pos

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.close()
        else:
            shutil.rmtree(self.scratch, ignore_errors=True)
            (self.folder / "skims.bin.partial").unlink(missing_ok=True)


def _pad_to(out, pos: int, align: int) -> int:
    """Write zeros to `out` (at `pos`) up to the next multiple of `align`; the new position."""
    gap = -pos % align
    if gap:
        out.write(bytes(gap))
    return pos + gap


def _check_name(s: str) -> None:
    if not s or any(c in s for c in '/\\:*?"<>|') or s.startswith("."):
        raise DataError(f"{s!r} can't be used as a skim or period name")


def _band_rows(shape: tuple[int, ...], itemsize: int) -> int:
    """Rows of the bands (about 32 MB each) a matrix is read in."""
    return max(1, (32 << 20) // max(1, shape[1] * itemsize))


def _distinct_values(path: Path) -> np.ndarray | None:
    """The distinct values of the float32 matrix at `path` as bit patterns, sorted, or None when
    there are more than MAX_CODES. Cells are compared by bit pattern, so -0.0, every NaN payload
    and infinity are values of their own and come back exactly. Reads one band at a time; a band's
    values come from one sort (NumPy's vectorised sort is several times faster than `np.unique`,
    which sorts and then copies twice more)."""
    source = np.load(path, mmap_mode="r")
    if source.dtype != np.float32 or source.ndim != 2:
        raise DataError(f"{path} is not a float32 matrix")
    bits = source.view(np.uint32)
    found = np.empty(0, dtype=np.uint32)
    step = _band_rows(bits.shape, 4)
    for first in range(0, bits.shape[0], step):
        ordered = np.sort(bits[first : first + step], axis=None)
        if len(ordered):
            ordered = ordered[np.concatenate(([True], ordered[1:] != ordered[:-1]))]
        found = ordered if not len(found) else np.union1d(found, ordered)
        if len(found) > MAX_CODES:
            return None
    return found


def _codes_of(band: np.ndarray, found: np.ndarray, kind: type) -> np.ndarray:
    """The position of each cell of `band` (uint32 bit patterns) among `found`, as `kind`: a hash
    lookup (Polars), which beats a binary search per cell several times over."""
    import polars as pl

    positions = pl.Series(np.arange(len(found), dtype=kind))
    coded = pl.Series(np.ascontiguousarray(band).reshape(-1)).replace_strict(
        pl.Series(found), positions, return_dtype=pl.UInt8 if kind is np.uint8 else pl.UInt16
    )
    return coded.to_numpy().reshape(band.shape)


def _write_codes(path: Path, values_path: Path, found: np.ndarray, kind: type) -> None:
    """Replace the float32 matrix at `path` by its codes among `found` (its distinct bit patterns,
    sorted), and write the values to `values_path`. Reads and writes one band at a time and
    checks each band's codes against its cells."""
    bits = np.load(path, mmap_mode="r").view(np.uint32)
    step = _band_rows(bits.shape, 4)
    handle, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    os.close(handle)
    try:
        out = np.lib.format.open_memmap(scratch, mode="w+", dtype=kind, shape=bits.shape)
        for first in range(0, bits.shape[0], step):
            band = bits[first : first + step]
            codes = _codes_of(band, found, kind)
            if not (np.take(found, codes) == band).all():
                raise DataError(f"{path.name}: its codes do not give back its cells")
            out[first : first + step] = codes
        out.flush()
        del out
        np.save(values_path, found.view(np.float32))
        os.chmod(scratch, 0o644)
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise


# ------------------------------------------------------------------ OMX in / out
def file_records(paths: Sequence[str | Path]) -> list[dict]:
    """What a manifest keeps of the files a store was made from, for `files_changed`."""
    return [
        {
            "path": str(Path(p).resolve()),
            "bytes": Path(p).stat().st_size,
            "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(Path(p).stat().st_mtime)),
            "mtime": int(Path(p).stat().st_mtime),
        }
        for p in paths
    ]


def files_changed(made_from: list[dict], paths: Sequence[str | Path]) -> bool:
    """Whether these files are others than the ones a store was made from (`file_records`), by name, size and time.
    False when one of them is not there: a store whose files were put away is used as it is."""
    if not paths or not all(Path(p).exists() for p in paths):
        return False

    def known(records: list[dict]) -> list[tuple]:
        return sorted((Path(r["path"]).name, r["bytes"], r.get("mtime", 0)) for r in records)

    return known(made_from) != known(file_records(paths))


def omx_changed(folder: str | Path, omx_paths: Sequence[str | Path]) -> bool:
    """Whether the store in `folder` was made from other OMX files than these. False when there is no store, and
    for a store that was not made from OMX files."""
    try:
        source = json.loads((Path(folder) / "manifest.json").read_text())["source"]
    except (FileNotFoundError, KeyError):
        return False
    return bool(source.get("omx")) and files_changed(source["omx"], omx_paths)


def make_store(folder: str | Path, omx_paths: Sequence[str | Path], *, again: bool = False) -> None:
    """Convert the OMX files to the store in `folder` if it is not there yet; with `again`, also when it was made
    from other files than these. One process converts and any other that asks meanwhile waits for it."""

    def wanted() -> bool:
        return not (Path(folder) / "manifest.json").exists() or (again and omx_changed(folder, omx_paths))

    if not wanted():
        return
    with writing(folder):
        if wanted():  # still, now that no other process is writing it
            convert_omx(omx_paths, folder, overwrite=True)


def convert_omx(
    omx_paths,
    folder: str | Path,
    *,
    dtype: str = "float32",
    sep: str = "__",
    mapping: str | None = None,
    rename: dict[str, str] | None = None,
    include=None,
    exclude=(),
    zones=None,
    overwrite: bool = False,
    check_precision: bool = True,
    codes: str = "exact",
    workers: int | None = None,
) -> Path:
    """One-off conversion of one or more OMX files to a skim store.

    * Matrix names are split on ``sep`` into (name, period), ActivitySim style:
      ``CAR_TIME__AM`` -> ("CAR_TIME", "AM"); ``DIST`` -> ("DIST", "ALL").
      ``rename`` maps original OMX names to new full names first.
    * Zone ids come from the OMX mapping (``mapping`` names it if there are
      several; with none, zones are numbered 1..Z and the manifest says so).
    * ``exclude`` is a pattern (``BIKE__*``) or a list of them: matrices whose names match one
      are left out, and ``include`` the names of the only ones to take. ``zones`` keeps only those zone ids, in that order (every one must
      be in the file); then a matrix is read whole, one at a time, to pick them from.
    * Reads each matrix straight into its float32 file: memory use stays at a
      few MB whatever the file size (with ``zones``: one matrix of the file).
    * ``codes="exact"`` keeps the matrices of a skim (all its periods) as integer codes and a
      table of each one's values when none has more than 65,536 distinct values
      (``SkimStoreWriter.encode``); every cell reads back the same float32. This is done once
      every matrix is written (the store holds them all as float32 meanwhile). ``codes="off"``
      keeps every matrix float32.
    * Records, per matrix, the largest change float32 storage made, so a
      modeller can see that nothing important was lost.
    * Converts a skim (all its periods) at a time, ``workers`` skims at once in separate
      processes (decompressing the OMX is the slowest part and runs on one core each). The store
      is the same whatever ``workers`` is. Left out, it is the number of cores (at most 8) for a
      conversion big enough to repay starting processes, and 1 for a small one; each process
      holds a few matrices at a time. ``workers=1`` converts in this process.
    """
    import h5py

    if codes not in ("exact", "off"):
        raise DataError(f"codes is 'exact' or 'off', not {codes!r}")
    if isinstance(omx_paths, (str, Path)):
        omx_paths = [omx_paths]
    omx_paths = [Path(p) for p in omx_paths]
    if gone := [str(p) for p in omx_paths if not p.exists()]:
        raise DataError(f"{', '.join(gone)}: the skim file is not there")
    include = [include] if isinstance(include, str) else include
    exclude = [exclude] if isinstance(exclude, str) else exclude
    rename = rename or {}
    zone_ids = map_name = None
    shape = None
    plan = []
    for p in omx_paths:
        with h5py.File(p, "r") as f:
            s = tuple(int(x) for x in f.attrs.get("SHAPE", next(iter(f["data"].values())).shape))
            if shape is not None and s != shape:
                raise DataError(f"{p}: shape {s} differs from {shape}")
            shape = s
            maps = list(f["lookup"].keys()) if "lookup" in f else []
            if maps:
                pick = mapping if mapping is not None else (maps[0] if len(maps) == 1 else None)
                if pick is None:
                    raise DataError(f"{p} has mappings {maps}; say which holds zone ids with mapping=")
                if pick not in maps:
                    raise DataError(f"{p}: no mapping {pick!r} (has {maps})")
                ids = np.asarray(f["lookup"][pick])
                if zone_ids is not None and not np.array_equal(ids, zone_ids):
                    raise DataError(f"{p}: zone mapping {pick!r} differs from the other files")
                zone_ids, map_name = ids, pick
            for k in f["data"].keys():
                if include is not None and k not in include:
                    continue
                if any(fnmatch(k, pattern) for pattern in exclude):
                    continue
                full = rename.get(k, k)
                name, _, period = full.partition(sep)
                plan.append((p, k, name, period or ALL))
    if shape is None:
        raise DataError("convert_omx: no OMX files given")
    if not plan:
        raise DataError(f"convert_omx: include= and exclude= leave no matrix of {', '.join(p.name for p in omx_paths)}")
    if zone_ids is None:
        zone_ids, map_name = np.arange(1, shape[0] + 1), None
    rows = None  # with zones=: where each kept zone is in the files
    if zones is not None:
        zones = np.asarray(zones)
        sort = np.argsort(zone_ids)
        rows = sort[np.minimum(np.searchsorted(zone_ids, zones, sorter=sort), len(zone_ids) - 1)]
        if (bad := zone_ids[rows] != zones).any():
            raise DataError(f"{omx_paths[0].name}: no zone {zones[bad][:5].tolist()}")
        zone_ids = zones
    seen: dict[tuple[str, str], str] = {}
    for p, k, n, per in plan:
        if (n, per) in seen:
            raise DataError(f"{n}/{per} is in both {seen[(n, per)]} and {p}:{k}")
        seen[(n, per)] = f"{p}:{k}"
    source = {
        "omx": file_records(omx_paths),
        "mapping": map_name,
        "zones_from": "omx mapping" if map_name else "numbered 1..Z (no mapping)",
        **({} if zones is None else {"zones_kept": len(zones), "of": shape[0]}),
    }
    w = SkimStoreWriter(folder, zone_ids, dtype=dtype, source=source, overwrite=overwrite)
    groups: dict[str, list[tuple[int, Path, str, str, str]]] = {}
    for at, (p, k, n, per) in enumerate(sorted(plan, key=lambda item: omx_paths.index(item[0]))):
        groups.setdefault(n, []).append((at, p, k, n, per))  # `at`: where the matrix is in the manifest
    job = dict(
        folder=Path(folder),
        shape=w.shape,
        dtype=w.dtype.str,
        rows=rows,
        check_precision=check_precision,
        encode=codes == "exact" and w.dtype == np.float32,
    )
    done = [(g, job) for g in sorted(groups.values(), key=len, reverse=True)]
    if workers is None:
        big = len(plan) * w.shape[0] * w.shape[1] >= _PARALLEL_CELLS
        workers = min(_cores(), 8, len(done)) if big else 1
    if workers > 1 and len(done) > 1:
        made = _convert_in_processes(done, min(workers, len(done)))
    else:
        made = [_convert_skim(*d) for d in done]
    entries: dict[int, tuple[_Entry, dict]] = {}
    for group, result in zip((d[0] for d in done), made):
        for item, (entry, note) in zip(group, result):
            entries[item[0]] = (entry, note)
    for at in sorted(entries):
        entry, note = entries[at]
        w.entries.append(entry)
        w.notes[entry.file] = note
    return w.close()


_PARALLEL_CELLS = 1 << 27  # cells in a conversion (matrices x zones^2) that repay starting processes


def _cores() -> int:
    try:
        n = len(os.sched_getaffinity(0))
    except AttributeError:  # macOS
        n = os.cpu_count() or 1
    return min(n, _capped.available())  # --cores caps it


def _convert_in_processes(tasks: list[tuple[list, dict]], workers: int) -> list[list[tuple[_Entry, dict]]]:
    """Run `_convert_skim` over `tasks` in `workers` new Python processes, each given its share of
    the tasks (the biggest first, to the one with least so far) and returning its results, which
    come back in the order of `tasks`."""
    shares: list[list[int]] = [[] for _ in range(workers)]
    load = [0] * workers
    for at in sorted(range(len(tasks)), key=lambda i: -len(tasks[i][0])):
        i = load.index(min(load))
        shares[i].append(at)
        load[i] += len(tasks[at][0])
    code = (
        f"import sys; sys.path[:] = {sys.path!r}; from choicegraph.skimstore import _convert_worker; _convert_worker()"
    )

    def run(share: list[int]) -> list[tuple[int, list[tuple[_Entry, dict]]]]:
        child = subprocess.Popen(
            [sys.executable, "-P", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out, err = child.communicate(pickle.dumps([(at, *tasks[at]) for at in share]))
        if child.returncode:
            raise DataError(f"skim conversion process failed:\n{err.decode(errors='replace')[-2000:]}")
        return pickle.loads(out)

    with ThreadPoolExecutor(workers) as pool:
        results = dict(pair for part in pool.map(run, [s for s in shares if s]) for pair in part)
    return [results[at] for at in range(len(tasks))]


def _convert_worker() -> None:
    """The other end of `_convert_in_processes`: read tasks from stdin, convert them, write the
    results to stdout (which anything else a library prints is kept off by pointing it at stderr)."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    tasks = pickle.loads(sys.stdin.buffer.read())
    out.write(pickle.dumps([(at, _convert_skim(items, job)) for at, items, job in tasks]))
    out.flush()


def _convert_skim(items: list[tuple[int, Path, str, str, str]], job: dict) -> list[tuple[_Entry, dict]]:
    """Convert the matrices of one skim from their OMX files to float32 files in the store's folder
    and, when `job["encode"]`, keep them as codes. Returns each matrix's manifest entry and note,
    in the order of `items`. The work of one process of `convert_omx`."""
    import h5py

    w = SkimStoreWriter._part(job["folder"], job["shape"], np.dtype(job["dtype"]))
    rows, check_precision = job["rows"], job["check_precision"]
    n_rows = job["shape"][0]
    for _, path, k, n, per in items:
        with h5py.File(path, "r") as f:
            ds = f["data"][k]
            tgt = w.target(n, per, source=k)
            note = {"source_dtype": ds.dtype.name}
            whole = None if rows is None else ds[:][np.ix_(rows, rows)]
            band = max(1, (64 << 20) // (ds.shape[1] * 8))  # ~64 MB of source rows at a time
            worst, nan = 0.0, 0
            for r0 in range(0, n_rows, band):
                block = ds[r0 : r0 + band] if whole is None else whole[r0 : r0 + band]
                tgt[r0 : r0 + band] = block
                if check_precision and block.dtype != w.dtype:
                    stored = tgt[r0 : r0 + band]
                    back = stored.astype(block.dtype)
                    # a cell that came back unchanged changed by 0: look only at the others
                    off = back != block
                    if off.any():
                        was, now = block[off], back[off]
                        diff = np.abs(now - was)
                        with np.errstate(invalid="ignore", divide="ignore"):
                            rel = np.where(was != 0, diff / np.abs(was), diff)
                        finite = np.isfinite(rel)
                        if finite.any():
                            worst = max(worst, float(rel[finite].max()))
                        if w.dtype.kind == "f":
                            nan += int(np.count_nonzero(np.isfinite(block) & ~np.isfinite(stored)))
                nan_src = ds.attrs.get("NA")
                if nan_src is not None:
                    note["na_value"] = float(nan_src)
            tgt.flush()
            del tgt
            if check_precision and ds.dtype != w.dtype:
                note["max_relative_change"] = worst
                if nan:
                    note["overflowed_to_inf"] = nan
            attrs = {a: _jsonable(v) for a, v in ds.attrs.items()}
            if attrs:
                note["attrs"] = attrs
            w.notes[f"{n}__{per}.npy"] = note
    if job["encode"]:
        w.encode(items[0][3])
    return [(e, w.notes[e.file]) for e in w.entries]


def _jsonable(v):
    if type(v).__name__ == "Empty":  # h5py's attribute with a type but no value
        return None
    if isinstance(v, bytes):
        return v.decode(errors="replace")
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    return v


def export_omx(
    store: SkimStore | str | Path,
    path: str | Path,
    *,
    sep: str = "__",
    mapping: str | None = None,
    compression: int | None = 1,
    dtype: str | None = None,
) -> Path:
    """Write a store back to a standard OMX file (chunked, gzip) for tools
    that still need OMX: Cube, Emme, TransCAD, ActivitySim, viewers."""
    store = store if isinstance(store, SkimStore) else SkimStore(store)

    def tables():
        for e in store.manifest["matrices"]:
            n, per = e["name"], e["period"]
            key = e.get("source_name") or (n if per == ALL else f"{n}{sep}{per}")
            m = np.asarray(store.matrix(n, per))  # a coded matrix, one at a time, decoded
            yield key, m if dtype is None else m.astype(dtype)

    mapping = mapping or store.manifest["zones"].get("mapping") or "zone_number"
    return write_omx(path, store.zone_ids, tables(), mapping=mapping, compression=compression)


def write_omx(path: str | Path, zone_ids, tables, *, mapping: str = "zone_number", compression: int | None = 1) -> Path:
    """Write (name, matrix) pairs, one at a time, as a standard OMX file (chunked, gzip). For matrices a
    step has in memory (ActivitySim's trip matrices): no skim store is made on the way."""
    import h5py

    zone_ids = np.asarray(zone_ids)
    Z = len(zone_ids)
    with h5py.File(path, "w") as f:
        f.attrs["OMX_VERSION"] = np.bytes_("0.2")
        f.attrs["SHAPE"] = np.array([Z, Z], np.int32)
        f.create_group("lookup").create_dataset(mapping, data=zone_ids)
        g = f.create_group("data")
        kw: dict[str, Any] = dict(chunks=(min(64, Z), Z))
        if compression:
            kw.update(compression="gzip", compression_opts=compression, shuffle=True)
        for key, m in tables:
            g.create_dataset(key, data=m, **kw)
    return Path(path)


def store_digest(folder: str | Path) -> str:
    """Short content id of a store's manifest, for run logs."""
    return hashlib.sha256((Path(folder) / "manifest.json").read_bytes()).hexdigest()[:12]
