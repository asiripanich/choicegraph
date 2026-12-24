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

A plan with no skim leg, no availability and many terms (`by_term`: the vehicle type model, 132
terms over 500 vehicle types) is written the other way round. One chain of 132 dependent additions
for a cell leaves the CPU waiting on each, so for each chooser it takes one term at a time and adds
it to every column together (the same additions to a cell, in the same order, so the same sums).
A term that is zero for the chooser (a household flag in a product or an "and") adds nothing
to a cell and is not worked out, where adding the zero cannot change a sum: the other factor is
finite (`finite` of the alternatives' columns) and so is the coefficient.

Three things make a destination model's kernel fast on a big table of zones:

* A sub-expression of row and alternative values only (the size term and "attractions" of a
  destination model) is a table (`utility_plan.UtilityPlan.tables`). Its kernel, `tables`,
  works it out once for each distinct combination of the row values it reads and each zone;
  the cell loop then reads `TB[k, tc, t]`. It is worked out in the same source, so a
  value is what the cell loop would have made.
* A leg that runs from each alternative to a zone of the chooser's (`dp.DIST`) is read down
  a column of its matrix, a cache line for each zone. It is given as the transposed matrix
  (`Skims.transposed`, a file of the skim store that every scenario shares) and read along a row.
* `sample_source` writes the other kernel: for a sample model, the utilities of a chooser
  over every zone, their softmax and the chooser's draws in one pass, returning only the zones
  drawn (and -1 for the number of zones available to a chooser whose utilities are blank, NaN).
  Nothing of size (choosers, zones) is made. It does the arithmetic the engine does
  (`BoundModel.probabilities` and `rng.sample_rows`: the sum in `exp` order of NumPy's
  pairwise sum, the running total, the first running share above the draw), so the sample is
  the engine's. It adds shadow prices before the softmax, and takes a Poisson sample too
  (`PoissonDraws`): each zone on the chooser's own draw for it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

import numba
import numpy as np

from .kernel_source import CELL, TOP, ValueWriter
from . import kernel_runtime
from .kernel_plan import ALT_END, Value, example_legs
from .utility_plan import (
    ALT_KIND,
    TABLE_KIND,
    UtilityCoefs,
    UtilityData,
    UtilityInputs,
    UtilityPlan,
    reads_a_column,
    table_rows,
)

BY_TERM_MIN = 32  # terms from which a plan is written a term at a time (a shorter chain does not wait on itself)
TABLE_BYTES = 64 << 20  # the tables of one block of choosers hold at most this much
MIN_BLOCK = 256  # choosers a block is never split below: its tables are then small whatever they hold

_HEADER = '''"""Written by choicegraph.utility_numba; do not edit."""
import numpy as np
from numba import njit
'''

_UTILITIES = """

@njit(cache=True, nogil=True, error_model="numpy")
def utilities(first, last, rows, R, A, alt_pos, ends, drawn, group, B, S, G, base, linear, fixed, avail, TB, tcode):
    for q in range(first, last):
        i = rows[q]
        g = group[i]
"""

# the same signature as _UTILITIES, to the loop over the choosers
_UTILITIES_HEAD = """

@njit(cache=True, nogil=True, error_model="numpy")
def utilities(first, last, rows, R, A, alt_pos, ends, drawn, group, B, S, G, base, linear, fixed, avail, TB, tcode):
"""

_TABLES = """

@njit(cache=True, nogil=True, error_model="numpy")
def tables(first, last, Ru, A, TB):
    for r in range(first, last):
        for t in range(A.shape[0]):
"""

# NumPy's own pairwise sum (what np.sum does along a contiguous row), so that the softmax of the
# sample kernel divides by the engine's own total. Written with a stack of its own: Numba's cache
# cannot hold a function that calls itself
_SAMPLE_HELPERS = """
import math


@njit(cache=True, nogil=True, error_model="numpy")
def _leaf(a, lo, n):
    if n < 8:
        res = 0.0
        for k in range(n):
            res += a[lo + k]
        return res
    r0, r1, r2, r3 = a[lo], a[lo + 1], a[lo + 2], a[lo + 3]
    r4, r5, r6, r7 = a[lo + 4], a[lo + 5], a[lo + 6], a[lo + 7]
    k = 8
    while k < n - (n % 8):
        r0 += a[lo + k]
        r1 += a[lo + k + 1]
        r2 += a[lo + k + 2]
        r3 += a[lo + k + 3]
        r4 += a[lo + k + 4]
        r5 += a[lo + k + 5]
        r6 += a[lo + k + 6]
        r7 += a[lo + k + 7]
        k += 8
    res = ((r0 + r1) + (r2 + r3)) + ((r4 + r5) + (r6 + r7))
    while k < n:
        res += a[lo + k]
        k += 1
    return res


@njit(cache=True, nogil=True, error_model="numpy")
def _psum(a, lo, n):
    at = np.empty((3, 64), dtype=np.int64)  # for each level: where its part starts, its length, how far it is
    held = np.empty(64)  # for each level: the sum of its first half
    at[0, 0] = lo
    at[1, 0] = n
    at[2, 0] = 0
    depth = 0
    ret = 0.0
    while depth >= 0:
        m = at[1, depth]
        if m <= 128:
            ret = _leaf(a, at[0, depth], m)
            depth -= 1
            continue
        h = m // 2
        h -= h % 8
        step = at[2, depth]
        if step == 0:
            at[2, depth] = 1
            depth += 1
            at[0, depth] = at[0, depth - 1]
            at[1, depth] = h
            at[2, depth] = 0
        elif step == 1:
            held[depth] = ret
            at[2, depth] = 2
            depth += 1
            at[0, depth] = at[0, depth - 1] + h
            at[1, depth] = m - h
            at[2, depth] = 0
        else:
            ret = held[depth] + ret
            depth -= 1
    return ret


@njit(cache=True, nogil=True, error_model="numpy")
def _share(x, lse):
    v = np.exp(x - lse)
    if v != v:
        return 0.0
    if v == np.inf:
        return 1.7976931348623157e308
    return v


@njit(inline="always")
def _mix(x):
    x = x + np.uint64(0x9E3779B97F4A7C15)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


@njit(cache=True, nogil=True, error_model="numpy")
def _take(row, keys, chance, at, prob):
    n = 0
    width = at.shape[0]
    for c in range(keys.shape[0]):
        bits = _mix(row + keys[c] * np.uint64(0xBF58476D1CE4E5B9)) >> np.uint64(11)
        if min((np.float64(bits) + 0.5) * (1.0 / 9007199254740992.0), 1.0 - 2.0**-53) < chance[c]:
            if n < width:
                at[n] = c
                prob[n] = chance[c]
            n += 1
    return n


@njit(cache=True, nogil=True, error_model="numpy")
def _likeliest(share, k, at, prob):
    Z = share.shape[0]
    chosen = np.zeros(Z, dtype=np.bool_)
    n = 0
    while n < k:
        best = -1
        for c in range(Z):
            if share[c] > 0.0 and not chosen[c] and (best < 0 or share[c] > share[best]):
                best = c
        if best < 0:
            break
        chosen[best] = True
        n += 1
    m = 0
    for c in range(Z):
        if chosen[c]:
            if m < at.shape[0]:
                at[m] = c
                prob[m] = 1.0
            m += 1
    return m
"""

_SAMPLE = """

@njit(cache=True, nogil=True, error_model="numpy")
def sample(first, last, rows, R, A, alt_pos, ends, group, B, S, TB, tcode, mstart, Um, cap, limit, prices, seg, keys, ids, step_key, navail, at, counts, prob, took):
    Z = A.shape[0]
    poisson = keys.shape[0] > 0
    u = np.empty(Z)
    cum = np.empty(Z)
    for q in range(first, last):
        i = rows[q]
        g = group[i]
"""

# what follows the loop over the zones of one chooser: the engine's logsumexp, probabilities and
# running shares, then each of the chooser's like choosers draws from them (rng.sample_rows). Shadow
# prices are added first, as BoundModel.utilities adds them. A Poisson sample (`keys` is given) takes
# each zone on a draw of its own, as BoundModel._poisson_sample does: `took` counts the zones, also
# those there was no room for
_SAMPLE_TAIL = """navail[i] = -1 if not top < np.inf else (n_ok if top > -np.inf else 0)
if prices.shape[0] > 0:
    top = -np.inf
    for c in range(Z):
        u[c] += prices[seg[i], c]
        if u[c] != u[c] or u[c] > top:
            top = u[c]
safe = top if np.isfinite(top) else 0.0
for c in range(Z):
    cum[c] = np.exp(u[c] - safe)
lse = safe + np.log(_psum(cum, 0, Z))
kk = n_ok if cap else Z
if kk < 1:
    kk = 1
if kk > limit:
    kk = limit
if poisson:
    possible = False
    for c in range(Z):
        x = _share(u[c], lse)
        possible |= x > 0.0
        u[c] = x
        cum[c] = 1.0 if x >= 1.0 else -math.expm1(float(kk) * math.log1p(-x))
    for p in range(mstart[i], mstart[i + 1]):
        took[p] = _take(_mix(ids[p] * np.uint64(0x9E3779B97F4A7C15) ^ step_key), keys, cum, at[p], prob[p])
        if took[p] == 0 and possible:
            took[p] = _likeliest(u, kk, at[p], prob[p])
    continue
run = 0.0
for c in range(Z):
    run += _share(u[c], lse)
    cum[c] = run
for c in range(Z):
    cum[c] /= run
width = Um.shape[1]
for p in range(mstart[i], mstart[i + 1]):
    for d in range(kk):
        x = Um[p, d]
        lo = 0
        hi = Z
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] > x:
                hi = mid
            else:
                lo = mid + 1
        j = lo if lo < Z else 0
        e = d
        while e > 0 and at[p, e - 1] > j:
            at[p, e] = at[p, e - 1]
            e -= 1
        at[p, e] = j
    d = 0
    while d < kk:
        e = d + 1
        while e < kk and at[p, e] == at[p, d]:
            e += 1
        counts[p, d] = e - d
        prob[p, d] = _share(u[at[p, d]], lse)
        for f in range(d + 1, e):
            at[p, f] = 0
            counts[p, f] = 0
            prob[p, f] = 0.0
        d = e
    for d in range(kk, width):
        at[p, d] = 0
        counts[p, d] = 0
        prob[p, d] = 0.0""".splitlines()


class _Writer(ValueWriter):
    """The body of the loop over choosers and columns, from a plan."""

    atoms = {
        "row": "R[i, {}]",
        ALT_KIND: "A[t, {}]",
        "coef": "B[g, {}]",
        "given": "G[{}][i - base, c]",
        TABLE_KIND: "TB[{}, tc, t]",
    }

    def __init__(self, plan: UtilityPlan, by_term: bool = False):
        self.plan = plan
        if by_term:  # the alternatives' values are read along a row of their transpose: one column of all of them
            self.atoms = {**_Writer.atoms, ALT_KIND: "X[{}, c]"}
        super().__init__(self._roots(plan))

    @staticmethod
    def _roots(plan: UtilityPlan) -> Iterator[tuple[Value, int]]:
        if plan.available is not None:
            yield plan.available, TOP
        for _, value in plan.terms:
            yield value, 0 if plan.available is not None else TOP

    def skim(self, leg: int) -> str:
        """A cell of the leg's matrix between two positions, NaN when one end has no zone. A leg
        that reads down a column is given transposed, and read along a row."""
        one = self.plan.legs[leg]
        ends = [("a" if end == ALT_END else f"e{self.plan.ends.index(end)}") for end in (one.frm, one.to)]
        x, y = ends
        cell = f"{y}, {x}" if reads_a_column(one) else f"{x}, {y}"
        return f"(cell(S[{leg}], {cell}) if ({x} >= 0 and {y} >= 0) else np.nan)"

    def body(self, finish: Callable[[str, str], list[str]], miss: list[str]) -> list[str]:
        """The lines that compute one cell: `finish(linear, fixed)` says what to do with an
        available alternative's two sums, `miss` with one that is not."""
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
        work += finish(lin, fix)
        lines = list(self.top)
        if ok is None:
            return lines + work
        return lines + [f"if {ok} != 0.0:", *("    " + w for w in work), "else:", *("    " + m for m in miss)]

    def terms_by_column(self) -> tuple[list[str], list[str]]:
        """The lines (at the level of a chooser) that work out every column of the chooser's sums one term
        after another, and the lines that begin the kernel (which alternatives' columns must be finite)."""
        plan = self.plan
        texts = [self.code(value)[0] for _, value in plan.terms]
        known = {name: line for line in self.top for name in [line.split(" = ", 1)[0]]}
        lines = [
            "if drawn.shape[0]:  # the alternatives this chooser drew, side by side",
            "    for k in range(A.shape[0]):",
            "        for c in range(linear.shape[1]):",
            "            X[k, c] = A[k, drawn[i, c]]",
            "for c in range(linear.shape[1]):",
            "    linear[i, c] = 0.0",
            "    fixed[i, c] = 0.0",
            "    avail[i, c] = True",
        ]
        finite: set[int] = set()
        scaled = False  # whether a term with a coefficient may be skipped
        for k, ((coef, value), text) in enumerate(zip(plan.terms, texts, strict=True)):
            guards = self._guards(value)
            conds = []
            for g, slots in guards:
                finite |= slots
                conds.append(" and ".join([f"{self.code(g)[0]} == 0.0", *(f"fin[{s}]" for s in sorted(slots))]))
            before = self._names(" ".join([text, *conds]), known)
            chooser = [line for line in before if not _reads_column(line)]
            inner = [line for line in before if line not in chooser]
            if coef is None:
                inner += [f"fixed[i, c] = fixed[i, c] + {text}"]
            else:
                inner += [f"linear[i, c] = linear[i, c] + {text} * b"]
            loop = ["for c in range(linear.shape[1]):", *("    " + line for line in inner)]
            lines += chooser + ([] if coef is None else [f"b = B[g, {coef}]"])
            guard = " or ".join(f"({c})" for c in dict.fromkeys(conds))
            if guard and coef is not None:
                guard, scaled = f"bok and ({guard})", True
            lines += [f"if not ({guard}):", *("    " + line for line in loop)] if guard else loop
        head = ["X = np.empty((A.shape[0], linear.shape[1])) if drawn.shape[0] else A"]
        if scaled:
            head += [
                "bok = True  # no coefficient is NaN or infinite: a term that is zero adds zero",
                "for gg in range(B.shape[0]):",
                "    for kk in range(B.shape[1]):",
                "        if not np.isfinite(B[gg, kk]):",
                "            bok = False",
            ]
        if finite:
            head += [
                "fin = np.ones(A.shape[0], dtype=np.bool_)",
                "for k in range(A.shape[0]):",
                "    for t in range(A.shape[1]):",
                "        if not np.isfinite(A[k, t]):",
                "            fin[k] = False",
            ]
        return lines, head

    @staticmethod
    def _names(text: str, known: dict[str, str]) -> list[str]:
        """The lines that make the names a text reads, and the names those read, in the order they were made."""
        need: set[str] = set()
        todo = [text]
        while todo:
            for name in re.findall(r"\bv\d+\b", todo.pop()):
                if name not in need:
                    need.add(name)
                    todo.append(known[name])
        return [line for name, line in known.items() if name in need]

    def _guards(self, v: Value) -> list[tuple[Value, set[int]]]:
        """Values that, when zero, make `v` zero (whatever the alternative), with the alternatives' columns
        that must be finite for it: the chooser's own values only, so each is worked out once for the chooser."""
        if _chooser_only(v):
            return [] if v[0] == "const" else [(v, set())]
        if v[0] == "and":
            return [g for child in v[1:] for g in self._guards(child)]
        if v[0] == "mul":
            out = []
            for x, y in ((v[1], v[2]), (v[2], v[1])):
                need = _finite_columns(y)
                if need is not None:
                    out += [(g, slots | need) for g, slots in self._guards(x)]
            return out
        return []

    def prelude(self) -> list[str]:
        """What the loop over a chooser's columns reads at each end: the chooser's own ends once
        per chooser, the alternative's at each column."""
        lines = [f"e{k} = ends[i, {k}]" for k in range(len(self.plan.ends))]
        return lines + (["tc = tcode[i]"] if self.plan.tables else [])


class _TableWriter(ValueWriter):
    """The loop over the distinct row values and the table's rows that works out each table."""

    atoms = {"row": "Ru[r, {}]", ALT_KIND: "A[t, {}]"}

    def __init__(self, plan: UtilityPlan):
        self.plan = plan
        super().__init__((t, TOP) for t in plan.tables)

    def function(self) -> str:
        cells = [f"TB[{k}, r, t] = {self.code(t)[0]}" for k, t in enumerate(self.plan.tables)]
        return _TABLES + "\n".join(" " * 12 + line for line in [*self.top, *cells]) + "\n"


def _head(plan: UtilityPlan, helpers: str = "") -> str:
    return _HEADER + (CELL if plan.legs else "") + helpers + (_TableWriter(plan).function() if plan.tables else "")


def _chooser_only(v: Value) -> bool:
    """Whether a value reads nothing of the alternative: the same for every column of a chooser."""
    if v[0] in ("const", "row", "coef"):
        return True
    return v[0] not in (ALT_KIND, TABLE_KIND, "given", "skim") and all(_chooser_only(c) for c in v[1:])


def _finite_columns(v: Value) -> set[int] | None:
    """The alternatives' columns that must be finite for `v` to be, or None when nothing can say it is."""
    if v[0] == "const":
        return set() if np.isfinite(v[1]) else None
    if v[0] == ALT_KIND:
        return {v[1]}
    if v[0] in ("eq", "ne", "lt", "le", "gt", "ge", "and", "or", "not"):  # 0 or 1
        return set()
    if v[0] in ("neg", "pos"):
        return _finite_columns(v[1])
    return None


def _reads_column(line: str) -> bool:
    """Whether a line of source reads something that varies with the column."""
    return bool(re.search(r"\bc\b", line))


def by_term(plan: UtilityPlan) -> bool:
    """Whether the plan's kernel is written a term at a time (see the text of the module)."""
    return plan.available is None and not plan.legs and not plan.tables and len(plan.terms) >= BY_TERM_MIN


def source(plan: UtilityPlan) -> str:
    """The Python source of the plan's kernel."""
    if by_term(plan):
        return _by_term_source(plan)
    writer = _Writer(plan)
    store = lambda lin, fix: [f"linear[i, c] = {lin}", f"fixed[i, c] = {fix}", "avail[i, c] = True"]  # noqa: E731
    miss = ["linear[i, c] = 0.0", "fixed[i, c] = 0.0", "avail[i, c] = False"]
    body = writer.body(store, miss)  # fills the names the lines above it need
    cell = ["t = drawn[i, c] if drawn.shape[0] else c"]
    if any(ALT_END in (leg.frm, leg.to) for leg in plan.legs):
        cell.append("a = alt_pos[t]")
    lines = [" " * 8 + line for line in writer.prelude()]
    lines += [" " * 8 + "for c in range(linear.shape[1]):"]
    lines += [" " * 12 + line for line in cell + body]
    return _head(plan) + _UTILITIES + "\n".join(lines) + "\n"


def _by_term_source(plan: UtilityPlan) -> str:
    writer = _Writer(plan, by_term=True)
    lines, head = writer.terms_by_column()
    prelude = writer.prelude()
    out = [" " * 4 + line for line in head]
    out += [" " * 4 + "for q in range(first, last):", " " * 8 + "i = rows[q]", " " * 8 + "g = group[i]"]
    out += [" " * 8 + line for line in prelude + lines]
    return _head(plan) + _UTILITIES_HEAD + "\n".join(out) + "\n"


def sample_source(plan: UtilityPlan) -> str:
    """The Python source of the plan's sample kernel: the utilities of each chooser over
    every row of the table, then the chooser's draws (see the module's text)."""
    writer = _Writer(plan)
    take = lambda lin, fix: [f"x = {lin} + {fix}", "n_ok += 1"]  # noqa: E731
    body = writer.body(take, ["x = -np.inf"])
    cell = ["t = c"]
    if any(ALT_END in (leg.frm, leg.to) for leg in plan.legs):
        cell.append("a = alt_pos[t]")
    lines = [" " * 8 + line for line in writer.prelude()]
    lines += [" " * 8 + "n_ok = 0", " " * 8 + "top = -np.inf", " " * 8 + "for c in range(Z):"]
    lines += [" " * 12 + line for line in cell + body]
    lines += [" " * 12 + "u[c] = x", " " * 12 + "if x != x or x > top:", " " * 16 + "top = x"]
    lines += [" " * 8 + line for line in _SAMPLE_TAIL]
    return _head(plan, _SAMPLE_HELPERS) + _SAMPLE + "\n".join(lines) + "\n"


def _in_ranges(compiled: Callable, args: tuple, n: int, step: int, threads: int) -> None:
    """compiled(first, last, *args) for each range of `step` choosers among n, on the threads."""
    list(
        kernel_runtime._pool(threads).map(lambda first: compiled(first, min(first + step, n), *args), range(0, n, step))
    )


# ---------------------------------------------------------------- the tables
def _inverse(a: np.ndarray) -> np.ndarray:
    """The place of each value of `a` among its distinct values, sorted."""
    _, inverse = np.unique(a, return_inverse=True)
    return inverse.ravel()


def _factorize(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(the code of each row of `values`, the first row with each code): rows with every
    value the same have one code. The rows are hashed to one number each; the codes are then
    checked against the values (a collision, which no data is likely to make, is told apart by
    sorting the columns one by one)."""
    n = len(values)
    if not n or not values.shape[1]:
        return np.zeros(n, dtype=np.int64), np.zeros(min(n, 1), dtype=np.int64)
    bits = np.ascontiguousarray(values + 0.0, dtype=np.float64).view(np.uint64)  # + 0.0: -0 is 0
    bits = np.where(values != values, np.uint64(0x7FF8000000000000), bits)  # every NaN is one value
    key = np.zeros(n, dtype=np.uint64)
    with np.errstate(over="ignore"):
        for column in bits.T:
            if (column == column[0]).all():  # the same everywhere: tells nothing
                continue
            key = (key ^ column) * np.uint64(0x9E3779B97F4A7C15)
            key ^= key >> np.uint64(29)
    _, first, code = np.unique(key, return_index=True, return_inverse=True)
    code = code.ravel().astype(np.int64)
    if (bits != bits[first][code]).any():  # two different rows with one hash
        code = np.zeros(n, dtype=np.int64)
        for column in values.T:
            inv = _inverse(column)
            code = _inverse(code * (int(inv.max()) + 1) + inv)
        first = np.unique(code, return_index=True)[1]
    return code, first


def _table_blocks(
    plan: UtilityPlan,
    compiled: Callable | None,
    name: str,
    rows: np.ndarray,
    alts: np.ndarray,
    tcode: np.ndarray,
    first: int,
    last: int,
) -> Iterator[tuple[int, int, np.ndarray]]:
    """The ranges of choosers [first, last) the tables are worked out for, with each range's
    tables (tables, distinct row values, table rows). `tcode` gets each chooser's row of them. A
    range holds as few choosers as keep its tables under TABLE_BYTES: with few distinct row
    values (a purpose, a segment) that is all of them, and with a row value of their own for every
    chooser it is the cost of working each cell out on the spot, in blocks. A plan with no tables
    is one range, with none."""
    if not plan.tables or compiled is None:
        yield first, last, np.empty((0, 0, 0))
        return
    codes, reps = _factorize(rows[first:last][:, table_rows(plan)])
    cells = len(plan.tables) * len(reps) * alts.shape[0]
    if cells * 8 > TABLE_BYTES and last - first > MIN_BLOCK:
        middle = (first + last) // 2
        yield from _table_blocks(plan, compiled, name, rows, alts, tcode, first, middle)
        yield from _table_blocks(plan, compiled, name, rows, alts, tcode, middle, last)
        return
    ru = np.ascontiguousarray(rows[first:last][reps], dtype=np.float64)
    out = np.empty((len(plan.tables), len(reps), alts.shape[0]))
    args = (ru, np.ascontiguousarray(alts, dtype=np.float64), out)
    kernel_runtime._compile_once(compiled, name, plan.model, args)
    threads, width = numba.get_num_threads(), max(alts.shape[0], 1)
    step = max(-(-kernel_runtime._SLICE[0] // width), len(reps) // (8 * threads))
    if threads == 1 or len(reps) <= step:
        compiled(0, len(reps), *args)
    else:
        _in_ranges(compiled, args, len(reps), step, threads)
    tcode[first:last] = codes
    yield first, last, out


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
    tables: np.ndarray,
    tcode: np.ndarray,
    transposed: bool = False,
) -> tuple:
    """The arguments after (first, last), each in the one layout and type the kernel is
    compiled for (a different layout would compile it again). `given` holds the givens of
    the choosers from `base` on, float64 (see utility_plan.Givens). A kernel written a term at a time
    reads the alternatives' values transposed (`transposed`): a column of them for all alternatives."""
    ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)  # noqa: E731
    floats = lambda a: np.ascontiguousarray(a, dtype=np.float64)  # noqa: E731
    drawn = ints(data.drawn) if data.drawn is not None else np.empty((0, 0), dtype=np.int64)
    return (
        ints(rows),
        floats(data.row_values),
        floats(data.alt_values.T if transposed else data.alt_values),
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
        tables,
        tcode,
    )


def _warm_tables(plan: UtilityPlan, text: str, check: bool = False) -> tuple[float, bool]:
    """Compile the tables' function, or load it from the cache: (seconds, whether it was compiled)."""
    if not plan.tables:
        return 0.0, False
    floats = np.zeros((1, 1))
    compiled, name = kernel_runtime._load(text, "tables"), kernel_runtime._name(text) + ".tables"
    return kernel_runtime._compile_once(compiled, name, plan.model, (floats, floats, np.zeros((1, 1, 1))), check)


def warm(plan: UtilityPlan, coding: Mapping[str, str] | None = None, check: bool = False) -> tuple[float, bool]:
    """Compile the plan's kernel for the skims of a store, or load it from the cache, as a
    run would on its first call: (seconds, whether it was compiled). `coding` says which of
    the store's skims are coded, and `check` only looks, as `logsum_numba.warm` takes them. `choicegraph compile`."""
    text = source(plan)
    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    data = UtilityData(floats, floats, ints, np.zeros((1, 1), dtype=np.int64), None, [])
    given = np.zeros((1, 1))
    given.flags.writeable = False  # as Givens.block hands them over
    args = _arguments(
        data,
        UtilityCoefs(ints, floats),
        ints,
        example_legs(plan, coding),
        (given,) * len(plan.givens),
        0,
        floats.copy(),
        floats.copy(),
        np.zeros((1, 1), dtype=bool),
        np.zeros((1, 1, 1)),
        ints,
        by_term(plan),
    )
    spent, made = _warm_tables(plan, text, check)
    seconds, fresh = kernel_runtime._compile_once(
        kernel_runtime._load(text, "utilities"), kernel_runtime._name(text), plan.model, args, check
    )
    return seconds + spent, fresh or made


def kernel(plan: UtilityPlan) -> Callable[[UtilityInputs, np.ndarray, np.ndarray, np.ndarray], None]:
    """The plan's kernel: (inputs, linear, fixed, avail) fills the three arrays, each
    (choosers, columns), for every chooser of every part. It runs on every core Numba would
    use (NUMBA_NUM_THREADS): the compiled loop holds no lock and each chooser writes its own
    rows, so plain threads each take a range of a part's choosers. Skims are read where they
    are, as the logsum kernel reads them. A plan with givens runs a block of choosers at a
    time, the block's givens worked out just before (`Givens.block`); a plan with tables, a
    block for each set of tables."""
    text = source(plan)
    compiled, name = kernel_runtime._load(text, "utilities"), kernel_runtime._name(text)
    tables = kernel_runtime._load(text, "tables") if plan.tables else None
    flipped = by_term(plan)

    def run(inputs: UtilityInputs, linear: np.ndarray, fixed: np.ndarray, avail: np.ndarray) -> None:
        data, coefs = inputs.data, inputs.coefs
        threads, width = numba.get_num_threads(), max(linear.shape[1], 1)
        givens = data.givens
        step_rows = linear.shape[0] if givens is None else givens.block_rows
        tcode = np.zeros(linear.shape[0], dtype=np.int64)
        whole = givens is None and not plan.tables
        for first in range(0, max(linear.shape[0], 1), max(step_rows, 1)):
            last = min(first + step_rows, linear.shape[0])
            given = () if givens is None else givens.block(first, last)
            blocks = _table_blocks(plan, tables, name + ".tables", data.row_values, data.alt_values, tcode, first, last)
            for lo, hi, table in blocks:
                for part in data.parts:
                    rows = part.rows
                    if not whole:  # the part's choosers in this block (rows are in order)
                        rows = rows[np.searchsorted(rows, lo) : np.searchsorted(rows, hi)]
                    n = len(rows)
                    if not n:
                        continue
                    args = _arguments(
                        data, coefs, rows, part.skims, given, first, linear, fixed, avail, table, tcode, flipped
                    )
                    kernel_runtime._compile_once(compiled, name, plan.model, args)
                    step = max(
                        -(-kernel_runtime._SLICE[0] // width), n // (8 * threads)
                    )  # choosers, about 4,096 cells at least
                    if threads == 1 or n <= step:
                        compiled(0, n, *args)
                    else:
                        _in_ranges(compiled, args, n, step, threads)

    return run


# ---------------------------------------------------------------- the sample kernel
@dataclass(frozen=True)
class PoissonDraws:
    """What a Poisson sample draws from: the id of each like chooser, the draw key of each row of
    the table (rng.alt_keys) and the step's key. Chooser i's draw for zone j is `StepStream.uniform`'s."""

    ids: np.ndarray
    keys: np.ndarray
    step_key: np.uint64

    def width(self, limit: int) -> int:
        """Room for the zones of one sample: they number `limit` at most on average, with a spread of
        its square root, so eight of those is more than a run ever draws (`run` widens it if not)."""
        return min(limit + 8 * int(np.ceil(np.sqrt(limit))), len(self.keys))


_NO_POISSON = PoissonDraws(np.zeros(0, dtype=np.uint64), np.zeros(0, dtype=np.uint64), np.uint64(0))
_NO_PRICES = np.zeros((0, 0)), np.zeros(0, dtype=np.int64)


def _sample_arguments(
    data: UtilityData,
    coefs: UtilityCoefs,
    rows: np.ndarray,
    skims: tuple,
    tables: np.ndarray,
    tcode: np.ndarray,
    mstart: np.ndarray,
    uniform: np.ndarray,
    cap: bool,
    limit: int,
    prices: tuple[np.ndarray, np.ndarray],
    poisson: PoissonDraws,
    navail: np.ndarray,
    at: np.ndarray,
    counts: np.ndarray,
    prob: np.ndarray,
    took: np.ndarray,
) -> tuple:
    ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)  # noqa: E731
    floats = lambda a: np.ascontiguousarray(a, dtype=np.float64)  # noqa: E731
    return (
        ints(rows),
        floats(data.row_values),
        floats(data.alt_values),
        ints(data.alt_pos),
        ints(data.ends),
        ints(coefs.group),
        floats(coefs.coefs),
        skims,
        tables,
        tcode,
        ints(mstart),
        floats(uniform),
        bool(cap),
        int(limit),
        floats(prices[0]),
        ints(prices[1]),
        np.ascontiguousarray(poisson.keys, dtype=np.uint64),
        np.ascontiguousarray(poisson.ids, dtype=np.uint64),
        np.uint64(poisson.step_key),
        navail,
        at,
        counts,
        prob,
        took,
    )


def warm_sample(plan: UtilityPlan, coding: Mapping[str, str] | None = None, check: bool = False) -> tuple[float, bool]:
    """`warm` for the sample kernel of the plan."""
    text = sample_source(plan)
    ints, floats = np.zeros(1, dtype=np.int64), np.zeros((1, 1))
    data = UtilityData(floats, floats, ints, np.zeros((1, 1), dtype=np.int64), None, [])
    args = _sample_arguments(
        data,
        UtilityCoefs(ints, floats),
        ints,
        example_legs(plan, coding),
        np.zeros((1, 1, 1)),
        ints,
        ints,
        floats,
        False,
        1,
        _NO_PRICES,
        _NO_POISSON,
        ints.copy(),
        np.zeros((1, 1), dtype=np.int64),
        np.zeros((1, 1), dtype=np.int64),
        floats.copy(),
        ints.copy(),
    )
    spent, made = _warm_tables(plan, text, check)
    seconds, fresh = kernel_runtime._compile_once(
        kernel_runtime._load(text, "sample"), kernel_runtime._name(text), plan.model, args, check
    )
    return seconds + spent, fresh or made


def sample_kernel(plan: UtilityPlan) -> Callable:
    """The plan's sample kernel: (inputs, mstart, draws, cap, limit, prices) -> (the number of rows
    each representative chooser has available, and for each of the like choosers it stands
    for the zones drawn, how many times each and its probability), as `rng.sample_rows`
    gives them.

    The choosers of `inputs` are one of each group of like choosers, group g's like choosers
    being the rows mstart[g]:mstart[g + 1] of `draws` (in the engine's order) and of the
    results. `draws` is their uniform draws, a column for each zone to draw, or `PoissonDraws`
    for a Poisson sample. `cap` is `sample.cap_at_available`, `limit` the spec's sample size and
    `prices` the shadow prices, (segments, rows of the table), with each group's segment.
    The plan has no givens: a sample model that reads a logsum is computed by the utility kernel."""
    assert not plan.givens
    text = sample_source(plan)
    compiled, name = kernel_runtime._load(text, "sample"), kernel_runtime._name(text)
    tables = kernel_runtime._load(text, "tables") if plan.tables else None

    def pass_over(inputs, mstart, uniform, poisson, cap, limit, prices, width):
        data, coefs = inputs.data, inputs.coefs
        n, threads, zones = len(mstart) - 1, numba.get_num_threads(), max(data.alt_values.shape[0], 1)
        members = int(mstart[-1])
        navail = np.zeros(n, dtype=np.int64)
        at, prob = np.empty((members, width), dtype=np.int64), np.empty((members, width))
        counts = np.empty((members, width) if poisson is _NO_POISSON else (0, 0), dtype=np.int64)
        took = np.zeros(members if poisson is not _NO_POISSON else 0, dtype=np.int64)
        tcode = np.zeros(n, dtype=np.int64)
        for lo, hi, table in _table_blocks(
            plan, tables, name + ".tables", data.row_values, data.alt_values, tcode, 0, n
        ):
            for part in data.parts:
                rows = part.rows[np.searchsorted(part.rows, lo) : np.searchsorted(part.rows, hi)]
                if not len(rows):
                    continue
                args = _sample_arguments(
                    data,
                    coefs,
                    rows,
                    part.skims,
                    table,
                    tcode,
                    mstart,
                    uniform,
                    cap,
                    limit,
                    prices,
                    poisson,
                    navail,
                    at,
                    counts,
                    prob,
                    took,
                )
                kernel_runtime._compile_once(compiled, name, plan.model, args)
                count = len(rows)
                step = max(-(-kernel_runtime._SLICE[0] // zones), count // (8 * threads))
                if threads == 1 or count <= step:
                    compiled(0, count, *args)
                else:
                    _in_ranges(compiled, args, count, step, threads)
        return navail, at, counts, prob, took

    def run(
        inputs: UtilityInputs,
        mstart: np.ndarray,
        draws: np.ndarray | PoissonDraws,
        cap: bool,
        limit: int,
        prices: tuple[np.ndarray, np.ndarray] | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        prices = prices or _NO_PRICES
        if not isinstance(draws, PoissonDraws):
            return pass_over(inputs, mstart, draws, _NO_POISSON, cap, limit, prices, draws.shape[1])[:4]
        none, width = np.zeros((0, 0)), draws.width(limit)
        navail, at, _, prob, took = pass_over(inputs, mstart, none, draws, cap, limit, prices, width)
        most = int(took.max(initial=0))
        if most > width:  # a sample had no room: the same draws again, with it
            navail, at, _, prob, took = pass_over(inputs, mstart, none, draws, cap, limit, prices, most)
        at, prob = at[:, : max(most, 1)].copy(), prob[:, : max(most, 1)].copy()
        empty = np.arange(at.shape[1])[None, :] >= took[:, None]
        at[empty], prob[empty] = 0, 0.0
        return navail, at, (~empty).astype(np.int64), prob

    return run
