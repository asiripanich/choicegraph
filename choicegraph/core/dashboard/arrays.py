"""Where the arrays of a run's index are kept: in memory for a run that has just ended, or in the folder of a saved run.

    runs/base/state/dashboard/
      <hash>.npy       one array, called by a hash of what it holds: two panels over the same column share it
      tables.parquet   the small tables: each column of each is one list
      index.json       what the arrays are for, and which run and which panels they were made of

An array that another run of the project has already is a hard link to that run's file (a scenario leaves the people as they were), so runs share it
on disk and, as files are read with mmap, in memory. index.json is written last, in one step, so a folder without it or
with files missing is one that a killed process left, and is made again. Deleting the folder loses nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import polars as pl

from ...errors import SpecError
from ...machine.locks import lock_file
from ..saved.runs import MARKERS
from ..world.layout import Layout

FOLDER = "dashboard"  # in the run's state/
INDEX, TABLES, LOCK = "index.json", "tables.parquet", ".lock"


class Arrays(Protocol):
    """Arrays by name."""

    def put(self, array: np.ndarray) -> str:
        """Keep the array, and give the name it is under. Two equal arrays are one."""
        ...

    def get(self, name: str) -> np.ndarray: ...


class InMemory:
    """The arrays of a run that is in memory itself."""

    def __init__(self) -> None:
        self._held: dict[str, np.ndarray] = {}

    def put(self, array: np.ndarray) -> str:
        name = _name(array)
        self._held.setdefault(name, array)
        return name

    def get(self, name: str) -> np.ndarray:
        return self._held[name]


class InFolder:
    """The arrays of a saved run, in its folder."""

    def __init__(self, run: Path) -> None:
        self.run, self.folder = Path(run), folder_of(run)
        self._beside: dict[str, Path] | None = None  # the arrays that the runs beside this one have
        self._made: set[str] = set()  # the files of the index being made

    def get(self, name: str) -> np.ndarray:
        """The array, read from the file as it is used. Each is opened when it is asked for and closed after its use, as a dashboard
        of twenty runs would hold more files open than a system allows."""
        try:
            return np.asarray(np.load(self.folder / f"{name}.npy", mmap_mode="r"))
        except FileNotFoundError:
            raise SpecError(f"{self.run} is no longer the run that was opened: open it again") from None

    # ---------------------------------------------------------------- making it
    def put(self, array: np.ndarray) -> str:
        name = _name(array)
        path = self.folder / f"{name}.npy"
        self._made.add(path.name)
        if _holds(path, array):
            return name
        if self._beside is None:
            self._beside = {p.name: p for p in _beside(self.run)}
        new = self._new(path)
        same = self._beside.get(path.name)
        if same is not None and _holds(same, array):
            try:
                os.link(same, new)
                new.replace(path)
                return name
            except OSError:  # a disk without links, or the run beside went away
                new.unlink(missing_ok=True)
        with open(new, "wb") as f:
            np.save(f, array)
        new.replace(path)
        return name

    def _new(self, path: Path) -> Path:
        """Where the file is written before it takes its name, whole."""
        return path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        """While this process makes the index, another that opens the run waits, and then reads what this one made."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with lock_file(self.folder / LOCK):
            yield

    def write(self, said: dict[str, Any], tables: Mapping[str, pl.DataFrame]) -> None:
        """Write what the arrays are for, and take out the files of an index before this one."""
        columns = {f"{table}/{c}": [df[c]] for table, df in tables.items() for c in df.columns}
        new = self._new(self.folder / TABLES)
        pl.DataFrame(columns).write_parquet(new)
        new.replace(self.folder / TABLES)
        files = {name: (self.folder / name).stat().st_size for name in sorted({*self._made, TABLES})}
        new = self._new(self.folder / INDEX)
        new.write_text(json.dumps({**said, "tables": {t: df.columns for t, df in tables.items()}, "files": files}))
        new.replace(self.folder / INDEX)
        for path in self.folder.iterdir():
            if path.name not in files and path.name not in (INDEX, LOCK):
                with contextlib.suppress(OSError):  # another process still reads it, on Windows
                    path.unlink()

    def read(self, of: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, pl.DataFrame]] | None:
        """What `write` was given, when it was of the same run and panels (`of`) and every file is there; else None."""
        try:
            said = json.loads((self.folder / INDEX).read_text())
            if said["of"] != of or any((self.folder / f).stat().st_size != size for f, size in said["files"].items()):
                return None
            held = pl.read_parquet(self.folder / TABLES)
        except (OSError, ValueError, KeyError, pl.exceptions.PolarsError):
            return None
        return said, {t: pl.DataFrame({c: held[f"{t}/{c}"][0] for c in names}) for t, names in said["tables"].items()}


def folder_of(run: str | Path) -> Path:
    """Where the index of the run in this folder is."""
    return Layout.of(run).state / FOLDER


def _name(array: np.ndarray) -> str:
    whole = np.ascontiguousarray(array)
    said = hashlib.blake2b(f"{whole.dtype.str}{whole.shape}".encode(), digest_size=12)
    said.update(whole.data.cast("B") if whole.size else b"")
    return said.hexdigest()


def _holds(path: Path, array: np.ndarray) -> bool:
    """Whether the file, called by the hash of this array, is there and whole."""
    try:
        there = np.load(path, mmap_mode="r")
    except (OSError, ValueError):
        return False
    return there.dtype == array.dtype and there.shape == array.shape


def _beside(run: Path) -> Iterator[Path]:
    """The arrays of the runs beside this one: those of its folder and, of a run that is one of several seeds or of a
    study, those of the project."""
    run = run.resolve()
    folders = [run.parent.glob(f"*/state/{FOLDER}/*.npy")]
    if any((run.parent / marker).exists() for marker in MARKERS):
        folders += [run.parent.parent.glob(f"{of}/state/{FOLDER}/*.npy") for of in ("*", "*/*")]
    return (path for found in folders for path in found if run not in path.parents)
