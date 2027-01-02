"""What the plans of the two kernels share: how a spec's expressions become values of a plan, and
how the data becomes the arrays a kernel reads.

`logsum_plan` and `utility_plan` say what their kernel loops over, what each name of a spec varies
with and which models they refuse. Hidden from them here: sorting an expression by what it varies
with, one place for expressions that read alike (`Planner`); a value for each row as numbers
(`as_columns`); the rows of coefficients and which of them a model keeps (`coefficient_rows`); the
combinations of periods, and the form a skim store's matrices are read in (`by_periods`,
`example_legs`, `SkimTypes`), also those of two zone levels (`small_leg`). Nothing here knows Numba.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, NoReturn

import numpy as np

from ..data import CodedMatrix, Skims
from ..expression_values import Evaluator
from ..expressions import BINARY, BOOLEAN, COMPARE, FUNCTIONS, UNARY, Op
from ..skim_read_ahead import Cells
from ..spec import Alternative, ChoiceModel
from ..spec_expressions import ALT, Ref, index_nodes, is_list_read, is_param_leaf, listed_name, split_period
from ..two_zone_skims import TwoZoneSkims

ALT_END = ALT  # the end of a skim leg that is the zone being computed: a logsum's pair, a model's alternative

CONST, ROW, ZONE, VIA, PAIR = "const", "row", "zone", "via", "pair"
GIVEN = "given"  # a leaf only the engine can work out (utility_plan lifts these into givens)

Value = tuple  # ("const", 1.0) | ("row", k) | ("zone", k) | ("via", k) | ("skim", k) | ("coef", k) | (op, *values)


class NotPlanned(Exception):
    """The model or its data has something no kernel reads: the text says what."""


class TextValue(NotPlanned):
    """The value of an expression the engine works out for a kernel is text, which a kernel cannot read as a
    number. `plan_utilities` plans again with `text=keys`: the comparisons of these values become givens."""

    def __init__(self, tree: ast.AST):
        super().__init__(f"{ast.unparse(tree)}: not a number")
        self.keys = frozenset({ast.dump(tree)})


@dataclass(frozen=True)
class Leg:
    """One skim a kernel reads for each pair."""

    name: str
    frm: str  # an end of the leg: ALT_END, or the od: key of a chooser's zone column (orig, primary, via, dest)
    to: str
    period: str  # the od: key that names its period: period or back_period
    partial: bool = False  # an end may have no zone (a tour with no park and ride lot): the value is NaN
    pinned: str | None = None  # a period the skim is fixed to (od.CAR_TIME__MD), whatever the chooser's periods are


@dataclass
class KernelPlan:
    """What every plan holds of the model its kernel computes; a value of the plan names a row of `rows`, a leg
    or a coefficient by its place."""

    model: str
    rows: list[ast.AST] = field(default_factory=list)  # one value per chooser
    legs: list[Leg] = field(default_factory=list)
    coefs: list[str] = field(default_factory=list)  # keys of the spec's effective coefficients
    # the data the coefficients are indexed by (p.b[chooser.purpose]): it chooses each chooser's row of coefficients
    # (`coefficient_rows`), and a kernel never reads it
    index_refs: tuple[Ref, ...] = ()


class Planner:
    """Fills a plan with the alternatives of a spec: `alternative` gives the values of one, and `finish` ends the
    plan. Each sub-expression is sorted by what it varies with and written as a value; two that read alike have one
    place in the plan. A subclass says what a name varies with (`_attribute_kind`) and which leg a skim is
    read along (`_leg_of`)."""

    ALT = ZONE  # the kind of a value that varies with the alternative only
    NOT_READ = "not read by a kernel"

    def __init__(self, spec: ChoiceModel, plan: KernelPlan, alts: list[ast.AST]):
        self.spec, self.plan = spec, plan
        self._alts = alts  # the plan's own list of values per alternative, filled as they are found
        self._row: dict[int, int] = {}
        self._alt: dict[int, int] = {}
        self._leg: dict[Leg, int] = {}
        self._shaped: dict[int, int] = {}  # id of a tree -> its shape
        self._shapes: dict[tuple, int] = {}
        self._coef: dict[str, int] = {}
        self._kind: dict[int, str] = {}
        self._value: dict[int, Value] = {}
        self._keep: list[ast.AST] = []  # trees whose id() is a key above

    # ---- the model -------------------------------------------------------
    def alternative(self, alt: Alternative) -> tuple[Value | None, tuple[tuple[int | None, Value], ...]]:
        """(its availability, None for always; its terms in spec order, each a coefficient, None for 1, and a value)."""
        terms = tuple((None if t.coef is None else self.coef(t.coef), self.value(t.expr.tree)) for t in alt.terms)
        return None if alt.available is None else self.value(alt.available.tree), terms

    def finish(self) -> None:
        """What the plan takes from the whole of its legs and coefficients."""
        plan, spec = self.plan, self.spec
        if (
            any(leg.period == "back_period" and not leg.pinned for leg in plan.legs)
            and spec.od.get("back_period") is None
        ):
            raise NotPlanned("a return leg needs od.back_period")
        refs = {ref for name in plan.coefs for ref in spec.effective[name].refs}
        plan.index_refs = tuple(sorted(refs, key=str))

    # ---- what a tree varies with ---------------------------------------
    def kind(self, node: ast.AST) -> str:
        key = id(node)
        if key not in self._kind:
            self._keep.append(node)
            self._kind[key] = self._kind_of(node)
        return self._kind[key]

    def _kind_of(self, node: ast.AST) -> str:
        if isinstance(node, (ast.Constant, ast.List)) or is_list_read(node):
            return CONST
        if is_param_leaf(node):  # the engine looks it up, once per chooser
            if any(self.kind(i) not in (CONST, ROW) for i in index_nodes(node)):
                self._refuse(node, "a parameter indexed by the destination")
            return ROW
        if isinstance(node, ast.Subscript):
            self._refuse(node, "not a parameter")
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            return self._attribute_kind(node, node.value.id)
        if isinstance(node, ast.Call):
            children = list(node.args)
        elif isinstance(node, ast.Compare):
            children = [node.left, *node.comparators]
        else:
            children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
        kinds = {self.kind(c) for c in children} - {CONST}
        if not kinds:
            return CONST
        if len(kinds) == 1 and GIVEN not in kinds:
            return kinds.pop()
        return PAIR  # a given is a value for each chooser and alternative: anything around it varies with both

    def _attribute_kind(self, node: ast.Attribute, ns: str) -> str:
        """What `ns.X` varies with; one that varies with both (PAIR) is a skim."""
        raise NotImplementedError

    def _leg_of(self, ns: str) -> Leg | None:
        """The leg the skim `ns.X` is read along, with no name yet."""
        raise NotImplementedError

    def _refuse(self, node: ast.AST, why: str) -> NoReturn:
        """Every sub-expression a plan cannot read is refused here, with its text."""
        raise NotPlanned(f"{ast.unparse(node)}: {why}")

    # ---- trees to values -----------------------------------------------
    def value(self, node: ast.AST) -> Value:
        key = id(node)
        if key not in self._value:
            self._value[key] = self._value_of(node)
        return self._value[key]

    def _value_of(self, node: ast.AST) -> Value:
        kind = self.kind(node)
        if isinstance(node, ast.Constant):
            return ("const", self._number(node))
        if kind == ROW:
            return ("row", self._slot(self._row, self.plan.rows, node))
        if kind == self.ALT:
            return (self.ALT, self._slot(self._alt, self._alts, node))
        if kind == GIVEN:
            return self._lift(node)
        if kind == VIA:
            return self._via(node)
        v = self.value
        if isinstance(node, ast.Attribute):
            return self._skim(node)
        if isinstance(node, ast.BinOp):
            return self._scalar(BINARY[type(node.op)], [v(node.left), v(node.right)], node)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.UAdd):
                return v(node.operand)
            return self._scalar(UNARY[type(node.op)], [v(node.operand)], node)
        if isinstance(node, ast.BoolOp):
            return self._scalar(BOOLEAN[type(node.op)], [v(x) for x in node.values], node)
        if isinstance(node, ast.Compare):
            parts, left = [], node.left
            for op, right in zip(node.ops, node.comparators):
                parts.append(self._compare(op, left, right))
                left = right
            return parts[0] if len(parts) == 1 else (BOOLEAN[ast.And].name, *parts)
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            fn = FUNCTIONS.get(node.func.id)
            if fn is not None:
                return self._scalar(fn, [v(a) for a in node.args], node)
        return self._refuse(node, self.NOT_READ)

    def _lift(self, node: ast.AST) -> Value:
        """The value of a node of kind GIVEN, for a plan that has them."""
        raise NotImplementedError

    def _via(self, node: ast.AST) -> Value:
        """The value of a node that varies with the via zone only, for a plan that has them."""
        raise NotImplementedError

    def _skim(self, node: ast.Attribute) -> Value:
        assert isinstance(node.value, ast.Name)
        along = self._leg_of(node.value.id)
        assert along is not None
        name, pinned = split_period(node.attr)
        leg = replace(along, name=name, pinned=pinned)
        if leg not in self._leg:
            self._leg[leg] = len(self.plan.legs)
            self.plan.legs.append(leg)
        return ("skim", self._leg[leg])

    def _scalar(self, op: Op, args: list[Value], node: ast.AST) -> Value:
        """An operation as a value. An operation on any number of values is applied to
        them pairwise, left to right, as the engine does; one the registry writes in
        others (clip) is written in them."""
        if not op.takes(len(args)):
            self._refuse(node, op.mistake(len(args)))
        if op.lower is not None:
            return op.lower(*args, make=lambda name, *a: (name, *a))
        if op.scalar is None:
            self._refuse(node, f"{op.name} has no form for a kernel")
        if op.args[1] is None and op.args[0] == 1:  # min and max
            out = args[0]
            for a in args[1:]:
                out = (op.name, out, a)
            return out
        return (op.name, *args)

    def _compare(self, op: ast.cmpop, left: ast.AST, right: ast.AST) -> Value:
        if isinstance(op, (ast.In, ast.NotIn)):
            right = self._written_list(right)
            if not isinstance(right, ast.List) or not right.elts:
                raise NotPlanned("in needs a list of numbers")
            same = [(COMPARE[ast.Eq].name, self.value(left), ("const", self._number(e))) for e in right.elts]
            hit: Value = same[0] if len(same) == 1 else (BOOLEAN[ast.Or].name, *same)
            return hit if isinstance(op, ast.In) else (UNARY[ast.Not].name, hit)
        return self._scalar(COMPARE[type(op)], [self.value(left), self.value(right)], left)

    def _written_list(self, node: ast.AST) -> ast.AST:
        """A constant that is a list as the list written out, which is what the kernel holds; else node."""
        if not is_list_read(node):
            return node
        assert self.spec.constants is not None
        members = self.spec.constants.values[listed_name(node)]
        assert isinstance(members, list)
        return ast.List([ast.Constant(member) for member in members], ast.Load())

    def _number(self, node: ast.AST) -> float:
        value = node.value if isinstance(node, ast.Constant) else None
        if isinstance(value, bool) or (isinstance(value, (int, float)) and not isinstance(value, bool)):
            return float(value)
        return self._refuse(node, "text in a value that differs by origin and destination")

    def _shape(self, node: ast.AST) -> int:
        """A number for the tree's structure: two trees that read alike have one. A model's
        expressions share their sub-trees (a derived local is one node read in many places), so
        the walk is by node, once each: an `ast.dump` of each tree would read every shared
        sub-tree again, 100 times over for a mode choice."""
        key = id(node)
        if key not in self._shaped:
            self._keep.append(node)
            parts: list = [type(node).__name__]
            for _, value in ast.iter_fields(node):
                if isinstance(value, ast.AST):
                    parts.append(self._shape(value))
                elif isinstance(value, list):
                    parts.append(tuple(self._shape(v) if isinstance(v, ast.AST) else repr(v) for v in value))
                else:
                    parts.append(repr(value))
            self._shaped[key] = self._shapes.setdefault(tuple(parts), len(self._shapes))
        return self._shaped[key]

    def _slot(self, index: dict[int, int], trees: list[ast.AST], node: ast.AST) -> int:
        key = self._shape(node)  # trees that read alike have one value
        if key not in index:
            index[key] = len(trees)
            trees.append(node)
        return index[key]

    def coef(self, name: str) -> int:
        if name not in self._coef:
            self._coef[name] = len(self.plan.coefs)
            self.plan.coefs.append(name)
        return self._coef[name]


# ---------------------------------------------------------------- the arrays
def as_columns(trees: list[ast.AST], value_of: Callable[[ast.AST], Any], n: int) -> np.ndarray:
    """The (n, len(trees)) array, in C order, of `value_of` each expression: a number for each of n rows, or one
    for all of them. Raises TextValue when a value is text. Each column is written as a row of the transpose
    and the whole transposed once, which takes a third of the time of writing them into strided columns."""
    transposed = np.empty((len(trees), n))
    for k, tree in enumerate(trees):
        transposed[k] = _as_numbers(value_of(tree), tree)
    return np.ascontiguousarray(transposed.T)


def _as_numbers(value: Any, tree: ast.AST) -> np.ndarray:
    a = np.asarray(value)
    if a.dtype.kind not in "biuf":
        # `not` or `where` over a column with nulls gives objects holding numbers; a null
        # itself has no number (NumPy reads it as false, a float conversion as nan)
        try:
            if a.dtype.kind != "O" or np.equal(a, np.array(None, dtype=object)).any():
                raise ValueError
            a = a.astype(float)
        except (TypeError, ValueError):
            raise TextValue(tree) from None
    return a


# the most combinations of the data a model's coefficients are indexed by that a model keeps rows for
COEF_ROWS_KEPT = 4096


def coefficient_rows(plan: KernelPlan, compiled: Any, bound: Evaluator) -> tuple[np.ndarray, np.ndarray]:
    """(each chooser's row of coefs, coefs): the coefficients of the plan, as `compiled` (the plan's model, with any
    coefficients) has them, differ only with the data they are indexed by, so there is one row for each
    combination of it among the choosers of `bound`. A combination's row is worked out once
    and kept on the model, for the chunks of choosers that follow: a chunk only works out the
    combinations it has that no earlier chunk did. The nest scales of a new row are checked."""
    from ..engine import check_nest_scales

    factors = [bound.factor(ref) for ref in plan.index_refs]
    code = np.zeros(bound.n, dtype=np.int64)
    for labels, codes in factors:
        code = code * len(labels) + codes
    _, first, group = np.unique(code, return_index=True, return_inverse=True)
    keys = [tuple(str(labels[codes[i]]) for labels, codes in factors) for i in first.tolist()]
    kept = compiled._coef_rows.setdefault((tuple(plan.coefs), plan.index_refs, bound.unit), {})
    new = [j for j, key in enumerate(keys) if key not in kept]
    if new:
        one_each = Evaluator(compiled, bound.ctx, bound.choosers[first[new]], bound.unit)
        rows = np.empty((len(new), len(plan.coefs)))
        for k, name in enumerate(plan.coefs):
            rows[:, k] = one_each.coef(name)
        check_nest_scales(compiled.spec, {nest.scale: one_each.coef(nest.scale) for nest in compiled.spec.nests})
        for r, j in enumerate(new):
            if len(kept) < COEF_ROWS_KEPT:
                kept[keys[j]] = rows[r]
        by_new = dict(zip(new, rows))
        coefs = np.stack([by_new[j] if j in by_new else kept[key] for j, key in enumerate(keys)])
    elif keys:
        coefs = np.stack([kept[key] for key in keys])
    else:
        coefs = np.empty((0, len(plan.coefs)))
    return group.ravel(), coefs


def of_periods(legs: Sequence[Leg]) -> list[str]:
    """The od: keys of the periods that legs are read in. One fixed to a period (od.X__MD) never changes."""
    free = {leg.period for leg in legs if not leg.pinned}
    return [key for key in ("period", "back_period") if key in free]


def combinations(
    plan: KernelPlan, bound: Evaluator, row: np.ndarray | None = None
) -> list[tuple[np.ndarray, dict[str, str]]]:
    """[(which pairs, the label of each period they go in, by its od: key)], for each combination of periods among the
    pairs. row: as in `by_periods`."""
    periods: dict[str, Any] = {key: bound.od(key) for key in of_periods(plan.legs)}
    combo = np.zeros(bound.n, dtype=np.int64)
    for groups in periods.values():
        combo = combo * len(groups.labels) + groups.codes
    used = np.unique(combo).tolist()
    if len(used) == 1:
        found = [np.arange(bound.n if row is None else len(row))]
    else:
        of_pair = combo if row is None else combo[row]
        found = [np.flatnonzero(of_pair == c) for c in used]
    out = []
    for pairs in found:
        if len(pairs):
            chooser = pairs[0] if row is None else row[pairs[0]]  # one of them tells the periods of all
            out.append((pairs, {key: str(g.labels[g.codes[chooser]]) for key, g in periods.items()}))
    return out


def by_periods(
    plan: KernelPlan,
    bound: Evaluator,
    ends: Callable[[str, np.ndarray], np.ndarray | None],
    row: np.ndarray | None = None,
    transposed: Callable[[Leg], bool] | None = None,
) -> list[tuple[np.ndarray, tuple]]:
    """The calls of a kernel: [(which pairs, the matrix of each leg for them)]. Pair q is of chooser row[q] of
    `bound`, or of chooser q without `row`. A kernel reads one matrix for each leg, so it runs once for each
    combination of the outbound and return periods among the pairs. The matrices are read where a skim store
    has them: a float32 matrix, or the (codes, values) of a coded one. A leg that `transposed` names is given as
    its transpose (`Skims.transposed`), for a kernel that reads it by its second zone first.

    ends: the position in the skims of an end of a leg, for some of the pairs (their numbers), as a column or a row of
    them for each pair; None for every zone. The skims are told what is about to be read (`Skims.expect`)."""
    skims: Any = bound.ctx.skims
    found = combinations(plan, bound, row)
    expected: list[tuple[str, str, bool, Cells]] = []
    shared: dict[tuple[int, str, str], Cells] = {}

    def cells(k: int, frm: str, to: str) -> Cells:
        """What call k reads of a leg between these ends."""

        def find():
            row, column = ends(frm, found[k][0]), ends(to, found[k][0])
            if row is None or column is None:  # every zone, at one end: whole rows
                return (np.arange(len(skims.zone_ids)) if row is None else row.ravel()), None
            return row, column

        return shared.setdefault((k, frm, to), Cells(find))

    def matrix(k: int, leg: Leg) -> Any:
        turned = transposed is not None and transposed(leg)
        label = leg.pinned or found[k][1][leg.period]
        expected.append((leg.name, label, turned, cells(k, *((leg.to, leg.frm) if turned else (leg.frm, leg.to)))))
        if isinstance(skims, TwoZoneSkims):
            return small_leg(skims, leg.name, label, turned)
        return _leg_arrays((skims.transposed if turned else skims.matrix)(leg.name, label))

    calls = [(pairs, tuple(matrix(k, leg) for leg in plan.legs)) for k, (pairs, _) in enumerate(found)]
    if expected and isinstance(skims, Skims):
        skims.expect(expected)
    return calls


def _leg_arrays(m: Any) -> Any:
    """What a kernel reads a leg's matrix from, without a copy: a skim store's matrix is read where it
    is, read-only (a float32 matrix, or the tuple (codes, values) of a coded one); anything else is
    copied to float64. The type of a leg is part of what Numba compiles a kernel for, so the store
    keeps one width of codes for all periods of a skim, and one kernel serves every pair of periods."""
    if isinstance(m, CodedMatrix):
        codes, values = np.asarray(m.codes), np.asarray(m.values)
        if (
            codes.dtype in (np.uint8, np.uint16)
            and values.dtype == np.float32
            and codes.ndim == 2
            and codes.flags.c_contiguous
            and not codes.flags.writeable
            and not values.flags.writeable
        ):
            return codes, values
        m = np.asarray(m)
    m = np.asarray(m)
    if m.dtype == np.float32 and m.ndim == 2 and m.flags.c_contiguous and not m.flags.writeable:
        return m
    return np.ascontiguousarray(m, dtype=np.float64)


_NO_MATRIX = np.zeros((1, 1), dtype=np.float32)  # between large zones, of a skim that only pairs of small zones have
_NO_MATRIX.flags.writeable = False


def small_leg(skims: TwoZoneSkims, name: str, period: str, transposed: bool = False) -> tuple:
    """What a kernel reads a leg from with two zone levels, without a copy: ((the large zones' matrix,), each small
    zone's row of it), and for a skim that pairs of small zones have too, ((the matrix,), (the row, where each origin's
    pairs start, their destinations, their values)). A cell is then what `TwoZoneSkims.gather` gives."""
    large, at, pairs = skims.parts(name, period, transposed)
    matrix = (_NO_MATRIX if large is None else _leg_arrays(large),)
    if pairs is None:
        return matrix, _closed(at)
    return matrix, (_closed(at), _closed(pairs.start), _closed(pairs.dest), _closed(pairs.read))


def _closed(a: np.ndarray) -> np.ndarray:
    """A view of `a` that is contiguous and closed to writing, as the arrays that a small zones folder maps are."""
    return read_only(np.ascontiguousarray(a).view(np.ndarray))


@dataclass(frozen=True)
class SkimTypes:
    """How a project's skims are kept, which is what its kernels are compiled for."""

    codes: Mapping[str, str] = field(default_factory=dict)  # skim -> "uint8" or "uint16": the coded ones
    pairs: frozenset[str] | None = None  # with two zone levels, the skims that pairs of small zones have


def example_legs(plan: KernelPlan, types: SkimTypes | None = None) -> tuple:
    """The legs of the types a run gives a kernel of `plan` for skims kept as `types` says (all float32 between one
    level of zones without it)."""
    types = types or SkimTypes()

    def one(leg: Leg) -> Any:
        matrix: Any = read_only(np.zeros((1, 1), dtype=np.float32))
        if (kind := types.codes.get(leg.name)) is not None:
            matrix = read_only(np.zeros((1, 1), dtype=kind)), read_only(np.zeros(1, dtype=np.float32))
        if types.pairs is None:
            return matrix
        ints = read_only(np.zeros(2, dtype=np.int64))
        if leg.name not in types.pairs:
            return (matrix,), ints
        dest, values = read_only(np.zeros(1, dtype=np.int32)), read_only(np.zeros(1, dtype=np.float32))
        return (matrix,), (ints, ints, dest, values)

    return tuple(one(leg) for leg in plan.legs)


def read_only(a: np.ndarray) -> np.ndarray:
    """`a`, closed to writing as a skim store's arrays are: Numba compiles for that too."""
    a.flags.writeable = False
    return a
