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

from ..data import DataError
from ..shadow import ShadowPrices, same_targets
from ..spec import SpecError
from .capacity import Solve
from .choice import ChoiceResult, _stream
from .layout import Layout

METHOD = "expected"
HOLD_GB = 4.0  # the most a model with no sample may hold of every chooser's utilities, in GB
# each chunk's demand is rounded to a multiple of this before it is added, so the sum is exact in any order: a run in
# blocks, or in other chunks, adds up the same demand, finds the same prices and makes the same choices
GRAIN = 2.0**-24


@dataclass
class _Held:
    """One chunk of choosers, as the rounds need them."""

    keys: np.ndarray  # (n,) int64: the choosers
    U: np.ndarray  # (n, J) float32: utilities without prices, sample correction included; -inf where not available
    cols: (
        np.ndarray | None
    )  # (n, J) int32: the zone (a column of the prices) of each utility; None: every zone in order
    labels: np.ndarray  # (n,) each chooser's segment, as text (the row of its prices once every segment is known)
    weight: np.ndarray  # (n,) float32


def solve(ctx, model, compiled, how: Solve, prepared=None) -> ChoiceResult:
    """The zone model run with shadow prices found by the expected method (see the module's docstring).
    `prepared`: the step's rows, when the caller has made them ready already."""
    name, zones = model.name, model.alternatives_from
    if model.shadow_pricing is None:
        raise SpecError(f"{name}: the spec has no shadow_pricing: block (supply:, segment:)")
    if model.nests:
        raise SpecError(f"{name}: the expected method needs a multinomial model; this one has nests")
    project = ctx.project
    team = project._team
    prepared = ctx.prepare(model) if prepared is None else prepared
    held, zone_ids, supply = _hold(ctx, compiled, prepared)
    segments = tuple(sorted(set().union(*team.gather("shadow segments", set(supply)))))
    S = np.zeros((len(segments), len(zone_ids)))  # the supply by segment and zone, as the spec gives it
    for i, segment in enumerate(segments):
        if segment in supply:
            S[i] = supply[segment]
    if not team.alone:  # a worker with no chooser of a segment has zeros for its supply
        S = np.max(team.gather("shadow supply", S), axis=0)
    code = {s: i for i, s in enumerate(segments)}
    for part in held:
        part.labels = np.array([code[s] for s in part.labels.tolist()], np.int32)
    keys = np.concatenate([part.keys for part in held]) if held else np.zeros(0, np.int64)
    order = np.argsort(keys)
    of = (keys[order], np.concatenate([p.labels for p in held])[order] if held else np.zeros(0, np.int32))
    group = _groups(S)  # the rounds have one row of prices per group of segments that share their supply
    for part in held:
        part.labels = group[part.labels]
    shared = np.zeros((int(group.max(initial=-1)) + 1, len(zone_ids)))
    shared[group] = S
    prices = ShadowPrices(zone_ids, tuple(str(g) for g in range(len(shared))), np.where(shared > 0, 0.0, -np.inf))
    ceiling = model.shadow_pricing.balance == "ceiling"
    saved = _saved(ctx, name, segments, zone_ids, S, scaled=not ceiling)
    if saved is not None:
        prices = _start_from(prices, saved, dict(zip(segments, group.tolist(), strict=True)))
    converged, rounds, log = False, 0, []
    for rounds in range(1, how.max_iterations + 1):
        demand = team.sum("shadow: expected demand", _demand(held, prices.values))
        gaps = _over_gaps(demand, shared, prices.values) if ceiling else _off_gaps(demand, scaled(shared, demand))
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
            prices = prices.update(demand, scaled(shared, demand), how.damping)
    ctx.record_shadow(name, METHOD, log)
    del held
    if not converged:
        warnings.warn(
            f"{name}: the expected method's demand is still more than {how.tolerance:.1%} off the supply after "
            f"{how.max_iterations} rounds; max_iterations: in its shadow_pricing: gives it more",
            stacklevel=2,
        )
    # each segment has its group's prices; in_sample: the sample the prices were found on
    prices = ShadowPrices(zone_ids, segments, prices.values[group], in_sample=False)
    final = prepared.run(compiled, entity=zones, shadow=prices)
    modelled = team.sum("shadow: modelled", _modelled(final, of, prices))
    target = S if ceiling else scaled(S, modelled)
    return dataclasses.replace(final, shadow=_frame(prices, target, modelled, rounds, converged))


def _groups(supply: np.ndarray) -> np.ndarray:
    """(segments,) each segment's group: segments with the same supply in every zone share it (the MTC work place
    model's income groups, whose supply is every job), as the simulation method has them (location.py `_together`)."""
    of: dict[bytes, int] = {}
    return np.array([of.setdefault(row.tobytes(), len(of)) for row in supply], np.int32)


def scaled(supply: np.ndarray, demand: np.ndarray) -> np.ndarray:
    """The supply scaled to each segment's demand: balance: match compares shares."""
    have, given = demand.sum(axis=1, keepdims=True), supply.sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(given > 0, supply * have / given, 0.0)


def _over_gaps(demand: np.ndarray, supply: np.ndarray, values: np.ndarray) -> np.ndarray:
    """balance: ceiling. How far each segment and zone is off: over its supply, or held below it by a price it no
    longer needs (a negative price on a zone under its supply)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        over = np.where(supply > 0, (demand - supply) / supply, 0.0)
    held = (values < 0) & np.isfinite(values) & (supply > 0)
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


def _hold(ctx, compiled, prepared) -> tuple[list[_Held], np.ndarray, dict[str, np.ndarray]]:
    """Every chooser's utilities of their sampled zones, a chunk at a time, with no prices: (the chunks, the zone ids,
    the supply of each segment seen)."""
    spec = compiled.spec
    eet, _, draws = _stream(compiled, ctx.project.streams, ctx.mode, None)
    held: list[_Held] = []
    supply: dict[str, np.ndarray] = {}
    zone_ids = None
    total = prepared.rows.height
    for bound in prepared.model_chunks(
        compiled, draws=draws, sample_method="poisson" if eet else None, terms=False, skip_stranded=True
    ):
        if zone_ids is None:
            zone_ids = np.asarray(bound.every_alt_id)
            if bound.drawn is None and total * len(zone_ids) * 4 > HOLD_GB * 2**30:
                raise SpecError(
                    f"{spec.name}: the expected method would hold {total:,} choosers' utilities for all "
                    f"{len(zone_ids):,} zones ({total * len(zone_ids) * 4 / 2**30:.1f} GB); give the spec "
                    f"sample: so each chooser holds only the zones they drew"
                )
        if not bound.n:
            continue
        labels = bound.shadow_segments().astype(str)
        new = tuple(dict.fromkeys(labels.tolist()) - supply.keys())
        if new:
            for segment, row in zip(new, bound.shadow_supply_rows(new), strict=True):
                supply[segment] = row
        w = bound.choosers["weight"].to_numpy() if "weight" in bound.choosers.columns else np.ones(bound.n)
        U = np.asarray(bound.utilities(shadow=False), np.float32)
        cols = None if bound.drawn is None else np.asarray(bound.drawn, np.int32)
        held.append(_Held(np.asarray(bound.ids, np.int64), U, cols, labels, np.asarray(w, np.float32)))
        del bound
    assert zone_ids is not None  # model_chunks binds at least one (empty) chunk
    return held, zone_ids, supply


def _demand(held: list[_Held], values: np.ndarray) -> np.ndarray:
    """The expected choices by segment and zone with these prices: each chooser's probabilities, weighted."""
    S, Z = values.shape
    out = np.zeros(S * Z)
    for part in held:
        seg = part.labels.astype(np.int64)
        price = values[seg] if part.cols is None else values[seg[:, None], part.cols]
        V = part.U.astype(np.float64) + price
        top = V.max(axis=1, keepdims=True)
        reach = np.isfinite(top[:, 0])  # a chooser with no zone open to them chooses nothing
        with np.errstate(invalid="ignore"):
            E = np.where(reach[:, None], np.exp(V - np.where(reach[:, None], top, 0.0)), 0.0)
        total = E.sum(axis=1, keepdims=True)
        P = np.divide(E, total, out=np.zeros_like(E), where=total > 0) * part.weight[:, None]
        cols = np.broadcast_to(np.arange(Z), P.shape) if part.cols is None else part.cols
        part_demand = np.bincount((seg[:, None] * Z + cols).ravel(), weights=P.ravel(), minlength=S * Z)
        out += np.round(part_demand / GRAIN) * GRAIN
    return out.reshape(S, Z)


def _modelled(final: ChoiceResult, of: tuple[np.ndarray, np.ndarray], prices: ShadowPrices) -> np.ndarray:
    """The final run's choices by segment and zone (weights in fractional mode); `of` is (choosers in key order,
    their segment codes)."""
    keys, codes = of
    out = np.zeros(prices.values.shape)
    if len(final.keys):
        rows = codes[np.searchsorted(keys, final.keys.astype(np.int64))].astype(np.int64)
        pos = {int(z): j for j, z in enumerate(prices.zone_ids.tolist())}
        cols = np.array([pos[int(z)] for z in final.options.tolist()], np.int64)
        np.add.at(out, (rows, cols), np.asarray(final.weight, float))
    return out


def _saved(ctx, name: str, segments, zone_ids, supply: np.ndarray, *, scaled: bool) -> pl.DataFrame | None:
    """The prices to start from: the loop's iteration before, else the run folder that the shadow_prices option
    names, else (a scenario's run) the base run's, where a zone's supply is the same in the scenario. Prices of
    another method are not a start for this one."""
    before = ctx.iteration_before(name)
    if before is not None and before.shadow is not None:
        return _of_method(before.shadow, f"{name}: the loop's iteration before")
    folder = ctx.project.options.get("shadow_prices")
    if not folder:
        base = getattr(ctx.project, "_warm_prices", None)
        path = None if base is None else Path(base) / f"{name}.parquet"
        if path is None or not path.exists():
            return None
        saved = pl.read_parquet(path)
        if saved["method"].unique().to_list() != [METHOD]:  # the base solved it another way: start afresh
            return None
        return same_targets(saved, segments, zone_ids, supply, scaled=scaled)
    path = Layout.of(ctx.project.decl.root / Path(folder)).shadow / f"{name}.parquet"
    if not path.exists():
        raise DataError(f"{name}: the shadow_prices option names {folder}, which has no {path}")
    return _of_method(pl.read_parquet(path), str(path))


def _of_method(saved: pl.DataFrame, where: str) -> pl.DataFrame:
    methods = saved["method"].unique().to_list()
    if methods and methods != [METHOD]:
        raise DataError(f"{where} holds prices of the method {methods[0]}, and this step uses {METHOD}")
    return saved


def _start_from(prices: ShadowPrices, saved: pl.DataFrame, seg: dict[str, int]) -> ShadowPrices:
    """The saved prices where they have the segment and zone; a closed zone stays closed. `seg` is the row of
    `prices` of each segment; segments that share a row saved the same prices."""
    values = prices.values.copy()
    pos = {int(z): j for j, z in enumerate(prices.zone_ids.tolist())}
    for s, z, v in saved.select("segment", "zone", "value").iter_rows():
        if s in seg and z in pos and np.isfinite(values[seg[s], pos[z]]) and np.isfinite(v):
            values[seg[s], pos[z]] = v
    return ShadowPrices(prices.zone_ids, prices.segments, values)


def _frame(
    prices: ShadowPrices, target: np.ndarray, modelled: np.ndarray, rounds: int, converged: bool
) -> pl.DataFrame:
    """The prices and the fit, by segment and zone, in the columns of the ActivitySim methods' table."""
    S, Z = prices.values.shape
    return pl.DataFrame(
        {
            "segment": np.repeat(np.asarray(prices.segments, dtype=object), Z).astype(str),
            "zone": np.tile(prices.zone_ids, S),
            "method": np.full(S * Z, METHOD),
            "target": target.ravel(),
            "modelled": modelled.ravel(),
            "value": prices.values.ravel(),
            "iterations": np.full(S * Z, rounds),
            "converged": np.full(S * Z, converged),
        }
    )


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
    values = np.zeros((len(segments), len(zones)))
    seg = {s: i for i, s in enumerate(segments)}
    pos = {int(z): j for j, z in enumerate(zones.tolist())}
    for s, z, v in saved.select("segment", "zone", "value").iter_rows():
        if z in pos:
            values[seg[s], pos[z]] = v
    terms = term(methods[0], values, bound.shadow_supply_rows(segments))
    return ShadowPrices(zones, segments, terms, in_sample=methods[0] != METHOD)


def call_inputs(call, shadow, term=as_terms) -> dict:
    """What a call on a step with shadow prices binds besides the spec: the prices the run settled on (the
    last choice of every chooser used them; with the simulation method only those who chose last did)."""
    from ..engine import BoundModel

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
    project, name = call.project, spec.name
    result = project.results.get(name)
    saved = getattr(result, "shadow", None)
    folder = getattr(project, "_saved_from", None)  # the shadow_prices folder of the run it was loaded from
    if saved is None and folder is not None:
        path = Path(folder) / f"{name}.parquet"
        saved = pl.read_parquet(path) if path.exists() else None
    if saved is None or not saved.height:
        call.note(
            f"{name} asks for shadow prices and the run has none yet; "
            f"it has its utilities computed without them (shadow=None says so)"
        )
        return {}
    if "simulation" in saved["method"].unique().to_list():
        call.note(
            f"{name} used shadow_pricing: simulation, which moves some choosers again on streams of their own; "
            f"the call computes utilities for every chooser on the first sample and the final prices, so it is not their last choice"
        )
    data, rows, _ = call._prepared
    return {"shadow": prices_from(saved, BoundModel(call.compiled, data, rows, build=False), term)}
