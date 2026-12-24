"""A model's logsum as a plan a backend can compile: the spec-to-plan half of the
compiled logsums.

A location model computes utilities for a mode choice logsum for every chooser and sampled zone. The
NumPy engine evaluates the mode model term by term on arrays of those pairs; a compiled
kernel loops over the pairs instead, reads each skim once and writes one logsum. This
module turns a spec into the plan such a kernel follows and makes the arrays it reads.
It knows nothing of Numba: `logsum_numba` turns a plan into a kernel, and another
backend (a GPU, say) would read the same plan and the same arrays.

Every value in a utility is sorted by what it varies with:

* row   : the chooser only (chooser columns, related tables, the origin zone, a
          parameter indexed by data). The NumPy engine evaluates these once per
          chooser, so text columns and parameter lookups stay there.
* zone  : the zone being computed only (dest.<column>). Evaluated once per zone.
* skim  : one cell of one matrix, for the pair's origin and destination.
* pair  : anything that mixes those. Only these are compiled.

The zone being computed is the pair's destination (`varies="dest"`, the plan of a location
model's tour mode logsum) or its origin (`varies="orig"`: the logsum from each drawn zone
back to the chooser's own destination, a trip destination model's return leg). With the
origin varying, orig.<column> and the chooser's origin column are the zone values, dest.
and the rest are row values, and each leg's two ends swap, so the kernel reads the matrix
along the chooser's fixed zone; the arithmetic is the same.

The plan keeps the NumPy engine's order of work (terms in spec order, the same sums for
the nests), so a kernel gives the engine's logsums to rounding.

Not planned (the engine then computes utilities for the model with NumPy): a model with
alternatives_from, a sample or logsums of its own, legs through a third zone (dp., ov.
and the like), alt. columns, and text that a pair-level expression would have to read.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field
from collections.abc import Mapping
from typing import Any, NoReturn

import numpy as np
import polars as pl

from .errors import DataError
from .data import CodedMatrix, DataContext
from .expressions import BINARY, BOOLEAN, COMPARE, FUNCTIONS, UNARY, Op
from .spec import ChoiceModel, Ref, _index_nodes, _is_param_leaf, split_period

# The skim legs a kernel reads: namespace -> (from, to, period). An end is "alt", the zone
# being computed (a logsum's pair, a model's alternative), or the name of a chooser's zone
# column in the spec's od: (orig, primary, via, dest). The period is the od: key that
# names it, period (outbound) or back_period (return).
ALT_END = "alt"
LEGS = {
    "od": ("orig", ALT_END, "period"),
    "do": (ALT_END, "orig", "back_period"),
    "od_back": ("orig", ALT_END, "back_period"),
    "do_out": (ALT_END, "orig", "period"),
}
_NOT_ROW = {"alt", "logsum", "dp", "ov", "vd", "dv", "vo"}

CONST, ROW, ZONE, PAIR = "const", "row", "zone", "pair"
GIVEN = "given"  # a leaf only the engine can work out (utility_plan lifts these into givens)

Value = tuple  # ("const", 1.0) | ("row", k) | ("zone", k) | ("skim", k) | ("coef", k) | (op, *values)


class NotPlanned(Exception):
    """The model uses something a logsum plan does not cover."""


@dataclass(frozen=True)
class Leg:
    """One skim a kernel reads for each pair."""

    name: str
    frm: str  # an end of the leg: ALT_END or the name of a chooser's zone column (orig, primary, via, dest)
    to: str
    period: str  # the od: key that names its period: period or back_period
    partial: bool = False  # an end may have no zone (a tour with no park and ride lot): the value is NaN
    pinned: str | None = None  # a period the skim is fixed to (od.CAR_TIME__MD), whatever the chooser's periods are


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
    varies: str = "dest"  # the od: end the zone being computed takes: dest, or orig for a logsum from the zone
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
    skims: tuple  # for each leg, its matrix, or a coded one's (codes, values) (`leg_arrays`)


class _Values:
    """What a plan's planner does with an expression, whatever the plan is for: sort each
    sub-expression by what it varies with, and write it as a value. A subclass says which
    names are rows, which are per alternative and which are skims."""

    ALT = ZONE  # the kind of a value that varies with the alternative only

    def __init__(self, spec: ChoiceModel, rows: list[ast.AST], alts: list[ast.AST], coefs: list[str]):
        self.spec = spec
        self._rows, self._alts, self.coefs = rows, alts, coefs  # the plan's own lists, filled as values are found
        self._row: dict[int, int] = {}
        self._alt: dict[int, int] = {}
        self._shaped: dict[int, int] = {}  # id of a tree -> its shape
        self._shapes: dict[tuple, int] = {}
        self._coef: dict[str, int] = {}
        self._given: dict[int, int] = {}
        self._givens: list[ast.AST] = []  # the plan's own list, when it has givens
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
            return ("row", self._slot(self._row, self._rows, node))
        if kind == self.ALT:
            return (self.ALT, self._slot(self._alt, self._alts, node))
        if kind == GIVEN:
            return self._lift(node)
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

    NOT_READ = "not read by a kernel"

    def _lift(self, node: ast.AST) -> Value:
        """node as a value the engine works out for each chooser and column ("given")."""
        return ("given", self._slot(self._given, self._givens, node))

    def _skim(self, node: ast.Attribute) -> Value:
        raise NotImplementedError

    def _scalar(self, op: Op, args: list[Value], node: ast.AST) -> Value:
        """An operation as a value. An operation on any number of values is applied to
        them pairwise, left to right, as the engine does; one the registry writes in
        others (clip) is written in them."""
        if not op.takes(len(args)):
            self._refuse(node, f"{op.name} takes {op.args} values")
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
            if not isinstance(right, ast.List) or not right.elts:
                raise NotPlanned("in needs a list of numbers")
            same = [(COMPARE[ast.Eq].name, self.value(left), ("const", self._number(e))) for e in right.elts]
            hit: Value = same[0] if len(same) == 1 else (BOOLEAN[ast.Or].name, *same)
            return hit if isinstance(op, ast.In) else (UNARY[ast.Not].name, hit)
        return self._scalar(COMPARE[type(op)], [self.value(left), self.value(right)], left)

    def _number(self, node: ast.AST) -> float:
        value = node.value if isinstance(node, ast.Constant) else None
        if isinstance(value, bool) or (isinstance(value, (int, float)) and not isinstance(value, bool)):
            return float(value)
        return self._refuse(node, self.TEXT)

    TEXT = "text in a value that differs by origin and destination"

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
            self._coef[name] = len(self.coefs)
            self.coefs.append(name)
        return self._coef[name]


class _Planner(_Values):
    """The plan of a model with named alternatives: a logsum for each pair of chooser and zone."""

    def __init__(self, spec: ChoiceModel, varies: str = "dest"):
        dest = spec.od.get("dest")
        if dest is not None and not (isinstance(dest, Ref) and dest.ns == "chooser"):
            raise NotPlanned("od.dest is not a chooser column")
        orig = spec.od.get("orig")
        if varies == "orig" and not (isinstance(orig, Ref) and orig.ns == "chooser"):
            raise NotPlanned("od.orig is not a chooser column")
        self.dest = dest  # None for a model with no od: (stop frequency): it computes no pair of zones
        self.varies = varies
        zone_ref = orig if varies == "orig" else dest
        self.zone_column = zone_ref.name if isinstance(zone_ref, Ref) else None  # the chooser column the zone replaces
        self.plan = LogsumPlan(spec.name, varies)
        super().__init__(spec, self.plan.rows, self.plan.zones, self.plan.coefs)
        self._leg: dict[Leg, int] = {}

    NOT_READ = "not read by a logsum kernel"

    def _attribute_kind(self, node: ast.Attribute, ns: str) -> str:
        if ns in LEGS and (self.dest is None or self.spec.od.get("orig") is None):
            self._refuse(node, "the model's od: has no orig and dest")
        if ns == "dest" and self.dest is None:
            self._refuse(node, "the model's od: has no dest")
        if ns in LEGS:
            return PAIR
        if ns == self.varies or (ns == "chooser" and node.attr == self.zone_column):
            return ZONE
        if ns in _NOT_ROW:
            self._refuse(node, "not read by a logsum kernel")
        return ROW

    def _skim(self, node: ast.Attribute) -> Value:
        assert isinstance(node.value, ast.Name)
        frm, to, period = LEGS[node.value.id]
        if self.varies == "orig":  # "orig" now names the chooser's fixed zone (its dest) and ALT the varying origin
            swap = {"orig": ALT_END, ALT_END: "orig"}
            frm, to = swap.get(frm, frm), swap.get(to, to)
        name, pinned = split_period(node.attr)
        leg = Leg(name, frm, to, period, pinned=pinned)
        if leg not in self._leg:
            self._leg[leg] = len(self.plan.legs)
            self.plan.legs.append(leg)
        return ("skim", self._leg[leg])

    # ---- the model -------------------------------------------------------
    def build(self) -> LogsumPlan:
        spec, plan = self.spec, self.plan
        if spec.alternatives_from or spec.sample or spec.logsums or spec.shadow_pricing or spec.sequence:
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
        if (
            any(leg.period == "back_period" and not leg.pinned for leg in plan.legs)
            and spec.od.get("back_period") is None
        ):
            raise NotPlanned("a return leg needs od.back_period")
        plan.index_refs = _index_refs(spec, plan.coefs)
        return plan


# A model chosen from has a kernel for its utilities from this much work for each chooser: its terms (every
# alternative's, added up) and two for each skim it reads. Measured on 50,000 households of the MTC starter
# project: tour and trip mode choice (700 and 696) and stop frequency (956) run 24%, 31% and 25% quicker;
# joint tour frequency (405), mandatory tour frequency (156), auto ownership (116) and the other plain
# choices (8 to 164) no quicker at all, for 4 to 10 s of compiling each.
ROW_KERNEL_MIN_WORK = 500


def worth_a_row_kernel(plan: LogsumPlan) -> bool:
    """Whether the utilities of a model chosen from are worth a compiled kernel: a model with a few
    dozen terms takes NumPy a pass over the choosers for each, which a kernel does not save. How
    many choosers a bind holds is the engine's to judge."""
    return sum(len(alt.terms) for alt in plan.alternatives) + 2 * len(plan.legs) >= ROW_KERNEL_MIN_WORK


def _index_refs(spec: ChoiceModel, coefs: list[str]) -> tuple[Ref, ...]:
    """The data the coefficients are indexed by."""
    refs: set[Ref] = set()
    for name in coefs:
        refs |= spec.effective[name].refs
    return tuple(sorted(refs, key=str))


def plan_logsums(spec: ChoiceModel, varies: str = "dest") -> LogsumPlan:
    """The plan of spec's logsum for a zone that takes the od: end `varies` (dest, or orig),
    or NotPlanned with the reason."""
    return _Planner(spec, varies).build()


def varies_for(sub: ChoiceModel, given: dict, id_column: str | None = None) -> str | None:
    """ "orig" when a parent's logsum_inputs `given` for sub-model `sub` set only the sub-model's
    origin column to the zone being computed (alt.<id_column>), so its logsum from each zone is
    planned with the origin varying; else None. Without id_column any alternatives column fits."""
    orig = sub.od.get("orig")
    if not (isinstance(orig, Ref) and orig.ns == "chooser" and set(given) == {orig.name}):
        return None
    ref = given[orig.name]
    if isinstance(ref, Ref) and ref.ns == "alt" and (id_column is None or ref.name == id_column):
        return "orig"
    return None


# ---------------------------------------------------------------- the arrays
def by_columns(n: int, columns: Any, width: int) -> np.ndarray:
    """The (n, width) array, in C order, whose column k is the kth array of `columns`. Each is written
    as a row of the transpose and the whole transposed once, which takes a third of the time of writing
    them into strided columns."""
    transposed = np.empty((width, n))
    for k, column in enumerate(columns):
        transposed[k] = column
    return np.ascontiguousarray(transposed.T)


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
    from .engine import BoundModel

    spec: ChoiceModel = compiled.spec
    varying = spec.od.get(plan.varies)
    if varying is None:
        raise NotPlanned("a logsum over zones needs od.dest")
    zone_ids = np.asarray(zone_ids)
    choosers = choosers.with_columns(pl.lit(zone_ids[0]).alias(varying.name))  # no row value reads it
    problems = ctx.check(choosers, spec.requires(), set(compiled.submodels))
    if problems:
        raise DataError(f"{spec.name}: data does not meet the spec:\n  " + "\n  ".join(problems))
    bound = BoundModel(compiled, ctx, choosers, build=False, unit=unit)
    return _parts(plan, bound, row, zone_ids, zone)


def own_inputs(plan: LogsumPlan, bound: Any) -> list[tuple[np.ndarray, LogsumInputs]]:
    """The arrays for the choosers of `bound` (a bind of the plan's model, or
    `BoundModel(..., build=False)`), each at its own od.dest, as `inputs` makes them for a
    model that is chosen from, not computed per zone. A model with no od: has no zone: its
    plan reads no skim and no zone value. The pairs are the choosers, in order."""
    assert plan.varies == "dest"
    dest = bound.spec.od.get("dest")
    if dest is None:
        return _parts(plan, bound, np.arange(bound.n), np.zeros(1, dtype=np.int64), np.zeros(bound.n, dtype=np.int64))
    column = bound.choosers[dest.name]
    if column.null_count():
        raise NotPlanned(f"{dest.name} has no zone for some choosers")
    zone_ids, zone = np.unique(column.to_numpy(), return_inverse=True)
    return _parts(plan, bound, np.arange(bound.n), zone_ids, zone.ravel())


def _parts(
    plan: LogsumPlan, bound: Any, row: np.ndarray, zone_ids: np.ndarray, zone: np.ndarray
) -> list[tuple[np.ndarray, LogsumInputs]]:
    from .engine import BoundModel
    from .twozone import TwoZoneSkims

    compiled, ctx, unit = bound.compiled, bound.ctx, bound.unit
    spec: ChoiceModel = compiled.spec
    skims = ctx.skims
    if isinstance(skims, TwoZoneSkims) or (plan.legs and skims is None):
        raise NotPlanned("the skims are not whole matrices")
    n, varying = bound.n, spec.od.get(plan.varies)

    row_values = by_columns(n, (_as_floats(bound._eval(tree, False), n, tree) for tree in plan.rows), len(plan.rows))

    zone_values = np.empty((len(zone_ids), len(plan.zones)))
    if plan.zones:
        assert varying is not None  # a plan with zone values reads them, which the planner refuses without od.dest
        at_zones = bound.choosers[np.zeros(len(zone_ids), dtype=np.int64)].with_columns(
            pl.Series(varying.name, zone_ids)
        )
        by_zone = BoundModel(compiled, ctx, at_zones, build=False, unit=unit)
        for k, tree in enumerate(plan.zones):
            zone_values[:, k] = _as_floats(by_zone._eval(tree, False), len(zone_ids), tree)

    group, coefs = coefficient_rows(compiled, ctx, bound, plan.index_refs, plan.coefs, unit)

    if skims is not None and plan.legs:
        fixed = bound._od("dest" if plan.varies == "orig" else "orig")  # the chooser's own end of each pair
        orig, dest_pos = skims.positions(fixed), skims.positions(zone_ids)
    else:
        orig, dest_pos = np.zeros(n, dtype=np.int64), np.zeros(len(zone_ids), dtype=np.int64)
    combo, matrices = period_sets(plan.legs, bound, skims)

    def one(rows: np.ndarray, zones: np.ndarray, c: int) -> LogsumInputs:
        ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)
        return LogsumInputs(
            ints(rows),
            ints(zones),
            ints(orig),
            ints(dest_pos),
            ints(group),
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


# the most combinations of the data a model's coefficients are indexed by that a model keeps rows for
COEF_ROWS_KEPT = 4096


def coefficient_rows(
    compiled: Any, ctx: DataContext, bound: Any, refs: tuple[Ref, ...], names: list[str], unit: str | None
) -> tuple[np.ndarray, np.ndarray]:
    """(each chooser's row of coefs, coefs): the effective coefficients `names` of `compiled`
    differ only with the data `refs` they are indexed by, so there is one row for each
    combination of it among the choosers of `bound`. A combination's row is worked out once
    and kept on the model, for the chunks of choosers that follow: a chunk only works out the
    combinations it has that no earlier chunk did. The nest scales of a new row are checked."""
    from .engine import BoundModel, check_nest_scales

    factors = [bound._factor(ref) for ref in refs]
    code = np.zeros(bound.n, dtype=np.int64)
    for labels, codes in factors:
        code = code * len(labels) + codes
    _, first, group = np.unique(code, return_index=True, return_inverse=True)
    keys = [tuple(str(labels[codes[i]]) for labels, codes in factors) for i in first.tolist()]
    kept = compiled._coef_rows.setdefault((tuple(names), refs, unit), {})
    new = [j for j, key in enumerate(keys) if key not in kept]
    if new:
        one_each = BoundModel(compiled, ctx, bound.choosers[first[new]], build=False, unit=unit)
        rows = np.empty((len(new), len(names)))
        for k, name in enumerate(names):
            rows[:, k] = one_each._coef(name)
        check_nest_scales(compiled.spec, {nest.scale: one_each._coef(nest.scale) for nest in compiled.spec.nests})
        for r, j in enumerate(new):
            if len(kept) < COEF_ROWS_KEPT:
                kept[keys[j]] = rows[r]
        by_new = dict(zip(new, rows))
        coefs = np.stack([by_new[j] if j in by_new else kept[key] for j, key in enumerate(keys)])
    elif keys:
        coefs = np.stack([kept[key] for key in keys])
    else:
        coefs = np.empty((0, len(names)))
    return group.ravel(), coefs


def period_sets(
    legs: list[Leg], bound: Any, skims: Any, transposed: Callable[[Leg], bool] | None = None
) -> tuple[np.ndarray, Callable[[int], tuple[np.ndarray, ...]]]:
    """(each chooser's combination of periods, the legs' matrices for a combination): a
    kernel reads one matrix for each leg, so it runs once for each combination of the
    outbound and return periods that the choosers have. A leg that `transposed` names is
    given as its transpose (`Skims.transposed`), for a kernel that reads it by its second
    zone first."""
    free = [
        leg for leg in legs if not leg.pinned
    ]  # a leg fixed to a period (od.X__MD) never changes with the choosers'
    out_period = bound._od("period") if any(leg.period != "back_period" for leg in free) else None
    back_period = bound._od("back_period") if any(leg.period == "back_period" for leg in free) else None
    combo = np.zeros(bound.n, dtype=np.int64)
    if out_period is not None:
        combo = out_period.codes.astype(np.int64)
    if back_period is not None:
        combo = combo * len(back_period.labels) + back_period.codes
    n_back = 1 if back_period is None else len(back_period.labels)

    def matrices(c: int) -> tuple[np.ndarray, ...]:
        assert skims is not None
        out = back = ""
        if out_period is not None:
            out = back = str(out_period.labels[c // n_back])
        if back_period is not None:
            back = str(back_period.labels[c % n_back])
        read = lambda leg: (  # noqa: E731
            skims.transposed if transposed is not None and transposed(leg) else skims.matrix
        )(leg.name, leg.pinned or (back if leg.period == "back_period" else out))
        return tuple(leg_arrays(read(leg)) for leg in legs)

    return combo, matrices


def leg_arrays(m: Any) -> Any:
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


def example_legs(plan: Any, coding: Mapping[str, str] | None = None) -> tuple:
    """The legs of the types a run gives a kernel of `plan` for a skim store: float32 matrices, and
    `coding` (skim name -> "uint8" or "uint16", as `SkimStore.coding` gives it) the coded ones."""

    def one(leg: Leg) -> Any:
        matrix = _readonly(np.zeros((1, 1), dtype=np.float32))
        kind = (coding or {}).get(leg.name)
        if kind is None:
            return matrix
        return _readonly(np.zeros((1, 1), dtype=kind)), _readonly(np.zeros(1, dtype=np.float32))

    return tuple(one(leg) for leg in plan.legs)


def _readonly(a: np.ndarray) -> np.ndarray:
    a.flags.writeable = False
    return a
