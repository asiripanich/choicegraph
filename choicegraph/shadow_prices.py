"""Shadow prices: zone constants that make modelled attractions match targets.

The spec says a destination model is constrained (``shadow_pricing:`` with a
target column and an optional segment). This module holds the prices
themselves, as a table by segment and zone; `core.choices.entity_shadow_prices` has the
rule that moves them.

Zones with a zero target get -inf, which makes them unavailable rather than
taking log(0). The engine keeps the shadow price as its own named utility
term, so appraisal can count it, strip it from logsums, or freeze it.

A price moves choosers among the alternatives they can take. One that their
utilities rule out (`can_take`), as -999 does, stays out whatever its price
(`for_takers`). ActivitySim's methods add their prices to every zone.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

BALANCES = ("match", "ceiling")  # what a target is: met exactly, or not passed
ALL = "*"  # segment label when the spec has no shadow_pricing.segment
RULED_OUT = 50.0  # an alternative whose utility is this far below a chooser's best is not theirs to take, as with -999


def can_take(U: np.ndarray) -> np.ndarray:
    """Which alternatives each chooser can take, from their utilities with no prices: not one that is unavailable, and
    not one that a utility such as -999 rules out. It asks for no demand, which a price takes away too."""
    return U > U.max(axis=1, keepdims=True, initial=-np.inf) - RULED_OUT


def for_takers(U: np.ndarray, prices: np.ndarray) -> np.ndarray:
    """The prices as each chooser meets them: -inf, which closes an alternative, also where their utilities U rule it out
    among the alternatives that are not closed. So no price, however high, brings it back."""
    closed = np.isneginf(prices)
    return np.where(can_take(np.where(closed, -np.inf, U) if closed.any() else U), prices, -np.inf)


@dataclass(frozen=True)
class ShadowPrices:
    zone_ids: np.ndarray  # zone order of the columns of `values`
    segments: tuple[str, ...]  # row labels of `values`
    values: np.ndarray  # (segments, zones); -inf marks a zone with zero target
    # whether the expected method found them: on a sample drawn without them, so its final run draws that same sample, and
    # only for the choosers who can take a zone (for_takers). ActivitySim's methods draw the sample with their prices
    expected: bool = False

    # ---- construction --------------------------------------------------
    @classmethod
    def zeros(cls, zone_ids, segments=(ALL,)) -> "ShadowPrices":
        zone_ids = np.asarray(zone_ids)
        segments = tuple(str(s) for s in segments)
        return cls(zone_ids, segments, np.zeros((len(segments), len(zone_ids))))

    # ---- alignment -----------------------------------------------------
    def segment_codes(self, labels) -> np.ndarray:
        """Row index into `values` for each label; every label must be known."""
        labels = np.asarray(labels).astype(str).tolist()
        lookup = {s: i for i, s in enumerate(self.segments)}
        codes = np.array([lookup.get(x, -1) for x in labels], dtype=np.int64)
        if (codes < 0).any():
            unknown = sorted(set(labels) - set(lookup))
            raise ValueError(f"shadow prices have no segment {unknown}; known: {list(self.segments)}")
        return codes

    def aligned(self, zone_ids) -> np.ndarray:
        """`values` with columns in the given zone order."""
        zone_ids = np.asarray(zone_ids)
        if np.array_equal(zone_ids, self.zone_ids):
            return self.values
        pos = {z: i for i, z in enumerate(self.zone_ids.tolist())}
        missing = [z for z in zone_ids.tolist() if z not in pos]
        if missing:
            raise ValueError(f"shadow prices have no zones {missing[:5]}")
        return self.values[:, [pos[z] for z in zone_ids.tolist()]]

    # ---- storage -------------------------------------------------------
    def to_frame(self) -> pl.DataFrame:
        S, Z = self.values.shape
        return pl.DataFrame(
            {
                "segment": np.repeat(np.asarray(self.segments, dtype=object), Z).astype(str),
                "zone": np.tile(self.zone_ids, S),
                "shadow_price": self.values.ravel(),
            }
        )

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.to_frame().write_parquet(path)

    @classmethod
    def load(cls, path: str | Path) -> "ShadowPrices":
        df = pl.read_parquet(path)
        segments = tuple(dict.fromkeys(df["segment"].to_list()))
        zone_ids = df.filter(pl.col("segment") == segments[0])["zone"].to_numpy()
        values = np.vstack(
            [
                df.filter(pl.col("segment") == s)
                .sort(pl.col("zone").replace_strict({z: i for i, z in enumerate(zone_ids.tolist())}))["shadow_price"]
                .to_numpy()
                for s in segments
            ]
        )
        return cls(zone_ids, segments, values)


def same_targets(saved: pl.DataFrame, segments, zone_ids, target: np.ndarray, *, scaled: bool = True) -> pl.DataFrame:
    """The rows of a saved price table (a result's `shadow` table) whose zone has the same target now, so a run can
    start from them; a zone whose target changed (a scenario that moves jobs) starts afresh. `target` is the
    (segments, zones) target as this run's spec gives it. With `scaled`, the saved table holds the target scaled to
    the choosers that run had, one factor per segment: the factor is taken as the median of saved / now, so a few
    zones that changed do not move it."""
    seg = {s: i for i, s in enumerate(segments)}
    pos = {int(z): j for j, z in enumerate(np.asarray(zone_ids).tolist())}
    now = np.asarray(target, float)
    rows = saved.select("segment", "zone", "target").rows()
    at = [(seg.get(s), pos.get(int(z)), t) for s, z, t in rows]
    factor = np.ones(len(segments))
    if scaled:
        for i in range(len(segments)):
            ratios = [t / now[i, j] for k, j, t in at if k == i and j is not None and t and now[i, j] > 0]
            if ratios:
                factor[i] = float(np.median(ratios))
    keep = [
        i is not None
        and j is not None
        and t is not None
        and bool(np.isclose(t, factor[i] * now[i, j], rtol=1e-6, atol=1e-9))
        for i, j, t in at
    ]
    return saved.filter(pl.Series(keep, dtype=pl.Boolean)) if keep else saved
