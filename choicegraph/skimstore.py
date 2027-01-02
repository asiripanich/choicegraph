"""Skim store: a folder of memory-mapped matrices, read on demand.

Why not OMX at run time
-----------------------
OMX is HDF5 with gzip, chunked, usually float64. Every read of any part of a
matrix decompresses whole chunks on one thread, and the usual loader reads
every matrix in full into each process's own memory before the model starts.
This store keeps OMX as the exchange format (convert once, export back when a
tool needs it: `omx`) and gives the engine plain float32 arrays that the operating
system pages in only where they are touched and shares between processes.

Layout
------
    <store>/manifest.json   shape, dtype, zone mapping name, the data file, when it was made, source, matrices
    <store>/zones.npy       zone ids, in matrix row order (from the OMX mapping)
    <store>/skims.bin       every matrix, back to back, each starting at a multiple of 16,384 bytes;
                            then every coded matrix's table of values (float32, 64-byte aligned)
    <store>/transposed/<digest>/<NAME>__<PERIOD>.npy   a matrix with its axes swapped, made when a kernel first asks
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

import contextlib
import hashlib
import json
import mmap
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np

from .data import CodedMatrix, Skims
from .errors import DataError
from .machine.files import delete, insist, note_mapped
from .machine.locks import lock_file
from .machine.system_limits import ensure_open_files
from .skim_read_ahead import PAGE, Cells, apart, fits, read_ahead

MANIFEST, DATA = "manifest.json", "skims.bin"  # the manifest is written last: a folder with one holds a whole store
FILES = {MANIFEST, "zones.npy", DATA, "transposed"}  # a store's own; a step may keep others beside them
ALIGN = 16384  # each matrix starts at a multiple of this many bytes in skims.bin
VALUES_ALIGN = 64  # and each table of values at a multiple of this
MAX_CODES = 1 << 16  # distinct values a matrix may have to be kept as codes
SMALL = 1 << 16  # bytes of a matrix (128 zones) that its writer keeps in memory, as files of its own take far longer
ALL = "ALL"
FEW = 4  # a matrix is read whole when more than one of this many of its pages is wanted
AT_ONCE = 16  # matrices whose wanted pages are asked for together


# ------------------------------------------------------------------ reading
def scaled(values: np.ndarray, factor: float) -> np.ndarray:
    """values times factor in float32, read-only as a store's own arrays are. Each product is worked out in double
    precision and rounded once, a few cells at a time: 1.0 gives the same bits, and no float64 copy is held. inf, which
    is no way at all, stays inf also times 0."""
    out = np.empty(values.shape, np.float32)
    with np.errstate(invalid="ignore"):  # inf times 0
        np.multiply(values, factor, out=out, dtype=np.float64, casting="same_kind")
    if not factor:
        out[np.isinf(values)] = np.inf
    out.flags.writeable = False
    return out


class SkimStore(Skims):
    """Lazy, read-only, shareable skims. Drop-in for ``Skims`` in a DataContext.

    Nothing is read when the store opens. ``matrix()`` maps the file the first
    time it is asked for; ``lookup()`` then touches only the pages holding the
    requested OD pairs. Every process that opens the same store shares one copy
    in the operating system's page cache.

    ``times`` ({skim: number}) reads every period of a skim times a number. The store's files stay as
    they are. A coded matrix keeps the shared codes and gets a table of values of its own; a float32
    matrix becomes a copy in this process's own memory, made when it is first asked for.
    """

    def __init__(self, folder: str | Path, *, prefetch: str = "declared", times: Mapping[str, float] | None = None):
        if prefetch not in ("declared", "off"):
            raise DataError(f"prefetch must be 'declared' or 'off', not {prefetch!r}")
        self.folder = Path(folder)
        self.prefetch_mode = prefetch
        self._times = times or {}
        self._warm: set[tuple[str, str]] = set()
        mf = self.folder / MANIFEST
        if not mf.exists():
            raise DataError(f"{self.folder} is not a skim store (no manifest.json)")
        written = mf.read_bytes()
        self.manifest, self._digest = json.loads(written), _digest(written)
        if "data" not in self.manifest:  # the layout before skims.bin: one .npy per matrix
            raise DataError(
                f"{mf}: this skim store has one file per matrix; rebuild it from its OMX file with convert_omx"
            )
        # The data file's map keeps one handle for the run, and so does each transposed matrix made later.
        ensure_open_files(8, f"the skim store {self.folder}")
        self._entries = {(e["name"], e["period"]): e for e in self.manifest["matrices"]}
        self._open: dict[tuple[str, str], Any] = {}
        self._transposed: dict[tuple[str, str], Any] = {}
        self._files: dict[tuple[str, str], tuple[mmap.mmap, int]] = {}  # their maps, and where the cells begin
        self._apart: set[mmap.mmap] = set()  # the maps of which a cell is read without its neighbours
        super().__init__(np.load(self.folder / "zones.npy"), self._open)
        self.dtype = np.dtype(self.manifest["dtype"])
        self.shape = tuple(self.manifest["shape"])
        self._data_path = self.folder / self.manifest["data"]["file"]
        self._map = self._mapped()
        note_mapped(self)

    def _mapped(self) -> mmap.mmap | None:
        """The data file, mapped, once it is known to be whole. A browser tab has its cells in another file (scripts/ui_tab/packed_skims.py)."""
        size, said = self._data_path.stat().st_size, self.manifest["data"]["bytes"]
        if size != said:
            raise DataError(f"{self._data_path} is {size} bytes, its manifest says {said}")
        return _map_file(self._data_path) if said else None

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

    def stored(self, names) -> Iterator[tuple[str, str, np.ndarray | None, Callable[[], np.ndarray]]]:
        """Each matrix of these skims as the file holds it, for a look through every cell: (name, period, the table of
        values of a coded matrix or None, its cells when called: codes or values). Both as a model reads them (times:).
        Cells are read from the file into one buffer, which the next call overwrites, so that no more than a matrix is
        in memory; a coded matrix whose table holds nothing of interest is not read at all."""
        keys = sorted((k for k in self._entries if k[0] in names), key=lambda k: self._entries[k]["offset"])
        if not keys:
            return
        buf = np.empty(0, np.uint8)
        with open(self._data_path, "rb", buffering=0) as fh:
            for name, period in keys:
                e = self._entries[name, period]
                dtype = np.dtype(e["dtype"])

                def cells(e=e, dtype=dtype, name=name) -> np.ndarray:
                    nonlocal buf
                    size = self.shape[0] * self.shape[1] * dtype.itemsize
                    buf = buf if len(buf) >= size else np.empty(size, np.uint8)
                    _fill(fh, e["offset"], buf.data[:size])
                    found = buf[:size].view(dtype).reshape(self.shape)
                    return found if "codes" in e else self._as_read(name, found)

                values = None
                if "codes" in e:
                    values = self._view(e["values_offset"], np.dtype(np.float32), (e["distinct"],))
                    values = self._as_read(name, values)
                yield name, period, values, cells

    def matrix(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        """The matrix, memory-mapped: a float32 array, or a `CodedMatrix` when the store keeps it as codes."""
        key = (name, period) if (name, period) in self._entries else (name, ALL)
        m = self._open.get(key)
        if m is None:
            cells = self._cells(name, period)
            e = self._entries[key]
            if "codes" in e:
                values = self._view(e["values_offset"], np.dtype(np.float32), (e["distinct"],))
                m = CodedMatrix(cells, self._as_read(name, values))
            else:
                m = self._as_read(name, cells)
            self._open[key] = m
        return m

    def _cells(self, name: str, period: str) -> np.ndarray:
        """What the data file holds for each cell of a matrix: its float32 value, or its code."""
        e = self._entries.get((name, period)) or self._entries.get((name, ALL))
        if e is None:
            have = sorted(p for n, p in self._entries if n == name)
            raise DataError(
                f"skim {name!r} has no period {period!r}" + (f" (has {have})" if have else " (no such skim)")
            )
        return self._view(e["offset"], np.dtype(e["dtype"]), self.shape)

    def _as_read(self, name: str, values: np.ndarray) -> np.ndarray:
        """Values of a skim as the store holds them, times the number the skim is read with."""
        return scaled(values, self._times[name]) if name in self._times else values

    def _view(self, offset: int, dtype: np.dtype, shape: tuple[int, ...]) -> np.ndarray:
        """A read-only array over the data file's map: no read, no copy, no new file handle."""
        return np.frombuffer(self._data(), dtype=dtype, count=int(np.prod(shape)), offset=offset).reshape(shape)

    def _data(self) -> mmap.mmap:
        """The data file's map. A released store maps the file again, if it is still there."""
        if self._map is None:
            manifest = self.folder / MANIFEST
            if not manifest.exists():
                raise DataError(
                    f"{self.folder}: this skim version was deleted when a newer one was written: a run keeps the newest "
                    "few (keep_versions: of its loop, 2 when left out)"
                )
            if json.loads(manifest.read_bytes()) != self.manifest:
                raise DataError(f"{self.folder}: the skim store was made again since it was opened; open it again")
            self._map = _map_file(self._data_path)
        return self._map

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
            source = self._cells(name, period)  # not times its number: every run on the store shares the file
            # under the store's own digest: another store put in this folder may have files older than the ones here
            made = self.folder / "transposed"
            path = made / self._digest / f"{key[0]}__{key[1]}.npy"
            try:
                if not _newer(path, self._data_path):
                    if not path.parent.exists():
                        for left in set(made.glob("*")) - {path.parent}:  # by the store that was here before
                            with contextlib.suppress(OSError):  # another process has it no longer, or uses it still
                                delete(left)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _write_transposed(source, path)
                found = np.load(path, mmap_mode="r")
                if found.shape != source.shape[::-1]:
                    raise OSError(f"{path} is not the matrix's transpose")
                self._files[key] = found._mmap, found.offset % mmap.ALLOCATIONGRANULARITY
            except OSError:
                found = np.ascontiguousarray(source.T)
                found.flags.writeable = False
            whole = self.matrix(*key) if "codes" in self._entries[key] else None  # for its table of values
            held[key] = (
                CodedMatrix(found, whole.values) if isinstance(whole, CodedMatrix) else self._as_read(name, found)
            )
        return held[key]

    # -- run planning -----------------------------------------------------
    def keys_for(self, names=None, periods=None) -> list[tuple[str, str]]:
        names = set(self.names()) if names is None else set(names)
        missing = names - self.names()
        if missing:
            raise DataError(f"skims not in store: {sorted(missing)}")
        return [k for k in self._entries if k[0] in names and (periods is None or k[1] in periods or k[1] == ALL)]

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

    def has(self, name: str, period: str) -> bool:
        return self.serves(name, period) is not None

    def warm_keys(self, keys) -> float:
        """warm() for stored (name, period) keys, as a stack hands each layer its own."""
        if self.prefetch_mode == "off":
            return 0.0
        if all(k in self._warm for k in keys) or not fits(self._bytes(keys)):  # else they push each other out again
            return 0.0
        keys = [k for k in keys if k not in self._warm]
        t = self._read(keys)
        self._warm.update(keys)
        return t

    def _bytes(self, keys) -> int:
        """The size of these matrices in the data file."""
        return sum(np.dtype(self._entries[k]["dtype"]).itemsize for k in keys) * int(np.prod(self.shape))

    def expect(self, reads) -> None:
        """Have the cells read from the disk together, when the matrices they are in do not fit in memory."""
        if self.prefetch_mode == "off":
            return
        asked = [(key, turned, cells) for n, p, turned, cells in reads if (key := self.serves(n, p)) is not None]
        if fits(self._bytes({key for key, _, _ in asked})):
            for held in self._apart:
                apart(held, False)
            self._apart.clear()
            return
        parts = []
        for key, turned, cells in asked:
            e, itemsize = self._entries[key], np.dtype(self._entries[key]["dtype"]).itemsize
            if not turned:
                parts.append((self._data(), e["offset"], self.shape, itemsize, cells))
            elif (file := self._files.get(key)) is not None:
                parts.append((*file, self.shape[::-1], itemsize, cells))
        for held in {part[0] for part in parts} - self._apart:
            apart(held)
            self._apart.add(held)
        read_ahead(parts)

    def stay(self, names) -> bool:
        return self.prefetch_mode == "off" or fits(self._bytes([k for k in self._entries if k[0] in names]))

    def cells_of(self, wanted):
        """As `Skims.cells_of`: every matrix once, in the order of the data file. One of which many pages are wanted is read
        from end to end, so that nothing waits for one page after another; the pages of the others are asked for together."""
        of_key: dict[tuple[str, str], list[tuple[Any, Cells]]] = {}
        for what, name, period, cells in wanted:
            if (key := self.serves(name, period)) is None:
                self._cells(name, period)  # says what is missing
            of_key.setdefault(key, []).append((what, cells))  # type: ignore[arg-type]
        data = self._data()  # a released store's file is gone
        order = sorted(of_key, key=lambda key: self._entries[key]["offset"])
        buf, held = np.empty(0, np.uint8), None
        with open(self._data_path, "rb", buffering=0) if self._data_path.exists() else contextlib.nullcontext() as fh:
            for some in (order[k : k + AT_ONCE] for k in range(0, len(order), AT_ONCE)):
                few = [key for key in some if fh is None or self._few(key, of_key[key])]
                if few and data not in self._apart:
                    apart(data)
                    self._apart.add(data)
                read_ahead([(data, *self._place(key), cells) for key in few for _, cells in of_key[key]])
                for key in some:
                    offset, shape, itemsize = self._place(key)
                    if key in few:
                        matrix = self._cells(*key)
                    else:
                        size = shape[0] * shape[1] * itemsize
                        if held != (offset, size):  # equal matrices may share their cells
                            buf = buf if len(buf) >= size else np.empty(size, np.uint8)
                            _fill(fh, offset, memoryview(buf)[:size])  # type: ignore[arg-type]
                            held = offset, size
                        matrix = buf[:size].view(self._entries[key]["dtype"]).reshape(shape)
                    for what, cells in of_key[key]:
                        found = matrix[cells.at]
                        if "codes" in self._entries[key]:
                            yield what, CodedMatrix(found, self.matrix(*key).values)  # type: ignore[union-attr]
                        else:
                            yield what, self._as_read(key[0], found)

    def _place(self, key: tuple[str, str]) -> tuple[int, tuple[int, int], int]:
        """Where a matrix is in the data file, its shape and the bytes of a cell."""
        e = self._entries[key]
        return e["offset"], self.shape, np.dtype(e["dtype"]).itemsize

    def _few(self, key: tuple[str, str], wanted: list[tuple[Any, Cells]]) -> bool:
        """Whether these cells are on so few pages of a matrix that they are quicker asked for than all of it read."""
        offset, shape, itemsize = self._place(key)
        pages = sum(len(cells.pages(offset % PAGE, shape, itemsize)) for _, cells in wanted)
        return pages * PAGE * FEW < shape[0] * shape[1] * itemsize

    def _read(self, keys) -> float:
        """Read the byte ranges of these matrices from the data file once, in file order, merging
        ranges that touch (or sit a padding apart), so the pages are in the shared cache."""
        t = time.perf_counter()
        ranges = []
        if keys:
            self._data()  # a released store's file is gone
        if not self._data_path.exists():
            return 0.0  # deleted since it was opened, by the save of a run that keeps its results only: the map has it still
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
        """Drop the matrices and close the map, for a store whose files are about to be moved or deleted: a matrix asked
        for afterwards is an error that says so, unless they are still there. One still held elsewhere keeps the map open
        until it is let go."""
        self._open.clear()
        self._transposed.clear()
        self._files.clear()
        self._apart.clear()
        data, self._map = self._map, None
        if data is not None:
            try:
                data.close()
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
        cls, folder: str | Path, *, local_copy: str | Path | None = None, prefetch: str = "declared"
    ) -> "SkimStore":
        """Open a store. With ``local_copy``, first sync it to that folder (a
        local disk) and open the copy: the right thing when the store sits on
        a network drive, since every process on the machine then shares one
        local copy instead of pulling pages across the network."""
        if local_copy is not None:
            folder = sync_store(folder, local_copy)
        return cls(folder, prefetch=prefetch)


class SkimStack(Skims):
    """A store laid over other skims: each (name, period) reads the store when it holds
    that matrix, else what lies below. A loop's assignment writes a skim version holding
    only the matrices it changed (CAR_TIME and CAR_DIST, say) and `skims:` may list
    several stores; walk and transit skims keep coming from the lowest. All of them
    share one zone system.

    Prefetching goes to the layer that serves each matrix, and each store keeps its
    own record of what it has read, so a new version is read afresh."""

    def __init__(self, below: Skims | None, store: SkimStore):
        if below is not None and not np.array_equal(np.asarray(below.zone_ids), store.zone_ids):
            raise DataError(f"the skims in {store.folder} have other zone ids than the skims they lie over")
        self.upper: list[SkimStore] = [store]  # newest first
        self.lowest: Skims | None = below
        if isinstance(below, SkimStack):
            self.upper, self.lowest = [store, *below.upper], below.lowest
        super().__init__(store.zone_ids, {})

    @property
    def layers(self) -> list[Skims]:
        """Every layer, the newest first."""
        return [*self.upper, *([] if self.lowest is None else [self.lowest])]

    def _layer(self, name: str, period: str) -> Skims:
        """The layer that answers, or else one whose error says what is missing: a layer with the skim, or the lowest."""
        layers = self.layers
        answers = (layer for layer in layers if layer.has(name, period))
        return next(answers, next((layer for layer in layers if name in layer.names()), layers[-1]))

    def has(self, name: str, period: str) -> bool:
        return any(layer.has(name, period) for layer in self.layers)

    def names(self) -> set[str]:
        return set().union(*(layer.names() for layer in self.layers))

    def periods(self) -> list[str]:
        ps = sorted({p for layer in self.layers for p in layer.periods() if p != ALL})
        return ps or [ALL]

    def matrix(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        return self._layer(name, period).matrix(name, period)

    def transposed(self, name: str, period: str) -> "np.ndarray | CodedMatrix":
        return self._layer(name, period).transposed(name, period)

    def expect(self, reads) -> None:
        by_layer: dict[int, tuple[Skims, list]] = {}
        for read in reads:
            layer = self._layer(read[0], read[1])
            by_layer.setdefault(id(layer), (layer, []))[1].append(read)
        for layer, theirs in by_layer.values():
            layer.expect(theirs)

    def stay(self, names) -> bool:
        return all(layer.stay(names) for layer in self.layers)

    def cells_of(self, wanted):
        by_layer: dict[int, tuple[Skims, list]] = {}
        for one in wanted:
            layer = self._layer(one[1], one[2])
            by_layer.setdefault(id(layer), (layer, []))[1].append(one)
        for layer, theirs in by_layer.values():
            yield from layer.cells_of(theirs)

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
        return f"SkimStack({' over '.join(repr(layer) for layer in self.layers)})"


def _fill(fh: BinaryIO, offset: int, view: memoryview) -> None:
    """Read the file from `offset` into the whole of `view`."""
    fh.seek(offset)
    got = 0
    while got < len(view):
        n = fh.readinto(view[got : got + (16 << 20)])  # type: ignore[attr-defined]
        if not n:
            raise DataError(f"{fh.name} ends in the middle of a skim")
        got += n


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
    want = (src / MANIFEST).read_bytes()

    def there() -> bool:
        return (dst / MANIFEST).exists() and (dst / MANIFEST).read_bytes() == want

    if there():
        return dst
    with writing(dst):
        if there():  # another process copied it meanwhile
            return dst
        m = json.loads(want)
        # every file, whatever its size says: a store made again from new values has files as big as the old ones
        names = m.get("files") or ["zones.npy", m["data"]["file"]]  # a small zones folder lists its files
        let_go(dst, names)
        (dst / MANIFEST).unlink(missing_ok=True)
        for f in names:
            tmp = dst / f"{f}.partial"
            shutil.copyfile(src / f, tmp)
            unlocked(dst, partial(os.replace, tmp, dst / f))  # a copy cut short is never taken for the file
        (dst / MANIFEST).write_bytes(want)
    return dst


def let_go(folder: Path, names: Iterable[str]) -> None:
    """Stop when another program reads one of these files of the store in `folder`, so that Windows would refuse to
    replace it. It is asked before the manifest is deleted, which makes the store one no more: the refused store stays
    whole. To give a file its own name changes nothing, and Windows refuses it as it does any other name."""
    for file in (folder / name for name in names):
        if file.exists():
            unlocked(folder, partial(os.rename, file, file))


def unlocked(folder: Path, act: Callable[[], None]) -> None:
    """`act()`, which takes the place of a file of the store in `folder`."""
    try:
        insist(act, folder)
    except PermissionError as error:
        raise DataError(
            f"{folder}: the skim store cannot be written again ({error.strerror}: {error.filename}). On Windows this is "
            "so while another program reads it: end the runs and close the notebooks that do, then try again"
        ) from None


def is_store(folder: str | Path) -> bool:
    """Whether there is a whole skim store in the folder, or the small zones laid over one: the manifest is written last."""
    return (Path(folder) / MANIFEST).is_file()


def matrices_of(folder: str | Path) -> list[dict]:
    """What the manifest of a store says of each of its matrices: its name, its period and how it is kept."""
    return json.loads((Path(folder) / MANIFEST).read_bytes())["matrices"]


def size_of(folder: str | Path) -> int:
    """The bytes of a store's matrices; 0 for one that is not made yet."""
    data = Path(folder) / DATA
    return data.stat().st_size if data.exists() else 0


def store_digest(folder: str | Path) -> str:
    """Short content id of a store's manifest, for run logs."""
    return _digest((Path(folder) / MANIFEST).read_bytes())


def _digest(manifest: bytes) -> str:
    return hashlib.sha256(manifest).hexdigest()[:12]


# ------------------------------------------------------------------ writing
@dataclass
class Entry:
    """A matrix of a store that is being written."""

    name: str
    period: str
    file: str  # its scratch file until close() packs it into skims.bin
    source: str | None = None
    codes: str | None = None  # the type of a coded matrix's codes; the scratch file then holds them
    values: str | None = None  # and the scratch file of its distinct values
    cells: np.ndarray | None = None  # what the scratch file would hold, of a small matrix, which has none
    table: np.ndarray | None = None  # and its distinct values
    distinct: int | None = None
    offset: int = 0  # where its cells start in skims.bin (set by close)
    dtype: str = ""
    values_offset: int = 0
    note: dict[str, Any] | None = None  # what else the manifest says of it


class SkimStoreWriter:
    """Write a store one matrix at a time (never holds more than one in memory, but for small ones).

    with SkimStoreWriter("skims/2026_base", zone_ids) as w:
        w.add("CAR_TIME", "AM", array)

    Each matrix goes to a scratch file in ``<store>/.scratch`` as it is added (and a skim is
    recoded there by ``encode``); ``close()`` packs them one by one into ``skims.bin``, deleting
    each scratch file once it is in, then writes the manifest. The store is valid only when the
    manifest exists. Disk use peaks at the scratch matrices plus the pack, as the loose files did.
    A matrix of up to ``SMALL`` bytes has no scratch file: it stays in memory until it is packed.

    A pickled copy of a writer adds matrices to the same store from another process: it gives back
    its `entries`, which the writer that closes the store adds to its own.
    """

    def __init__(self, folder: str | Path, zone_ids, *, source: dict | None = None, overwrite: bool = False):
        self.folder = Path(folder)
        if (self.folder / MANIFEST).exists() and not overwrite:
            raise FileExistsError(f"{self.folder} already holds a skim store (pass overwrite=True)")
        self.folder.mkdir(parents=True, exist_ok=True)
        let_go(self.folder, [DATA])
        for stale in (MANIFEST, DATA, f"{DATA}.partial"):  # the manifest first: it vouches for the rest
            unlocked(self.folder, partial((self.folder / stale).unlink, missing_ok=True))
        shutil.rmtree(self.folder / ".scratch", ignore_errors=True)
        shutil.rmtree(self.folder / "transposed", ignore_errors=True)
        self.scratch = self.folder / ".scratch"
        self.scratch.mkdir()
        self.zone_ids = np.asarray(zone_ids)
        if len(np.unique(self.zone_ids)) != len(self.zone_ids):
            raise DataError("zone ids are not unique")
        self.source = source or {}
        self.entries: list[Entry] = []
        Z = len(self.zone_ids)
        self.shape = (Z, Z)

    @contextmanager
    def filling(self, name: str, period: str | None, source: str | None = None) -> Iterator[np.ndarray]:
        """A (Z, Z) array of zeros to fill in place: what it holds as the ``with`` block ends is the matrix. Let go of
        it then (``del``): it can be a mapped file, which Windows does not let the writer replace or delete before."""
        self._check_open()
        check_name(name)
        period = period or ALL
        check_name(period)
        if any(e.name == name and e.period == period for e in self.entries):
            raise DataError(f"skim {name}/{period} added twice")
        entry = Entry(name, period, f"{name}__{period}.npy", source)
        self.entries.append(entry)
        if self.shape[0] * self.shape[1] * 4 <= SMALL:
            entry.cells = np.zeros(self.shape, np.float32)
            yield entry.cells
        else:
            cells = np.lib.format.open_memmap(self.scratch / entry.file, mode="w+", dtype=np.float32, shape=self.shape)
            yield cells
            cells.flush()

    def _check_open(self) -> None:
        """Stop when this writer has ended, or another has since written the store: matrices would be missing from it."""
        if not self.scratch.is_dir():
            raise DataError(
                f"{self.folder}: this writer of skims is closed. Add every matrix inside its `with` block, and write a "
                "store with one writer at a time"
            )

    def _check_case(self) -> None:
        """Stop when two matrices differ in name only by case, on a disk that takes the names of their files for the same."""
        if not self.scratch.with_name(self.scratch.name.upper()).is_dir():
            return
        seen: dict[str, Entry] = {}
        for e in self.entries:
            first = seen.setdefault(e.file.lower(), e)
            if first is not e:
                raise DataError(
                    f"{self.folder}: the skims {first.name}/{first.period} and {e.name}/{e.period} have names that differ only "
                    "in case, which this disk does not tell apart. Rename one of them"
                )

    def _cells(self, entry: Entry) -> np.ndarray:
        """A matrix as it was added, or its codes once it is coded."""
        return np.load(self.scratch / entry.file, mmap_mode="r") if entry.cells is None else entry.cells

    def add(self, name: str, period: str | None, array, source: str | None = None) -> None:
        array = np.asarray(array)
        if array.shape != self.shape:
            raise DataError(f"skim {name}/{period}: shape {array.shape}, store is {self.shape}")
        with self.filling(name, period, source) as cells:
            cells[:] = array

    def encode(self, name: str) -> bool:
        """Keep a skim's float32 matrices, all written (flushed and closed), as codes and a table of
        each one's values, when none has more than MAX_CODES distinct values: each file is replaced by
        its codes, whole or not at all, and checked to give back every cell bit for bit. False when
        one has more: the skim stays float32 in every period. The codes of all of a skim's periods
        have one width (uint8 when every period has at most 256 values), so that a kernel, which
        Numba compiles for the types of its arrays, is the same for every pair of periods."""
        entries = [e for e in self.entries if e.name == name]
        found = []
        for e in entries:
            values = _distinct_values(self._cells(e), e.file)
            if values is None:
                return False
            found.append(values)
        kind = np.uint8 if max(len(v) for v in found) <= 256 else np.uint16
        for e, values in zip(entries, found):
            if e.cells is None:
                e.values = f"{e.name}__{e.period}__V.npy"
                _write_codes(self.scratch / e.file, self.scratch / e.values, values, kind)
            else:
                codes = np.empty(self.shape, kind)
                _fill_codes(codes, e.cells, values, e.file)
                e.cells, e.table = codes, values.view(np.float32)
            e.codes, e.distinct = np.dtype(kind).name, len(values)
        return True

    def close(self) -> Path:
        total = self._pack()
        manifest = {
            "shape": list(self.shape),
            "dtype": "float32",
            "zones": {"file": "zones.npy", "count": len(self.zone_ids), "mapping": self.source.get("mapping")},
            "data": {"file": DATA, "bytes": total, "align": ALIGN},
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
                    **({"note": e.note} if e.note else {}),
                }
                for e in self.entries
            ],
        }
        np.save(self.folder / "zones.npy", self.zone_ids)
        tmp = self.folder / "manifest.json.tmp"
        tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / MANIFEST)  # store becomes valid only now
        return self.folder

    def _pack(self) -> int:
        """Append every scratch matrix to ``skims.bin.partial`` (each at a multiple of ALIGN, then
        deleted), then the tables of values (at a multiple of VALUES_ALIGN), and rename it to
        skims.bin. Returns the file's size."""
        self._check_open()
        self._check_case()
        partial = self.folder / "skims.bin.partial"
        pos = 0
        with open(partial, "wb") as out:
            for e in self.entries:
                cells = self._cells(e)
                pos = _pad_to(out, pos, ALIGN)
                e.offset, e.dtype = pos, cells.dtype.name
                step = _band_rows(cells.shape, cells.dtype.itemsize)
                for first in range(0, cells.shape[0], step):
                    out.write(np.ascontiguousarray(cells[first : first + step]).data)
                pos += cells.nbytes
                del cells
                if e.cells is None:
                    (self.scratch / e.file).unlink()
                if e.values:
                    e.table = np.load(self.scratch / e.values)
                    (self.scratch / e.values).unlink()
                e.cells = None
            for e in self.entries:
                if e.table is not None:
                    pos = _pad_to(out, pos, VALUES_ALIGN)
                    e.values_offset = pos
                    out.write(e.table.data)
                    pos += e.table.nbytes
                    e.table = None
            out.flush()
            os.fsync(out.fileno())
        os.chmod(partial, 0o644)
        os.replace(partial, self.folder / DATA)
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


def check_name(s: str) -> None:
    """Stop for a skim or period name that can't be part of a file's name."""
    if not s or any(c in s for c in '/\\:*?"<>|') or s.startswith("."):
        raise DataError(f"{s!r} can't be used as a skim or period name")


def _band_rows(shape: tuple[int, ...], itemsize: int) -> int:
    """Rows of the bands (about 32 MB each) a matrix is read in."""
    return max(1, (32 << 20) // max(1, shape[1] * itemsize))


def _distinct_values(cells: np.ndarray, name: str) -> np.ndarray | None:
    """The distinct values of a float32 matrix as bit patterns, sorted, or None when
    there are more than MAX_CODES. Cells are compared by bit pattern, so -0.0, every NaN payload
    and infinity are values of their own and come back exactly. Reads one band at a time; a band's
    values come from one sort (NumPy's vectorised sort is several times faster than `np.unique`,
    which sorts and then copies twice more)."""
    if cells.dtype != np.float32 or cells.ndim != 2:
        raise DataError(f"{name} is not a float32 matrix")
    bits = cells.view(np.uint32)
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
    sorted), and write the values to `values_path`."""
    handle, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    os.close(handle)
    try:
        _map_codes(path, scratch, found, kind)  # both files are closed again: Windows replaces no open one
        np.save(values_path, found.view(np.float32))
        os.chmod(scratch, 0o644)
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise


def _map_codes(path: Path, scratch: str, found: np.ndarray, kind: type) -> None:
    """Write the codes of the matrix at `path` to `scratch`."""
    cells = np.load(path, mmap_mode="r")
    codes = np.lib.format.open_memmap(scratch, mode="w+", dtype=kind, shape=cells.shape)
    _fill_codes(codes, cells, found, path.name)
    codes.flush()


def _fill_codes(out: np.ndarray, cells: np.ndarray, found: np.ndarray, name: str) -> None:
    """Fill `out` with the codes of a matrix, one band at a time, each checked against its cells."""
    bits = cells.view(np.uint32)
    step = _band_rows(bits.shape, 4)
    for first in range(0, bits.shape[0], step):
        band = bits[first : first + step]
        codes = _codes_of(band, found, out.dtype.type)
        if not (np.take(found, codes) == band).all():
            raise DataError(f"{name}: its codes do not give back its cells")
        out[first : first + step] = codes
