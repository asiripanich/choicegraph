"""Shadow prices for a choice among entities: the spec's `shadow_pricing:` block.

One constant per alternative is added to every chooser's utility of that
alternative and adjusted until demand fits supply. The spec says what to fit
(`balance:`):

    match   : demand == supply scaled to total demand (work and school places):
                 c += damping * ln(T / D)
    ceiling : demand <= supply. Constants are <= 0 and only bite where an
              alternative is over-subscribed (vacant floorspace, dwellings):
                 c = min(0, c + damping * ln(S / D))

The block also says how to solve it (`Solve`): the method, its rounds, its
tolerance and its damping.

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

MODES = ("match", "ceiling")
METHODS = ("expected",)  # the methods the core solves with; extensions add their own


def check_balance(value, where: str, allowed: tuple[str, ...] = MODES) -> str:
    """The spec's shadow_pricing.balance, with a pointer to the new name for an old one."""
    if value not in allowed:
        raise SpecError(f"{where}.balance must be one of {allowed}, got {value!r}")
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
        unknown = set(raw) - {"supply", "demand", "balance"}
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
        unknown = set(raw) - {"method", "max_iterations", "damping", "tolerance"}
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
        if isinstance(out.max_iterations, bool) or not isinstance(out.max_iterations, int) or out.max_iterations < 0:
            raise SpecError(f"{where}.max_iterations must be a whole number >= 0")
        for name, value in (("damping", out.damping), ("tolerance", out.tolerance)):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise SpecError(f"{where}: {name} is a number above 0, not {value!r}")
        if not out.damping > 0 or not out.tolerance > 0:
            raise SpecError(f"{where}: damping and tolerance must be > 0")
        return cls(out.method, int(out.max_iterations), float(out.damping), float(out.tolerance))

    @classmethod
    def of_step(cls, options: dict, where: str) -> "Solve":
        return cls.parse(options.get("shadow_pricing"), where)

    @classmethod
    def of_model_step(cls, options: dict, model) -> "Solve":
        """The settings of a model step with no kind that finds shadow prices (a choice among a model's alternatives,
        not among entities): refused when the spec or the settings do not give one the core solves."""
        name = model.name
        if model.alternatives_from is None or model.sequence is not None:
            raise SpecError(f"{name}: shadow_pricing: is for a destination model (alternatives_from: zones)")
        given = options.get("shadow_pricing") or {}
        if isinstance(given, dict) and given.get("method") is None:
            raise SpecError(
                f"{name}: shadow_pricing: on a model step runs the core's expected method, which is "
                f"opt-in: say method: expected. ActivitySim's methods run with kind: activitysim.location"
            )
        if model.shadow_pricing is None:
            raise SpecError(f"{name}: shadow_pricing: needs a shadow_pricing block (supply:, segment:) in the spec")
        return cls.of_step(options, name)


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
