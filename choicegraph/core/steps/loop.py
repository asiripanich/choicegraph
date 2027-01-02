"""A demand and supply loop while it runs: what its iterations add up, and when it has settled."""

from __future__ import annotations

from typing import Any

from ..packages.run_order import PlanLoop
from ..tables.matrices import Msa, OdMatrices


class LoopState:
    """What one running loop keeps between its iterations."""

    def __init__(self, loop: PlanLoop, k: int = 0, block: bool = False):
        self.loop = loop
        self.block = block  # a block of a run in blocks: it runs one pass's steps and sees no other pass (core.parallel.loop_passes)
        self.msa: dict[str, Msa] = {}
        self.kept: dict[tuple[str, str], Any] = {}  # (package, step) -> what it keeps for its next pass
        self.keep_raw = (
            False  # hold each pass's matrices as they were summed, before the average (core.saved.kept_passes)
        )
        self.begin(k)

    def begin(self, k: int) -> None:
        self.iteration = k
        self.moved = self.base = 0.0
        self.skim_change: float | None = None
        self.reported: dict[str, float] = {}
        self.raw: dict[str, OdMatrices] = {}

    @property
    def goes_on(self) -> bool:
        """Whether another pass is sure to follow this one: until: compares a pass with the one before."""
        return self.iteration == 1 < self.loop.max_iterations

    def add(self, raw: OdMatrices) -> OdMatrices:
        msa = self.msa.setdefault(raw.name, Msa())
        if self.keep_raw:
            self.raw[raw.name] = raw
        moved, base = msa.add(raw)
        self.moved += moved
        self.base += base
        assert msa.average is not None
        return msa.average

    def change(self) -> float | None:
        """Sum of |this iteration's trips - the previous average| over the previous
        average's total trips, across the loop's matrices; None on the first iteration."""
        if self.iteration < 2 or not self.msa:
            return None
        return self.moved / self.base if self.base else 0.0

    def averages(self) -> dict[str, OdMatrices]:
        """The loop's matrices, averaged over the iterations so far."""
        return {name: m.average for name, m in self.msa.items() if m.average is not None}

    def row(self) -> dict:
        """The iteration's row of log.loops, once its steps have run. `converged`: the demand moved by less than the
        loop's until: asks, so it is the last."""
        change, until = self.change(), self.loop.demand_change
        return {
            "iteration": self.iteration,
            "demand_change": change,
            "trips": sum(m.total() for m in self.averages().values()),
            "skim_change": self.skim_change,
            "until": until,
            "converged": until is not None and change is not None and change < until,
            "reported": self.reported,
        }
