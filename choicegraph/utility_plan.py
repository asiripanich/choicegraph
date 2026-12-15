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

A value of the plan is ("const", x), ("row", k), ("alt", k), ("skim", k), ("coef", k) or
(operation, *values). A sub-expression the plan cannot read will be a sixth kind,
("given", k): an array of choosers by alternatives the engine works out in NumPy and the
kernel reads as G[k][i, c]. `plan.givens` holds those trees; it is empty until a step
lifts the refusals below.

Whether a model holds every row of the table or only the rows each chooser drew is not in
the plan: the alternative in column c of chooser i is row `drawn[i, c]` of the table when
the bind has `BoundModel.drawn`, and row c otherwise.

What a plan cannot read is refused, with the text of the sub-expression, in
`_Values._refuse` (and at the data, where a value turns out to be text, in
`logsum_plan._as_floats`): text compared with a mixed value, a timetable feature
(`tt.`), `logsum.X`, a function with no `scalar` form in `expressions.py`. A later step
lifts these into values the engine hands the kernel; that is where to hook it.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

import numpy as np

from .logsum_plan import (
    ALT_END,
    LEGS,
    PAIR,
    ROW,
    Leg,
    NotPlanned,
    Value,
    _as_floats,
    _index_refs,
    _Values,
    coefficient_rows,
    period_sets,
)
from .spec import ALT, PARAM, VIA_NS, ChoiceModel, Ref

ALT_KIND = "alt"  # the kind and the tag of a value per row of the alternatives table
_UNREADABLE = {"logsum": "a sub-model's logsum", "tt": "a timetable feature"}  # namespaces with no value yet
Slot = tuple[str, int]  # ("row", k) or ("alt", k): a value of the plan


@dataclass
class UtilityPlan:
    """What a backend compiles, and what `utility_data` evaluates for it."""

    model: str
    rows: list[ast.AST] = field(default_factory=list)  # one value per chooser
    alts: list[ast.AST] = field(default_factory=list)  # one value per row of the alternatives table
    givens: list[ast.AST] = field(default_factory=list)  # one value per chooser and column, from NumPy (none yet)
    ends: list[str] = field(default_factory=list)  # the chooser's zone columns the legs start or end at (od: keys)
    legs: list[Leg] = field(default_factory=list)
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
    skims: tuple[np.ndarray, ...]  # one matrix per leg, read where it is (a skim store's memory maps)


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

    def __init__(self, spec: ChoiceModel):
        self.plan = UtilityPlan(spec.name)
        super().__init__(spec, self.plan.rows, self.plan.alts, self.plan.coefs)
        self._leg: dict[Leg, int] = {}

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
        if ns in _UNREADABLE:
            self._refuse(node, f"{_UNREADABLE[ns]} is not read by a utility kernel")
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
        leg = Leg(node.attr, template.frm, template.to, template.period, template.partial)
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
        if any(leg.period == "back_period" for leg in plan.legs) and spec.od.get("back_period") is None:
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


def _parameters(tree: ast.AST) -> set[str]:
    """The names of the parameters (p.name, p.name[...]) an expression reads."""
    return {
        n.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == PARAM
    }


def plan_utilities(spec: ChoiceModel) -> UtilityPlan:
    """The plan of the utilities of spec, a model over an alternatives table, or NotPlanned
    with the reason. It needs the spec only, no data."""
    return _UtilityPlanner(spec).build()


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

    row_values = np.empty((n, len(plan.rows)))
    for k, tree in enumerate(plan.rows):
        row_values[:, k] = _as_floats(bound._eval(tree, False), n, tree)

    # one value per row of the table: a bind of one chooser that holds the whole table
    table = bound.every_alt_id
    one = BoundModel(compiled, ctx, bound.choosers[:1], build=False, unit=bound.unit)
    alt_values = np.empty((len(table), len(plan.alts)))
    for k, tree in enumerate(plan.alts):
        value = np.broadcast_to(np.asarray(one._eval(tree, True)), (1, len(table)))[0]
        alt_values[:, k] = _as_floats(value, len(table), tree)

    ends = np.empty((n, len(plan.ends)), dtype=np.int64)
    for k, key in enumerate(plan.ends):
        whole = any(not leg.partial and key in (leg.frm, leg.to) for leg in plan.legs)
        ends[:, k] = _positions(skims, bound._od(key), whole)
    uses_alt = any(ALT_END in (leg.frm, leg.to) for leg in plan.legs)
    alt_pos = _positions(skims, table, True) if uses_alt else np.zeros(len(table), dtype=np.int64)

    parts: list[UtilityPart] = []
    if n:
        combo, matrices = period_sets(plan.legs, bound, skims)
        used = np.unique(combo)
        for c in used.tolist():
            rows = np.arange(n) if len(used) == 1 else np.flatnonzero(combo == c)
            parts.append(UtilityPart(rows, matrices(c) if plan.legs else ()))
    drawn = None if bound.drawn is None else np.ascontiguousarray(bound.drawn, dtype=np.int64)
    return UtilityData(row_values, alt_values, alt_pos, ends, drawn, parts)


def utility_coefficients(plan: UtilityPlan, compiled, bound) -> UtilityCoefs:
    """The coefficients of `compiled` (the plan's model, with any coefficients) for the
    choosers of `bound`. Calling this again with other coefficients is all a caller does
    when only coefficients change, except for the values in `plan.param_slots`."""
    group, coefs, _ = coefficient_rows(compiled, bound.ctx, bound, plan.index_refs, plan.coefs, bound.unit)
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
    return UtilityData(rows, alts, data.alt_pos, data.ends, data.drawn, data.parts)
