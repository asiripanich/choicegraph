"""Shadow prices for a choice among entities: the spec's `shadow_pricing:` block.

One constant per alternative is added to every chooser's utility of that
alternative and adjusted until demand fits supply. The spec says what to fit
(`balance:`):

    match   : demand == supply scaled to total demand (work and school places):
                 c += damping * ln(T / D)
    ceiling : demand <= supply. Constants are <= 0 and only bite where an
              alternative is over-subscribed (vacant floorspace, dwellings):
                 c = min(0, c + damping * ln(S / D))

An alternative that no chooser can take is left out of the fit: its supply holds
nobody, so `match` gives the others all of the demand.

The block also says how to solve it (`Solve`): the method, its rounds, its
tolerance and its damping.

Demand is each chooser's size (employees, a household's 1) times its weight,
times the probability. Fractional runs balance exact expected demand; micro
runs balance expected demand and then draw, so drawn demand can still miss
supply by sampling noise.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
import polars as pl

from ...engine import softmax
from ...errors import DataError, SpecError
from ...shadow import BALANCES

METHODS = ("expected",)  # the methods the core solves with; extensions add their own


def check_balance(value, where: str) -> str:
    """The spec's shadow_pricing.balance."""
    if value not in BALANCES:
        raise SpecError(f"{where}.balance must be one of {BALANCES}, got {value!r}")
    return str(value)


@dataclass(frozen=True)
class EntityShadowPrice:
    """The `shadow_pricing:` block of a choice among entities: what demand must fit."""

    supply: str  # attribute of the alternatives
    demand: str | None = None  # attribute of the chooser (None: each chooser counts 1)
    balance: str = "match"

    @classmethod
    def parse(cls, raw: dict, where: str) -> "EntityShadowPrice":
        where = f"{where}.shadow_pricing"
        if not isinstance(raw, dict) or "supply" not in raw:
            raise SpecError(f"{where}: needs at least 'supply'")
        unknown = set(raw) - {f.name for f in fields(cls)}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
        out = cls(**{k: raw[k] for k in raw})
        check_balance(out.balance, where)
        return out


@dataclass(frozen=True)
class Solve:
    """How the core solves a spec's shadow_pricing: block, from the block's own
    `method: expected`, `max_iterations: 200`, `damping: 1` and `tolerance: 0.005`."""

    method: str = "expected"
    max_iterations: int = 200
    damping: float = 1.0
    tolerance: float = 0.005

    @classmethod
    def parse(cls, raw, where: str) -> "Solve":
        where = f"{where}: shadow_pricing"
        if raw is None:
            return cls()
        if not isinstance(raw, dict):
            raise SpecError(f"{where} must be a mapping, e.g. {{method: expected, max_iterations: 200}}")
        unknown = set(raw) - {f.name for f in fields(cls)}
        if unknown:
            raise SpecError(f"{where}: the core's method does not take {sorted(unknown)}")
        out = cls(**raw)
        if out.method not in METHODS:
            raise SpecError(
                f"{where}.method: the core solves with {METHODS}, not {out.method!r}"
                + (
                    "; ctramp, daysim and simulation are ActivitySim's methods: name kind: activitysim.location in the step"
                    if out.method in ("ctramp", "daysim", "simulation")
                    else ""
                )
            )
        if not (isinstance(out.max_iterations, int) and out.max_iterations >= 0):
            raise SpecError(f"{where}.max_iterations must be a whole number >= 0")
        if not out.damping > 0 or not out.tolerance > 0:
            raise SpecError(f"{where}: damping and tolerance must be > 0")
        return cls(out.method, int(out.max_iterations), float(out.damping), float(out.tolerance))

    @classmethod
    def of_step(cls, options: dict, where: str) -> "Solve":
        return cls.parse(options.get("shadow_pricing"), where)


@dataclass
class CapacityResult:
    constants: np.ndarray  # per alternative, added to utility
    supply: np.ndarray
    demand: np.ndarray  # modelled (expected) demand at the constants
    iterations: int
    converged: bool
    history: list
    balance: str

    def report(self, alt_ids) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "alternative": np.asarray(alt_ids),
                "supply": self.supply,
                "demand": self.demand,
                "constant": self.constants,
            }
        )


def balance(
    U0: np.ndarray,
    demand: np.ndarray,
    supply: np.ndarray,
    mode: str = "match",
    *,
    damping: float = 1.0,
    tol: float = 0.005,
    max_iter: int = 200,
    start: np.ndarray | None = None,
) -> CapacityResult:
    """Find per-alternative constants so demand fits supply (see module docstring).

    U0 is choosers x alternatives utilities (-inf where unavailable), demand the
    chooser sizes x weights, supply one value per alternative.
    """
    if mode not in BALANCES:
        raise ValueError(f"mode must be one of {BALANCES}")
    S = np.asarray(supply, float)
    d = np.asarray(demand, float)
    if not np.isfinite(S).all() or (S < 0).any():
        raise DataError("shadow price supply must be finite and >= 0 for every alternative")
    asks = d > 0
    reach = np.isfinite(U0).any(axis=0, where=asks[:, None]) if asks.any() else np.ones(len(S), bool)
    if mode == "match":
        if S[reach].sum() <= 0:
            raise DataError("shadow price supply is zero for every alternative")
        S = S / S[reach].sum() * d.sum()
    elif d.sum() > S[reach].sum() * (1 + 1e-12):
        raise DataError(
            f"total demand {d.sum():,.1f} is more than total supply {S[reach].sum():,.1f}, so no prices can fit it"
        )
    ok = reach & (S > 0)
    c = np.zeros(len(S)) if start is None else np.asarray(start, float).copy()
    c = np.where(S > 0, np.nan_to_num(c, neginf=0.0), -np.inf)
    history, converged, D = [], False, None
    for it in range(max_iter + 1):
        D = d @ softmax(U0 + c[None, :])
        gaps = (D[ok] - S[ok]) / S[ok]
        # under a ceiling, an alternative below its supply is right only without a price: one that a start has too low
        # holds demand away for nothing
        gaps = np.abs(gaps) if mode == "match" else np.where(c[ok] < 0, np.abs(gaps), np.maximum(gaps, 0.0))
        err = float(gaps.max(initial=0.0))
        history.append(err)
        if err <= tol:
            converged = True
            break
        if it == max_iter:
            break
        step = np.zeros_like(c)
        pos = (S > 0) & (D > 0)
        step[pos] = damping * np.log(S[pos] / D[pos])
        if mode == "match":
            c = np.where(S > 0, c + step, -np.inf)
        else:
            c = np.where(S > 0, np.minimum(0.0, c + np.where(D > 0, step, -c)), -np.inf)
    assert D is not None
    return CapacityResult(c, S, D, it, converged, history, mode)
