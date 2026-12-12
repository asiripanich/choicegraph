"""Orchestration layer: wires steps together. No choice logic lives here.

Each step reads a context, returns its own result table, and the pipeline
attaches the result to a NEW context for later steps. Nothing is edited in
place, so every intermediate state can be checkpointed and inspected.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from .data import DataContext
from .engine import CompiledModel
from .rng import RandomStreams
from .shadow import ShadowPrices
from .spec import SpecError


@dataclass(frozen=True)
class Step:
    name: str
    model: CompiledModel
    writes: str                      # "table.column" the result is attached to
    how: str = "simulate"            # simulate | eet
    chunk_size: int | None = None

    @property
    def reads(self) -> set[str]:
        return {str(r) for r in self.model.spec.requires()}


def run_pipeline(steps: list[Step], ctx: DataContext, streams: RandomStreams,
                 checkpoint_dir: str | Path | None = None) -> tuple[DataContext, dict[str, pl.DataFrame]]:
    results: dict[str, pl.DataFrame] = {}
    for step in steps:
        table, column = step.writes.split(".")
        id_col = ctx.id_column(table)
        method = "eet" if step.how == "eet" else "monte_carlo"
        out = step.model.simulate(ctx, streams, step.chunk_size, method).rename({step.model.spec.name: column})
        results[step.name] = out
        if checkpoint_dir:
            Path(checkpoint_dir).mkdir(parents=True, exist_ok=True)
            out.write_parquet(Path(checkpoint_dir) / f"{step.name}.parquet")
        base = ctx.table(table)
        merged = base.join(out.rename({column: "_new"}), on=id_col, how="left", maintain_order="left")
        if column in base.columns:       # filtered-out rows keep their old value
            merged = merged.with_columns(pl.coalesce("_new", column).alias(column)).drop("_new")
        else:
            merged = merged.rename({"_new": column})
        ctx = ctx.with_table(table, merged)
    return ctx, results


# ================================================================ shadow pricing
# The loop lives here, not in the engine: the engine only takes a shadow price
# table and reports attractions. Two evaluators give the same answers:
#   NumPy  : bind once, then with_shadow(prices) reuses the design and utilities
#   kernel : fused.destination_utilities() stores rows x zones utilities once,
#            then every iteration is a compiled softmax and sum
TREATMENTS = ("solve", "freeze_prices", "freeze_locations")


@dataclass
class ShadowPriceResult:
    prices: ShadowPrices
    targets: np.ndarray               # (segments, zones), zones in prices.zone_ids order
    attractions: np.ndarray           # modelled, same shape
    iterations: int
    history: list                     # max relative error after each evaluation
    converged: bool
    treatment: str = "solve"
    evaluator: _NumpyEvaluator | _KernelEvaluator | None = None  # for logsums with or without the shadow price term

    @property
    def max_relative_error(self) -> float:
        return ShadowPrices.max_relative_error(self.attractions, self.targets)

    def report(self) -> pl.DataFrame:
        """Target, modelled attractions and shadow price per segment and zone.
        For a frozen-price run this is the table of target misses."""
        T, A = self.targets, self.attractions
        with np.errstate(divide="ignore", invalid="ignore"):
            rel = np.where(T > 0, (A - T) / T, np.where(A > 0, np.inf, 0.0))
        return self.prices.to_frame().with_columns(
            target=pl.Series(T.ravel()), modelled=pl.Series(A.ravel()), relative_error=pl.Series(rel.ravel()))

    def logsums(self, shadow: bool = True) -> np.ndarray:
        """Destination logsum per chooser at these prices. shadow=False strips
        the shadow price term (appraisal switch 2); True counts it (switch 1)."""
        if self.evaluator is None:
            raise ValueError("this shadow price result has no evaluator to compute logsums with")
        return self.evaluator.logsums(self.prices, shadow)


class _NumpyEvaluator:
    def __init__(self, model: CompiledModel, ctx: DataContext, weight: str | None):
        self.bound = model.bind(ctx)
        self.weight = weight
        self.zone_ids = self.bound.alt_ids
        self.totals = self.bound.shadow_totals(weight)

    def targets(self, ctx: DataContext, segments) -> np.ndarray:
        totals = {s: self.totals.get(s, 0.0) for s in segments}
        if self.bound.spec.shadow_price is None:
            raise SpecError(f"{self.bound.spec.name}: the spec has no shadow_price block")
        return ctx.shadow_targets(self.bound.spec.shadow_price.target.name, self.zone_ids, totals)

    def attractions(self, prices: ShadowPrices) -> np.ndarray:
        return self.bound.with_shadow(prices).attraction_matrix(self.weight, prices.segments)

    def logsums(self, prices: ShadowPrices, shadow: bool) -> np.ndarray:
        return self.bound.with_shadow(prices).logsums(shadow)


class _KernelEvaluator:
    def __init__(self, kernel, ctx: DataContext, weight: str, dtype):
        if weight is None:
            raise ValueError("the compiled kernel needs a weight column")
        self.kernel = kernel
        self.du = kernel.destination_utilities(ctx, weight, dtype)
        self.zone_ids = self.du.zone_ids
        self.totals = self.du.shadow_totals()

    def targets(self, ctx: DataContext, segments) -> np.ndarray:
        totals = {s: self.totals.get(s, 0.0) for s in segments}
        return ctx.shadow_targets(self.kernel.dest.spec.shadow_price.target.name, self.zone_ids, totals)

    def attractions(self, prices: ShadowPrices) -> np.ndarray:
        return self.du.attraction_matrix(prices)

    def logsums(self, prices: ShadowPrices, shadow: bool) -> np.ndarray:
        return self.du.logsums(prices, shadow)


def _evaluator(model, ctx, weight, kernel, dtype):
    if model.spec.shadow_price is None:
        raise SpecError(f"{model.spec.name}: the spec has no shadow_price block")
    if kernel is not None:
        if kernel.dest.spec is not model.spec:
            raise ValueError("the kernel was compiled for a different destination model")
        return _KernelEvaluator(kernel, ctx, weight, dtype)
    return _NumpyEvaluator(model, ctx, weight)


def solve_shadow_prices(model: CompiledModel, ctx: DataContext, weight: str | None = None, *,
                        start: ShadowPrices | None = None, max_iter: int = 50, tol: float = 0.005,
                        damping: float = 1.0, kernel=None, dtype=np.float64,
                        save: str | Path | None = None) -> ShadowPriceResult:
    """Iterate sp += damping * ln(T / A) until the largest relative error over
    zones with a target is below `tol` (0.5% by default).

    `start` warm-starts from earlier prices (a base run, say). `kernel` is a
    compiled fused.FusedDestinationMode for the same destination model: pass one
    stores destination utilities (dtype=np.float32 halves the memory), each
    iteration is a compiled softmax. `save` writes the prices to Parquet.
    """
    ev = _evaluator(model, ctx, weight, kernel, dtype)
    segments = tuple(sorted(ev.totals))
    T = ev.targets(ctx, segments)
    sp = ShadowPrices.from_targets(ev.zone_ids, segments, T)
    if start is not None:
        warm = start.with_segments(segments)
        sp = ShadowPrices(ev.zone_ids, segments, np.where(T > 0, np.nan_to_num(warm.aligned(ev.zone_ids),
                                                                                 neginf=0.0), -np.inf))
    history, converged, A = [], False, None
    for it in range(max_iter + 1):
        A = ev.attractions(sp)
        err = ShadowPrices.max_relative_error(A, T)
        history.append(err)
        if err < tol:
            converged = True
            break
        if it == max_iter:
            break
        sp = sp.update(A, T, damping)
    if save:
        sp.save(save)
    assert A is not None
    return ShadowPriceResult(sp, T, A, it, history, converged, "solve", ev)


def apply_shadow_prices(model: CompiledModel, ctx: DataContext, prices: ShadowPrices,
                        weight: str | None = None, *, kernel=None, dtype=np.float64) -> ShadowPriceResult:
    """Freeze prices (appraisal switch 3): use the given prices as they are, for
    example a base run's in a project run, and report how far attractions miss
    the targets instead of re-solving."""
    ev = _evaluator(model, ctx, weight, kernel, dtype)
    segments = tuple(sorted(set(ev.totals) | set(prices.segments)))
    T = ev.targets(ctx, segments)
    frozen = prices.with_segments(segments)
    sp = ShadowPrices(ev.zone_ids, segments, frozen.aligned(ev.zone_ids))
    A = ev.attractions(sp)
    err = ShadowPrices.max_relative_error(A, T)
    return ShadowPriceResult(sp, T, A, 0, [err], False, "freeze_prices", ev)


@dataclass
class DestinationResult:
    """Output of a constrained destination step: the chosen or branched rows,
    and the shadow prices with their report."""
    rows: pl.DataFrame
    shadow: ShadowPriceResult
    treatment: str


def run_destination(model: CompiledModel, ctx: DataContext, *, weight: str | None = None,
                    into: str = "dest_zone", how: str = "branch", streams: RandomStreams | None = None,
                    treatment: str = "solve", base: DestinationResult | None = None,
                    **solve_options) -> DestinationResult:
    """A shadow-priced destination step with the appraisal treatments.

    treatment
      solve            : find prices for this run (warm-started from `base` if given)
      freeze_prices    : use base.shadow.prices unchanged and report target misses
      freeze_locations : reuse the base run's destinations; in fractional runs
                         these are the base weights (base.rows), so only the
                         later models (mode, say) see the project
    how
      branch   : fractional, one row per destination with weight x probability
      simulate : micro-simulation, one destination per chooser (needs streams)

    Whether logsums count the shadow price is chosen when they are used:
    result.shadow.logsums(shadow=True | False).
    """
    if treatment not in TREATMENTS:
        raise ValueError(f"treatment must be one of {TREATMENTS}")
    if treatment != "solve" and base is None:
        raise ValueError(f"treatment {treatment!r} needs the base run's DestinationResult")
    if treatment == "freeze_locations":
        assert base is not None
        return DestinationResult(base.rows, base.shadow, treatment)
    if treatment == "freeze_prices":
        assert base is not None
        result = apply_shadow_prices(model, ctx, base.shadow.prices, weight)
    else:
        start = base.shadow.prices if base is not None else solve_options.pop("start", None)
        result = solve_shadow_prices(model, ctx, weight, start=start, **solve_options)
    bound = model.bind(ctx, shadow=result.prices)
    if how == "branch":
        if weight is None:
            raise ValueError("how='branch' needs a weight column")
        rows = bound.branch(weight=weight, into=into)
    elif how == "simulate":
        if streams is None:
            raise ValueError("how='simulate' needs random streams")
        rows = bound.simulate(streams).rename({model.spec.name: into})
    else:
        raise ValueError("how must be 'branch' or 'simulate'")
    return DestinationResult(rows, result, treatment)
