"""What Python in a browser tab lacks, and what takes its place. `install` runs once, before choicegraph is imported.

Pyodide is Python compiled for the browser. There a program has one thread and starts no other, a whole number that counts or points
has 32 bits, and a file that is mapped into memory is not written back. Its Polars is built without Parquet, without a writer of CSV
and without the engine that streams a table to a file.

    threads   a thread does nothing (those of a run only watch it: its memory, a line now and then); a pool works in its caller
    system    the module `resource`, which says that there is no limit on open files
    counts    np.repeat and np.bincount take counts of 64 bits
    files     a file mapped for writing is an array, written at flush(); a disk without links between files
    tables    a Parquet file is an Arrow stream under the same name, packed, with what its writer said of it after the stream; `as_here`
              makes one of a Parquet file on a computer that reads those. A CSV file is read as bytes: Polars maps one that has
              a name into memory, and asks for threads of its own from 1 MB on

    roads     what AequilibraE imports for its projects and maps, which no step of ours calls. Only where an example has it, and once
              pandas is there, which would take the stand-in of pyarrow for the real one

There is no Numba either; choicegraph itself does without (choicegraph.kernels.when_to_use).
"""

from __future__ import annotations

import concurrent.futures
import concurrent.futures.thread
import csv
import errno
import glob
import importlib.abc
import importlib.machinery
import io
import json
import os
import sys
import threading
import types
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import numpy as np
import polars as pl

# How a table is packed. The saved runs stay in the tab's memory: packed, one takes a tenth of the room
SQUEEZED: Literal["zstd"] = "zstd"
SAID = b"choicegraph-said"  # ends a file whose writer said something of it: the stream, that text, its length in 8 bytes, this


def install() -> None:
    threads()
    system()
    counts()
    files()
    tables()


def threads() -> None:
    class Here(concurrent.futures.Executor):
        """A pool that does the work at once, in the thread that asks."""

        def __init__(self, *args, **more) -> None:
            pass

        def submit(self, fn, /, *args, **more) -> concurrent.futures.Future:
            done: concurrent.futures.Future = concurrent.futures.Future()
            try:
                done.set_result(fn(*args, **more))
            except BaseException as exc:
                done.set_exception(exc)
            return done

    threading.Thread.start = lambda self: None  # type: ignore[method-assign]
    threading.Thread.join = lambda self, timeout=None: None  # type: ignore[method-assign]
    concurrent.futures.ThreadPoolExecutor = concurrent.futures.thread.ThreadPoolExecutor = Here  # type: ignore[assignment,misc]


def system() -> None:
    said = types.ModuleType("resource")
    said.RLIMIT_NOFILE, said.RLIM_INFINITY = 7, -1  # type: ignore[attr-defined]
    said.getrlimit = lambda which: (-1, -1)  # type: ignore[attr-defined]
    sys.modules["resource"] = said


def counts() -> None:
    repeat, bincount = np.repeat, np.bincount
    small = lambda a: np.asarray(a).astype(np.intp) if np.asarray(a).dtype.kind in "iu" else a
    np.repeat = lambda a, repeats, axis=None: repeat(a, small(repeats), axis)
    np.bincount = lambda x, /, weights=None, minlength=0: bincount(small(x), weights, int(minlength))


def files() -> None:
    mapped = np.memmap

    class Written(np.ndarray):
        """An array that goes into its file at flush()."""

        def __new__(cls, filename, dtype=np.uint8, mode="r+", offset=0, shape=None, order="C"):
            if mode in ("r", "c"):
                return mapped(filename, dtype, mode, offset, shape, order)
            held = b"" if mode == "w+" else Path(filename).read_bytes()[offset:]
            own = np.zeros(shape, dtype, order).view(cls)
            if held:
                own.reshape(-1, order="A").view(np.uint8)[: len(held)] = np.frombuffer(held, np.uint8)
            own._place = (filename, offset, order)
            return own

        def __array_finalize__(self, of) -> None:
            self._place = None

        def flush(self) -> None:
            whole = self if self._place else self.base
            if (place := getattr(whole, "_place", None)) is not None:
                filename, offset, order = place
                with open(filename, "r+b") as f:
                    f.seek(offset)
                    f.write(whole.tobytes(order))

    np.memmap = Written  # type: ignore[assignment,misc]

    def link(*args, **more) -> None:
        raise OSError(errno.ENOTSUP, "this disk has no links")

    os.link = link


# ---------------------------------------------------------------------------- roads
ONLY_NAMED = frozenset({"geopandas", "pyproj", "shapely", "rtree", "pyarrow", "numexpr", "requests"})


def roads() -> None:
    import pandas  # noqa: F401  # it looks for pyarrow and numexpr as it is imported
    import scipy.optimize
    import scipy.sparse.csgraph  # noqa: F401

    class Named(types.ModuleType):
        """Has whatever is imported from it, which stops whoever uses it."""

        def __getattr__(self, name: str) -> type:
            if name.startswith("__"):
                raise AttributeError(name)
            return type(name, (_Missing,), {"__module__": self.__name__})

    class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, name, path=None, target=None):
            if name.partition(".")[0] in ONLY_NAMED:
                return importlib.machinery.ModuleSpec(name, self, is_package=True)
            return None

        def create_module(self, spec):
            return Named(spec.name)

        def exec_module(self, module) -> None:
            pass

    sys.meta_path.append(Finder())


class _MissingType(type):
    def __getattr__(cls, name: str) -> type:
        if name.startswith("__"):
            raise AttributeError(name)
        return cls


class _Missing(metaclass=_MissingType):
    def __init__(self, *args, **more) -> None:
        raise NotImplementedError(f"{type(self).__module__}.{type(self).__name__} is not in a browser tab")


# ---------------------------------------------------------------------------- tables
def as_here(table: pl.DataFrame, said: Mapping[str, str] | None = None) -> bytes:
    """A table as its file has it in a tab. said: what a Parquet file would have as metadata."""
    out = io.BytesIO()
    table.write_ipc_stream(out, compression=SQUEEZED)
    return out.getvalue() + _end(said)


def _end(said: Mapping[str, str] | None) -> bytes:
    if not said:
        return b""
    text = json.dumps(dict(said)).encode()
    return text + len(text).to_bytes(8, "little") + SAID


def said_of(body: bytes) -> dict[str, str]:
    if not body.endswith(SAID):
        return {}
    end = len(body) - len(SAID) - 8
    size = int.from_bytes(body[end : end + 8], "little")
    return json.loads(body[end - size : end])


def _bytes(source) -> bytes:
    if isinstance(source, bytes):
        return source
    return source.read() if hasattr(source, "read") else Path(source).read_bytes()


def _stream(source):
    """What Polars reads a table from: the file itself where there is one, whose bytes then don't go through Python's memory."""
    return source if isinstance(source, (str, Path)) else io.BytesIO(_bytes(source))


def _nothing_more(what: str, more: dict, known: tuple[str, ...]) -> None:
    """An option that is passed over would give another table without a word."""
    if odd := sorted(set(more) - set(known)):
        raise NotImplementedError(f"{what} in a browser tab does not know {', '.join(odd)}")


def read_table(source, *, columns=None, **more) -> pl.DataFrame:
    _nothing_more("read_parquet", more, ("memory_map",))
    if isinstance(source, (list, tuple)):
        each = list(source)
    elif isinstance(source, (str, Path)) and "*" in str(source):
        each = sorted(glob.glob(str(source), recursive=True))
    else:
        each = [source]
    return pl.concat([pl.read_ipc_stream(_stream(s), columns=columns) for s in each])


def schema_of(source) -> dict[str, pl.DataType]:
    return pl.read_ipc_stream(_stream(source), n_rows=0).schema


def write_table(table: pl.DataFrame, file, *, metadata=None, **more) -> None:
    _nothing_more("write_parquet", more, ("compression", "compression_level", "statistics", "row_group_size"))
    if hasattr(file, "write"):
        file.write(as_here(table, metadata))
        return
    table.write_ipc_stream(file, compression=SQUEEZED)
    with open(file, "ab") as f:
        f.write(_end(metadata))


def write_csv(table: pl.DataFrame, file=None, *, include_header=True, separator=",", **more) -> str | None:
    _nothing_more("write_csv", more, ())
    out = io.StringIO()
    rows = csv.writer(out, delimiter=separator, lineterminator="\n")
    if include_header:
        rows.writerow(table.columns)
    text = table.select(pl.all().cast(pl.String))
    rows.writerows([["" if v is None else v for v in row] for row in text.iter_rows()])
    if file is None:
        return out.getvalue()
    if not hasattr(file, "write"):
        Path(file).write_text(out.getvalue(), encoding="utf-8")
    elif isinstance(file, io.TextIOBase):
        file.write(out.getvalue())
    else:
        file.write(out.getvalue().encode())
    return None


def tables() -> None:
    from polars.expr.string import ExprStringNameSpace

    read_csv = pl.read_csv
    pl.read_csv = lambda source, **more: read_csv(_bytes(source), **more)
    pl.read_parquet, pl.read_parquet_schema = read_table, schema_of
    pl.read_parquet_metadata = lambda source: said_of(_bytes(source))
    pl.scan_parquet = lambda source, **more: read_table(source, **more).lazy()
    pl.scan_csv = lambda source, **more: pl.read_csv(source, **more).lazy()
    pl.DataFrame.write_parquet, pl.DataFrame.write_csv = write_table, write_csv
    pl.LazyFrame.sink_parquet = lambda self, path, **more: write_table(self.collect(), path, **more)
    pl.LazyFrame.sink_csv = lambda self, path, **more: write_csv(self.collect(), path, **more)

    split = ExprStringNameSpace.split

    def split_with_a_blank(self, by, **more):
        """This Polars stops ("capacity overflow") at a column that has no blank: it gets one more row, which is one."""
        text = pl.Expr._from_pyexpr(self._pyexpr)
        longer = text.append(pl.lit(None, dtype=pl.String)).rechunk()
        return split(longer.str, by, **more).head(pl.len())

    ExprStringNameSpace.split = split_with_a_blank  # type: ignore[method-assign]
