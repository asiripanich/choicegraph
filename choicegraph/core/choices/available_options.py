"""Which options each chooser had, and which of them had some chance: what a choice was made from, packed so that hundreds of
thousands of choosers are counted at once (core.result_tables.choice_sets)."""

from __future__ import annotations

from collections.abc import Collection, Sequence

import numpy as np
import polars as pl

from ...engine import BoundModel

MOST = 64  # lines that a set may have: a bit each


def sets(b: BoundModel, choices: pl.DataFrame, lines: Sequence[Collection[int]], leasts: Sequence[int]) -> pl.DataFrame:
    """key; available: a bit for each line that has an available option; likely{N}, for each N of leasts: for each line whose
    options have a chance of at least N% together; chance: that of the option chosen, empty where it is not available now. choices: key and option, as the
    choice log has them. lines: the options of each, by what the log stores, at most MOST; an option may be on several."""
    options = b.option_values()
    U, P = b.utilities(), b.probabilities()
    has = np.isfinite(U)
    available = np.zeros(b.n, np.uint64)
    likely = {least: np.zeros(b.n, np.uint64) for least in leasts}
    for k, line in enumerate(lines):
        its, bit = np.isin(options, list(line)), np.uint64(1) << np.uint64(k)
        if options.ndim == 1:
            have, chance = has[:, its], P[:, its]
        else:  # each chooser has options of its own
            have, chance = has & its, P
        there = have.any(axis=1)
        available[there] |= bit
        together = np.where(have, chance, 0.0).sum(axis=1)
        for least, mine in likely.items():
            mine[there & (together >= least / 100)] |= bit
    ids = pl.DataFrame({"key": b.ids.astype(np.int64)})
    took = ids.join(choices.select("key", "option"), on="key", how="left", maintain_order="left")["option"]
    at = has & (options == took.fill_null(-1).to_numpy()[:, None])
    chance = np.where(at.any(axis=1), np.where(at, P, 0.0).sum(axis=1), np.nan)
    return ids.with_columns(
        pl.Series("available", available),
        *(pl.Series(f"likely{least}", mine) for least, mine in likely.items()),
        pl.Series("chance", chance, nan_to_null=True),
    )
