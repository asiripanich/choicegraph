"""Every chooser of one model of a saved run, for the questions that the Explain screen asks of a whole model: who took an option
and who did not, and what they would have taken if a part of the utility counted for more (core.saved.why and what_if).

The model is called again on the rows of the run: of all its households, or of an even sample of HOMES of them where it has
more, as the tables of a whole region would not fit in memory. Each choice then stands for so many of the run's.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.decl import HOUSEHOLDS
from ..panels.choice_sets import HOMES
from ..project import Project
from ..saved.asked import Asked, even, weight
from ..saved.why import names_of
from .opened import OpenRun


@dataclass(frozen=True)
class Kept:
    """The choosers that some filters keep, and the households that these are of."""

    choosers: pl.Series
    households: pl.Series


class Everyone:
    """The rows of a run that its models are called on, read once for one question after another."""

    def __init__(self, run: OpenRun) -> None:
        self.run = run
        self.every = run.columns.stored(HOUSEHOLDS, run.decl.entities[HOUSEHOLDS].key)
        self._part: tuple[list[int], Project] | None = None  # the households that were read last, and their rows

    def choices(self, model: str, kept: Kept | None = None) -> pl.DataFrame:
        """key, option and weight of the model's choices in the whole run, as the log has them: of a loop, those of its last
        iteration. kept: the choosers asked about; None: all."""
        project = self.run.project
        if model not in project.log.models:
            raise SpecError(f"{self.run.folder.name} has no choices of a model {model!r}")
        found = project.log.choices(model, run=project.run_id, columns=["key", "option", "prob", "weight", "margin"])
        found = found.unique("key", keep="last", maintain_order=True)
        return found if kept is None else found.filter(pl.col("key").is_in(kept.choosers.implode()))

    def asked(self, model: str, kept: Kept | None = None, option: int | None = None) -> tuple[Asked, tuple[int, int]]:
        """The question about these choosers, whatever they took, or about one option; and how many households were read, of how many."""
        every, choices = self._households(kept), self.choices(model, kept)
        read = even(every.to_frame(), HOMES).to_series()
        part = self._rows(read.to_list())
        call = part.model(model)
        if len(read) < len(self._all) and (counted := call.counted_over_all()):
            raise SpecError(
                f"it reads {', '.join(counted)}, which counts rows of every household, and only {HOMES:,} households are read here"
            )
        if len(read) < len(every):
            there = choices.filter(pl.col("key").is_in(part.log.choices(model, columns=["key"])["key"].implode()))
            choices = there.with_columns(pl.col("weight") * (weight(choices) / (weight(there) or 1.0)))
        inside = None if option is None else np.asarray([option])
        return Asked(part, model, names_of(part, model), choices, inside), (len(read), len(every))

    @property
    def _all(self) -> pl.Series:
        assert self.every is not None  # a run that can be opened has households
        return self.every

    def _households(self, kept: Kept | None) -> pl.Series:
        """Those to read: all, unless the run has so many that a sample is to be of the ones asked about."""
        return (self._all if kept is None or len(self._all) <= HOMES else kept.households.unique()).sort()

    def _rows(self, households: list[int]) -> Project:
        if self._part is None or self._part[0] != households:
            self._part = None  # before the next are read, as both may not fit
            self._part = households, self.run.project._of_household(*households)
        self.run.lend_skims(self._part[1])
        return self._part[1]
