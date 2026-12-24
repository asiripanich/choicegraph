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

`kernel_runtime` keeps the source, compiles it once on a machine and runs it; `warm` compiles it
ahead of a run (`choicegraph compile`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping

import numba
import numpy as np

from . import kernel_runtime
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
    return kernel_runtime._compile_once(
        kernel_runtime._load(text), kernel_runtime._name(text), plan.model, _example_arrays(plan, coding), check
    )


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
    compiled, name = kernel_runtime._load(text), kernel_runtime._name(text)

    def run(a: LogsumInputs) -> tuple[np.ndarray, int]:
        n, threads = len(a.row), numba.get_num_threads()
        out = np.empty(n)
        # pairs from one origin read the same row of each skim: taken one origin after another,
        # the rows stay in the processor's cache, where pairs in any order miss at every read
        order = _by_origin(a) if a.skims and n >= kernel_runtime._SLICE[0] else None
        row, zone = (a.row, a.zone) if order is None else (a.row[order], a.zone[order])
        args = (row, zone, a.orig, a.dest, a.group, a.row_values, a.zone_values, a.coefs, a.skims, out, *_NO_ROWS)
        kernel_runtime._compile_once(compiled, name, plan.model, args)
        step = min(max(n // (8 * threads), kernel_runtime._SLICE[0]), kernel_runtime._SLICE[1])
        if threads == 1 or n <= step:
            stranded = int(compiled(0, n, *args))
        else:
            stranded = int(
                sum(
                    kernel_runtime._pool(threads).map(
                        lambda first: compiled(first, min(first + step, n), *args), range(0, n, step)
                    )
                )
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
    compiled, name = kernel_runtime._load(text), kernel_runtime._name(text)

    def run(a: LogsumInputs, linear: np.ndarray, fixed: np.ndarray, avail: np.ndarray) -> None:
        n, threads = len(a.row), numba.get_num_threads()
        order = _by_origin(a) if a.skims and n >= kernel_runtime._SLICE[0] else None  # as `kernel` takes its pairs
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
        kernel_runtime._compile_once(compiled, name, plan.model, args)
        step = min(max(n // (8 * threads), kernel_runtime._SLICE[0]), kernel_runtime._SLICE[1])
        if threads == 1 or n <= step:
            compiled(0, n, *args)
        else:
            list(
                kernel_runtime._pool(threads).map(
                    lambda first: compiled(first, min(first + step, n), *args), range(0, n, step)
                )
            )

    return run
