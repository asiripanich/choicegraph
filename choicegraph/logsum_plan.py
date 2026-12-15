"""A model's logsum as a plan a backend can compile: the spec-to-plan half of the
compiled logsums.

A location model scores a mode choice logsum for every chooser and sampled zone. The
NumPy engine evaluates the mode model term by term on arrays of those pairs; a compiled
kernel loops over the pairs instead, reads each skim once and writes one logsum. This
module turns a spec into the plan such a kernel follows and makes the arrays it reads.
It knows nothing of Numba: `logsum_numba` turns a plan into a kernel, and another
backend (a GPU, say) would read the same plan and the same arrays.

Every value in a utility is sorted by what it varies with:

* row   : the chooser only (chooser columns, related tables, the origin zone, a
          parameter indexed by data). The NumPy engine evaluates these once per
          chooser, so text columns and parameter lookups stay there.
* zone  : the destination zone only (dest.<column>). Evaluated once per zone.
* skim  : one cell of one matrix, for the pair's origin and destination.
* pair  : anything that mixes those. Only these are compiled.

The plan keeps the NumPy engine's order of work (terms in spec order, the same sums for
the nests), so a kernel gives the engine's logsums to rounding.

Not planned (the engine then scores the model with NumPy): a model with
alternatives_from, a sample or logsums of its own, legs through a third zone (dp., ov.
and the like), alt. columns, and text that a pair-level expression would have to read.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from .data import DataContext, DataError
from .expressions import BINARY, BOOLEAN, COMPARE, FUNCTIONS, UNARY, Op
from .spec import ChoiceModel, Ref, _index_nodes, _is_param_leaf

# legs a kernel reads: namespace -> (from the origin to the destination?, at the return period?)
LEGS = {"od": (True, False), "do": (False, True), "od_back": (True, True), "do_out": (False, False)}
_NOT_ROW = {"alt", "logsum", "dp", "ov", "vd", "dv", "vo"}

CONST, ROW, ZONE, PAIR = "const", "row", "zone", "pair"

Value = tuple  # ("const", 1.0) | ("row", k) | ("zone", k) | ("skim", k) | ("coef", k) | (op, *values)


class NotPlanned(Exception):
    """The model uses something a logsum plan does not cover."""


@dataclass(frozen=True)
class Leg:
    """One skim a kernel reads for each pair."""

    name: str
    outbound: bool  # origin -> destination; else destination -> origin
    back: bool  # at od.back_period; else at od.period


@dataclass(frozen=True)
class AltPlan:
    name: str
    available: Value | None
    terms: tuple[tuple[int | None, Value], ...]  # (coefficient or None for 1, value), in spec order


@dataclass(frozen=True)
class NestPlan:
    scale: int  # coefficient
    members: tuple[tuple[str, int], ...]  # ("alt", index) or ("nest", index)


@dataclass
class LogsumPlan:
    """What a backend compiles, and what `inputs` evaluates for it."""

    model: str
    rows: list[ast.AST] = field(default_factory=list)  # one value per chooser
    zones: list[ast.AST] = field(default_factory=list)  # one value per destination zone
    legs: list[Leg] = field(default_factory=list)
    coefs: list[str] = field(default_factory=list)  # keys of the spec's effective coefficients
    alternatives: list[AltPlan] = field(default_factory=list)
    nests: list[NestPlan] = field(default_factory=list)
    root: tuple[tuple[str, int], ...] = ()  # what the root sums, in the engine's order
    index_refs: tuple[Ref, ...] = ()  # the data the coefficients are indexed by


@dataclass
class LogsumInputs:
    """The arrays one kernel call reads. Pair q is chooser row[q] at zone zone[q]."""

    row: np.ndarray  # (pairs,) the chooser of each pair
    zone: np.ndarray  # (pairs,) its destination, as a row of the zone arrays
    orig: np.ndarray  # (choosers,) origin position in the skims
    dest: np.ndarray  # (zones,) destination position in the skims
    group: np.ndarray  # (choosers,) row of coefs
    row_values: np.ndarray  # (choosers, len(plan.rows))
    zone_values: np.ndarray  # (zones, len(plan.zones))
    coefs: np.ndarray  # (groups, len(plan.coefs))
    skims: tuple[np.ndarray, ...]  # one matrix per leg


class _Planner:
    def __init__(self, spec: ChoiceModel):
        self.spec = spec
        dest = spec.od.get("dest")
        if not (isinstance(dest, Ref) and dest.ns == "chooser"):
            raise NotPlanned("od.dest is not a chooser column")
        self.dest = dest
        self.plan = LogsumPlan(spec.name)
        self._row: dict[str, int] = {}
        self._zone: dict[str, int] = {}
        self._leg: dict[Leg, int] = {}
        self._coef: dict[str, int] = {}
        self._kind: dict[int, str] = {}
        self._value: dict[int, Value] = {}
        self._keep: list[ast.AST] = []  # trees whose id() is a key above

    # ---- what a tree varies with ---------------------------------------
    def kind(self, node: ast.AST) -> str:
        key = id(node)
        if key not in self._kind:
            self._keep.append(node)
            self._kind[key] = self._kind_of(node)
        return self._kind[key]

    def _kind_of(self, node: ast.AST) -> str:
        if isinstance(node, (ast.Constant, ast.List)):
            return CONST
        if _is_param_leaf(node):  # the engine looks it up, once per chooser
            if any(self.kind(i) not in (CONST, ROW) for i in _index_nodes(node)):
                raise NotPlanned(f"{ast.unparse(node)}: a parameter indexed by the destination")
            return ROW
        if isinstance(node, ast.Subscript):
            raise NotPlanned(f"{ast.unparse(node)}: not a parameter")
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            ns = node.value.id
            if ns in LEGS:
                return PAIR
            if ns == "dest" or (ns == "chooser" and node.attr == self.dest.name):
                return ZONE
            if ns in _NOT_ROW:
                raise NotPlanned(f"{ns}.{node.attr}: not read by a logsum kernel")
            return ROW
        if isinstance(node, ast.Call):
            children = list(node.args)
        elif isinstance(node, ast.Compare):
            children = [node.left, *node.comparators]
        else:
            children = [c for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr)]
        kinds = {self.kind(c) for c in children} - {CONST}
        if not kinds:
            return CONST
        return kinds.pop() if len(kinds) == 1 else PAIR

    # ---- trees to values -----------------------------------------------
    def value(self, node: ast.AST) -> Value:
        key = id(node)
        if key not in self._value:
            self._value[key] = self._value_of(node)
        return self._value[key]

    def _value_of(self, node: ast.AST) -> Value:
        kind = self.kind(node)
        if isinstance(node, ast.Constant):
            return ("const", _number(node))
        if kind == ROW:
            return ("row", self._slot(self._row, self.plan.rows, node))
        if kind == ZONE:
            return ("zone", self._slot(self._zone, self.plan.zones, node))
        v = self.value
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            outbound, back = LEGS[node.value.id]
            leg = Leg(node.attr, outbound, back)
            if leg not in self._leg:
                self._leg[leg] = len(self.plan.legs)
                self.plan.legs.append(leg)
            return ("skim", self._leg[leg])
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
        raise NotPlanned(f"{ast.unparse(node)}: not read by a logsum kernel")

    def _scalar(self, op: Op, args: list[Value], node: ast.AST) -> Value:
        """An operation as a value. An operation on any number of values is applied to
        them pairwise, left to right, as the engine does; one the registry writes in
        others (clip) is written in them."""
        if not op.takes(len(args)):
            raise NotPlanned(f"{ast.unparse(node)}: {op.name} takes {op.args} values")
        if op.lower is not None:
            return op.lower(*args, make=lambda name, *a: (name, *a))
        if op.scalar is None:
            raise NotPlanned(f"{ast.unparse(node)}: {op.name} has no form for a kernel")
        if op.args[1] is None and op.args[0] == 1:  # min and max
            out = args[0]
            for a in args[1:]:
                out = (op.name, out, a)
            return out
        return (op.name, *args)

    def _compare(self, op: ast.cmpop, left: ast.AST, right: ast.AST) -> Value:
        if isinstance(op, (ast.In, ast.NotIn)):
            if not isinstance(right, ast.List) or not right.elts:
                raise NotPlanned("in needs a list of numbers")
            same = [(COMPARE[ast.Eq].name, self.value(left), ("const", _number(e))) for e in right.elts]
            hit: Value = same[0] if len(same) == 1 else (BOOLEAN[ast.Or].name, *same)
            return hit if isinstance(op, ast.In) else (UNARY[ast.Not].name, hit)
        return self._scalar(COMPARE[type(op)], [self.value(left), self.value(right)], left)

    def _slot(self, index: dict[str, int], trees: list[ast.AST], node: ast.AST) -> int:
        key = ast.dump(node)  # trees that read alike have one value
        if key not in index:
            index[key] = len(trees)
            trees.append(node)
        return index[key]

    def coef(self, name: str) -> int:
        if name not in self._coef:
            self._coef[name] = len(self.plan.coefs)
            self.plan.coefs.append(name)
        return self._coef[name]

    # ---- the model -------------------------------------------------------
    def build(self) -> LogsumPlan:
        spec, plan = self.spec, self.plan
        if spec.alternatives_from or spec.sample or spec.logsums or spec.shadow_price or spec.sequence:
            raise NotPlanned("a model with named alternatives and no sample or logsums of its own")
        if spec.kind == "probabilities":
            raise NotPlanned("a model with probabilities has no utilities")
        for alt in spec.alternatives:
            terms = tuple((None if t.coef is None else self.coef(t.coef), self.value(t.expr.tree)) for t in alt.terms)
            available = None if alt.available is None else self.value(alt.available.tree)
            plan.alternatives.append(AltPlan(alt.name, available, terms))
        names = {a.name: ("alt", j) for j, a in enumerate(spec.alternatives)}
        names.update({n.name: ("nest", k) for k, n in enumerate(spec.nests)})
        for nest in spec.nests:
            plan.nests.append(NestPlan(self.coef(nest.scale), tuple(names[m] for m in nest.members)))
        nested = {m for n in spec.nests for m in n.members}
        order = [a.name for a in spec.alternatives] + [n.name for n in spec.nests]
        plan.root = tuple(names[m] for m in order if m not in nested)
        if any(leg.back for leg in plan.legs) and spec.od.get("back_period") is None:
            raise NotPlanned("a return leg needs od.back_period")
        refs: set[Ref] = set()
        for name in plan.coefs:
            refs |= spec.effective[name].refs
        plan.index_refs = tuple(sorted(refs, key=str))
        return plan


def _number(node: ast.AST) -> float:
    value = node.value if isinstance(node, ast.Constant) else None
    if isinstance(value, bool) or (isinstance(value, (int, float)) and not isinstance(value, bool)):
        return float(value)
    raise NotPlanned(f"{ast.unparse(node)}: text in a value that differs by origin and destination")


def plan_logsums(spec: ChoiceModel) -> LogsumPlan:
    """The plan of spec's logsum, or NotPlanned with the reason."""
    return _Planner(spec).build()


# ---------------------------------------------------------------- the arrays
def _as_floats(value: Any, n: int, tree: ast.AST) -> np.ndarray:
    a = np.asarray(value)
    if a.dtype.kind not in "biuf":
        # `not` or `where` over a column with nulls gives objects holding numbers; a null
        # itself has no number (NumPy reads it as false, a float conversion as nan)
        try:
            if a.dtype.kind != "O" or np.equal(a, np.array(None, dtype=object)).any():
                raise ValueError
            a = a.astype(float)
        except (TypeError, ValueError):
            raise NotPlanned(f"{ast.unparse(tree)}: not a number") from None
    return np.broadcast_to(a.astype(float), (n,))


def inputs(
    plan: LogsumPlan,
    compiled: Any,
    ctx: DataContext,
    choosers: pl.DataFrame,
    row: np.ndarray,
    zone_ids: np.ndarray,
    zone: np.ndarray,
    unit: str | None = None,
) -> list[tuple[np.ndarray, LogsumInputs]]:
    """The arrays for the pairs (choosers[row[q]], zone_ids[zone[q]]): one set for each
    combination of periods among them, with the pairs it covers (positions in row).

    Raises NotPlanned when a value turns out to be text, or the skims are not plain
    matrices (two zone levels)."""
    from .engine import BoundModel, check_nest_scales
    from .twozone import TwoZoneSkims

    spec: ChoiceModel = compiled.spec
    skims = ctx.skims
    if isinstance(skims, TwoZoneSkims) or (plan.legs and skims is None):
        raise NotPlanned("the skims are not whole matrices")
    n, zone_ids, dest = choosers.height, np.asarray(zone_ids), spec.od["dest"]
    choosers = choosers.with_columns(pl.lit(zone_ids[0]).alias(dest.name))  # no row value reads it
    problems = ctx.check(choosers, spec.requires(), set(compiled.submodels))
    if problems:
        raise DataError(f"{spec.name}: data does not meet the spec:\n  " + "\n  ".join(problems))
    bound = BoundModel(compiled, ctx, choosers, build=False, unit=unit)

    row_values = np.empty((n, len(plan.rows)))
    for k, tree in enumerate(plan.rows):
        row_values[:, k] = _as_floats(bound._eval(tree, False), n, tree)

    at_zones = choosers[np.zeros(len(zone_ids), dtype=np.int64)].with_columns(pl.Series(dest.name, zone_ids))
    by_zone = BoundModel(compiled, ctx, at_zones, build=False, unit=unit)
    zone_values = np.empty((len(zone_ids), len(plan.zones)))
    for k, tree in enumerate(plan.zones):
        zone_values[:, k] = _as_floats(by_zone._eval(tree, False), len(zone_ids), tree)

    # coefficients differ only with the data they are indexed by: one row for each combination
    code = np.zeros(n, dtype=np.int64)
    for ref in plan.index_refs:
        labels, codes = bound._factor(ref)
        code = code * len(labels) + codes
    _, first, group = np.unique(code, return_index=True, return_inverse=True)
    one_each = BoundModel(compiled, ctx, choosers[first], build=False, unit=unit)
    coefs = np.empty((len(first), len(plan.coefs)))
    for k, name in enumerate(plan.coefs):
        coefs[:, k] = one_each._coef(name)
    check_nest_scales(spec, {nest.scale: one_each._coef(nest.scale) for nest in spec.nests})

    if skims is not None and plan.legs:
        orig, dest_pos = skims.positions(bound._od("orig")), skims.positions(zone_ids)
    else:
        orig, dest_pos = np.zeros(n, dtype=np.int64), np.zeros(len(zone_ids), dtype=np.int64)
    out_period = bound._od("period") if plan.legs else None
    back_period = bound._od("back_period") if any(leg.back for leg in plan.legs) else None
    combo = np.zeros(n, dtype=np.int64)
    if out_period is not None:
        combo = out_period.codes.astype(np.int64)
    if back_period is not None:
        combo = combo * len(back_period.labels) + back_period.codes

    def matrices(c: int) -> tuple[np.ndarray, ...]:
        assert skims is not None and out_period is not None
        out = back = str(out_period.labels[c if back_period is None else c // len(back_period.labels)])
        if back_period is not None:
            back = str(back_period.labels[c % len(back_period.labels)])
        return _alike([np.asarray(skims.matrix(leg.name, back if leg.back else out)) for leg in plan.legs])

    def one(rows: np.ndarray, zones: np.ndarray, c: int) -> LogsumInputs:
        ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)
        return LogsumInputs(
            ints(rows),
            ints(zones),
            ints(orig),
            ints(dest_pos),
            ints(group.ravel()),
            row_values,
            zone_values,
            coefs,
            matrices(c) if plan.legs else (),
        )

    used = np.unique(combo)
    if len(used) == 1:
        return [(np.arange(len(row)), one(row, zone, int(used[0])))]
    of_pair = combo[row]
    parts = []
    for c in used.tolist():
        pairs = np.flatnonzero(of_pair == c)
        if len(pairs):
            parts.append((pairs, one(row[pairs], zone[pairs], c)))
    return parts


def _alike(matrices: list[np.ndarray]) -> tuple[np.ndarray, ...]:
    """The matrices as arrays of one type, which a kernel indexes without a copy: a skim
    store's are already (float32, read-only); anything else is copied to float64."""
    kinds = {(m.dtype, m.flags.c_contiguous, m.flags.writeable, m.ndim) for m in matrices}
    if len(kinds) == 1 and next(iter(kinds))[1] and next(iter(kinds))[3] == 2:
        return tuple(matrices)
    return tuple(np.ascontiguousarray(m, dtype=np.float64) for m in matrices)
