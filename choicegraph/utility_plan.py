"""The utilities of a model over an alternatives table as a plan a backend can compile.

`logsum_plan` plans the logsum of a model with named alternatives, for each pair of a
chooser and a zone. This module plans the other shape: a model with `alternatives_from:`
(destination models, scheduling, tour frequency, vehicle type) has one template
alternative whose terms hold for every row of the table, and what a backend must produce
is one utility and one availability for each chooser and each row. The NumPy engine
evaluates each term over choosers by alternatives; a kernel would loop over both instead
and write the three arrays `BoundModel._accumulate` returns (`fixed`, the linear part and
`avail`). Nothing here knows Numba, and nothing here is run by the engine yet: the plan,
the arrays a kernel would read and a reference evaluator in the tests come first, so the
plan is tested before any kernel exists.

Every value is sorted by what it varies with, as in `logsum_plan`:

* row   : the chooser only (chooser columns, related tables, the origin's zone values, a
          parameter indexed by data, a leg between two of the chooser's own zones). The
          NumPy engine evaluates these once per chooser.
* alt   : the alternative only (`alt.X`, `dest.X`). Evaluated once per row of the table.
* skim  : one cell of one matrix between two zones, each the chooser's origin, one of its
          other zone columns (`od.primary`, `od.via`) or the alternative.
* pair  : anything that mixes those. Only these are compiled.

A sub-expression of row and alternative values only, with enough operations to pay (the
size term of a destination model: a coefficient looked up by the chooser's purpose times each
size column of the zone, summed and logged), is a seventh kind, ("table", k): a kernel works it
out once for each distinct combination of the row values it reads and each zone, and reads it
as TB[k][code[i]][t]. `plan.tables` holds those sub-expressions.

A value of the plan is ("const", x), ("row", k), ("alt", k), ("skim", k), ("coef", k) or
(operation, *values). A sub-expression the plan cannot read is a sixth kind,
("given", k): an array of choosers by alternatives the engine works out in NumPy and the
kernel reads as G[k][i - base, c]. `plan.givens` holds those trees, each the smallest
sub-expression that cannot be read: a sub-model's `logsum.X`, a timetable feature
(`tt.X`), a comparison of text. The expression around a given stays in the kernel. A
given is worked out a block of choosers at a time (`Givens`), so the arrays the kernel
reads stay small.

Whether a model holds every row of the table or only the rows each chooser drew is not in
the plan: the alternative in column c of chooser i is row `drawn[i, c]` of the table when
the bind has `BoundModel.drawn`, and row c otherwise.

Text is a given when a comparison shows it: a string in a comparison with a value that
varies with both choosers and alternatives, or, where only the data shows it (a chooser
column compared with an alternatives column, both text), the comparison of the two values
the data named (`text=` of `plan_utilities`; `TextValue` says which). What a plan still
refuses, with the text of the sub-expression, is a model-level feature (nests, probabilities,
a missing `od:` key, two zone skims), a parameter inside a given, a function with no
`scalar` form in `expressions.py`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np

from .logsum_plan import (
    ALT_END,
    GIVEN,
    LEGS,
    PAIR,
    ROW,
    Leg,
    NotPlanned,
    Value,
    _as_floats,
    _index_refs,
    _Values,
    by_columns,
    coefficient_rows,
    period_sets,
)
from .spec import ALT, PARAM, VIA_NS, ChoiceModel, Ref, split_period

ALT_KIND = "alt"  # the kind and the tag of a value per row of the alternatives table
TABLE_KIND = "table"  # the tag of a value read from a table of (distinct row values) by (table rows)
MIN_TABLE_OPS = 5  # operations a sub-expression needs before a table read pays for itself
GIVEN_NS = ("logsum", "tt")  # a sub-model's logsum and a timetable feature: worked out by the engine
Slot = tuple[str, int]  # ("row", k) or ("alt", k): a value of the plan


def reads_a_column(leg: Leg) -> bool:
    """Whether a kernel reads the leg's matrix down a column: from each alternative to a
    zone of the chooser's, so that the alternative is the row index. Such a leg is given as
    the transposed matrix (`Skims.transposed`) and read along a row."""
    return leg.frm == ALT_END and leg.to != ALT_END


@dataclass
class UtilityPlan:
    """What a backend compiles, and what `utility_data` evaluates for it."""

    model: str
    rows: list[ast.AST] = field(default_factory=list)  # one value per chooser
    alts: list[ast.AST] = field(default_factory=list)  # one value per row of the alternatives table
    givens: list[ast.AST] = field(default_factory=list)  # one value per chooser and column, from NumPy
    ends: list[str] = field(default_factory=list)  # the chooser's zone columns the legs start or end at (od: keys)
    legs: list[Leg] = field(default_factory=list)
    # sub-expressions of row and alternative values only (no skim, coefficient or given): worked out once for
    # each distinct combination of the row values they read and each row of the table, and read as ("table", k)
    tables: list[Value] = field(default_factory=list)
    coefs: list[str] = field(default_factory=list)  # keys of the spec's effective coefficients
    available: Value | None = None
    terms: tuple[tuple[int | None, Value], ...] = ()  # (coefficient or None for 1, value), in spec order
    # the chooser columns a coefficient is looked up by (p.b[chooser.purpose]); they choose the row of
    # `coefs` for each chooser (UtilityCoefs.group) and a kernel never reads them
    index_refs: tuple[Ref, ...] = ()
    # parameter name -> the row and alternative values that read it inside an expression, so a
    # caller that changes the parameter refreshes only these (a coefficient is in `coefs`)
    param_slots: dict[str, tuple[Slot, ...]] = field(default_factory=dict)


@dataclass
class UtilityPart:
    """The choosers that share one combination of periods, and the matrices of their legs."""

    rows: np.ndarray  # (m,) positions in the choosers
    skims: tuple  # for each leg, its matrix or a coded one's (codes, values) (`logsum_plan.leg_arrays`), read where they are (a skim store's memory maps)


GIVEN_BLOCK_BYTES = 64 << 20  # the givens of one block of choosers hold at most this much


class Givens:
    """The plan's givens for the choosers of one bind: for each given, the engine's value for
    every chooser and column, as float64. A sub-model's logsum is an array the bind holds
    already, so it is read from there; the others (a timetable feature, a comparison of
    text) are worked out a block of choosers at a time, so a model with many of them never
    holds more than `GIVEN_BLOCK_BYTES` of them at once."""

    def __init__(self, plan: UtilityPlan, bound):
        self.trees, self.bound = plan.givens, bound
        self.whole = [self._is_logsum(t) for t in self.trees]  # kept by the bind: its own array
        held = sum(1 for w in self.whole if not w)
        # choosers in a block: held float64 arrays of block x columns stay under the limit
        self.block_rows = max(1, GIVEN_BLOCK_BYTES // (8 * max(bound.J, 1) * max(held, 1)))

    @staticmethod
    def _is_logsum(tree: ast.AST) -> bool:
        return isinstance(tree, ast.Attribute) and isinstance(tree.value, ast.Name) and tree.value.id == "logsum"

    def __len__(self) -> int:
        return len(self.trees)

    def block(self, first: int, last: int) -> tuple[np.ndarray, ...]:
        """The givens of choosers first..last, each (last - first, columns)."""
        bound, out = self.bound, []
        view = None
        for tree, whole in zip(self.trees, self.whole):
            if whole:
                value = self._floats(bound._eval(tree, True), bound.n, tree)[first:last]
            else:
                view = view or bound._rows(first, last)
                value = self._floats(view._eval(tree, True), last - first, tree)
            value = np.ascontiguousarray(value)
            if value.flags.writeable:  # one type for Numba: a slice of the bind's own array is read-only too
                value = value.view()
                value.flags.writeable = False
            out.append(value)
        return tuple(out)

    def _floats(self, value: Any, n: int, tree: ast.AST) -> np.ndarray:
        try:
            return np.broadcast_to(np.asarray(value).astype(float, copy=False), (n, self.bound.J))
        except (TypeError, ValueError):
            raise NotPlanned(f"{ast.unparse(tree)}: not a number") from None


@dataclass
class UtilityData:
    """Everything a kernel reads but the coefficients: what a caller keeps when only the
    coefficients change. Chooser i, column c is the alternative at row `drawn[i, c]` of
    the table, or row c with no `drawn`."""

    row_values: np.ndarray  # (choosers, len(plan.rows))
    alt_values: np.ndarray  # (table rows, len(plan.alts))
    alt_pos: np.ndarray  # (table rows,) position of each alternative's zone in the skims
    ends: np.ndarray  # (choosers, len(plan.ends)) position in the skims of each end, -1 for no zone
    drawn: np.ndarray | None  # (choosers, columns) table row of each column, None for every row
    parts: list[UtilityPart]
    givens: Givens | None = None  # the plan's givens, worked out as the kernel asks for a block


@dataclass
class UtilityCoefs:
    """The coefficients: `coefs[group[i], k]` is coefficient `plan.coefs[k]` for chooser i."""

    group: np.ndarray  # (choosers,) row of coefs
    coefs: np.ndarray  # (groups, len(plan.coefs))


@dataclass
class UtilityInputs:
    data: UtilityData
    coefs: UtilityCoefs


class _UtilityPlanner(_Values):
    ALT = ALT_KIND
    NOT_READ = "not read by a utility kernel"

    def __init__(self, spec: ChoiceModel, text: frozenset[str] = frozenset()):
        self.plan = UtilityPlan(spec.name)
        super().__init__(spec, self.plan.rows, self.plan.alts, self.plan.coefs)
        self._givens = self.plan.givens
        self._leg: dict[Leg, int] = {}
        self._text = text  # ast.dump of the values the data showed to be text

    # ---- text -----------------------------------------------------------------
    def _compare(self, op: ast.cmpop, left: ast.AST, right: ast.AST) -> Value:
        """A comparison of text is a given: NumPy compares, the kernel reads the answer."""
        operands = [left, right]
        if isinstance(right, ast.List):  # in and not in
            operands = [left, *right.elts]
        strings = any(isinstance(o, ast.Constant) and isinstance(o.value, str) for o in operands)
        known = any(self.kind(o) in (ROW, ALT_KIND) and ast.dump(o) in self._text for o in operands)
        if strings or known:
            return self._lift(ast.Compare(left=cast(ast.expr, left), ops=[op], comparators=[cast(ast.expr, right)]))
        return super()._compare(op, left, right)

    def _lift(self, node: ast.AST) -> Value:
        if _parameters(node):  # a given is worked out once, so it could not follow a parameter that changes
            self._refuse(node, "a parameter inside a value the engine works out")
        self._keep.append(node)
        return super()._lift(node)

    # ---- legs ----------------------------------------------------------------
    def _leg_of(self, ns: str) -> Leg | None:
        """The skim leg `ns.X` reads, with no name yet, or None when ns is not a leg. In a
        model over a table the destination of every leg is the alternative; the legs
        through od.via end at each alternative (or at the chooser's zone) as the engine says."""
        if ns in LEGS:
            return Leg("", *LEGS[ns])
        if ns == "dp":  # the second leg of a detour: from the alternative to od.primary
            return Leg("", ALT_END, "primary", "period")
        if ns in VIA_NS:
            frm, to, period = VIA_NS[ns]
            return Leg("", self._via_end(frm), self._via_end(to), period, partial=True)
        return None

    def _via_end(self, key: str) -> str:
        od = self.spec.od
        if (key == "via" and od.get("via") == ALT) or (key == "dest" and od.get("dest") is None):
            return ALT_END
        return key

    def _attribute_kind(self, node: ast.Attribute, ns: str) -> str:
        if ns in ("dest", ALT):
            return ALT_KIND
        if ns in GIVEN_NS:
            return GIVEN
        leg = self._leg_of(ns)
        if leg is None:
            return ROW
        for end in (leg.frm, leg.to):
            if end != ALT_END and self.spec.od.get(end) is None:
                self._refuse(node, f"the model's od: has no {end}")
        return PAIR if ALT_END in (leg.frm, leg.to) else ROW  # between two zones of the chooser's own

    def _skim(self, node: ast.Attribute) -> Value:
        assert isinstance(node.value, ast.Name)
        template = self._leg_of(node.value.id)
        assert template is not None
        name, pinned = split_period(node.attr)
        leg = Leg(name, template.frm, template.to, template.period, template.partial, pinned)
        if leg not in self._leg:
            self._leg[leg] = len(self.plan.legs)
            self.plan.legs.append(leg)
            for end in (leg.frm, leg.to):
                if end != ALT_END and end not in self.plan.ends:
                    self.plan.ends.append(end)
        return ("skim", self._leg[leg])

    # ---- the model -------------------------------------------------------------
    def build(self) -> UtilityPlan:
        spec, plan = self.spec, self.plan
        if not spec.alternatives_from:
            raise NotPlanned("a model with named alternatives has no table of alternatives (plan_logsums plans it)")
        if spec.kind == "probabilities":
            raise NotPlanned("a model with probabilities has no utilities")
        if spec.nests:
            raise NotPlanned("a model over a table with nests")
        alt = spec.alternatives[0]  # the template: its terms hold for every row of the table
        plan.terms = tuple((None if t.coef is None else self.coef(t.coef), self.value(t.expr.tree)) for t in alt.terms)
        plan.available = None if alt.available is None else self.value(alt.available.tree)
        tables: dict[Value, int] = {}
        plan.terms = tuple((coef, _tabulate(value, tables)) for coef, value in plan.terms)
        if plan.available is not None:
            plan.available = _tabulate(plan.available, tables)
        plan.tables = list(tables)
        if (
            any(leg.period == "back_period" and not leg.pinned for leg in plan.legs)
            and spec.od.get("back_period") is None
        ):
            raise NotPlanned("a return leg needs od.back_period")
        plan.index_refs = _index_refs(spec, plan.coefs)
        plan.param_slots = self._param_slots()
        return plan

    def _param_slots(self) -> dict[str, tuple[Slot, ...]]:
        slots: dict[str, list[Slot]] = {}
        for tag, trees in (("row", self.plan.rows), (ALT_KIND, self.plan.alts)):
            for k, tree in enumerate(trees):
                for name in sorted(_parameters(tree)):
                    slots.setdefault(name, []).append((tag, k))
        return {name: tuple(found) for name, found in sorted(slots.items())}


def _leaves(v: Value) -> tuple[set[str], int]:
    """(the kinds of the leaves of a value, its operations)."""
    if v[0] in ("const", "row", ALT_KIND, "coef", "skim", "given"):
        return {v[0]}, 0
    kinds, ops = set(), 1
    for child in v[1:]:
        k, o = _leaves(child)
        kinds |= k
        ops += o
    return kinds, ops


def _tabulate(v: Value, tables: dict[Value, int]) -> Value:
    """`v` with each largest sub-expression of row and alternative values (at least one of
    each, and MIN_TABLE_OPS operations) replaced by a read of its table, which `tables`
    collects (the same sub-expression is one table)."""
    kinds, ops = _leaves(v)
    if kinds == {"row", ALT_KIND} or kinds == {"row", ALT_KIND, "const"}:
        if ops >= MIN_TABLE_OPS:
            return (TABLE_KIND, tables.setdefault(v, len(tables)))
    if v[0] in ("const", "row", ALT_KIND, "coef", "skim", "given"):
        return v
    return (v[0], *(_tabulate(child, tables) for child in v[1:]))


def table_rows(plan: UtilityPlan) -> list[int]:
    """The row values (their positions in `plan.rows`) the plan's tables read, sorted."""

    def rows(v: Value) -> set[int]:
        if v[0] == "row":
            return {v[1]}
        return set().union(*(rows(c) for c in v[1:])) if v[0] not in ("const", ALT_KIND) else set()

    return sorted(set().union(*(rows(t) for t in plan.tables)) if plan.tables else set())


def _parameters(tree: ast.AST) -> set[str]:
    """The names of the parameters (p.name, p.name[...]) an expression reads."""
    return {
        n.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == PARAM
    }


def plan_utilities(spec: ChoiceModel, text: frozenset[str] = frozenset()) -> UtilityPlan:
    """The plan of the utilities of spec, a model over an alternatives table, or NotPlanned
    with the reason. It needs the spec only, no data. `text` names (by `ast.dump`) the row
    and alternative values the data showed to be text (`TextValue.keys`): a comparison of
    one of them is a given."""
    return _UtilityPlanner(spec, text).build()


class TextValue(NotPlanned):
    """A row or alternative value of the plan is text, which a kernel cannot read as a
    number. Plan again with `text=keys`: the comparisons of these values become givens."""

    def __init__(self, tree: ast.AST):
        super().__init__(f"{ast.unparse(tree)}: not a number")
        self.keys = frozenset({ast.dump(tree)})


def _numbers(value: Any, n: int, tree: ast.AST) -> np.ndarray:
    try:
        return _as_floats(value, n, tree)
    except NotPlanned:
        raise TextValue(tree) from None


# ---------------------------------------------------------------- the arrays
def _positions(skims, zones: np.ndarray, whole: bool) -> np.ndarray:
    """Where each zone is in the skims. A leg that may have no zone at an end (a tour with no
    park and ride lot) gives -1 there; any other leg with a zone the skims lack is an error."""
    from .engine import _has_zone

    zones = np.asarray(zones)
    if whole:
        return skims.positions(zones)
    ok = _has_zone(zones)
    out = np.full(zones.shape, -1, dtype=np.int64)
    if ok.any():
        out[ok] = skims.positions(zones[ok].astype(np.int64))
    return out


def utility_data(plan: UtilityPlan, bound) -> UtilityData:
    """The arrays a kernel reads for the choosers of `bound`, a BoundModel of the plan's model
    (a bind, or `BoundModel(..., build=False)`): everything but the coefficients. A bind that
    holds only the rows each chooser drew (`bound.drawn`) says so in the result.

    Raises NotPlanned when a value turns out to be text, or the skims are not whole matrices
    (two zone levels)."""
    from .engine import BoundModel
    from .twozone import TwoZoneSkims

    compiled, ctx, n = bound.compiled, bound.ctx, bound.n
    skims = ctx.skims
    if plan.legs and (skims is None or isinstance(skims, TwoZoneSkims)):  # a model with no leg reads no skim
        raise NotPlanned("the skims are not whole matrices")

    row_values = by_columns(n, (_numbers(bound._eval(tree, False), n, tree) for tree in plan.rows), len(plan.rows))

    # one value per row of the table: a bind of one chooser that holds the whole table
    table = bound.every_alt_id
    one = BoundModel(compiled, ctx, bound.choosers[:1], build=False, unit=bound.unit)
    alt_values = np.empty((len(table), len(plan.alts)))
    for k, tree in enumerate(plan.alts):
        value = np.broadcast_to(np.asarray(one._eval(tree, True)), (1, len(table)))[0]
        alt_values[:, k] = _numbers(value, len(table), tree)

    ends = np.empty((n, len(plan.ends)), dtype=np.int64)
    for k, key in enumerate(plan.ends):
        whole = any(not leg.partial and key in (leg.frm, leg.to) for leg in plan.legs)
        ends[:, k] = _positions(skims, bound._od(key), whole)
    uses_alt = any(ALT_END in (leg.frm, leg.to) for leg in plan.legs)
    alt_pos = _positions(skims, table, True) if uses_alt else np.zeros(len(table), dtype=np.int64)

    parts: list[UtilityPart] = []
    if n:
        combo, matrices = period_sets(plan.legs, bound, skims, reads_a_column)
        used = np.unique(combo)
        for c in used.tolist():
            rows = np.arange(n) if len(used) == 1 else np.flatnonzero(combo == c)
            parts.append(UtilityPart(rows, matrices(c) if plan.legs else ()))
    drawn = None if bound.drawn is None else np.ascontiguousarray(bound.drawn, dtype=np.int64)
    return UtilityData(
        row_values, alt_values, alt_pos, ends, drawn, parts, Givens(plan, bound) if plan.givens else None
    )


def utility_coefficients(plan: UtilityPlan, compiled, bound) -> UtilityCoefs:
    """The coefficients of `compiled` (the plan's model, with any coefficients) for the
    choosers of `bound`. Calling this again with other coefficients is all a caller does
    when only coefficients change, except for the values in `plan.param_slots`."""
    group, coefs = coefficient_rows(compiled, bound.ctx, bound, plan.index_refs, plan.coefs, bound.unit)
    return UtilityCoefs(group, coefs)


def utility_inputs(plan: UtilityPlan, bound) -> UtilityInputs:
    """`utility_data` and `utility_coefficients` of the bind's own model."""
    return UtilityInputs(utility_data(plan, bound), utility_coefficients(plan, bound.compiled, bound))


def refresh_parameters(plan: UtilityPlan, data: UtilityData, bound, changed: set[str]) -> UtilityData:
    """`data` with the row and alternative values that read a parameter in `changed` worked
    out again from `bound`, a BoundModel of the changed coefficients' model. The rest of
    `data` (skims, ends, the other values) is shared with the old one."""
    from .engine import BoundModel

    stale = {slot for name in changed for slot in plan.param_slots.get(name, ())}
    rows, alts = data.row_values.copy(), data.alt_values.copy()
    n, table = bound.n, len(bound.every_alt_id)
    one = None
    for tag, k in sorted(stale):
        if tag == "row":
            rows[:, k] = _as_floats(bound._eval(plan.rows[k], False), n, plan.rows[k])
        else:
            one = one or BoundModel(bound.compiled, bound.ctx, bound.choosers[:1], build=False, unit=bound.unit)
            value = np.broadcast_to(np.asarray(one._eval(plan.alts[k], True)), (1, table))[0]
            alts[:, k] = _as_floats(value, table, plan.alts[k])
    return UtilityData(rows, alts, data.alt_pos, data.ends, data.drawn, data.parts, data.givens)
