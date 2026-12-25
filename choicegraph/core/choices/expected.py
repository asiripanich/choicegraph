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
   that supplies nothing is closed to its segment. Segments with the same supply in every zone (income groups that
   compete for the same jobs) share it, and one price per zone: only the sum of their demand is held to it.
3. The model runs once more with the final prices and chooses as any run does. Its sample model draws without
   them, so each chooser has the sample the prices were found on: with the prices in the sample model too (as
   ActivitySim's methods have them), the sample correction gives back part of each price, and on a small sample
   the zones end up far from their supply.

The result's `shadow` table (and `state/shadow_prices/<model>.parquet`) has the same columns as the ActivitySim
methods': segment, zone, method, target (the supply scaled to the segment's choosers), modelled (the final run's
choices), value (the price), iterations and converged (whether the expected demand came within `tolerance` of
the supply in every zone that some chooser could reach). Of segments that share their supply, only the sums over
them are comparable: each one's own choices follow the model, not the target.

The spec's `balance:` says what the prices aim at. `match` (the default) gives each zone its share of the
segment's choosers: the supply is scaled to the number choosing. `ceiling` treats the supply as a cap: a zone
over it gets a negative price, a zone under it has none, and the supply is not scaled (the target column holds
the supply as given). With a ceiling, a zone with no supply is closed and the prices only ever push choosers away.
"""

from __future__ import annotations

import dataclasses
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ...shadow import ShadowPrices
from .capacity import Solve
from .choice import ChoiceResult, _stream, weights_of
from .shadow_targets import ShadowTargets, saved_values

METHOD = "expected"
HOLD_GB = 4.0  # the most a model with no sample may hold of every chooser's utilities, in GB
# each chunk's demand is rounded to a multiple of this before it is added, so the sum is exact in any order: a run in
# blocks, or in other chunks, adds up the same demand, finds the same prices and makes the same choices
GRAIN = 2.0**-24


@dataclass
class _Held:
    """One chunk of choosers, as the rounds need them."""

    U: np.ndarray  # (n, J) float32: utilities without prices, sample correction included; -inf where not available
    cols: (
        np.ndarray | None
    )  # (n, J) int32: the zone (a column of the prices) of each utility; None: every zone in order
    weight: np.ndarray  # (n,) float32
    row: np.ndarray  # (n,) int64: the row of the prices each chooser's segment has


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
    prices = ShadowPrices(zone_ids, tuple(str(g) for g in range(len(shared))), np.where(shared > 0, 0.0, -np.inf))
    ceiling = model.shadow_pricing.balance == "ceiling"
    saved = targets.saved_prices(scaled=not ceiling)
    if saved is not None:  # a closed zone stays closed; segments that share a row saved the same prices
        for row, was in zip(group, saved, strict=True):
            values = prices.values[row]
            values[:] = np.where(np.isfinite(values) & np.isfinite(was), was, values)
    converged, rounds, log = False, 0, []
    reach = np.ones(shared.shape, bool)  # the zones that some chooser can take: the others' supply holds nobody
    for rounds in range(1, how.max_iterations + 1):
        demand = team.sum("shadow: expected demand", _demand(held, prices.values))
        reach = demand > 0
        target = shared if ceiling else scaled(shared, demand, reach)
        gaps = _over_gaps(demand, shared, prices.values) if ceiling else _off_gaps(demand, target)
        worst = float(gaps.max(initial=0.0))
        converged = worst <= how.tolerance
        log.append(
            {
                "round": rounds,
                "zones_off": int((gaps > how.tolerance).sum()),
                "worst_gap": worst,
                "converged": converged,
            }
        )
        if converged:
            break
        if ceiling:
            prices = _lowered(prices, demand, shared, how.damping)
        else:
            prices = prices.update(demand, target, how.damping)
    ctx.record_shadow(name, METHOD, log)
    del held
    if not converged:
        warnings.warn(
            f"{name}: the expected method's demand is still more than {how.tolerance:.1%} off the supply after "
            f"{how.max_iterations} rounds; max_iterations: in its shadow_pricing: gives it more",
            stacklevel=2,
        )
    # each segment has its group's prices; in_sample: the sample the prices were found on
    prices = ShadowPrices(zone_ids, targets.segments, prices.values[group], in_sample=False)
    final = prepared.run(compiled, shadow=prices)
    modelled = targets.chosen(final)
    aim = S if ceiling else scaled(S, modelled, reach[group])
    return dataclasses.replace(final, shadow=targets.table(prices.values, aim, modelled, rounds, converged))


def scaled(supply: np.ndarray, demand: np.ndarray, reach: np.ndarray) -> np.ndarray:
    """The supply scaled to each segment's demand: balance: match compares shares. reach: the zones that some chooser of
    the segment can take, whose supply adds up to the demand."""
    have, given = demand.sum(axis=1, keepdims=True), np.where(reach, supply, 0.0).sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(given > 0, supply * have / given, 0.0)


def _over_gaps(demand: np.ndarray, supply: np.ndarray, values: np.ndarray) -> np.ndarray:
    """balance: ceiling. How far each segment and zone is off: over its supply, or held below it by a price it no
    longer needs (a negative price on a zone under its supply). A zone that no chooser can reach is not off."""
    with np.errstate(divide="ignore", invalid="ignore"):
        over = np.where(supply > 0, (demand - supply) / supply, 0.0)
    held = (values < 0) & np.isfinite(values) & (supply > 0) & (demand > 0)
    return np.where(held, np.abs(over), np.maximum(over, 0.0))


def _lowered(prices: ShadowPrices, demand: np.ndarray, supply: np.ndarray, damping: float) -> ShadowPrices:
    """balance: ceiling. price = min(0, price + damping * ln(supply / demand)): a zone over its supply gets a
    negative price, and a price comes back toward 0 as the zone falls under. A zone no one chooses keeps its price."""
    values = prices.values
    step = np.zeros_like(values)
    ok = (supply > 0) & (demand > 0) & np.isfinite(values)
    step[ok] = damping * np.log(supply[ok] / demand[ok])
    new = np.where(ok, np.minimum(0.0, values + step), values)
    return ShadowPrices(prices.zone_ids, prices.segments, new, prices.in_sample)


def _off_gaps(demand: np.ndarray, target: np.ndarray) -> np.ndarray:
    """The relative gap between demand and target of each segment and zone; 0 where no chooser can reach it."""
    judged = (target > 0) & (demand > 0)
    gaps = np.zeros(np.shape(target))
    gaps[judged] = np.abs(demand[judged] - target[judged]) / target[judged]
    return gaps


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


def _demand(held: list[_Held], values: np.ndarray) -> np.ndarray:
    """The expected choices by segment and zone with these prices: each chooser's probabilities, weighted."""
    S, Z = values.shape
    out = np.zeros(S * Z)
    for part in held:
        row = part.row
        price = values[row] if part.cols is None else values[row[:, None], part.cols]
        V = part.U.astype(np.float64) + price
        top = V.max(axis=1, keepdims=True)
        reach = np.isfinite(top[:, 0])  # a chooser with no zone open to them chooses nothing
        with np.errstate(invalid="ignore"):
            E = np.where(reach[:, None], np.exp(V - np.where(reach[:, None], top, 0.0)), 0.0)
        total = E.sum(axis=1, keepdims=True)
        P = np.divide(E, total, out=np.zeros_like(E), where=total > 0) * part.weight[:, None]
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
    return ShadowPrices(zones, segments, terms, in_sample=methods[0] != METHOD)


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
    from ...evaluator import Evaluator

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
