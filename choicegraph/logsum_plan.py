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
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from .errors import DataError
from .data import DataContext
from .kernel_plan import (
    ALT_END,
    LEGS,
    PAIR,
    ROW,
    ZONE,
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
from .spec import ChoiceModel, Ref, split_period

_NOT_ROW = {"alt", "logsum", "dp", "ov", "vd", "dv", "vo"}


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
