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
* via   : the zone the pair goes through only (via.<column>, and the chooser column od.via names, a
          tour's park and ride lot). Evaluated once per such zone, and once for a pair with none.
* skim  : one cell of one matrix, for two of the pair's zones: origin, destination, via.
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
alternatives_from, a sample or logsums of its own, the second leg of a detour (dp.), alt.
columns, and text that a pair-level expression would have to read.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

import numpy as np
import polars as pl

from ..data import DataContext, Skims
from ..expression_values import Evaluator, has_zone
from ..large_skims import EVERY, GATHERING, Read, apart
from ..spec import ChoiceModel
from ..spec_expressions import ALT, ALT_LEGS, LEGS, VIA_NS, Ref, _refs
from .plan import (
    ALT_END,
    PAIR,
    ROW,
    VIA,
    ZONE,
    KernelPlan,
    Leg,
    NotPlanned,
    Planner,
    Value,
    as_columns,
    by_periods,
    coefficient_rows,
    combinations,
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
    vias: list[ast.AST] = field(default_factory=list)  # one value per via zone, and for none
    alternatives: list[AltPlan] = field(default_factory=list)
    nests: list[NestPlan] = field(default_factory=list)
    root: tuple[tuple[str, int], ...] = ()  # what the root sums, in the engine's order

    @property
    def goes_through(self) -> bool:
        """Whether a utility reads the zone a pair goes through."""
        return bool(self.vias) or any("via" in (leg.frm, leg.to) for leg in self.legs)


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
    via: np.ndarray  # (pairs,) the zone each goes through, as a row of the via arrays, whose last is for none
    via_pos: np.ndarray  # (via zones + 1,) position in the skims, -1 for none
    via_values: np.ndarray  # (via zones + 1, len(plan.vias))
    skims: tuple  # for each leg, its matrix, or a coded one's (codes, values) (`plan.by_periods`)

    def position(self, end: str, pairs: np.ndarray) -> np.ndarray:
        """Where an end of a leg is in the skims, for these pairs."""
        if end == ALT_END:
            return self.dest[self.zone[pairs]]
        return self.via_pos[self.via[pairs]] if end == "via" else self.orig[self.row[pairs]]


Calls = Iterable[tuple[np.ndarray, LogsumInputs]]  # the arrays of each call of a kernel, and the pairs it covers
DEFAULT_HELD = 2**29  # bytes of skims that one call holds outside a step, which says how many (`large_skims.gathering`)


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
        via = spec.od.get("via")
        self.via_column = via.name if isinstance(via, Ref) and via.ns == "chooser" else None
        self._via_slots: dict[int, int] = {}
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
        if self.via_column is not None:
            if ns in VIA_NS:
                for end in LEGS[ns][:2]:
                    if self.spec.od.get(end) is None:
                        self._refuse(node, f"the model's od: has no {end}")
                return PAIR
            if ns == "via" or (ns == "chooser" and node.attr == self.via_column):
                return VIA
        if ns in (ALT, "logsum", "via", *LEGS):  # the legs that are left go through a third zone
            self._refuse(node, self.NOT_READ)
        return ROW

    def _via(self, node: ast.AST) -> Value:
        return (VIA, self._slot(self._via_slots, self.plan.vias, node))

    def _leg_of(self, ns: str) -> Leg:
        # "orig" names the chooser's own end of a pair: their destination when it is the origin that varies
        names = {self.varies: ALT_END, "via": "via"}
        frm, to = (names.get(end, "orig") for end in LEGS[ns][:2])
        return Leg("", frm, to, LEGS[ns][2], partial=ns in VIA_NS)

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
        if any(ref.ns == "via" or ref == spec.od.get("via") for ref in plan.index_refs):
            raise NotPlanned("a coefficient indexed by the via zone")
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
    via: pl.Series | None = None,
) -> Calls:
    """The arrays for the pairs (choosers[row[q]], zone_ids[zone[q]]): one set for each
    combination of periods among them, with the pairs it covers (positions in row).
    via: the zone each pair goes through, in place of the chooser's own od.via.

    Raises NotPlanned when a value turns out to be text."""
    spec: ChoiceModel = compiled.spec
    varying = spec.od.get(plan.varies)
    if varying is None:
        raise NotPlanned("a logsum over zones needs od.dest")
    zone_ids = np.asarray(zone_ids)
    choosers = choosers.with_columns(pl.lit(zone_ids[0]).alias(varying.name))  # no row value reads it
    compiled.check_data(ctx, choosers)
    return _parts(plan, Evaluator(compiled, ctx, choosers, unit), row, zone_ids, zone, via)


def own_inputs(plan: LogsumPlan, bound: Evaluator) -> Calls:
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


def _through(plan: LogsumPlan, bound: Evaluator, row: np.ndarray, via: pl.Series | None) -> tuple:
    """`LogsumInputs.via`, `via_pos` and `via_values`."""
    if not plan.goes_through:
        return np.zeros(len(row), np.int64), np.zeros(1, np.int64), np.empty((1, 0))
    column = bound.spec.od["via"].name
    zones = np.asarray((bound.choosers[column] if via is None else via).to_numpy())
    there = has_zone(zones)
    ids, at = np.unique(zones[there].astype(np.int64), return_inverse=True)
    place = np.full(len(zones), len(ids), dtype=np.int64)  # the row for none
    place[there] = at.ravel()
    positions = np.full(len(ids) + 1, -1, dtype=np.int64)
    if any("via" in (leg.frm, leg.to) for leg in plan.legs):
        positions[:-1] = bound.ctx.skims.positions(ids)  # type: ignore[union-attr]  # _parts refuses a leg without skims
    one_each = bound.choosers[np.zeros(len(ids) + 1, dtype=np.int64)].with_columns(
        pl.Series(column, [*ids.tolist(), None], dtype=pl.Int64)
    )
    by_via = Evaluator(bound.compiled, bound.ctx, one_each, bound.unit)
    values = as_columns(plan.vias, lambda tree: by_via.eval(tree, False), len(ids) + 1)
    return place[row] if via is None else place, positions, values


def repeated_inputs(plan: LogsumPlan, bound: Evaluator, given: pl.DataFrame) -> Calls:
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
    return _calls(plan, every, arrays)


def _parts(
    plan: LogsumPlan,
    bound: Evaluator,
    row: np.ndarray,
    zone_ids: np.ndarray,
    zone: np.ndarray,
    via: pl.Series | None = None,
) -> Calls:
    arrays = _arrays(plan, bound, row, zone_ids, zone, via)
    return _calls(plan, bound, arrays, row)


def _calls(plan: LogsumPlan, bound: Evaluator, arrays: LogsumInputs, row: np.ndarray | None = None) -> Calls:
    """The arrays of each call of the kernel, with the skims it reads: whole matrices, or when these do not fit in memory
    the values of the step's trips alone, or of the call's own pairs."""
    skims = bound.ctx.skims
    if isinstance(skims, Skims) and plan.legs and not plan.goes_through:
        if (found := _of_trips(plan, bound, arrays, row)) is not None:
            return found
        if not skims.whole.stay({leg.name for leg in plan.legs}):
            return _of_pairs(plan, skims, arrays, combinations(plan, bound, row))
    return _by_call(arrays, by_periods(plan, bound, arrays.position, row))


def _of_trips(plan: LogsumPlan, bound: Evaluator, arrays: LogsumInputs, row: np.ndarray | None) -> Calls | None:
    """`_calls` with the values that the step gathered (`gathered`): a chooser's origin is then its place among the trips.
    None when it gathers none, or not for these pairs: a chooser may go to one zone only."""
    step, skims = GATHERING.get(), bound.ctx.skims
    if step is None or skims is None or plan.varies != "dest":
        return None
    zone = np.zeros(len(arrays.orig), dtype=np.int64)
    zone[arrays.row] = arrays.zone
    if (zone[arrays.row] != arrays.zone).any():
        return None
    dest, nowhere, calls = arrays.dest[zone], np.zeros_like(arrays.dest), []
    trips = step.trips(bound.compiled, skims, _reads(plan), bound.unit, arrays.orig, dest)
    if trips is None:
        return None
    before, place = None, arrays.orig
    for pairs, label in combinations(plan, bound, row):
        group = trips.group(label)
        choosers = slice(None) if group == EVERY else np.unique(arrays.row[pairs])
        if before != group:
            at = trips.find(group, arrays.orig[choosers], dest[choosers])
            if at is None:
                return None
            before, place = group, np.zeros_like(arrays.orig)
            place[choosers] = at
        calls.append((pairs, replace(arrays, orig=place, dest=nowhere), trips.legs(group, _reads(plan, label))))
    return [part for pairs, own, skims in calls for part in _by_call(own, [(pairs, skims)])]


def _of_pairs(
    plan: LogsumPlan, skims: Skims, arrays: LogsumInputs, calls: list[tuple[np.ndarray, dict[str, str]]]
) -> Calls:
    """`_calls` for choosers with a zone each of many, such as a sample of destinations: the values between the zones of a
    call's pairs are read when the call comes and forgotten after it. Its zones are then the pairs of zones, each once."""
    step = GATHERING.get()
    limit = DEFAULT_HELD if step is None or step.limit is None else step.limit
    for pairs, label in calls:
        reads = _reads(plan, label)
        orig, dest = arrays.orig[arrays.row[pairs]], arrays.dest[arrays.zone[pairs]]
        for some, trips, place in apart(skims, orig, dest, len(set(reads)), limit):
            own = pairs[some]
            zone = np.empty(len(trips), dtype=np.int64)
            zone[place] = arrays.zone[own]
            yield (
                own,
                replace(
                    arrays,
                    row=arrays.row[own],
                    zone=place,
                    via=arrays.via[own],
                    orig=np.zeros_like(arrays.orig),
                    dest=np.arange(len(trips)),
                    zone_values=arrays.zone_values[zone],
                    skims=trips.legs(EVERY, reads),
                ),
            )
            del trips


def _reads(plan: LogsumPlan, label: Mapping[str, str] = MappingProxyType({})) -> list[Read]:
    """What each leg of the plan reads, for the pairs in periods with these labels, or for any."""
    return [
        Read(leg.name, leg.pinned or label.get(leg.period, ""), "" if leg.pinned else leg.period, leg.frm == ALT_END)
        for leg in plan.legs
    ]


def _arrays(
    plan: LogsumPlan,
    bound: Evaluator,
    row: np.ndarray,
    zone_ids: np.ndarray,
    zone: np.ndarray,
    via: pl.Series | None = None,
) -> LogsumInputs:
    """The arrays of all the pairs, but for the skims, which differ by period."""
    n, skims, varying = bound.n, bound.ctx.skims, bound.spec.od.get(plan.varies)
    if plan.legs and skims is None:
        raise NotPlanned("the data has no skims")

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

    through, via_pos, via_values = _through(plan, bound, row, via)
    ints = lambda a: np.ascontiguousarray(a, dtype=np.int64)
    return LogsumInputs(
        ints(row),
        ints(zone),
        ints(orig),
        ints(dest_pos),
        ints(group),
        row_values,
        zone_values,
        coefs,
        ints(through),
        ints(via_pos),
        via_values,
        (),
    )


def _by_call(arrays: LogsumInputs, calls: list[tuple[np.ndarray, tuple]]) -> Calls:
    """The arrays of each call of `by_periods`: its pairs and their skims."""
    parts = []
    for pairs, skims in calls:
        whole = len(pairs) == len(arrays.row)
        row, zone, via = (a if whole else a[pairs] for a in (arrays.row, arrays.zone, arrays.via))
        parts.append((pairs, replace(arrays, row=row, zone=zone, via=via, skims=skims)))
    return parts
