"""The one folder every compiled kernel lives in.

Numba's cached machine code (`cache=True`) and the kernel sources choicegraph writes
for a model (runtime.py) are kept under one root:

    <root>/numba/     Numba's cache, for every kernel
    <root>/kernels/   the sources written from specs, loaded by name

The root is `CHOICEGRAPH_CACHE`, or `choicegraph` in the user's cache folder. It is
made for the user alone (mode 0700, owned by them, never a link), so nobody else can
put code there for choicegraph to load; when it cannot be made, `choicegraph-<user id>`
in the temporary folder is tried the same way. Windows has no owners and modes to check:
there both folders are in the user's profile, which Windows keeps from other users, and
who sets `CHOICEGRAPH_CACHE` to a folder elsewhere sees to it that others cannot write there.

The folder is the same for every version of choicegraph, so an upgrade or an edit does
not make a model compile again (about 40 s for a large mode choice). That is safe
because Numba keys each kernel on its own file, and Numba does not notice a change in a
function a kernel calls from another file. So a kernel with `cache=True` calls nothing
of choicegraph's (tests/test_cache.py checks), and a generated kernel imports only numpy
and numba and is named by the hash of its source. Kernels not loaded for `STALE_DAYS`
days are removed.

This module is imported first by the package, before any function with `cache=True` is
defined, and points Numba at its folder (NUMBA_CACHE_DIR, which processes started from
this one inherit, and Numba's config when Numba is loaded already).
"""

from __future__ import annotations

import itertools
import os
import stat
import sys
import tempfile
import time
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..machine.locks import lock_file

STALE_DAYS = 30  # a generated kernel not loaded for this long is removed
PREFIX = "choicegraph_kernel_"
_FOLDER: Path | None = None
_PRUNED = False


def _private(path: Path) -> Path:
    """`path`, made if need be, and checked to be a real folder only its owner can use."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):  # a link or file where a folder should be
        raise OSError(f"{path} is not a folder")
    if hasattr(os, "getuid"):
        if info.st_uid != os.getuid():
            raise OSError(f"{path} belongs to another user")
        if stat.S_IMODE(info.st_mode) & 0o077:
            path.chmod(0o700)
    if not os.access(path, os.W_OK | os.X_OK):
        raise OSError(f"{path} cannot be written")
    return path


def _roots() -> list[Path]:
    home = os.environ.get("CHOICEGRAPH_CACHE") or Path(
        os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "choicegraph"
    )
    who = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    return [Path(home), Path(tempfile.gettempdir()) / f"choicegraph-{who}"]


def folder() -> Path:
    """The root: it has `numba` and `kernels` in it."""
    global _FOLDER
    if _FOLDER is None:
        failed = []
        for root in _roots():
            try:
                here = _private(root)
                _private(here / "numba")
                _private(here / "kernels")
            except OSError as error:
                failed.append(str(error))
                continue
            _FOLDER = here
            break
        else:
            raise OSError("no folder to keep compiled kernels in; set CHOICEGRAPH_CACHE (" + "; ".join(failed) + ")")
    return _FOLDER


def prune_kernels(now: float | None = None) -> list[str]:
    """Remove generated kernels not loaded for STALE_DAYS days: the source (a load sets
    the time it was last read), its lock and Numba's files for it. Gives the names removed."""
    here = folder()
    limit = (time.time() if now is None else now) - STALE_DAYS * 86400
    gone = []
    for source in (here / "kernels").glob(f"{PREFIX}*.py"):
        try:
            if source.stat().st_atime >= limit:
                continue
            for kept in [*(here / "numba").rglob(f"{source.stem}.*"), *source.parent.glob(f"{source.stem}.*")]:
                kept.unlink(missing_ok=True)
            gone.append(source.stem)
        except OSError:
            continue
    return gone


def prune_once() -> None:
    """prune_kernels, the first time this process asks."""
    global _PRUNED
    if not _PRUNED:
        _PRUNED = True
        prune_kernels()


@contextmanager
def lock(name: str, waiting=None) -> Iterator[None]:
    """Hold the lock called `name`, one file beside the kernel sources, so that processes
    that need the same kernel compile it one after another: the first compiles and the
    others, once they have the lock, load what it saved. The operating system drops the
    lock when its process ends, however it ends, so a killed compile never blocks the
    rest. `waiting()` is called once if the lock is taken already, before the wait."""
    with lock_file(folder() / "kernels" / f"{name}.lock", waiting):
        yield


def guard_saves() -> None:
    """Make Numba safe to use by several processes at once on a cold cache. A module that has functions with `cache=True` calls
    this before it defines them.

    Numba keeps an index for each function, which says for each types of its arguments the number of a file of machine code. It
    reads the index, takes the next number, writes the index and then the file, with no lock. So two processes that save one
    function for different types in the same instant take the same number, and the index may then name the machine code of other
    types. Numba does not look: called with it, a function fails ("can't unbox array") or, where the types have the same size,
    gives wrong numbers. Here a save holds a lock, and it writes the file before the index that names it, so that whoever reads
    the index finds what it says. A load takes no machine code of other types: the function compiles again, which mends the cache."""
    try:
        from numba.core.caching import IndexDataCacheFile as Kept
        from numba.core.typing.templates import Signature
    except ImportError:  # a later Numba that keeps them another way
        return
    needed = "load", "_load_index", "_save_index", "_save_data", "_data_name"
    if getattr(Kept, "guarded", False) or not all(hasattr(Kept, name) for name in needed):
        return
    plain_load = Kept.load

    def save(self, key, data) -> None:
        with lock_file(Path(f"{self._index_path}.lock")):
            index = self._load_index()
            new = key not in index
            if new:
                taken = set(index.values())
                index[key] = next(name for i in itertools.count(1) if (name := self._data_name(i)) not in taken)
            self._save_data(index[key], data)
            if new:
                self._save_index(index)

    def load(self, key):
        found = plain_load(self, key)
        made_for = next((x.args for x in found or () if isinstance(x, Signature)), None)
        return None if made_for is not None and tuple(made_for) != tuple(key[0]) else found

    Kept.save, Kept.load, Kept.guarded = save, load, True  # type: ignore[method-assign, attr-defined]


def setup() -> Path:
    """Find the folder and point Numba's cache at it."""
    cache = str(folder() / "numba")
    os.environ["NUMBA_CACHE_DIR"] = cache
    if sys.modules.get("numba"):  # its settings were read when it was loaded
        import numba

        numba.config.CACHE_DIR = cache  # type: ignore[attr-defined]  # not in the stubs
    return folder()


try:
    setup()
except OSError as error:  # kernels then compile into Numba's own folders; a logsum kernel needs this one
    warnings.warn(f"compiled kernels will not be kept in one folder: {error}", stacklevel=2)
