"""A utility plan as a Numba kernel: the plan-to-code half of the compiled utilities.

`kernel(plan)` writes one Python function for the model's structure and compiles it with
Numba. For each chooser of a part (the choosers that share their periods) and each column
of the alternatives it holds, the function works out the template alternative's terms in
the spec's order and writes the three arrays `BoundModel._accumulate` returns: the linear
part, the fixed part and availability. The alternative in column c of chooser i is row
`drawn[i, c]` of the alternatives table when the bind holds only the rows each chooser
drew, and row c otherwise; one source serves both (an empty `drawn` means every row).

The source depends on the plan's structure alone: no model name, no table length, no
number of periods and no coefficient (they are the array `B`), so one compile serves
every scenario, coefficient file and model of that structure. Each term is added as
`value * coefficient`, one after the other and without fast math, which is what the NumPy
engine's sums do, so a cell has the engine's own rounding. A value only the available
alternative reads is worked out only then, so an unavailable alternative reads no skim.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import numba
import numpy as np

from .kernel_source import TOP, ValueWriter
from . import logsum_numba
from .logsum_plan import ALT_END, Value
from .utility_plan import ALT_KIND, UtilityCoefs, UtilityData, UtilityInputs, UtilityPlan

_HEADER = '''"""Written by choicegraph.utility_numba; do not edit."""
import numpy as np
from numba import njit


@njit(cache=True, nogil=True, error_model="numpy")
def utilities(first, last, rows, R, A, alt_pos, ends, drawn, group, B, S, G, base, linear, fixed, avail):
    for q in range(first, last):
        i = rows[q]
        g = group[i]
'''


class _Writer(ValueWriter):
    """The body of the loop over choosers and columns, from a plan."""

    atoms = {"row": "R[i, {}]", ALT_KIND: "A[t, {}]", "coef": "B[g, {}]", "given": "G[{}][i - base, c]"}

    def __init__(self, plan: UtilityPlan):
        self.plan = plan
        super().__init__(self._roots(plan))

    @staticmethod
    def _roots(plan: UtilityPlan) -> Iterator[tuple[Value, int]]:
        if plan.available is not None:
            yield plan.available, TOP
        for _, value in plan.terms:
            yield value, 0 if plan.available is not None else TOP

    def skim(self, leg: int) -> str:
        """A cell of the leg's matrix between two positions, NaN when one end has no zone."""
        one = self.plan.legs[leg]
        ends = [("a" if end == ALT_END else f"e{self.plan.ends.index(end)}") for end in (one.frm, one.to)]
        x, y = ends
        return f"(np.float64(S[{leg}][{x}, {y}]) if ({x} >= 0 and {y} >= 0) else np.nan)"

    def body(self) -> list[str]:
        plan = self.plan
        ok = None if plan.available is None else self.code(plan.available)[0]
        terms = [(coef, self.code(value)[0]) for coef, value in plan.terms]
        work = list(self.own.pop(0, []))
        lin, fix = "0.0", "0.0"  # single assignment: every name is made once
        for k, (coef, text) in enumerate(terms):
            if coef is None:
                work.append(f"f{k} = {fix} + {text}")
                fix = f"f{k}"
            else:
                work.append(f"l{k} = {lin} + {text} * B[g, {coef}]")
                lin = f"l{k}"
        work += [f"linear[i, c] = {lin}", f"fixed[i, c] = {fix}", "avail[i, c] = True"]
        lines = list(self.top)
        if ok is None:
            return lines + work
        return lines + [f"if {ok} != 0.0:", *("    " + w for w in work), "else:", *_unavailable]

    def prelude(self) -> list[str]:
        """What the loop over a chooser's columns reads at each end: the chooser's own ends once
        per chooser, the alternative's at each column."""
        return [f"e{k} = ends[i, {k}]" for k in range(len(self.plan.ends))]


_unavailable = ["    linear[i, c] = 0.0", "    fixed[i, c] = 0.0", "    avail[i, c] = False"]


def source(plan: UtilityPlan) -> str:
    """The Python source of the plan's kernel."""
    writer = _Writer(plan)
    body = writer.body()  # fills the names the lines above it need
    cell = ["t = drawn[i, c] if drawn.shape[0] else c"]
    if any(ALT_END in (leg.frm, leg.to) for leg in plan.legs):
        cell.append("a = alt_pos[t]")
    lines = [" " * 8 + line for line in writer.prelude()]
    lines += [" " * 8 + "for c in range(linear.shape[1]):"]
    lines += [" " * 12 + line for line in cell + body]
    return _HEADER + "\n".join(lines) + "\n"


def _in_ranges(compiled: Callable, args: tuple, n: int, step: int, threads: int) -> None:
    """compiled(first, last, *args) for each range of `step` choosers among n, on the threads."""
    list(logsum_numba._pool(threads).map(lambda first: compiled(first, min(first + step, n), *args), range(0, n, step)))


def _arguments(
    data: UtilityData,
    coefs: UtilityCoefs,
    rows: np.ndarray,
    skims: tuple,
    given: tuple[np.ndarray, ...],
    base: int,
    linear,
    fixed,
    avail,
) -> tuple:
    """The arguments after (first, last), each in the one layout and type the kernel is
    compiled for (a different layout would compile it again). `given` holds the givens of
    the choosers from `base` on, float64 (see utility_plan.Givens)."""
    ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)  # noqa: E731
    floats = lambda a: np.ascontiguousarray(a, dtype=np.float64)  # noqa: E731
    drawn = ints(data.drawn) if data.drawn is not None else np.empty((0, 0), dtype=np.int64)
    return (
        ints(rows),
        floats(data.row_values),
        floats(data.alt_values),
        ints(data.alt_pos),
        ints(data.ends),
        drawn,
        ints(coefs.group),
        floats(coefs.coefs),
        skims,
        given,
        base,
        linear,
        fixed,
        avail,
    )


def warm(plan: UtilityPlan) -> tuple[float, bool]:
    """Compile the plan's kernel for the skims of a store, or load it from the cache, as a
    run would on its first call: (seconds, whether it was compiled). `choicegraph compile`."""
    text = source(plan)
    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    skim = np.zeros((1, 1), dtype=np.float32)
    skim.flags.writeable = False  # as the skim store hands them over
    data = UtilityData(floats, floats, ints, np.zeros((1, 1), dtype=np.int64), None, [])
    given = np.zeros((1, 1))
    given.flags.writeable = False  # as Givens.block hands them over
    args = _arguments(
        data,
        UtilityCoefs(ints, floats),
        ints,
        (skim,) * len(plan.legs),
        (given,) * len(plan.givens),
        0,
        floats.copy(),
        floats.copy(),
        np.zeros((1, 1), dtype=bool),
    )
    return logsum_numba._compile_once(logsum_numba._load(text, "utilities"), logsum_numba._name(text), plan.model, args)


def kernel(plan: UtilityPlan) -> Callable[[UtilityInputs, np.ndarray, np.ndarray, np.ndarray], None]:
    """The plan's kernel: (inputs, linear, fixed, avail) fills the three arrays, each
    (choosers, columns), for every chooser of every part. It runs on every core Numba would
    use (NUMBA_NUM_THREADS): the compiled loop holds no lock and each chooser writes its own
    rows, so plain threads each take a range of a part's choosers. Skims are read where they
    are, as the logsum kernel reads them. A plan with givens runs a block of choosers at a
    time, the block's givens worked out just before (`Givens.block`)."""
    text = source(plan)
    compiled, name = logsum_numba._load(text, "utilities"), logsum_numba._name(text)

    def run(inputs: UtilityInputs, linear: np.ndarray, fixed: np.ndarray, avail: np.ndarray) -> None:
        data, coefs = inputs.data, inputs.coefs
        threads, width = numba.get_num_threads(), max(linear.shape[1], 1)
        givens = data.givens
        step_rows = linear.shape[0] if givens is None else givens.block_rows
        for first in range(0, max(linear.shape[0], 1), max(step_rows, 1)):
            last = min(first + step_rows, linear.shape[0])
            given = () if givens is None else givens.block(first, last)
            for part in data.parts:
                rows = part.rows
                if givens is not None:  # the part's choosers in this block (rows are in order)
                    rows = rows[np.searchsorted(rows, first) : np.searchsorted(rows, last)]
                n = len(rows)
                if not n:
                    continue
                args = _arguments(data, coefs, rows, part.skims, given, first, linear, fixed, avail)
                logsum_numba._compile_once(compiled, name, plan.model, args)
                step = max(
                    -(-logsum_numba._SLICE[0] // width), n // (8 * threads)
                )  # choosers, about 4,096 cells at least
                if threads == 1 or n <= step:
                    compiled(0, n, *args)
                else:
                    _in_ranges(compiled, args, n, step, threads)

    return run
