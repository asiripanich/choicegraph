"""How unusual a choice is: its place among all the choices that its model made in the run.

A chance of 3% says little by itself. It is a long shot for a choice between two cars and one, and more than most people
gave the zone they work in, of two thousand. So each choice is set beside the others of its model.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from ..world.choice_log import ChoiceLog

SAMPLE = 100_000  # choices of a model that the others stand for: an even sample, which places a choice to a thousandth


class Rarity:
    """Of one run; what it has read of a model stays in memory (0.4 MB)."""

    def __init__(self, log: ChoiceLog, run: str) -> None:
        self._log, self._run = log, run
        self._chances: dict[str, np.ndarray] = {}

    def below(self, model: str, chance: float) -> float:
        """The share of the model's choices that had a higher chance than this one: 0.97 for one of the least likely 3%."""
        chances = self._of(model)
        if not len(chances):
            return 0.0
        return 1.0 - float(np.searchsorted(chances, chance, side="right")) / len(chances)

    def _of(self, model: str) -> np.ndarray:
        if model not in self._chances:
            scan = self._log._scan("choices", model, self._run)
            if scan is None:
                self._chances[model] = np.zeros(0)
            else:
                every = max(1, int(scan.select(pl.len()).collect().item()) // SAMPLE)
                found = scan.select(pl.col("prob").gather_every(every)).collect()["prob"]
                self._chances[model] = np.sort(found.drop_nulls().to_numpy())
        return self._chances[model]
