"""Shadow prices: zone constants that make modelled attractions match targets.

The spec says a destination model is constrained (``shadow_pricing:`` with a
target column and an optional segment). This module holds the prices
themselves, as a table by segment and zone, and the update rule

    sp[s, z] += damping * ln(T[s, z] / A[s, z])

For an MNL destination choice this is the same as the attraction balancing
factors of a doubly constrained gravity model, so it converges cleanly. With
fractional runs A is an exact expected value, not a noisy count.

Zones with a zero target get -inf, which makes them unavailable rather than
taking log(0). The engine keeps the shadow price as its own named utility
term, so appraisal can count it, strip it from logsums, or freeze it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl


ALL = "*"  # segment label when the spec has no shadow_pricing.segment


@dataclass(frozen=True)
class ShadowPrices:
    zone_ids: np.ndarray  # zone order of the columns of `values`
    segments: tuple[str, ...]  # row labels of `values`
    values: np.ndarray  # (segments, zones); -inf marks a zone with zero target
    # whether the sample model (sample:) draws with the prices too, as ActivitySim's methods do; the expected
    # method's prices were found on a sample drawn without them, so its final run draws that same sample
    in_sample: bool = True

    # ---- construction --------------------------------------------------
    @classmethod
    def zeros(cls, zone_ids, segments=(ALL,)) -> "ShadowPrices":
        zone_ids = np.asarray(zone_ids)
        segments = tuple(str(s) for s in segments)
        return cls(zone_ids, segments, np.zeros((len(segments), len(zone_ids))))

    @classmethod
    def from_targets(cls, zone_ids, segments, targets: np.ndarray) -> "ShadowPrices":
        """Zero prices, with zones that have no target already unavailable."""
        sp = cls.zeros(zone_ids, segments)
        return cls(sp.zone_ids, sp.segments, np.where(np.asarray(targets) > 0, 0.0, -np.inf))

    # ---- the update ----------------------------------------------------
    def update(self, modelled: np.ndarray, targets: np.ndarray, damping: float = 1.0) -> "ShadowPrices":
        """sp += damping * ln(T / A). Zero-target zones stay unavailable; a zone
        with a target but no modelled attractions keeps its price (it cannot be
        reached, and no constant will change that)."""
        A, T = np.asarray(modelled, float), np.asarray(targets, float)
        if A.shape != self.values.shape or T.shape != self.values.shape:
            raise ValueError(f"expected arrays of shape {self.values.shape}, got {A.shape} and {T.shape}")
        step = np.zeros_like(self.values)
        ok = (T > 0) & (A > 0)
        step[ok] = damping * np.log(T[ok] / A[ok])
        new = np.where(T > 0, self.values + step, -np.inf)
        new = np.where(np.isfinite(self.values) | (T <= 0), new, step)  # a zone that gains a target
        return ShadowPrices(self.zone_ids, self.segments, new, self.in_sample)

    @staticmethod
    def max_relative_error(modelled: np.ndarray, targets: np.ndarray) -> float:
        A, T = np.asarray(modelled, float), np.asarray(targets, float)
        mask = T > 0
        if not mask.any():
            return 0.0
        return float(np.max(np.abs(A[mask] - T[mask]) / T[mask]))

    # ---- alignment -----------------------------------------------------
    def segment_codes(self, labels) -> np.ndarray:
        """Row index into `values` for each label; every label must be known."""
        labels = np.asarray(labels).astype(str)
        lookup = {s: i for i, s in enumerate(self.segments)}
        unknown = sorted(set(np.unique(labels)) - set(lookup))
        if unknown:
            raise ValueError(f"shadow prices have no segment {unknown}; known: {list(self.segments)}")
        return np.array([lookup[x] for x in labels], dtype=np.int64)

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

    def with_segments(self, segments) -> "ShadowPrices":
        """Same prices, rows added (as zeros) or reordered to match `segments`."""
        segments = tuple(str(s) for s in segments)
        if segments == self.segments:
            return self
        rows = {s: i for i, s in enumerate(self.segments)}
        values = np.vstack([self.values[rows[s]] if s in rows else np.zeros(len(self.zone_ids)) for s in segments])
        return ShadowPrices(self.zone_ids, segments, values, self.in_sample)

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
