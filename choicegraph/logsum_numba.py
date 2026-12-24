"""A logsum plan as a Numba kernel: the plan-to-code half of the compiled logsums.

`kernel(plan)` writes Python source for the model and compiles it with Numba: one small
function for each alternative's utility and one loop over pairs, which threads run on
every core. The same loop can instead write each alternative's utility to the three arrays
`BoundModel._accumulate` returns (`row_kernel`), for a model with named alternatives that is
itself the one chosen from (tour and trip mode choice, stop frequency): one function does
both, so that a mode choice used both ways compiles once. Numba and LLVM take far longer
over one large function than over many small ones, and over a conditional expression (`1.0 if a < b else 0.0`, two blocks and a name
assigned in both) than over `np.float64(a < b)`, so the source avoids both. For each pair it reads each
skim it needs once, works out the utilities in the NumPy engine's order and writes one logsum; it
makes no arrays, so its functions are compiled with `_nrt=False`: Numba then counts no
references to the arrays they are given. Counted, each pair would count the references of every skim
array it hands to an alternative's function up and down, with atomic operations on counts that every
thread shares, and twice as many for a coded skim (a codes array and a values array): half of the
kernel's time for float skims and two thirds for coded ones. A value only one alternative uses is worked out only when the
alternative is available, so the skims of an unavailable mode are never read.

The source is kept in the kernels folder of the cache (see `_cache`) under a name made
from its own text, and Numba keeps the machine code in its folder beside it, so a model
compiles once on a machine: about 17 s for a 21-mode nested logit, then well under a
second to load.

Numba compiles a kernel when it is first called, for the types of the arrays it is given.
`kernel` does that first call itself, under a lock on a file beside the source
(`_cache.lock`), so that scenarios started together on a cold cache compile each kernel
once: the first compiles, the others wait and load what it saved. A compile that happens
inside a run is said in the run's log; `warm` does it ahead of a run (`choicegraph compile`).
"""

from __future__ import annotations

import atexit
import hashlib
import importlib.util
import logging
import os
import re
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numba
import numpy as np
from numba.core.dispatcher import Dispatcher

from . import _cache
from .kernel_plan import Value, example_legs
from .kernel_source import CELL, TOP, ValueWriter
from .logsum_plan import LogsumInputs, LogsumPlan

_HEADER = '''"""Written by choicegraph.logsum_numba; do not edit."""
import numpy as np
from numba import njit
'''

_LOOP = """

@njit(cache=True, nogil=True, error_model="numpy", _nrt=False)
def compute(first, last, row, zone, orig, dest, group, R, Z, B, S, out, linear, fixed, avail):
    stranded = 0
    rows = avail.shape[0] > 0  # utilities of each chooser into linear, fixed and avail; else a logsum of each pair into out
    for q in range(first, last):
        i = row[q]
        z = zone[q]
        o = orig[i]
        d = dest[z]
        g = group[i]
"""


class _Writer(ValueWriter):
    """The body of the loop over pairs, from a plan."""

    atoms = {"row": "R[i, {}]", "zone": "Z[z, {}]", "coef": "B[g, {}]"}

    def __init__(self, plan: LogsumPlan):
        self.plan = plan
        super().__init__(self._roots(plan))

    @staticmethod
    def _roots(plan: LogsumPlan) -> Iterator[tuple[Value, int]]:
        """Each value an alternative reads, with the scope it is worked out in: the
        alternative's own when its availability guards it."""
        for j, alt in enumerate(plan.alternatives):
            if alt.available is not None:
                yield alt.available, TOP
            for _, value in alt.terms:
                yield value, j if alt.available is not None else TOP

    def skim(self, leg: int) -> str:
        legs = self.plan.legs[leg]
        at = ", ".join("o" if end == "orig" else "d" for end in (legs.frm, legs.to))
        return f"cell(S[{leg}], {at})"

    # ---- the loop body ---------------------------------------------------
    def body(self) -> tuple[list[str], list[str]]:
        """(the functions of the alternatives, the lines of the loop body). An alternative's
        utility is a function of its own: Numba and LLVM take longer over one large function
        than over many small ones, so a kernel of 21 modes compiles in a fraction of the time.
        A function gives (available, linear part, fixed part); an unavailable alternative's
        linear part is -inf, so that the sum of the two is its utility."""
        plan, funcs, alts = self.plan, [], []
        written = []
        for j, alt in enumerate(plan.alternatives):  # first, so that every shared value has its line
            ok = None if alt.available is None else self.code(alt.available)[0]
            terms = [(coef, self.code(value)[0]) for coef, value in alt.terms]
            written.append((ok, terms))
        shared = {line.split(" = ")[0] for line in self.top}
        for j, (alt, (ok, terms)) in enumerate(zip(plan.alternatives, written)):
            work = (
                [] if ok is None else [f"if {ok} == 0.0:", "    return False, -np.inf, 0.0"]
            )  # before any skim is read
            work += self.own.pop(j, [])
            lin, fix = f"lin{j}_0", f"fix{j}_0"
            work += [f"{lin} = 0.0", f"{fix} = 0.0"]
            for k, (coef, text) in enumerate(terms, 1):
                if coef is None:
                    work.append(f"fix{j}_{k} = {fix} + {text}")
                    fix = f"fix{j}_{k}"
                else:
                    work.append(f"lin{j}_{k} = {lin} + {text} * B[g, {coef}]")
                    lin = f"lin{j}_{k}"
            work.append(f"return True, {lin}, {fix}")
            text = "\n".join(work)
            skims = sorted({int(n) for n in re.findall(r"\bS\[(\d+)\]", text)})
            tops = sorted(set(re.findall(r"\bv\d+\b", text)) & shared, key=lambda n: int(n[1:]))
            text = re.sub(r"\bS\[(\d+)\]", r"S\1", text)
            params = ", ".join(["i", "z", "o", "d", "g", "R", "Z", "B", *(f"S{n}" for n in skims), *tops])
            funcs.append(
                f'@njit(cache=True, nogil=True, error_model="numpy", _nrt=False)\ndef alt{j}({params}):\n'
                + "\n".join("    " + line for line in text.splitlines())
                + "\n"
            )
            args = ", ".join(["i", "z", "o", "d", "g", "R", "Z", "B", *(f"S[{n}]" for n in skims), *tops])
            alts += [f"# alternative {j}", f"ok{j}, ln{j}, fx{j} = alt{j}({args})"]
        lines = self.top + alts
        # utilities wanted: what `_accumulate` returns for chooser i, written for the alternatives that are
        # available only (the arrays are made of zeros, so a cell nobody writes is a page nobody touches)
        lines.append("if rows:")
        for j in range(len(plan.alternatives)):
            lines += [
                f"    if ok{j}:",
                f"        linear[{j}, i] = ln{j}",
                f"        fixed[{j}, i] = fx{j}",
                f"        avail[i, {j}] = True",
            ]
        lines.append("    continue")
        lines += [f"u{j} = ln{j} + fx{j}" for j in range(len(plan.alternatives))]
        done: dict[tuple[str, int], str] = {("alt", j): f"u{j}" for j in range(len(plan.alternatives))}

        def node(member: tuple[str, int]) -> str:
            if member not in done:
                nest = plan.nests[member[1]]
                parts = [node(m) for m in nest.members]
                mu = f"B[g, {nest.scale}]"
                scaled = [f"e{member[1]}_{k}" for k in range(len(parts))]
                lines.extend(f"{s} = {p} / {mu}" for s, p in zip(scaled, parts))
                lines.extend(_logsumexp(scaled, f"w{member[1]}"))
                lines.append(f"n{member[1]} = {mu} * w{member[1]}")
                done[member] = f"n{member[1]}"
            return done[member]

        lines.extend(_logsumexp([node(m) for m in plan.root], "root"))
        return funcs, lines


def _sum(terms: list[str]) -> str:
    """The terms added in the order numpy's sum adds them (its pairwise sum), so a
    kernel's nest sums round as the engine's do."""
    n = len(terms)
    if n < 8:
        out = terms[0]
        for t in terms[1:]:
            out = f"({out} + {t})"
        return out
    if n <= 128:
        r, i = terms[:8], 8
        while i < n - (n % 8):
            r = [f"({r[k]} + {terms[i + k]})" for k in range(8)]
            i += 8
        out = f"((({r[0]} + {r[1]}) + ({r[2]} + {r[3]})) + (({r[4]} + {r[5]}) + ({r[6]} + {r[7]})))"
        for t in terms[i:]:
            out = f"({out} + {t})"
        return out
    half = n // 2
    half -= half % 8
    return f"({_sum(terms[:half])} + {_sum(terms[half:])})"


def _logsumexp(values: list[str], into: str) -> list[str]:
    """engine.logsumexp for one row: `into` = log(sum(exp(values)))."""
    top = f"m{into}_0"
    lines = [f"{top} = {values[0]}"]
    for k, v in enumerate(values[1:], 1):  # the largest so far, a new name each time
        lines.append(f"m{into}_{k} = {v} if {v} > {top} else {top}")
        top = f"m{into}_{k}"
    lines.append(f"s{into} = {top} if np.isfinite({top}) else 0.0")
    names = [f"x{into}_{k}" for k in range(len(values))]
    lines.extend(f"{x} = np.exp({v} - s{into})" for x, v in zip(names, values))
    lines.append(f"{into} = s{into} + np.log({_sum(names)})")
    return lines


def source(plan: LogsumPlan) -> str:
    """The Python source of the plan's kernel."""
    indent = " " * 8
    funcs, body = _Writer(plan).body()
    lines = [indent + line for line in body]
    tail = [
        indent + "out[q] = root",
        indent + "if root == -np.inf:",
        indent + "    stranded += 1",
        "    return stranded",
    ]
    return _HEADER + (CELL if plan.legs else "") + "\n\n" + "\n\n".join(funcs) + _LOOP + "\n".join(lines + tail) + "\n"


# ---------------------------------------------------------------- compiling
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


def _example_arrays(plan: LogsumPlan, coding: Mapping[str, str] | None = None) -> tuple:
    """Arrays of the types a run gives the kernel of this plan (see `logsum_plan.inputs`):
    skims as a store holds them, read-only (`coding` says which are coded, as `example_legs`)."""
    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    return (
        ints, ints, ints, ints, ints, floats, floats, floats, example_legs(plan, coding),
        np.zeros(1), floats, floats, np.zeros((1, 1), dtype=bool),
    )  # fmt: skip


def warm(plan: LogsumPlan, coding: Mapping[str, str] | None = None, check: bool = False) -> tuple[float, bool]:
    """Compile the plan's kernel for the skims of a store, or load it from the cache, as a
    run would on its first call: (seconds, whether it was compiled). `coding` says which of
    the store's skims are coded (`SkimStore.coding`); without it they are all float32.
    `check` only looks: (0, whether it would compile). `choicegraph compile`."""
    text = source(plan)
    return _compile_once(_load(text), _name(text), plan.model, _example_arrays(plan, coding), check)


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


def _by_origin(a: LogsumInputs) -> np.ndarray | None:
    """The pairs in the order of their choosers' origins (None when they are in it already).
    Pairs come chooser by chooser as a rule, so the choosers are sorted, far fewer than
    the pairs, and each brings their run of pairs."""
    key = a.orig[a.row]
    if (np.diff(key) >= 0).all():
        return None
    if not (np.diff(a.row) >= 0).all():
        return np.argsort(key, kind="stable")
    count = np.bincount(a.row, minlength=len(a.orig))
    choosers = np.argsort(a.orig, kind="stable")
    taken = count[choosers]
    first = np.cumsum(count) - count  # where each chooser's run of pairs starts
    placed = np.cumsum(taken) - taken  # and where it goes
    return np.repeat(first[choosers] - placed, taken) + np.arange(len(a.row))


_NO_ROWS = (np.empty((0, 0)), np.empty((0, 0)), np.empty((0, 0), dtype=bool))  # a logsum run has no utilities to write
_NO_PAIRS = np.empty(0)  # and a utilities run no logsums


def kernel(plan: LogsumPlan) -> Callable[[LogsumInputs], tuple[np.ndarray, int]]:
    """The plan's kernel: inputs -> (the logsum of each pair, how many pairs have no
    alternative available; their logsum is -inf). It runs on every core Numba would use
    (NUMBA_NUM_THREADS): the compiled loop holds no lock, so plain threads each take
    slices of the pairs. A Numba parallel loop cannot take the skims, more than a
    hundred matrices for a model with transit modes."""
    text = source(plan)
    compiled, name = _load(text), _name(text)

    def run(a: LogsumInputs) -> tuple[np.ndarray, int]:
        n, threads = len(a.row), numba.get_num_threads()
        out = np.empty(n)
        # pairs from one origin read the same row of each skim: taken one origin after another,
        # the rows stay in the processor's cache, where pairs in any order miss at every read
        order = _by_origin(a) if a.skims and n >= _SLICE[0] else None
        row, zone = (a.row, a.zone) if order is None else (a.row[order], a.zone[order])
        args = (row, zone, a.orig, a.dest, a.group, a.row_values, a.zone_values, a.coefs, a.skims, out, *_NO_ROWS)
        _compile_once(compiled, name, plan.model, args)
        step = min(max(n // (8 * threads), _SLICE[0]), _SLICE[1])
        if threads == 1 or n <= step:
            stranded = int(compiled(0, n, *args))
        else:
            stranded = int(
                sum(_pool(threads).map(lambda first: compiled(first, min(first + step, n), *args), range(0, n, step)))
            )
        if order is None:
            return out, stranded
        back = np.empty(n)
        back[order] = out
        return back, stranded

    return run


def row_kernel(plan: LogsumPlan) -> Callable[[LogsumInputs, np.ndarray, np.ndarray, np.ndarray], None]:
    """The plan's utilities kernel: (inputs, linear, fixed, avail) fills the three arrays for
    the choosers of the inputs, whose pair q is chooser row[q] at its own zone. `linear` and
    `fixed` are (alternatives, choosers) and `avail` (choosers, alternatives), all made of zeros:
    only an available alternative is written. It is the logsum kernel's function, run to write
    utilities, so a mode choice that is also a logsum sub-model compiles once. It runs on every
    core like `kernel`; each chooser writes its own column, so the slices of pairs do not meet."""
    text = source(plan)
    compiled, name = _load(text), _name(text)

    def run(a: LogsumInputs, linear: np.ndarray, fixed: np.ndarray, avail: np.ndarray) -> None:
        n, threads = len(a.row), numba.get_num_threads()
        order = _by_origin(a) if a.skims and n >= _SLICE[0] else None  # as `kernel` takes its pairs
        row, zone = (a.row, a.zone) if order is None else (a.row[order], a.zone[order])
        args = (
            row,
            zone,
            a.orig,
            a.dest,
            a.group,
            a.row_values,
            a.zone_values,
            a.coefs,
            a.skims,
            _NO_PAIRS,
            linear,
            fixed,
            avail,
        )
        _compile_once(compiled, name, plan.model, args)
        step = min(max(n // (8 * threads), _SLICE[0]), _SLICE[1])
        if threads == 1 or n <= step:
            compiled(0, n, *args)
        else:
            list(_pool(threads).map(lambda first: compiled(first, min(first + step, n), *args), range(0, n, step)))

    return run
