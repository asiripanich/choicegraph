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
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import polars as pl

from ..data import DataContext
from ..evaluator import Evaluator
from ..spec import ChoiceModel
from ..spec_tree import ALT, ALT_LEGS, LEGS, Ref, _refs
from .plan import (
    ALT_END,
    PAIR,
    ROW,
    ZONE,
    KernelPlan,
    Leg,
    NotPlanned,
    Planner,
    Value,
    as_columns,
    by_periods,
    coefficient_rows,
)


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
class LogsumPlan(KernelPlan):
    """What a backend compiles, and what `inputs` evaluates for it."""

    varies: str = "dest"  # the od: end the zone being computed takes: dest, or orig for a logsum from the zone
    zones: list[ast.AST] = field(default_factory=list)  # one value per destination zone
    alternatives: list[AltPlan] = field(default_factory=list)
    nests: list[NestPlan] = field(default_factory=list)
    root: tuple[tuple[str, int], ...] = ()  # what the root sums, in the engine's order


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
    skims: tuple  # for each leg, its matrix, or a coded one's (codes, values) (`plan.by_periods`)


class _LogsumPlanner(Planner):
    """The plan of a model with named alternatives: a logsum for each pair of chooser and zone."""

    NOT_READ = "not read by a logsum kernel"
    plan: LogsumPlan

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
        plan = LogsumPlan(spec.name, varies=varies)
        super().__init__(spec, plan, plan.zones)

    def _attribute_kind(self, node: ast.Attribute, ns: str) -> str:
        if ns in ALT_LEGS and (self.dest is None or self.spec.od.get("orig") is None):
            self._refuse(node, "the model's od: has no orig and dest")
        if ns == "dest" and self.dest is None:
            self._refuse(node, "the model's od: has no dest")
        if ns in ALT_LEGS:
            return PAIR
        if ns == self.varies or (ns == "chooser" and node.attr == self.zone_column):
            return ZONE
        if ns in (ALT, "logsum", *LEGS):  # the legs that are left go through a third zone
            self._refuse(node, self.NOT_READ)
        return ROW

    def _leg_of(self, ns: str) -> Leg:
        # "orig" names the chooser's own end of a pair: their destination when it is the origin that varies
        frm, to = (ALT_END if end == self.varies else "orig" for end in LEGS[ns][:2])
        return Leg("", frm, to, LEGS[ns][2])

    # ---- the model -------------------------------------------------------
    def build(self) -> LogsumPlan:
        spec, plan = self.spec, self.plan
        if spec.alternatives_from or spec.sample or spec.logsums or spec.shadow_pricing or spec.sequence:
            raise NotPlanned("a model with named alternatives and no sample or logsums of its own")
        if spec.kind == "probabilities":
            raise NotPlanned("a model with probabilities has no utilities")
        for alt in spec.alternatives:
            plan.alternatives.append(AltPlan(alt.name, *self.alternative(alt)))
        names = {a.name: ("alt", j) for j, a in enumerate(spec.alternatives)}
        names.update({n.name: ("nest", k) for k, n in enumerate(spec.nests)})
        for nest in spec.nests:
            plan.nests.append(NestPlan(self.coef(nest.scale), tuple(names[m] for m in nest.members)))
        nested = {m for n in spec.nests for m in n.members}
        order = [a.name for a in spec.alternatives] + [n.name for n in spec.nests]
        plan.root = tuple(names[m] for m in order if m not in nested)
        self.finish()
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
    return _LogsumPlanner(spec, varies).build()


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
    spec: ChoiceModel = compiled.spec
    varying = spec.od.get(plan.varies)
    if varying is None:
        raise NotPlanned("a logsum over zones needs od.dest")
    zone_ids = np.asarray(zone_ids)
    choosers = choosers.with_columns(pl.lit(zone_ids[0]).alias(varying.name))  # no row value reads it
    compiled.check_data(ctx, choosers)
    return _parts(plan, Evaluator(compiled, ctx, choosers, unit), row, zone_ids, zone)


def own_inputs(plan: LogsumPlan, bound: Evaluator) -> list[tuple[np.ndarray, LogsumInputs]]:
    """The arrays for the choosers of `bound`, each at its own od.dest, as `inputs` makes them for a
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


def repeated_inputs(plan: LogsumPlan, bound: Evaluator, given: pl.DataFrame) -> list[tuple[np.ndarray, LogsumInputs]]:
    """The arrays for each chooser of `bound` once for each row of `given`, whose values stand in the columns it names
    (not the od: ends), as `inputs` makes them: pair q is chooser q // len(given) with row q % len(given). What reads
    none of those columns is worked out once for each chooser."""
    times, names = given.height, set(given.columns)
    zone_ids, zone = np.unique(bound.od("dest"), return_inverse=True)
    arrays = _arrays(plan, bound, np.repeat(np.arange(bound.n), times), zone_ids, np.repeat(zone.ravel(), times))
    changes = lambda refs: any(bound.columns_read(ref) & names for ref in refs)
    trees = {k: tree for k, tree in enumerate(plan.rows) if changes(_refs(tree))}
    by_given = changes(plan.index_refs)
    periods = [ref for key in ("period", "back_period") if isinstance(ref := bound.spec.od.get(key), Ref)]
    every = bound.repeated(
        given, {*periods, *(ref for t in trees.values() for ref in _refs(t)), *(plan.index_refs if by_given else ())}
    )
    if trees or by_given:  # then each pair has values of its own
        values = np.repeat(arrays.row_values, times, axis=0)
        values[:, list(trees)] = as_columns(list(trees.values()), lambda tree: every.eval(tree, False), every.n)
        group, coefs = np.repeat(arrays.group, times), arrays.coefs
        if by_given:
            found = coefficient_rows(plan, bound.compiled, every)
            group, coefs = np.ascontiguousarray(found[0], dtype=np.int64), found[1]
        orig = np.repeat(arrays.orig, times)
        arrays = replace(arrays, row=np.arange(every.n), orig=orig, group=group, coefs=coefs, row_values=values)
    return _by_call(arrays, by_periods(plan, every))


def _parts(
    plan: LogsumPlan, bound: Evaluator, row: np.ndarray, zone_ids: np.ndarray, zone: np.ndarray
) -> list[tuple[np.ndarray, LogsumInputs]]:
    return _by_call(_arrays(plan, bound, row, zone_ids, zone), by_periods(plan, bound, row))


def _arrays(
    plan: LogsumPlan, bound: Evaluator, row: np.ndarray, zone_ids: np.ndarray, zone: np.ndarray
) -> LogsumInputs:
    """The arrays of all the pairs, but for the skims, which differ by period."""
    from ..twozone import TwoZoneSkims

    n, skims, varying = bound.n, bound.ctx.skims, bound.spec.od.get(plan.varies)
    if isinstance(skims, TwoZoneSkims) or (plan.legs and skims is None):
        raise NotPlanned("the skims are not whole matrices")

    row_values = as_columns(plan.rows, lambda tree: bound.eval(tree, False), n)
    zone_values = np.empty((len(zone_ids), 0))
    if plan.zones:
        assert varying is not None  # a plan with zone values reads them, which the planner refuses without od.dest
        at_zones = bound.choosers[np.zeros(len(zone_ids), dtype=np.int64)].with_columns(
            pl.Series(varying.name, zone_ids)
        )
        by_zone = Evaluator(bound.compiled, bound.ctx, at_zones, bound.unit)
        zone_values = as_columns(plan.zones, lambda tree: by_zone.eval(tree, False), len(zone_ids))

    group, coefs = coefficient_rows(plan, bound.compiled, bound)

    if skims is not None and plan.legs:
        fixed = bound.od("dest" if plan.varies == "orig" else "orig")  # the chooser's own end of each pair
        orig, dest_pos = skims.positions(fixed), skims.positions(zone_ids)
    else:
        orig, dest_pos = np.zeros(n, dtype=np.int64), np.zeros(len(zone_ids), dtype=np.int64)

    ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)
    return LogsumInputs(
        ints(row), ints(zone), ints(orig), ints(dest_pos), ints(group), row_values, zone_values, coefs, ()
    )


def _by_call(arrays: LogsumInputs, calls: list[tuple[np.ndarray, tuple]]) -> list[tuple[np.ndarray, LogsumInputs]]:
    """The arrays of each call of `by_periods`: its pairs and their skims."""
    parts = []
    for pairs, skims in calls:
        whole = len(pairs) == len(arrays.row)
        row, zone = (arrays.row, arrays.zone) if whole else (arrays.row[pairs], arrays.zone[pairs])
        parts.append((pairs, replace(arrays, row=row, zone=zone, skims=skims)))
    return parts
