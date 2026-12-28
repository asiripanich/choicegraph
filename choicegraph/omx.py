"""OMX files, the exchange format for matrices, in and out of a skim store (`skimstore`).

`convert_omx` makes a store of one or more files and `make_store` does so only when there is no store yet, or one of
other files; `export_omx` writes a store back to a file, and `write_omx` any matrices. How a file lays out its matrices,
zones and attributes, the choice of what to take, and the processes that share a big conversion stay in here.
"""

from __future__ import annotations

import functools
import json
import os
import pickle
import subprocess
import sys
import time
import zlib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fnmatch import fnmatch
from itertools import repeat
from pathlib import Path
from typing import Any

import numpy as np

from .data import RowIndex
from .errors import DataError
from .machine import cores
from .skimstore import ALL, Entry, SkimStore, SkimStoreWriter, writing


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
        source = json.loads((Path(folder) / "manifest.json").read_bytes())["source"]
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
    mapping: str | None = None,
    rename: dict[str, str] | None = None,
    include=None,
    exclude=(),
    zones=None,
    overwrite: bool = False,
    codes: str = "exact",
    workers: int | None = None,
) -> Path:
    """One-off conversion of one or more OMX files to a skim store.

    * Matrix names are split on ``__`` into (name, period), ActivitySim style:
      ``CAR_TIME__AM`` -> ("CAR_TIME", "AM"); ``DIST`` -> ("DIST", "ALL").
      ``rename`` maps original OMX names to new full names first.
    * Zone ids come from the OMX mapping (``mapping`` names it if there are
      several; with none, zones are numbered 1..Z and the manifest says so).
    * ``exclude`` is a pattern (``BIKE__*``) or a list of them: matrices whose names match one
      are left out, and ``include`` the names of the only ones to take. ``zones`` keeps only those
      zone ids, in that order (every one must be in the file); then a matrix is read whole, one at
      a time, to pick them from.
    * Reads each matrix straight into its float32 file: memory use stays at a
      few MB whatever the file size (with ``zones``: one matrix of the file).
      Matrices of up to 128 zones stay in memory instead, at most 96 KB each.
    * ``codes="exact"`` keeps the matrices of a skim (all its periods) as integer codes and a
      table of each one's values when none has more than 65,536 distinct values
      (``SkimStoreWriter.encode``); every cell reads back the same float32. This is done once
      a skim's matrices are all written as float32. ``codes="off"`` keeps every matrix float32.
    * Records, per matrix, the largest change float32 storage made, so a
      modeller can see that nothing important was lost.
    * Converts a skim (all its periods) at a time, ``workers`` skims at once in separate
      processes (decompressing the OMX is the slowest part and runs on one core each). The store
      is the same whatever ``workers`` is. Left out, it is the number of cores (at most 8) for a
      conversion big enough to repay starting processes, and 1 for a small one; each process
      holds a few matrices at a time. ``workers=1`` converts in this process.
    """
    if codes not in ("exact", "off"):
        raise DataError(f"codes is 'exact' or 'off', not {codes!r}")
    if isinstance(omx_paths, (str, Path)):
        omx_paths = [omx_paths]
    if gone := [str(p) for p in omx_paths if not Path(p).exists()]:
        raise DataError(f"{', '.join(gone)}: the skim file is not there")
    include = [include] if isinstance(include, str) else include
    exclude = [exclude] if isinstance(exclude, str) else exclude
    plan = _read_omx([Path(p) for p in omx_paths], mapping, rename or {}, include, exclude, zones)
    w = SkimStoreWriter(folder, plan.zone_ids, source=plan.source, overwrite=overwrite)
    by_name: dict[str, list[_Matrix]] = {}
    for m in plan.matrices:
        by_name.setdefault(m.name, []).append(m)
    skims = sorted(by_name.values(), key=len, reverse=True)
    if workers is None:
        big = len(plan.matrices) * w.shape[0] * w.shape[1] >= _PARALLEL_CELLS
        workers = min(cores.available(), 8) if big else 1
    workers = min(workers, len(skims))
    if workers > 1:
        _convert_in_processes(w, skims, plan.rows, codes == "exact", workers)
    else:
        _convert_skims(w, skims, plan.rows, codes == "exact")
    place = {(m.name, m.period): at for at, m in enumerate(plan.matrices)}
    w.entries.sort(key=lambda e: place[e.name, e.period])
    return w.close()


def matrices_of(path: str | Path) -> list[tuple[str, str]]:
    """The skim and the period of each matrix of an OMX file, from its header alone."""
    import h5py

    with h5py.File(path, "r") as f:
        return [_skim_of(key) for key in f["data"].keys()]


def _skim_of(name: str) -> tuple[str, str]:
    """The skim and the period that a matrix of this name becomes: SOV_TIME__AM is SOV_TIME in AM."""
    skim, _, period = name.partition("__")
    return skim, period or ALL


@dataclass
class _Matrix:
    """A matrix to convert: its file, its name there, and the skim and period it becomes."""

    file: Path
    key: str
    name: str
    period: str


@dataclass
class _Plan:
    """What `convert_omx` makes a store of."""

    matrices: list[_Matrix]  # in the order of the manifest
    zone_ids: np.ndarray
    rows: np.ndarray | None  # where each of these zones is in the files; None when they are the files' zones
    source: dict[str, Any]  # the manifest's record of the files


def _read_omx(paths: list[Path], mapping: str | None, rename: dict[str, str], include, exclude, zones) -> _Plan:
    """What the OMX files hold and what of it to convert, from their headers alone. Refuses files that do not go
    together, and choices that leave nothing or give two matrices one name."""
    import h5py

    zone_ids = map_name = shape = None
    matrices: list[_Matrix] = []
    for p in paths:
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
                if (include is None or k in include) and not any(fnmatch(k, pattern) for pattern in exclude):
                    matrices.append(_Matrix(p, k, *_skim_of(rename.get(k, k))))
    if shape is None:
        raise DataError("convert_omx: no OMX files given")
    if not matrices:
        raise DataError(f"convert_omx: include= and exclude= leave no matrix of {', '.join(p.name for p in paths)}")
    if zone_ids is None:
        zone_ids = np.arange(1, shape[0] + 1)
    rows = None
    if zones is not None:
        zones = np.asarray(zones)
        rows = RowIndex(zone_ids).find(zones)
        if (bad := rows < 0).any():
            raise DataError(f"{paths[0].name}: no zone {zones[bad][:5].tolist()}")
        zone_ids = zones
    seen: dict[tuple[str, str], _Matrix] = {}
    for m in matrices:
        first = seen.setdefault((m.name, m.period), m)
        if first is not m:
            raise DataError(f"{m.name}/{m.period} is in both {first.file}:{first.key} and {m.file}:{m.key}")
    source = {
        "omx": file_records(paths),
        "mapping": map_name,
        "zones_from": "omx mapping" if map_name else "numbered 1..Z (no mapping)",
        **({} if zones is None else {"zones_kept": len(zones), "of": shape[0]}),
    }
    return _Plan(matrices, zone_ids, rows, source)


_PARALLEL_CELLS = 1 << 27  # cells in a conversion (matrices x zones^2) that repay starting processes


def _convert_in_processes(
    w: SkimStoreWriter, skims: list[list[_Matrix]], rows: np.ndarray | None, encode: bool, workers: int
) -> None:
    """`_convert_skims` in `workers` new Python processes, each given its share of the skims (the biggest
    first, to the one with the fewest matrices so far)."""
    shares: list[list[list[_Matrix]]] = [[] for _ in range(workers)]
    for skim in skims:
        min(shares, key=lambda share: sum(map(len, share))).append(skim)
    code = f"import sys; sys.path[:] = {sys.path!r}; from choicegraph.omx import _convert_worker; _convert_worker()"

    def run(share: list[list[_Matrix]]) -> list[Entry]:
        child = subprocess.Popen(
            [sys.executable, "-P", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out, err = child.communicate(pickle.dumps((w, share, rows, encode)))
        if child.returncode:
            raise DataError(f"skim conversion process failed:\n{err.decode(errors='replace')[-2000:]}")
        return pickle.loads(out)

    with ThreadPoolExecutor(workers) as pool:
        made = list(pool.map(run, shares))
    w.entries += [entry for entries in made for entry in entries]


def _convert_worker() -> None:
    """The other end of `_convert_in_processes`: read its share from stdin, convert it, write the entries of the
    matrices to stdout (which anything else a library prints is kept off by pointing it at stderr)."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    w, *share = pickle.loads(sys.stdin.buffer.read())
    _convert_skims(w, *share)
    out.write(pickle.dumps(w.entries))
    out.flush()


def _convert_skims(w: SkimStoreWriter, skims: list[list[_Matrix]], rows: np.ndarray | None, encode: bool) -> None:
    """Write the matrices of each skim from their OMX files to `w` (of these rows and columns), and keep them as
    codes with `encode`."""
    import h5py

    for skim in skims:
        for m in skim:
            with h5py.File(m.file, "r") as f, w.filling(m.name, m.period, source=m.key) as kept:
                w.entries[-1].note = _copy_matrix(f["data"][m.key], kept, rows)
            del kept  # `encode` replaces the file of a big one, which Windows does not while it is mapped
        if encode:
            w.encode(skim[0].name)


def _copy_matrix(given, kept: np.ndarray, rows: np.ndarray | None) -> dict[str, Any]:
    """Fill `kept` with a matrix of an OMX file, a band at a time. Gives the manifest's note on it: its type in the
    file, the largest change that storing it as float32 made, and its attributes."""
    note: dict[str, Any] = {"source_dtype": given.dtype.name}
    whole = given if rows is None else given[:][np.ix_(rows, rows)]
    band = max(1, (64 << 20) // (given.shape[1] * 8))  # ~64 MB of source rows at a time
    worst, overflowed = 0.0, 0
    for r0 in range(0, len(kept), band):
        block = whole[r0 : r0 + band]
        kept[r0 : r0 + band] = block
        if block.dtype != np.float32:
            change, lost = _change(block, kept[r0 : r0 + band])
            worst, overflowed = max(worst, change), overflowed + lost
    if (missing := given.attrs.get("NA")) is not None:
        note["na_value"] = float(missing)
    if given.dtype != np.float32:
        note["max_relative_change"] = worst
        if overflowed:
            note["overflowed_to_inf"] = overflowed
    if attrs := {a: _jsonable(v) for a, v in given.attrs.items()}:
        note["attrs"] = attrs
    return note


def _change(given: np.ndarray, kept: np.ndarray) -> tuple[float, int]:
    """The largest relative change of a cell between `given` and `kept`, and how many finite ones became infinite."""
    back = kept.astype(given.dtype)
    off = back != given  # the others changed by 0
    if not off.any():
        return 0.0, 0
    was, now = given[off], back[off]
    diff = np.abs(now - was)
    with np.errstate(invalid="ignore", divide="ignore"):
        change = np.where(was != 0, diff / np.abs(was), diff)
    finite = np.isfinite(change)
    lost = np.isfinite(was) & ~np.isfinite(now)
    return float(change[finite].max(initial=0.0)), int(np.count_nonzero(lost))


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


def export_omx(store: SkimStore | str | Path, path: str | Path, *, mapping: str | None = None) -> Path:
    """Write a store back to a standard OMX file (chunked, gzip) for tools
    that still need OMX: Cube, Emme, TransCAD, ActivitySim, viewers."""
    store = store if isinstance(store, SkimStore) else SkimStore(store)

    def tables():
        for e in store.manifest["matrices"]:
            n, per = e["name"], e["period"]
            key = e.get("source_name") or (n if per == ALL else f"{n}__{per}")
            yield key, np.asarray(store.matrix(n, per))  # a coded matrix, one at a time, decoded

    mapping = mapping or store.manifest["zones"].get("mapping") or "zone_number"
    return write_omx(path, store.zone_ids, tables(), mapping=mapping)


def write_omx(path: str | Path, zone_ids, tables, *, mapping: str = "zone_number") -> Path:
    """Write (name, matrix) pairs, one at a time, as a standard OMX file (chunked, gzip). For matrices a
    step has in memory (ActivitySim's trip matrices): no skim store is made on the way.

    The chunks are compressed here, on this process's threads: HDF5 would compress them one after the other,
    which is nearly all the time a file takes."""
    import h5py

    zone_ids = np.asarray(zone_ids)
    Z = len(zone_ids)
    rows = min(64, Z)  # of a chunk
    with h5py.File(path, "w") as f, ThreadPoolExecutor(cores.threads()) as pool:
        f.attrs["OMX_VERSION"] = np.bytes_("0.2")
        f.attrs["SHAPE"] = np.array([Z, Z], np.int32)
        f.create_group("lookup").create_dataset(mapping, data=zone_ids)
        g = f.create_group("data")
        for key, m in tables:
            m = np.asarray(m)
            if m.shape != (Z, Z):
                raise DataError(f"{path}: {key} has shape {m.shape}, expected {(Z, Z)}")
            ds = g.create_dataset(
                key, m.shape, m.dtype, chunks=(rows, Z), compression="gzip", compression_opts=1, shuffle=True
            )
            firsts = range(0, Z, rows)
            chunks = pool.map(_packed_chunk, [m[i : i + rows] for i in firsts], repeat(rows * Z * m.itemsize))
            for first, chunk in zip(firsts, chunks):
                ds.id.write_direct_chunk((first, 0), chunk)
    return Path(path)


def _packed_chunk(rows: np.ndarray, size: int) -> bytes:
    """Rows of a matrix as HDF5 stores a chunk of `size` bytes under its shuffle and gzip filters: the first byte
    of every cell, then every second byte and so on, compressed. Rows the matrix does not fill are 0."""
    cells = np.ascontiguousarray(rows).view(np.uint8)
    if not cells.any():  # most chunks of a trip matrix
        return _zero_chunk(size)
    planes = np.zeros((rows.itemsize, size // rows.itemsize), np.uint8)
    planes[:, : rows.size] = cells.reshape(-1, rows.itemsize).T
    return zlib.compress(planes.data, 1)


@functools.lru_cache(maxsize=1)
def _zero_chunk(size: int) -> bytes:
    return zlib.compress(bytes(size), 1)
