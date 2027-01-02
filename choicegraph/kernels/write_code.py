"""What every generated kernel shares: turning a plan's values into Python source.

A value is ("const", x), ("row", k), ("zone" or "alt", k), ("coef", k), ("skim", k) or
(operation, *values). `ValueWriter` writes one as an expression from the registry's
scalar forms (`expressions.py`), and gives a name to what the source would otherwise work
out twice: a value that two places read, an operand a scalar form names more than once,
and an expression nested too deep for Python's parser. A name is defined in the scope of
the places that read it: a value only one alternative reads is worked out only when that
alternative is available, so the skims of an unavailable mode are never read.

`logsum_numba` and `utility_numba` write the loops around it. Nothing here may import
choicegraph's engine: a generated kernel imports only numpy and numba (see cache.py).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from ..expressions import OPERATIONS
from .plan import Value

# How a kernel reads a skim cell. A leg is a float32 matrix, or a tuple (codes, values) of a coded
# one, or with two zone levels (two_zone_skims.TwoZoneSkims) a tuple that begins with a tuple (plan.small_leg): the
# matrix between large zones, with the large zone of each small one and, for a skim that some pairs of small
# zones have a value of, those pairs by origin. Numba picks the branch when it compiles for the leg's type (a
# branch on isinstance is pruned), so the source is the same for any mix of legs. Written into each kernel's
# source, as a function it calls cannot live in another file (see cache.py).
CELL = """

@njit(cache=True, nogil=True, _nrt=False)
def whole(P, x, y):
    if isinstance(P, tuple):
        return np.float64(P[1][P[0][x, y]])
    return np.float64(P[x, y])


@njit(cache=True, nogil=True, _nrt=False)
def paired(P, x, y):
    at, start, dest, values = P[1]
    lo = start[x]
    end = start[x + 1]
    hi = end
    while lo < hi:
        mid = (lo + hi) >> 1
        if dest[mid] < y:
            lo = mid + 1
        else:
            hi = mid
    if lo < end and dest[lo] == y:
        v = np.float64(values[lo])
        if v == v:
            return v
    return whole(P[0][0], at[x], at[y])


@njit(cache=True, nogil=True, _nrt=False)
def cell(P, x, y):
    if isinstance(P, tuple):
        if isinstance(P[0], tuple):
            if isinstance(P[1], tuple):
                return paired(P, x, y)
            return whole(P[0][0], P[1][x], P[1][y])
        return np.float64(P[1][P[0][x, y]])
    return np.float64(P[x, y])
"""

# How a kernel that goes over every zone reads them from one zone: `line` gives what `along` reads. That is the
# matrix itself, or with two zone levels the values to every small zone, laid out in `room`: a search among the
# pairs for each zone would take longer than all else
LINE = """

@njit(cache=True, nogil=True)
def room(P):
    if isinstance(P, tuple):
        if isinstance(P[0], tuple):
            if isinstance(P[1], tuple):
                return np.empty(P[1][0].shape[0])
            return np.empty(P[1].shape[0])
    return np.empty(0)


@njit(cache=True, nogil=True, _nrt=False)
def spread(M, at, x, W):
    X = at[x]
    for y in range(at.shape[0]):
        W[y] = whole(M, X, at[y])


@njit(cache=True, nogil=True)
def line(P, x, W):
    if isinstance(P, tuple):
        if isinstance(P[0], tuple):
            if x >= 0:
                if isinstance(P[1], tuple):
                    at, start, dest, values = P[1]
                    spread(P[0][0], at, x, W)
                    for k in range(start[x], start[x + 1]):
                        v = np.float64(values[k])
                        if v == v:
                            W[dest[k]] = v
                else:
                    spread(P[0][0], P[1], x, W)
            return W
    return P


@njit(cache=True, nogil=True)
def along(L, x, y):
    if isinstance(L, tuple):
        return np.float64(L[1][L[0][x, y]])
    if L.ndim == 1:
        return np.float64(L[y])
    return np.float64(L[x, y])
"""

TOP = -1  # the scope of a value more than one alternative reads
MAX_DEPTH = 24  # brackets inside one another in a line of the source, well under Python's limit


def literal(x: float) -> str:
    if x != x:
        return "np.nan"
    if x in (float("inf"), float("-inf")):
        return "np.inf" if x > 0 else "(-np.inf)"
    return repr(float(x)) if x >= 0 else f"({float(x)!r})"


class ValueWriter:
    """Source for the values a kernel reads. `atoms` maps a value kind to the source of
    one of its slots ("row" -> "R[i, {}]"); a subclass writes a skim read in `skim`."""

    atoms: dict[str, str] = {}

    def __init__(self, roots: Iterable[tuple[Value, int]]):
        self.refs: dict[Value, int] = defaultdict(int)
        self.scopes: dict[Value, set[int]] = defaultdict(set)
        self.forced: set[Value] = set()
        self.names: dict[Value, str] = {}
        self.top: list[str] = []
        self.own: dict[int, list[str]] = defaultdict(list)
        for value, scope in roots:
            self._count(value, scope)

    # ---- which values get a name, and where -----------------------------
    def _count(self, v: Value, scope: int, edge: bool = True) -> None:
        if v[0] == "const" or v[0] in self.atoms:
            return
        if edge:
            self.refs[v] += 1
        if scope in self.scopes[v]:
            return
        new = not self.scopes[v]
        self.scopes[v].add(scope)
        if v[0] == "skim":
            return
        # an operand its source names more than once is worked out once, under a name
        for k in OPERATIONS[v[0]].reads_twice:
            if v[1 + k][0] != "const" and v[1 + k][0] not in self.atoms:
                self.forced.add(v[1 + k])
        for child in v[1:]:
            self._count(child, scope, edge=new)

    def _scope(self, v: Value) -> int:
        scopes = self.scopes[v]
        return next(iter(scopes)) if len(scopes) == 1 else TOP

    def _lines(self, scope: int) -> list[str]:
        return self.top if scope == TOP else self.own[scope]

    def _name(self, v: Value, code: str) -> str:
        name = f"v{len(self.names)}"
        self._lines(self._scope(v)).append(f"{name} = {code}")
        self.names[v] = name
        return name

    # ---- values as source ------------------------------------------------
    def skim(self, leg: int) -> str:
        """Source of one cell of the leg's matrix for the pair or the cell being worked on."""
        raise NotImplementedError

    def code(self, v: Value) -> tuple[str, int]:
        """(source, depth of its brackets) of a value; lines for the names it needs are added."""
        kind = v[0]
        if kind == "const":
            return literal(v[1]), 0
        if kind in self.atoms:
            return self.atoms[kind].format(v[1]), 0
        if v in self.names:
            return self.names[v], 0
        if kind == "skim":
            return self._name(v, self.skim(v[1])), 0
        parts = [self.code(c) for c in v[1:]]
        args, depth = [p[0] for p in parts], 1 + max(p[1] for p in parts)
        scalar = OPERATIONS[kind].scalar
        assert scalar is not None  # the plan holds only what has a form
        text = scalar(args)
        if self.refs[v] > 1 or v in self.forced or depth > MAX_DEPTH:
            return self._name(v, text), 0
        return text, depth
