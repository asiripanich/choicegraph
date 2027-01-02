"""The bands that the distance to the chosen zone is shown in, when a person picks their own.

    Bands(0, 20, 5).edges      0  5  10  15  20  inf
    Bands(10, 30, 15).edges    0  10  25  30  inf

What is nearer than the first distance has a band of its own, and what is farther than the last one too, so that the shares still
add up to everybody. A step that does not fit the range leaves a narrower last band.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from ...errors import SpecError
from .tables_shown import Panel

MOST = 50  # bands between the first distance and the last


@dataclass(frozen=True)
class Bands:
    low: float
    high: float
    step: float

    @classmethod
    def parse(cls, given: object) -> Bands:
        """From three numbers: the first distance, the last one and the step."""
        if not isinstance(given, list | tuple) or len(given) != 3:
            raise SpecError("distance bands are three numbers: from, to and the step")
        if any(isinstance(x, bool) or not isinstance(x, int | float) or not math.isfinite(x) for x in given):
            raise SpecError("distance bands are three numbers: from, to and the step")
        out = cls(*map(float, given))
        if out.low < 0:
            raise SpecError("the first distance can't be below 0")
        if out.high <= out.low:
            raise SpecError("the last distance must be above the first one")
        if out.step <= 0:
            raise SpecError("the step must be above 0")
        if (out.high - out.low) / out.step > MOST + 1e-9:
            raise SpecError(f"that makes more than {MOST} bands: take a larger step or a shorter range")
        return out

    @property
    def edges(self) -> tuple[float, ...]:
        n = math.ceil((self.high - self.low) / self.step - 1e-9)
        inside = [float(f"{self.low + k * self.step:.10g}") for k in range(n)]  # 0.3, not 0.30000000000000004
        return (*([0.0] if self.low > 0 else []), *inside, self.high, math.inf)


def can_be_cut(panel: Panel) -> bool:
    """Whether the panel is a model's that chooses a zone, shown by how far away it is."""
    return panel.step is not None and panel.summary.kind == "bins"


def parsed(given: Mapping[str, object]) -> dict[str, Bands]:
    """panel -> its bands, in the order of their names."""
    return {name: Bands.parse(given[name]) for name in sorted(given)}
