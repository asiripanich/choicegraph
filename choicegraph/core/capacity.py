"""Capacity and price balancing for any choice among entities.

Generalises shadow pricing. One constant per alternative is added to every
chooser's utility of that alternative and adjusted until demand fits supply:

    shadow : demand <= supply. Constants are <= 0 and only bite where an
             alternative is over-subscribed (vacant floorspace, dwellings):
                 c = min(0, c + damping * ln(S / D))
    price  : the same constraint, reported as a price. With utility linear in
             price, a constant c is the same as raising the price by c / b_price,
             so the balanced prices are written back to the alternatives and
             the next year starts from the market price.
    target : demand == supply scaled to total demand (the existing shadow
             pricing for work and school places): c += damping * ln(T / D).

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

MODES = ("shadow", "price", "target")


@dataclass(frozen=True)
class Capacity:
    supply: str  # attribute of the alternatives
    demand: str | None = None  # attribute of the chooser (None: each chooser counts 1)
    balance: str = "shadow"
    price: str = "price"  # attribute adjusted when balance is price
    damping: float = 1.0
    tol: float = 0.005
    max_iter: int = 200

    @classmethod
    def parse(cls, raw: dict, where: str) -> "Capacity":
        if not isinstance(raw, dict) or "supply" not in raw:
            raise SpecError(f"{where}.capacity: needs at least 'supply'")
        unknown = set(raw) - {"supply", "demand", "balance", "price", "damping", "tol", "max_iter"}
        if unknown:
            raise SpecError(f"{where}.capacity: unknown keys {sorted(unknown)}")
        out = cls(**{k: raw[k] for k in raw})
        if out.balance not in MODES:
            raise SpecError(f"{where}.capacity.balance must be one of {MODES}, got {out.balance!r}")
        return out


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
    mode: str = "shadow",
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
        raise DataError("capacity supply must be finite and >= 0 for every alternative")
    if mode == "target":
        if S.sum() <= 0:
            raise DataError("capacity target is zero for every alternative")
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
        if mode == "target":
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
        if mode == "target":
            c = np.where(S > 0, c + step, -np.inf)
        else:
            c = np.where(S > 0, np.minimum(0.0, c + np.where(D > 0, step, -c)), -np.inf)
    assert D is not None
    return CapacityResult(c, S, D, it, converged, history, mode)
