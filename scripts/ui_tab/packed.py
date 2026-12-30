"""The travel times of a skim store in a file a tenth of its size, for a project whose times are too many to send to a browser tab.

`pack` writes `inputs/skims.packed` from the store `inputs/skims`. In a tab the store has no skims.bin, and `install` has choicegraph read a
table from the packed file when it is first asked for, so that only those that something reads take memory. `unpack` makes skims.bin again,
byte for byte, for a project that leaves the tab.

A table is packed by itself: its codes, or the difference of each from the one before it in its row where that comes out smaller, with the first bytes of
all cells before the second ones, by zlib. The file is these one after another with their tables of values, then a JSON text that says
where each is, the length of that text in 8 bytes, and MARK.
"""

from __future__ import annotations

import json
import mmap
import zlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import IO, Any
from weakref import WeakValueDictionary

import numpy as np

from choicegraph.skimstore import SkimStore

MARK = b"choicegraph-packed"


def beside(store: Path) -> Path:
    """The packed file of a store, which stands next to its folder."""
    return store.with_name(f"{store.name}.packed")


def pack(store: Path, out: Path) -> None:
    """The same store gives the same file, byte for byte."""
    held = SkimStore(store)
    tables = held.manifest["matrices"]

    def packed(e: dict[str, Any]) -> tuple[bytes, bool, bytes]:
        cells = held._view(e["offset"], np.dtype(e["dtype"]), held.shape)
        ways = [(_squeezed(cells), False)]
        if "codes" in e:  # whole numbers, whose differences add up again without a loss
            differ = cells.copy()
            differ[:, 1:] -= cells[:, :-1]
            ways.append((_squeezed(differ), True))
        body, along = min(ways, key=lambda way: len(way[0]))
        values = (
            held._view(e["values_offset"], np.dtype(np.float32), (e["distinct"],)).tobytes() if "codes" in e else b""
        )
        return body, along, values

    where, at = [], 0
    with out.open("wb") as f, ThreadPoolExecutor(4) as pool:
        for e, (body, along, values) in zip(tables, pool.map(packed, tables), strict=True):
            said = {
                "name": e["name"],
                "period": e["period"],
                "at": at,
                "size": len(body),
                "along": along,
                "values": len(values),
            }
            where.append(said)
            at += f.write(body) + f.write(values)
        text = json.dumps(where).encode()
        f.write(text + len(text).to_bytes(8, "little") + MARK)


def _squeezed(cells: np.ndarray) -> bytes:
    return zlib.compress(cells.view(np.uint8).reshape(-1, cells.itemsize).T.tobytes(), 9)


class Packed:
    """A packed file, by where the store's own data file would have each part."""

    def __init__(self, file: Path, manifest: dict[str, Any]) -> None:
        body = self.body = file.read_bytes()
        if not body.endswith(MARK):
            raise ValueError(f"{file} is not a packed skim store, or not all of it")
        end = len(body) - len(MARK) - 8
        size = int.from_bytes(body[end : end + 8], "little")
        where = {(p["name"], p["period"]): p for p in json.loads(body[end - size : end])}
        self.shape = tuple(manifest["shape"])
        self.cells = {e["offset"]: (e, where[e["name"], e["period"]]) for e in manifest["matrices"]}
        self.values = {e["values_offset"]: p for e, p in self.cells.values() if "codes" in e}
        self.held: WeakValueDictionary[int, np.ndarray] = WeakValueDictionary()  # the tables that something reads now

    def part(self, offset: int) -> np.ndarray:
        """The cells of a table, or its values, that begin there."""
        if (held := self.values.get(offset)) is not None:
            return np.frombuffer(self.body, np.float32, held["values"] // 4, held["at"] + held["size"]).copy()
        entry, held = self.cells[offset]
        kind = np.dtype(entry["dtype"])
        if (cells := self.held.get(offset)) is None:
            raw = zlib.decompress(memoryview(self.body)[held["at"] : held["at"] + held["size"]])
            cells = np.empty((len(raw) // kind.itemsize, kind.itemsize), np.uint8)
            for i, one in enumerate(np.frombuffer(raw, np.uint8).reshape(kind.itemsize, -1)):
                cells[:, i] = one
            if held["along"]:
                table = cells.reshape(-1).view(kind).reshape(self.shape)
                np.cumsum(table, axis=1, dtype=kind, out=table)
            self.held[offset] = cells  # each view of an array keeps the array itself, not the view it was made from
        table = cells.reshape(-1).view(kind).reshape(self.shape)
        table.flags.writeable = False
        return table


def install() -> None:
    """Have a store without its data file read the packed one beside it. The stores of two runs that are compared share its tables:
    beyond 2 GB, a Python in a tab gives the page wrong answers."""
    opened: WeakValueDictionary[tuple[str, int], Packed] = WeakValueDictionary()
    mapped, view = SkimStore._mapped, SkimStore._view

    def _mapped(self: SkimStore) -> mmap.mmap | None:
        self._packed = None  # type: ignore[attr-defined]
        if self._data_path.exists() or not beside(self.folder).is_file():
            return mapped(self)
        about = str(beside(self.folder).resolve()), beside(self.folder).stat().st_mtime_ns
        if (packed := opened.get(about)) is None:
            packed = opened[about] = Packed(beside(self.folder), self.manifest)
        self._packed = packed  # type: ignore[attr-defined]
        self.prefetch_mode = "off"  # it has no pages of a file to read ahead
        return None

    def _view(self: SkimStore, offset: int, dtype: np.dtype, shape: tuple[int, ...]) -> np.ndarray:
        if (held := self._packed) is None:  # type: ignore[attr-defined]
            return view(self, offset, dtype, shape)
        return held.part(offset).reshape(shape)

    SkimStore._mapped, SkimStore._view = _mapped, _view  # type: ignore[method-assign]


def unpack(store: Path, out: IO[bytes]) -> None:
    """Write the store's data file."""
    manifest = json.loads((store / "manifest.json").read_bytes())
    held = Packed(beside(store), manifest)
    at = 0
    for offset, body in _in_order(held):
        out.write(b"\0" * (offset - at))
        at = offset + out.write(body)
    out.write(b"\0" * (manifest["data"]["bytes"] - at))


def _in_order(held: Packed) -> Iterator[tuple[int, memoryview]]:
    for offset in sorted({*held.cells, *held.values}):
        yield offset, memoryview(held.part(offset)).cast("B")
