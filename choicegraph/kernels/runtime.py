"""A generated kernel from its source to a run on every core: `CompiledKernel`.

Its callers write the source and give the arrays. Hidden from them here: where the source and the
machine code are kept, that a kernel compiles once, and how a loop is shared out over threads.

The source is kept in the kernels folder of the cache (see cache.py) under a name made
from its own text, and Numba keeps the machine code in its folder beside it, so a model
compiles once on a machine: about 17 s for a 21-mode nested logit, then well under a
second to load.

Numba compiles a kernel when it is first called, for the types of the arrays it is given. `warm`
makes that first call, under a lock on a file beside the source (`cache.lock`), so that
scenarios started together on a cold cache compile each kernel once: the first compiles, the
others wait and load what it saved.
"""

from __future__ import annotations

import atexit
import hashlib
import importlib.util
import logging
import os
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numba
import numpy as np
from numba.core.dispatcher import Dispatcher

from . import cache as _cache

_cache.guard_saves()

_LOADED: dict[tuple[str, str], Callable] = {}  # (kernel, function) -> the function
_READY: set[tuple] = set()  # (the function, types of its arguments) compiled or loaded by this process
_LOG = logging.getLogger("choicegraph.run")  # where a run's rows go (core.reporting.progress)


def _name(text: str) -> str:
    """The name of the kernel with this source: a hash of the whole text."""
    return f"{_cache.PREFIX}{hashlib.sha256(text.encode()).hexdigest()[:20]}"


def _kernel_path(text: str) -> Path:
    return _cache.folder() / "kernels" / f"{_name(text)}.py"


def _holds(path: Path, text: str) -> bool:
    try:
        return path.read_text(encoding="utf-8") == text
    except OSError:
        return False


def _write(path: Path, text: str) -> None:
    """Keep `text` at `path`, whole or not at all. The folder is the user's alone, so
    nobody can change the file between the check and the load."""
    if _holds(path, text):  # only ever run what was written here
        return
    # One writer at a time, and none once the source is there: Windows opens no file while another process replaces
    # it, so of processes started together one that wrote late made another fail to load the kernel. This is not the
    # lock a compile holds, which would keep the rest waiting here for as long as it takes.
    with _cache.lock(f"{path.stem}.write"):
        if _holds(path, text):
            return
        handle, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # new, mode 0600
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(text)
            os.replace(scratch, path)
        except BaseException:
            Path(scratch).unlink(missing_ok=True)
            raise


def _load(text: str, function: str) -> Callable:
    """The function `function` of the kernel source `text`, written to the cache folder and loaded."""
    path = _kernel_path(text)
    name = path.stem
    if (name, function) not in _LOADED:
        _cache.prune_once()
        _write(path, text)
        # Loaded now, for the pruning of kernels nobody loads. The time it was written stays: Numba before 0.68 compiles
        # again when that moves.
        os.utime(path, ns=(time.time_ns(), path.stat().st_mtime_ns))
        module = sys.modules.get(name)
        if module is None or getattr(module, "__file__", None) != str(path):  # one source may hold several functions
            found = importlib.util.spec_from_file_location(name, path)
            assert found is not None and found.loader is not None
            module = importlib.util.module_from_spec(found)
            sys.modules[name] = module  # Numba's cache finds the function by its module
            found.loader.exec_module(module)
        _LOADED[name, function] = getattr(module, function)
    return _LOADED[name, function]


def _types(args: Any) -> Any:
    """What Numba compiles a kernel for, of its arguments: an array's dtype, dimensions, layout, whether
    it can be written and is aligned; the same thing for each array of a tuple. It reads these
    straight off the arrays, as `numba.typeof` takes a dozen milliseconds over a kernel's skims."""
    if isinstance(args, np.ndarray):
        f = args.flags
        return (args.dtype.str, args.ndim, f.c_contiguous, f.f_contiguous, f.writeable, f.aligned)
    if isinstance(args, tuple):
        return tuple(_types(a) for a in args)
    return numba.typeof(args)


def _in_cache(compiled: Dispatcher, args: tuple) -> bool | None:
    """Whether Numba's cache holds the kernel built for arguments of the types of `args`, read from
    its index alone (nothing is loaded or compiled): None when it cannot be told, which is
    Numba changing the way it keeps its index."""
    try:
        cache = compiled._cache  # type: ignore[attr-defined]  # not in the stubs
        key = cache._index_key(tuple(numba.typeof(a) for a in args), compiled.targetctx.codegen())  # type: ignore[attr-defined]  # not in the stubs
        return key in cache._cache_file._load_index()
    except Exception:
        return None


def warm(
    compiled: Callable, name: str, args: tuple, check: bool = False, waiting: Callable[[], None] | None = None
) -> tuple[float, bool]:
    """Make `compiled` ready for arguments of the types of `args`, once in this process: the seconds
    it took, and whether it had to compile (it was not in Numba's cache). A call with `args`, chosen to
    do next to nothing, makes Numba compile or load it. The call is made under the lock called `name`, so that of
    several processes asking for a new kernel only the first compiles; `waiting` is called when this one has to wait.

    `check` only looks: (0, whether it would have to compile), with nothing loaded or compiled."""
    key = (compiled, _types(args))
    made = getattr(compiled, "dispatcher", compiled)  # what Numba made of a loop that takes its turn (every_core.py)
    if key in _READY or not isinstance(made, Dispatcher):  # a plain function: a test's
        return 0.0, False
    if check:
        return 0.0, _in_cache(made, args) is not True
    with _cache.lock(name, waiting):
        start = time.perf_counter()
        before = sum(made.stats.cache_misses.values())
        compiled(*args)
        seconds, fresh = time.perf_counter() - start, sum(made.stats.cache_misses.values()) > before
    _READY.add(key)
    return seconds, fresh


_POOLS: dict[int, ThreadPoolExecutor] = {}  # by thread count, so a pool in use is never resized
_POOLS_LOCK = threading.Lock()


def _pool(threads: int) -> ThreadPoolExecutor:
    with _POOLS_LOCK:
        if threads not in _POOLS:
            _POOLS[threads] = ThreadPoolExecutor(threads, thread_name_prefix="choicegraph-logsums")
        return _POOLS[threads]


def shutdown() -> None:
    """Stop the threads the kernels use, after the work they have. A later call starts
    new ones. Runs when the interpreter exits."""
    with _POOLS_LOCK:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        pool.shutdown(wait=True)


atexit.register(shutdown)


_SLICE = 4096, 65536  # cells a thread takes at a time: enough of them that quick cores take more


class CompiledKernel:
    """The function `function` of the kernel source `text`, a loop over items: `function(first, last, *args)`
    works on the items from first to last, holds no lock, and gives a count or nothing. A run's log calls it the kernel
    of `model`."""

    def __init__(self, text: str, function: str, model: str):
        self._compiled, self._name, self._model = _load(text, function), _name(text), model

    def warm(self, args: tuple, check: bool = False) -> tuple[float, bool]:
        """Compile the function for arguments of these types, or load it from the cache: (seconds, whether it was
        compiled), as `warm` above. A run's log says when it compiles, or waits for another process that does."""
        waiting = lambda: _LOG.info("    kernel %s is being compiled by another process; waiting for it", self._model)
        seconds, fresh = warm(self._compiled, self._name, (0, 0, *args), check, waiting)
        if fresh and not check:
            _LOG.info(
                "    compiled the kernel of %s in %.1f s; it is kept, and `choicegraph compile` does this before a run",
                self._model,
                seconds,
            )
        return seconds, fresh

    def run(self, n: int, args: tuple, width: int | None = None) -> int:
        """Run the function over all n items, and give the sum of its counts. An item is one cell (a pair), or
        `width` cells (a chooser and each of its alternatives). Plain threads each take slices of the items, on every
        core Numba would use (NUMBA_NUM_THREADS): a Numba parallel loop cannot take the skims, more than a hundred
        matrices for a model with transit modes."""
        self.warm(args)
        threads = numba.get_num_threads()
        if width is None:  # only slices of pairs have an upper limit
            step = min(max(n // (8 * threads), _SLICE[0]), _SLICE[1])
        else:
            step = max(-(-_SLICE[0] // max(width, 1)), n // (8 * threads))
        if threads == 1 or n <= step:
            return self._compiled(0, n, *args) or 0
        part = lambda first: self._compiled(first, min(first + step, n), *args) or 0
        return sum(_pool(threads).map(part, range(0, n, step)))
