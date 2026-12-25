"""Shadow prices for a choice among entities: the spec's `shadow_pricing:` block.

One constant per alternative is added to every chooser's utility of that
alternative and adjusted until demand fits supply. The spec says what to fit
(`balance:`):

    match   : demand == supply scaled to total demand (work and school places):
                 c += damping * ln(T / D)
    ceiling : demand <= supply. Constants are <= 0 and only bite where an
              alternative is over-subscribed (vacant floorspace, dwellings):
                 c = min(0, c + damping * ln(S / D))

An alternative that no chooser can take (`can_take`) is left out of the fit: its
supply holds nobody, so `match` gives the others all of the demand. One that can
be taken and that nobody takes is held empty by its constant alone, and gets a
new one (`moved`).

The rules (`can_take`, `gaps`, `moved`, `capped`) are also those of the expected method for
a zone model (core.choices.expected), which has a row of prices per segment.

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
RULED_OUT = 50.0  # an alternative whose utility is this far below a chooser's best is not theirs to take, as with -999
GRAIN = (
    2.0**-24
)  # the expected method rounds demand to a multiple of this (6e-8 choosers), so less than half of it is 0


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

    def not_settled(self, model: str) -> str:
        """The warning about a model whose prices are not found after every round."""
        return (
            f"{model}: the expected demand is still more than {self.tolerance:.1%} off the supply after "
            f"{self.max_iterations} rounds of shadow prices; max_iterations: in its shadow_pricing: gives it more"
        )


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


def can_take(U: np.ndarray) -> np.ndarray:
    """Which alternatives each chooser can take, from their utilities with no prices: not one that is unavailable, and
    not one that a utility such as -999 rules out, which no price should bring back. It asks for no demand, which a
    price takes away too."""
    return U > U.max(axis=1, keepdims=True, initial=-np.inf) - RULED_OUT


def gaps(demand: np.ndarray, target: np.ndarray, prices: np.ndarray, mode: str, reach: np.ndarray) -> np.ndarray:
    """How far demand is off the target of each alternative, as a share of the target. More than the target is off.
    Less is off only where some chooser can take the alternative (reach), and under a ceiling only where it has a
    price, which holds them away for nothing."""
    counted = (target > 0) & ((demand > 0) | (target > GRAIN))
    off = np.zeros(np.shape(target))
    off[counted] = (demand[counted] - target[counted]) / target[counted]
    return np.where(reach if mode == "match" else reach & (prices != 0), np.abs(off), np.maximum(off, 0.0))


def moved(
    prices: np.ndarray, demand: np.ndarray, target: np.ndarray, mode: str, reach: np.ndarray, damping: float
) -> np.ndarray:
    """The prices of the next round: price + damping * ln(target / demand), and never above 0 under a ceiling. For a
    logit choice of a destination these are the attraction balancing factors of a doubly constrained gravity model.

    A demand of 0 where some chooser can take the alternative (reach) means a price far too low (from another run, or
    from the loop's iteration before) or a utility far below the others'. The price goes up as for the most that rounds
    to 0, and at least to where the alternative is on a par with the rest: the highest price of its segment, or 0 under
    a ceiling."""
    empty = reach & (demand == 0) & (target > GRAIN)
    taken = (demand > 0) & (target > 0) & (reach | (demand > target))
    new = prices.copy()
    new[taken] += damping * np.log(target[taken] / demand[taken])
    if mode == "ceiling":
        return capped(np.where(empty, 0.0, new), reach)
    new[empty] += damping * np.log(target[empty] / (GRAIN / 2))
    highest = new.max(axis=-1, keepdims=True, initial=-np.inf, where=taken)
    return np.where(empty, np.maximum(new, highest), new)


def capped(prices: np.ndarray, reach: np.ndarray) -> np.ndarray:
    """The prices of a ceiling: none above 0, and the highest of each segment 0, among the alternatives that some chooser
    can take (reach). Where these have room for everyone one is not full, and needs no price. The same added to every price
    moves nobody, so prices that all went down, as they do round after round where the supply is too small, come back at
    once."""
    prices = np.minimum(prices, 0.0)
    highest = prices.max(axis=-1, keepdims=True, initial=-np.inf, where=reach)
    return np.minimum(prices - np.where(np.isfinite(highest), highest, 0.0), 0.0)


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
    closed = np.where(S > 0, 0.0, -np.inf)
    asks = d > 0
    reach = np.asarray(can_take(U0 + closed).any(axis=0, where=asks[:, None])) if asks.any() else S > 0
    _check_supply(S, float(d.sum()), reach, mode)
    T = S / np.where(reach, S, 0.0).sum() * d.sum() if mode == "match" else S
    c = closed
    if start is not None:
        c = np.where(S > 0, np.nan_to_num(np.asarray(start, float), neginf=0.0), -np.inf)
        c = capped(c, reach) if mode == "ceiling" else c
    history, converged, D = [], False, None
    for it in range(max_iter + 1):
        D = d @ softmax(U0 + c[None, :])
        history.append(float(gaps(D, T, c, mode, reach).max(initial=0.0)))
        converged = history[-1] <= tol
        if converged or it == max_iter:
            break
        c = moved(c, D, T, mode, reach, damping)
    assert D is not None
    return CapacityResult(c, T, D, it, converged, history, mode)


def _check_supply(supply: np.ndarray, demand: float, reach: np.ndarray, mode: str) -> None:
    """Stop when no prices can fit the demand to the supply of the alternatives that can be taken."""
    total, usable = supply.sum(), np.where(reach, supply, 0.0).sum()
    away = (
        "at alternatives that no chooser can take: unavailable, or with a utility such as -999, "
        f"{RULED_OUT:.0f} or more below their best"
    )
    if total <= 0:
        raise DataError("shadow price supply is zero for every alternative")
    if usable <= 0:
        raise DataError(
            f"shadow price supply is zero for every alternative that can be taken; all {total:,.1f} is {away}"
        )
    if mode == "ceiling" and demand > usable * (1 + 1e-12):
        if usable == total:
            raise DataError(
                f"total demand {demand:,.1f} is more than total supply {total:,.1f}, so no prices can fit it"
            )
        raise DataError(
            f"total demand {demand:,.1f} is more than the supply that can be taken, {usable:,.1f}, so no prices can fit "
            f"it; the rest of the total supply of {total:,.1f} is {away}"
        )
