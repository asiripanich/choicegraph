"""A demand and supply loop while it runs: what its iterations add up, and when it has settled."""

from __future__ import annotations

from .matrices import Msa, OdMatrices
from .runplan import PlanLoop


class LoopState:
    """What one running loop keeps between its iterations."""

    def __init__(self, loop: PlanLoop, k: int = 0, block: bool = False):
        self.loop = loop
        self.block = block  # a block of a run in blocks: it runs one pass's steps and sees no other pass (core.passes)
        self.msa: dict[str, Msa] = {}
        self.begin(k)

    def begin(self, k: int) -> None:
        self.iteration = k
        self.moved = self.base = 0.0
        self.skim_change: float | None = None
        self.reported: dict[str, float] = {}

    def add(self, raw: OdMatrices) -> OdMatrices:
        msa = self.msa.setdefault(raw.name, Msa())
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

    def trips(self) -> float:
        return sum(m.average.total() for m in self.msa.values() if m.average is not None)
