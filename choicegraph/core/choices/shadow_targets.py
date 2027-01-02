"""What each zone should attract, by segment, for a destination model whose shadow prices a step finds.

Every way of finding the prices (`core.choices.expected_shadow_prices`, the activitysim location kind's) starts from the same facts
and ends in the same table, and `ShadowTargets` holds them. It hides how the processes of a split run agree on the
segments and their targets, where saved prices come from (the loop's iteration before, the shadow_prices option's
folder, a scenario's base run), and the columns of the saved table (a result's `shadow`,
`state/shadow_prices/<model>.parquet`): segment, zone, method, balance, target, modelled, value, iterations and
converged. A method keeps its own rule for moving a price and for when the fit is good enough.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...data import positions
from ...errors import DataError
from ...shadow_prices import same_targets
from ..world.run_folder_layout import Layout

if TYPE_CHECKING:
    from ...expression_values import Evaluator
    from ..steps.step_context import StepContext
    from .choice import ChoiceResult


class ShadowTargets:
    """`add` every bound chunk of the step's choosers, then `agree` once: the attributes are there after it."""

    segments: tuple[str, ...]
    zone_ids: np.ndarray
    target: np.ndarray  # (segments, zones), the spec's supply: as given
    codes: np.ndarray  # each chooser's segment, a row of `target`, in the order the chunks were added
    group: np.ndarray  # each segment's number among the different targets: segments with the same target share one

    def __init__(self, ctx: StepContext, model: str, method: str):
        self.model, self.method = model, method
        self._ctx, self._team = ctx, ctx.team
        self._keys: list[np.ndarray] = []
        self._labels: list[np.ndarray] = []
        self._supply: dict[str, np.ndarray] = {}

    def add(self, bound: Evaluator) -> None:
        """Note the segment of each of the model's choosers, and the targets of the segments new to it."""
        labels = bound.shadow_segments().astype(str)
        self.zone_ids = np.asarray(bound.every_alt_id)
        self._keys.append(np.asarray(bound.ids, np.int64))
        self._labels.append(labels)
        new = tuple(dict.fromkeys(labels.tolist()) - self._supply.keys())
        if new:
            self._supply.update(zip(new, bound.shadow_supply_rows(new), strict=True))

    def agree(self) -> None:
        """Every process of a split run has the same segments and targets after it: one with no chooser of a segment
        has no target for it, and the others have the target itself."""
        self.segments = tuple(sorted(set().union(*self._team.gather("shadow segments", set(self._supply)))))
        target = np.zeros((len(self.segments), len(self.zone_ids)))
        for i, segment in enumerate(self.segments):
            if segment in self._supply:
                target[i] = self._supply[segment]
        self.target = np.max(self._team.gather("shadow targets", target), axis=0)
        self._chooser = np.concatenate(self._keys)
        self.codes = positions(np.array(self.segments, str), np.concatenate(self._labels))
        del self._keys, self._labels, self._supply  # one text label a chooser
        seen: dict[bytes, int] = {}
        self.group = np.array([seen.setdefault(row.tobytes(), len(seen)) for row in self.target], np.int64)

    def segment_of(self, keys: np.ndarray) -> np.ndarray:
        """The segment of each of these choosers, as a row of `target`."""
        return self.codes[positions(self._chooser, keys)]

    def chosen(self, result: ChoiceResult) -> np.ndarray:
        """The choices by segment and zone (weights in fractional mode), every process's together."""
        S, Z = self.target.shape
        cell = self.segment_of(result.keys) * Z + positions(self.zone_ids, result.options)
        out = np.bincount(cell, weights=result.weight, minlength=S * Z).astype(float).reshape(S, Z)
        return self._team.sum("shadow: modelled", out)

    @property
    def kept(self) -> bool:
        """Whether the prices stay as the base run ended on them, so that no round moves them (the option
        keep_shadow_prices, core.saved.warm_start)."""
        return self._ctx.project.warm.kept

    def saved_prices(self, *, scaled: bool, who: str = "") -> np.ndarray | None:
        """The prices to start from, (segments, zones) and nan where none is saved; None when nothing is. They are
        those of the loop's iteration before; else of the run folder that the shadow_prices option names; else, in a
        scenario's run, of the base run, for each zone whose target is the same in the scenario, or for all where they are
        `kept`. scaled: whether this
        method scales the targets to the choosers (shadow_prices.same_targets). who: starts the message about a folder with
        another method's prices."""
        saved = self._saved(scaled, who)
        return None if saved is None else saved_values(saved, self.segments, self.zone_ids)

    def _saved(self, scaled: bool, who: str) -> pl.DataFrame | None:
        before = self._ctx.iteration_before(self.model)
        if before is not None and before.shadow is not None:
            return self._of_method(before.shadow, f"{self.model}: the loop's iteration before")
        project, file = self._ctx.project, f"{self.model}.parquet"
        folder = project.options.get("shadow_prices")
        if folder:
            path = Layout.of(project.decl.root / Path(folder)).shadow / file
            if not path.exists():
                raise DataError(f"{self.model}: the shadow_prices option names {folder}, which has no {path}")
            return self._of_method(pl.read_parquet(path), f"{who}{path}")
        base = project.warm.prices
        if base is None or not (base / file).exists():
            if self.kept:
                raise DataError(f"{self.model}: keep_shadow_prices: the base run has no prices of it to keep")
            return None
        saved = pl.read_parquet(base / file)
        if self.kept:
            return self._of_method(saved, f"{self.model}: keep_shadow_prices: the base run")
        if saved["method"].unique().to_list() != [self.method]:  # the base solved it another way: start afresh
            return None
        return same_targets(saved, self.segments, self.zone_ids, self.target, scaled=scaled)

    def _of_method(self, saved: pl.DataFrame, where: str) -> pl.DataFrame:
        methods = saved["method"].unique().to_list()
        if methods and methods != [self.method]:
            raise DataError(f"{where} holds prices of the method {methods[0]}, and this step uses {self.method}")
        return saved

    def table(
        self,
        values: np.ndarray,
        target: np.ndarray,
        modelled: np.ndarray,
        rounds: int,
        converged: bool,
        balance: str = "match",
    ) -> pl.DataFrame:
        """The prices and the fit, by segment and zone, as a run saves them. target: what the method aimed at; balance:
        whether it is a share to meet (match) or a cap (ceiling)."""
        S, Z = self.target.shape
        return pl.DataFrame(
            {
                "segment": np.repeat(np.asarray(self.segments, dtype=object), Z).astype(str),
                "zone": np.tile(self.zone_ids, S),
                "method": np.full(S * Z, self.method),
                "balance": np.full(S * Z, balance),
                "target": target.ravel(),
                "modelled": modelled.ravel(),
                "value": values.ravel(),
                "iterations": np.full(S * Z, rounds),
                "converged": np.full(S * Z, converged),
            }
        )


def saved_values(saved: pl.DataFrame, segments, zone_ids) -> np.ndarray:
    """The prices of a saved table as (segments, zones), nan where it has none."""
    row = {s: i for i, s in enumerate(segments)}
    col = {int(z): j for j, z in enumerate(np.asarray(zone_ids).tolist())}
    out = np.full((len(row), len(col)), np.nan)
    for s, z, v in saved.select("segment", "zone", "value").iter_rows():
        if s in row and z in col:
            out[row[s], col[z]] = v
    return out
