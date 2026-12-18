"""Shadow prices for a choice among entities: the spec's `shadow_pricing:` block.

One constant per alternative is added to every chooser's utility of that
alternative and adjusted until demand fits supply. The spec says what to fit
(`balance:`):

    match   : demand == supply scaled to total demand (work and school places):
                 c += damping * ln(T / D)
    ceiling : demand <= supply. Constants are <= 0 and only bite where an
              alternative is over-subscribed (vacant floorspace, dwellings):
                 c = min(0, c + damping * ln(S / D))
    price   : the same constraint, reported as a price. With utility linear in
              price, a constant c is the same as raising the price by c / b_price,
              so the balanced prices are written back to the alternatives and
              a later run starts from the market price.

The step says how to solve it (`with: {shadow_pricing: {...}}`, `Solve`): the
method, its rounds, its tolerance and its damping.

Demand is each chooser's size (employees, a household's 1) times its weight,
times the probability. Fractional runs balance exact expected demand; micro
runs balance expected demand and then draw, so drawn demand can still miss
supply by sampling noise.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ..data import DataError
from ..spec import SpecError

MODES = ("match", "ceiling", "price")
RENAMED_MODES = {"target": "match", "shadow": "ceiling"}  # the balance names before shadow_pricing:
METHODS = ("expected",)  # the methods the core solves with; extensions add their own
MOVED_TO_STEP = {"damping": "damping", "tol": "tolerance", "max_iter": "max_iterations"}


def check_balance(value, where: str, allowed: tuple[str, ...] = MODES) -> str:
    """The spec's shadow_pricing.balance, with a pointer to the new name for an old one."""
    if value in RENAMED_MODES:
        raise SpecError(f"{where}.balance: {value} is now {RENAMED_MODES[value]}")
    if value not in allowed:
        raise SpecError(f"{where}.balance must be one of {allowed}, got {value!r}")
    return str(value)


@dataclass(frozen=True)
class EntityShadowPrice:
    """The `shadow_pricing:` block of a choice among entities: what demand must fit."""

    supply: str  # attribute of the alternatives
    demand: str | None = None  # attribute of the chooser (None: each chooser counts 1)
    balance: str = "match"
    price: str = "price"  # attribute adjusted when balance is price

    @classmethod
    def parse(cls, raw: dict, where: str) -> "EntityShadowPrice":
        where = f"{where}.shadow_pricing"
        if not isinstance(raw, dict) or "supply" not in raw:
            raise SpecError(f"{where}: needs at least 'supply'")
        moved = sorted(set(raw) & set(MOVED_TO_STEP))
        if moved:
            said = ", ".join(f"{MOVED_TO_STEP[k]}: {raw[k]}" for k in moved)
            raise SpecError(
                f"{where}: {', '.join(moved)} say how to solve it, so they go in the step: with: {{shadow_pricing: {{{said}}}}}"
            )
        unknown = set(raw) - {"supply", "demand", "balance", "price"}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
        out = cls(**{k: raw[k] for k in raw})
        check_balance(out.balance, where)
        return out


@dataclass(frozen=True)
class Solve:
    """How the core solves a spec's shadow_pricing: block, from the step's
    `with: {shadow_pricing: {method: expected, max_iterations: 200, damping: 1, tolerance: 0.005}}`."""

    method: str = "expected"
    max_iterations: int = 200
    damping: float = 1.0
    tolerance: float = 0.005

    @classmethod
    def parse(cls, raw, where: str) -> "Solve":
        where = f"{where}: with: shadow_pricing"
        if raw is None:
            return cls()
        if not isinstance(raw, dict):
            raise SpecError(f"{where} must be a mapping, e.g. {{method: expected, max_iterations: 200}}")
        unknown = set(raw) - {"method", "max_iterations", "damping", "tolerance"}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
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
        return cls.parse((options.get("with") or {}).get("shadow_pricing"), where)


@dataclass
class CapacityResult:
    constants: np.ndarray  # per alternative, added to utility
    supply: np.ndarray
    demand: np.ndarray  # modelled (expected) demand at the constants
    iterations: int
    converged: bool
    history: list
    balance: str
    price_coef: float | None = None

    @property
    def price_change(self) -> np.ndarray | None:
        """Price rise per alternative that the constants stand for (balance: price)."""
        if self.price_coef is None:
            return None
        return np.where(np.isfinite(self.constants), self.constants / self.price_coef, np.nan)

    def report(self, alt_ids) -> pl.DataFrame:
        df = pl.DataFrame(
            {
                "alternative": np.asarray(alt_ids),
                "supply": self.supply,
                "demand": self.demand,
                "constant": self.constants,
            }
        )
        if self.price_coef is not None:
            df = df.with_columns(price_change=pl.Series(self.price_change))
        return df


def _softmax(U: np.ndarray) -> np.ndarray:
    m = U.max(axis=1, keepdims=True)
    m = np.where(np.isfinite(m), m, 0.0)
    e = np.exp(U - m)
    s = e.sum(axis=1, keepdims=True)
    return e / np.where(s > 0, s, 1.0)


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
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    S = np.asarray(supply, float)
    d = np.asarray(demand, float)
    if not np.isfinite(S).all() or (S < 0).any():
        raise DataError("shadow price supply must be finite and >= 0 for every alternative")
    if mode == "match":
        if S.sum() <= 0:
            raise DataError("shadow price supply is zero for every alternative")
        S = S / S.sum() * d.sum()
    elif d.sum() > S.sum() * (1 + 1e-12):
        raise DataError(
            f"total demand {d.sum():,.1f} is more than total supply {S.sum():,.1f}, so no prices can fit it"
        )
    c = np.zeros(len(S)) if start is None else np.asarray(start, float).copy()
    c = np.where(S > 0, np.nan_to_num(c, neginf=0.0), -np.inf)
    history, converged, D = [], False, None
    for it in range(max_iter + 1):
        D = d @ _softmax(U0 + c[None, :])
        if mode == "match":
            ok = S > 0
            err = float(np.max(np.abs(D[ok] - S[ok]) / S[ok])) if ok.any() else 0.0
        else:
            over = S > 0
            err = float(np.max(np.maximum(D[over] - S[over], 0) / S[over])) if over.any() else 0.0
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
