"""Where the arrays of a run's index are kept: in memory for a run that has just ended, or in the folder of a saved run.

    runs/base/state/dashboard/
      <hash>.npy             one array, called by a hash of what it holds: two panels over the same column share it
      <run>-<hash>.column    a column of the run's tables (core.result_tables.columns): its values, and the array it goes with
      tables.parquet         the small tables of the panels: each column of each is one list
      index.json             what the arrays are for, and which run and which panels they were made of

An array that another run of the project has already is a hard link to that run's file (a scenario leaves the people as they were), so runs share it
on disk and, as files are read with mmap, in memory. index.json is written last, in one step, so a folder without it or
with files missing is one that a killed process left, and is made again. A column that a filter names for the first time adds its
files later. Deleting the folder loses nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import polars as pl

from ...errors import SpecError
from ...machine.files import insist
from ...machine.locks import lock_file
from ..saved.runs import MARKERS
from ..world.run_folder_layout import Layout
from .columns import Column

FOLDER = "dashboard"  # in the run's state/
INDEX, TABLES, LOCK, COLUMN = "index.json", "tables.parquet", ".lock", ".column"


class FolderGone(SpecError):
    """A file of the index was deleted, or is no longer whole: opening the run again makes it again."""


class Arrays(Protocol):
    """Arrays by name, and the columns that are made of them."""

    def put(self, array: np.ndarray) -> str:
        """Keep the array, and give the name it is under. Two equal arrays are one."""
        ...

    def get(self, name: str) -> np.ndarray: ...

    def column(self, table: str, name: str) -> Column | None:
        """A column that was kept; None when there is none."""
        ...

    def keep(self, table: str, name: str, column: Column) -> None: ...


class InMemory:
    """The arrays of a run that is in memory itself."""

    def __init__(self) -> None:
        self._held: dict[str, np.ndarray] = {}

    @property
    def names(self) -> Collection[str]:
        return self._held.keys()

    def put(self, array: np.ndarray) -> str:
        name = _name(array)
        self._held.setdefault(name, array)
        return name

    def get(self, name: str) -> np.ndarray:
        return self._held[name]

    def column(self, table: str, name: str) -> Column | None:
        return None  # core.result_tables.columns has it in memory already

    def keep(self, table: str, name: str, column: Column) -> None:
        pass


class OnTop(InMemory):
    """In memory, on top of other arrays: what is put stays here, and the rest is read from those."""

    def __init__(self, below: Arrays) -> None:
        super().__init__()
        self._below = below

    def get(self, name: str) -> np.ndarray:
        return self._held[name] if name in self._held else self._below.get(name)


class InFolder:
    """The arrays of a saved run, in its folder."""

    def __init__(self, run: Path, of: Mapping[str, Any]) -> None:
        """of: what the run's columns depend on, as plain values. Those that were made of anything else are not read."""
        self.run, self.folder = Path(run), folder_of(run)
        self._of = _hash(json.dumps(of, sort_keys=True).encode())[:12]
        self._beside: dict[str, Path] | None = None  # the arrays that the runs beside this one have
        self._columns: dict[tuple[str, str], list[str]] = {}  # the columns kept, and the arrays of each
        self._spare = InMemory()  # what a full disk did not take

    def get(self, name: str) -> np.ndarray:
        """The array, read from the file as it is used. Each is opened when it is asked for and closed after its use, as a dashboard
        of twenty runs would hold more files open than a system allows."""
        if name in self._spare.names:
            return self._spare.get(name)
        path = self.folder / f"{name}.npy"
        try:
            return np.asarray(np.load(path, mmap_mode="r"))
        except (FileNotFoundError, ValueError, EOFError):
            with contextlib.suppress(OSError):  # what is no array is made again when the run is opened again
                path.unlink()
            raise FolderGone(f"{self.run} is no longer the run that was opened: open it again") from None

    def column(self, table: str, name: str) -> Column | None:
        path = self._column(table, name)
        try:
            said = pl.read_parquet(path)
            arrays, sizes = said["arrays"][0].to_list(), said["sizes"][0].to_list()
            if sizes != [(self.folder / f"{array}.npy").stat().st_size for array in arrays]:
                return None
        except (OSError, pl.exceptions.PolarsError):
            return None
        self._columns[table, name] = arrays
        empty = arrays[1] if len(arrays) > 1 else None
        return Column(arrays[0], said["values"][0] if said["coded"][0] else None, empty, said["wide"][0])

    def _column(self, table: str, name: str) -> Path:
        return self.folder / f"{self._of}-{_hash(f'{table} {name}'.encode())}{COLUMN}"

    # ---------------------------------------------------------------- making it
    def put(self, array: np.ndarray) -> str:
        try:
            return self._put(array)
        except OSError:  # a full disk, or a folder that is not ours to write to
            return self._spare.put(array)

    def _put(self, array: np.ndarray) -> str:
        name = _name(array)
        path = self.folder / f"{name}.npy"
        if _holds(path, array):
            return name
        self.folder.mkdir(exist_ok=True)  # not its parents: a run that was deleted since does not come back
        if self._beside is None:
            self._beside = {p.name: p for p in _beside(self.run)}
        same = self._beside.get(path.name)
        if same is not None and _holds(same, array):
            with contextlib.suppress(
                OSError
            ):  # a disk without links, or one of the two files is not whole or went away
                os.link(same, path)
                return name
        with self._new(path) as new, open(new, "wb") as f:
            np.save(f, array)
        return name

    def keep(self, table: str, name: str, column: Column) -> None:
        arrays = [column.array, *([] if column.empty is None else [column.empty])]
        if any(a in self._spare.names for a in arrays):
            return
        said = {"table": table, "name": name, "coded": column.values is not None, "wide": column.wide}
        values = pl.Series("values", [column.values if column.values is not None else pl.Series([None])])
        with contextlib.suppress(OSError):  # it is worked out again the next time
            sizes = [(self.folder / f"{a}.npy").stat().st_size for a in arrays]
            with self._new(self._column(table, name)) as new:
                pl.DataFrame({**said, "arrays": [arrays], "sizes": [sizes]}).with_columns(values).write_parquet(new)
            self._columns[table, name] = arrays

    @contextlib.contextmanager
    def _new(self, path: Path) -> Iterator[Path]:
        """Where to write the file: it takes its name once it is whole, and nothing stays of one that could not be written."""
        new = path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")
        try:
            yield new
            insist(lambda: new.replace(path), path.parent)
        except pl.exceptions.PolarsError as exc:  # what Polars makes of a full disk
            raise OSError(str(exc)) from exc
        finally:
            new.unlink(missing_ok=True)

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        """While this process makes the index, another that opens the run waits, and then reads what this one made."""
        self.folder.mkdir(exist_ok=True)
        with lock_file(self.folder / LOCK):
            yield

    def write(
        self, said: dict[str, Any], tables: Mapping[str, pl.DataFrame], arrays: set[str], but: set[tuple[str, str]]
    ) -> None:
        """Write what the arrays are for, and take out every other file: those of an index before this one, and of the
        columns (table, name) that need no place of their own. arrays: the names of those that `said` tells of."""
        columns = {f"{table}/{c}": [df[c]] for table, df in tables.items() for c in df.columns}
        with self._new(self.folder / TABLES) as new:
            pl.DataFrame(columns).write_parquet(new)
        used = arrays.union(*(its for at, its in self._columns.items() if at not in but))
        kept = {at: its for at, its in self._columns.items() if used.issuperset(its)}
        names = {f"{a}.npy" for a in used} | {self._column(*at).name for at in kept}
        files = {name: (self.folder / name).stat().st_size for name in sorted({*names, TABLES})}
        with self._new(self.folder / INDEX) as new:
            whole = {**said, "tables": {t: df.columns for t, df in tables.items()}, "files": files}
            new.write_text(json.dumps(whole), encoding="utf-8")
        for path in self.folder.iterdir():
            if path.name not in files and path.name not in (INDEX, LOCK):
                with contextlib.suppress(OSError):  # another process still reads it, on Windows
                    path.unlink()

    def read(self, of: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, pl.DataFrame]] | None:
        """What `write` was given, when it was of the same run and panels (`of`) and every file is there; else None."""
        try:
            said = json.loads((self.folder / INDEX).read_bytes())
            if said["of"] != of or any((self.folder / f).stat().st_size != size for f, size in said["files"].items()):
                return None
            held = pl.read_parquet(self.folder / TABLES)
        except (OSError, ValueError, KeyError, TypeError, pl.exceptions.PolarsError):
            return None
        return said, {t: pl.DataFrame({c: held[f"{t}/{c}"][0] for c in names}) for t, names in said["tables"].items()}


def folder_of(run: str | Path) -> Path:
    """Where the index of the run in this folder is."""
    return Layout.of(run).state / FOLDER


def _name(array: np.ndarray) -> str:
    whole = np.ascontiguousarray(array)
    return _hash(f"{whole.dtype.str}{whole.shape}".encode(), whole.data.cast("B") if whole.size else b"")


def _hash(*parts: bytes | memoryview) -> str:
    said = hashlib.blake2b(digest_size=12)
    for part in parts:
        said.update(part)
    return said.hexdigest()


def _holds(path: Path, array: np.ndarray) -> bool:
    """Whether the file, called by the hash of this array, is there and whole."""
    try:
        there = np.load(path, mmap_mode="r")
    except (OSError, ValueError, EOFError):  # EOFError: an empty file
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
