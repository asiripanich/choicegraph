"""Shadow prices for a zone model by the expected method, the core's own way to solve `shadow_pricing:`.

The spec says what each zone supplies, by segment, and how the prices are found:

    shadow_pricing:
      method: expected
      max_iterations: 200
      damping: 1.0
      tolerance: 0.005
      segment: chooser.income_segment
      supply: dest.TOTEMP

The method is opt-in: without `method:` the model runs with no shadow prices (ActivitySim's methods, in the
activitysim.location kind, stay the default for location models until this one gives the same zone shares on
MTC). max_iterations, damping and tolerance are optional, with the defaults shown.

How it works, in three parts:

1. Each chooser draws their sample once (with no prices) and the model computes the utilities of the zones they
   drew, sample correction included. These are held as float32, a chunk of choosers at a time: about 0.25 GB a
   million choosers at 30 zones. A model with no sample holds every zone, and is refused when that would pass
   `HOLD_GB`, with a word to add `sample:`.
2. The prices move on the expected demand, the sum of every chooser's probabilities, by segment and zone:
   `price += damping * ln(supply / demand)`, the supply scaled to each segment's choosers. Nothing is re-run in
   these rounds and no draw is made, so a model with no sample finds the same prices whatever the seed. A zone
   that supplies nothing is closed to its segment, and only the choosers who can take a zone count for it
   (shadow_prices.can_take): no price brings the others there, in these rounds and in the final run. Segments with
   the same supply in every zone (income groups that compete for the same jobs) share it, and one price per
   zone: only the sum of their demand is held to it.
3. The model runs once more with the final prices and chooses as any run does. Its sample model draws without
   them, so each chooser has the sample the prices were found on: with the prices in the sample model too (as
   ActivitySim's methods have them), the sample correction gives back part of each price, and on a small sample
   the zones end up far from their supply.

The result's `shadow` table (and `state/shadow_prices/<model>.parquet`) has the same columns as the ActivitySim
methods': segment, zone, method, target (the supply scaled to the segment's choosers), modelled (the final run's
choices), value (the price), iterations and converged (whether the expected demand came within `tolerance` of
the supply in every zone that some chooser could reach; not so when a zone's target is more than all who could, which
a warning says). Of segments that share their supply, only the sums over
them are comparable: each one's own choices follow the model, not the target.

A scenario may keep the prices of its base run (the option keep_shadow_prices): then the first round only says how far they
leave each zone from its supply, and moves none.

The spec's `balance:` says what the prices aim at. `match` (the default) gives each zone its share of the
segment's choosers: the supply is scaled to the number choosing. `ceiling` treats the supply as a cap: a zone
over it gets a negative price, a zone under it has none, and the supply is not scaled (the target column holds
the supply as given). With a ceiling, a zone with no supply is closed and the prices only ever push choosers away.
"""

from __future__ import annotations

import dataclasses
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ...engine import softmax
from ...errors import SpecError
from ...shadow_prices import ShadowPrices, for_takers
from .choice import ChoiceResult, _stream, weights_of
from .entity_shadow_prices import GRAIN, Solve, capped, gaps, moved, nearest
from .shadow_targets import ShadowTargets, saved_values

METHOD = "expected"
HOLD_GB = 4.0  # the most a model with no sample may hold of every chooser's utilities, in GB


@dataclass
class _Held:
    """One chunk of choosers, as the rounds need them."""

    U: np.ndarray  # (n, J) float32: utilities without prices, sample correction included; -inf where not theirs to take
    cols: (
        np.ndarray | None
    )  # (n, J) int32: the zone (a column of the prices) of each utility; None: every zone in order
    weight: np.ndarray  # (n,) float32
    row: np.ndarray  # (n,) int64: the row of the prices each chooser's segment has

    def prices(self, values: np.ndarray) -> np.ndarray:
        """The price of each utility, from the prices by segment and zone."""
        return values[self.row] if self.cols is None else values[self.row[:, None], self.cols]


def solve(ctx, model, compiled, how: Solve, prepared=None) -> ChoiceResult:
    """The zone model run with shadow prices found by the expected method (see the module's docstring).
    `prepared`: the step's rows, when the caller has made them ready already."""
    name = model.name
    if model.shadow_pricing is None:
        raise SpecError(f"{name}: the spec has no shadow_pricing: block (supply:, segment:)")
    if model.nests:
        raise SpecError(f"{name}: the expected method needs a multinomial model; this one has nests")
    team = ctx.team
    prepared = ctx.prepare(model) if prepared is None else prepared
    held, targets = _hold(ctx, compiled, prepared)
    zone_ids, S, group = targets.zone_ids, targets.target, targets.group
    # the rounds have one row of prices per group of segments that share their supply (the MTC work place model's
    # income groups, whose supply is every job)
    shared = np.zeros((int(group.max(initial=-1)) + 1, len(zone_ids)))
    shared[group] = S
    values = np.where(shared > 0, 0.0, -np.inf)
    balance = model.shadow_pricing.balance
    for part in held:
        part.U += for_takers(part.U, part.prices(values)).astype(np.float32)
    takers = team.sum("shadow: who can take each zone", _demand(held, values, np.isfinite))
    reach = takers > 0
    saved = targets.saved_prices(scaled=balance == "match")
    if saved is not None:  # a closed zone stays closed; segments that share a row saved the same prices
        for row, was in zip(group, saved, strict=True):
            values[row] = np.where(np.isfinite(values[row]) & np.isfinite(was), was, values[row])
        values = capped(values, reach) if balance == "ceiling" else values
    converged, rounds, log = False, 0, []
    demand = target = np.zeros_like(shared)
    for rounds in range(1, 2 if targets.kept else how.max_iterations + 1):
        demand = team.sum("shadow: expected demand", _demand(held, values))
        target = scaled(shared, demand, reach) if balance == "match" else shared
        aim, near = nearest(target, demand.sum(axis=1, keepdims=True), takers, balance)
        off = gaps(demand, target, values, balance, reach)
        worst = float(off.max(initial=0.0))
        converged = worst <= how.tolerance
        log.append(
            {
                "round": rounds,
                "zones_off": int((off > how.tolerance).sum()),
                "worst_gap": worst,
                "converged": converged,
            }
        )
        if targets.kept or converged or gaps(demand, near, values, balance, reach).max(initial=0.0) <= how.tolerance:
            break
        values = moved(values, demand, aim, balance, reach, how.damping)
    ctx.record_shadow(name, METHOD, log)
    del held
    if not converged and not targets.kept:
        warnings.warn(how.not_settled(name, balance, zone_ids, target, demand, takers), stacklevel=2)
    prices = ShadowPrices(zone_ids, targets.segments, values[group], expected=True)  # each segment has its group's
    final = prepared.run(compiled, shadow=prices)
    modelled = targets.chosen(final)
    aim = scaled(S, modelled, reach[group]) if balance == "match" else S
    return dataclasses.replace(final, shadow=targets.table(prices.values, aim, modelled, rounds, converged, balance))


def scaled(supply: np.ndarray, demand: np.ndarray, reach: np.ndarray) -> np.ndarray:
    """The supply scaled to each segment's demand: balance: match compares shares. reach: the zones that some chooser of
    the segment can take, whose supply adds up to the demand."""
    have, given = demand.sum(axis=1, keepdims=True), np.where(reach, supply, 0.0).sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(given > 0, supply * have / given, 0.0)


def _hold(ctx, compiled, prepared) -> tuple[list[_Held], ShadowTargets]:
    """Every chooser's utilities of their sampled zones, a chunk at a time, with no prices, and what the zones supply."""
    spec = compiled.spec
    eet, _, draws = _stream(compiled, ctx.streams, ctx.mode, None)
    held: list[_Held] = []
    targets = ShadowTargets(ctx, spec.name, METHOD)
    total = prepared.rows.height
    for bound in prepared.model_chunks(
        compiled, draws=draws, sample_method="poisson" if eet else None, terms=False, skip_stranded=True
    ):
        zones = len(bound.every_alt_id)
        if not held and bound.drawn is None and total * zones * 4 > HOLD_GB * 2**30:
            raise SpecError(
                f"{spec.name}: the expected method would hold {total:,} choosers' utilities for all "
                f"{zones:,} zones ({total * zones * 4 / 2**30:.1f} GB); give the spec "
                f"sample: so each chooser holds only the zones they drew"
            )
        targets.add(bound)
        U = np.asarray(bound.utilities(shadow=False), np.float32)
        cols = None if bound.drawn is None else np.asarray(bound.drawn, np.int32)
        held.append(_Held(U, cols, weights_of(bound).astype(np.float32), row=np.zeros(bound.n, np.int64)))
        del bound
    targets.agree()
    ends = np.cumsum([len(part.weight) for part in held])
    for part, codes in zip(held, np.split(targets.codes, ends[:-1]), strict=True):
        part.row = targets.group[codes]
    return held, targets


def _demand(held: list[_Held], values: np.ndarray, of: Callable[[np.ndarray], np.ndarray] = softmax) -> np.ndarray:
    """The expected choices by segment and zone with these prices: each chooser's probabilities, weighted. of: what to
    add up from the utilities instead of the probabilities. Each chunk's demand is rounded to a multiple of GRAIN before
    it is added, so the same chunks add up to the same in any order, whichever process holds them. Other chunks, as those
    of a run in blocks, are rounded elsewhere: their prices differ by less than a millionth, too little to move a chooser
    whose choice was not a tie."""
    S, Z = values.shape
    out = np.zeros(S * Z)
    for part in held:
        row = part.row
        P = of(part.U.astype(np.float64) + part.prices(values)) * part.weight[:, None]
        cols = np.broadcast_to(np.arange(Z), P.shape) if part.cols is None else part.cols
        part_demand = np.bincount((row[:, None] * Z + cols).ravel(), weights=P.ravel(), minlength=S * Z)
        out += np.round(part_demand / GRAIN) * GRAIN
    return out.reshape(S, Z)


# ---------------------------------------------------------------- calls (cg.model) on a step with shadow prices
def as_terms(method: str, values: np.ndarray, supply: np.ndarray) -> np.ndarray:
    """The utility term a method's saved values stand for: the expected method saves the term itself."""
    return values


def prices_from(saved: pl.DataFrame, bound, term=as_terms) -> ShadowPrices:
    """The prices a run saved (a result's `shadow` table), as the engine adds them to the utilities of this
    model's zones. `term(method, values, supply)` turns a method's saved values into utility terms."""
    segments = tuple(dict.fromkeys(saved["segment"].to_list()))
    methods = saved["method"].unique().to_list()
    zones = np.asarray(bound.alt_ids)
    values = saved_values(saved, segments, zones)
    values[np.isnan(values)] = 0.0
    terms = term(methods[0], values, bound.shadow_supply_rows(segments))
    return ShadowPrices(zones, segments, terms, expected=methods[0] == METHOD)


def saved_prices(project, name: str) -> pl.DataFrame | None:
    """The prices the run settled on for a model, or None."""
    saved = getattr(project.results.get(name), "shadow", None)
    folder = project._saved_from  # the shadow_prices folder of the run it was loaded from
    if saved is None and folder is not None:
        path = Path(folder) / f"{name}.parquet"
        saved = pl.read_parquet(path) if path.exists() else None
    return saved if saved is not None and saved.height else None


def by_simulation(saved: pl.DataFrame | None) -> bool:
    """Whether zones closed as they filled up, so only those who chose last had the prices the run ended with."""
    return saved is not None and "simulation" in saved["method"].unique().to_list()


def call_inputs(call, shadow, term=as_terms) -> dict:
    """What a call on a step with shadow prices binds besides the spec: the prices the run settled on (the
    last choice of every chooser used them; with the simulation method only those who chose last did)."""
    from ...expression_values import Evaluator

    spec = call.spec
    if shadow is None:
        return {}
    if isinstance(shadow, ShadowPrices):
        if spec.shadow_pricing is None:
            raise SpecError(f"{spec.name}: shadow= gives prices to a spec with a shadow_pricing block")
        return {"shadow": shadow}
    if not isinstance(shadow, str) or shadow != "run":
        raise SpecError(f"{spec.name}: shadow= is 'run', None or shadow prices, not {shadow!r}")
    if spec.shadow_pricing is None or "shadow_pricing" not in call.step.options:
        return {}  # the step runs without prices
    name = spec.name
    saved = saved_prices(call.project, name)
    if saved is None:
        call.note(
            f"{name} asks for shadow prices and the run has none yet; "
            f"it has its utilities computed without them (shadow=None says so)"
        )
        return {}
    if by_simulation(saved):
        call.note(
            f"{name} used shadow_pricing: simulation, which moves some choosers again on streams of their own; "
            f"the call computes utilities for every chooser on the first sample and the final prices, so it is not their last choice"
        )
    data, rows, _ = call._prepared
    return {"shadow": prices_from(saved, Evaluator(call.compiled, data, rows), term)}
