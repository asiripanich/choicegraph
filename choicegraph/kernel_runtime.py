"""How a generated kernel gets from its source to a run on every core.

The source is kept in the kernels folder of the cache (see `_cache`) under a name made
from its own text, and Numba keeps the machine code in its folder beside it, so a model
compiles once on a machine: about 17 s for a 21-mode nested logit, then well under a
second to load.

Numba compiles a kernel when it is first called, for the types of the arrays it is given. That
first call is made here, under a lock on a file beside the source (`_cache.lock`), so that
scenarios started together on a cold cache compile each kernel once: the first compiles, the
others wait and load what it saved. A compile that happens inside a run is said in the run's log.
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

from . import _cache

_LOADED: dict[tuple[str, str], Callable] = {}  # (kernel, function) -> the function
_READY: set[tuple] = set()  # (kernel, types of its arrays) compiled or loaded by this process
_LOG = logging.getLogger("choicegraph.run")  # where a run's rows go (core.progress)


def _name(text: str) -> str:
    """The name of the kernel with this source: a hash of the whole text."""
    return f"{_cache.PREFIX}{hashlib.sha256(text.encode()).hexdigest()[:20]}"


def _kernel_path(text: str) -> Path:
    return _cache.folder() / "kernels" / f"{_name(text)}.py"


def _write(path: Path, text: str) -> None:
    """Keep `text` at `path`, whole or not at all. The folder is the user's alone, so
    nobody can change the file between the check and the load."""
    try:
        if path.read_text() == text:  # only ever run what was written here
            return
    except OSError:
        pass
    handle, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # new, mode 0600
    try:
        with os.fdopen(handle, "w") as out:
            out.write(text)
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise


def _load(text: str, function: str = "compute") -> Callable:
    """The function `function` of the kernel source `text`, written to the cache folder and loaded."""
    path = _kernel_path(text)
    name = path.stem
    if (name, function) not in _LOADED:
        _cache.prune_once()
        _write(path, text)
        os.utime(path)  # loaded now, for the pruning of kernels nobody loads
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


def _in_cache(compiled: Dispatcher, types: tuple) -> bool | None:
    """Whether Numba's cache holds the kernel built for arguments of these types, read from
    its index alone (nothing is loaded or compiled): None when it cannot be told, which is
    Numba changing the way it keeps its index."""
    try:
        cache = compiled._cache  # type: ignore[attr-defined]  # not in the stubs
        key = cache._index_key(types, compiled.targetctx.codegen())  # type: ignore[attr-defined]  # not in the stubs
        return key in cache._cache_file._load_index()
    except Exception:
        return None


def _compile_once(compiled: Callable, name: str, model: str, args: tuple, check: bool = False) -> tuple[float, bool]:
    """Make the kernel ready for arrays of these types, once in this process: the seconds
    it took, and whether it had to compile (it was not in Numba's cache). Under the lock of
    the kernel, so that of several processes asking for a new one only the first compiles.
    A call over no pairs makes Numba compile or load it and computes no utilities.

    `check` only looks: (0, whether it would have to compile), with nothing loaded or compiled."""
    key = (name, _types(args))
    if key in _READY or not isinstance(compiled, Dispatcher):  # a plain function: a test's
        return 0.0, False
    if check:
        types = (numba.typeof(0), numba.typeof(0), *(numba.typeof(a) for a in args))
        return 0.0, _in_cache(compiled, types) is not True
    waited = lambda: _LOG.info("    kernel %s is being compiled by another process; waiting for it", model)
    with _cache.lock(name, waited):
        start = time.perf_counter()
        before = sum(compiled.stats.cache_misses.values())
        compiled(0, 0, *args)
        seconds, fresh = time.perf_counter() - start, sum(compiled.stats.cache_misses.values()) > before
    _READY.add(key)
    if fresh:
        _LOG.info(
            "    compiled the kernel of %s in %.1f s; it is kept, and `choicegraph compile` does this before a run",
            model,
            seconds,
        )
    return seconds, fresh


_POOLS: dict[int, ThreadPoolExecutor] = {}  # by thread count, so a pool in use is never resized
_POOLS_LOCK = threading.Lock()
_SLICE = 4096, 65536  # pairs a thread takes at a time: enough of them that quick cores take more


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
