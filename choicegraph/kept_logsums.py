"""Logsums of another model kept from one round of a destination model to the next.

A way of finding shadow prices that has everyone choose again (ActivitySim's ctramp and daysim) runs the same choosers
in every round. The prices move which zones they draw, not the mode choice logsum of a zone, so the logsum of a
(chooser, zone) pair that a round draws again is read from the round before:

    kept = KeptLogsums(rounds=10)
    for each round:
        prepared.run(compiled, shadow=prices, kept=kept)

It holds the pairs of one round, 10 bytes each: about 0.3 KB for a chooser with a sample of 30 zones. The pairs of
earlier rounds than the last are not held: they would find a few more, for up to five times the memory. A model
without a sample keeps none, as its pairs are every zone of every chooser.

The choosers, the skims and the coefficients must be the same in every round.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import numpy as np
import polars as pl


@dataclass(frozen=True)
class _Pairs:
    """The logsums of the zones that one chunk of choosers drew: chooser by chooser, their zones in table order."""

    ids: np.ndarray  # the choosers
    drew: np.ndarray  # how many zones each drew
    zone: np.ndarray  # rows of the zones table, as the smallest integers that hold them
    logsum: np.ndarray

    def places(self, zones: int) -> np.ndarray:
        """Each pair as one number, which rises along the pairs."""
        return np.repeat(np.arange(len(self.ids)), self.drew) * zones + self.zone


class KeptLogsums:
    """The logsums that the last round worked out, for the next one to read. rounds: how many there may be, as the
    last of them keeps nothing."""

    def __init__(self, rounds: int):
        self.left = rounds
        # the first round's chunks of choosers: the rounds after it are cut the same way, so that a chunk finds its own
        self.slices: list[pl.DataFrame] | None = None
        self._before: dict[tuple, _Pairs] = {}
        self._now: dict[tuple, _Pairs] = {}

    @contextmanager
    def round(self) -> Iterator[None]:
        """One round of the model runs inside."""
        self.left -= 1
        token = KEPT.set(self)
        try:
            yield
        finally:
            KEPT.reset(token)
            self._before, self._now = self._now, {}

    def read(
        self,
        name: str,
        ids: np.ndarray,
        row: np.ndarray,
        zone: np.ndarray,
        zones: int,
        compute: Callable[[np.ndarray], np.ndarray],
    ) -> np.ndarray:
        """Sub-model `name`'s logsum for each pair (chooser ids[row[q]], row zone[q] of the table of `zones`): the round
        before's where it had the pair, and compute(q) for the positions q of the others."""
        key = name, len(ids), ids[0]
        # a chunk is bound again within a round when some of its choosers are left out
        had = self._before.pop(key, None) or self._now.get(key)
        out, new = np.empty(len(row)), np.arange(len(row))
        if had is not None and np.array_equal(had.ids, ids):
            places, wanted = had.places(zones), row * zones + zone
            at = np.minimum(np.searchsorted(places, wanted), len(places) - 1)
            found = places[at] == wanted
            out[found], new = had.logsum[at[found]], np.flatnonzero(~found)
        if len(new):
            token = KEPT.set(None)  # what the sub-model reads is not a pair of this model's
            try:
                out[new] = compute(new)
            finally:
                KEPT.reset(token)
        if self.left > 0:
            small = zone.astype(np.min_scalar_type(max(zones - 1, 0)))
            self._now[key] = _Pairs(ids, np.bincount(row, minlength=len(ids)), small, out)
        return out


# the logsums kept for the round that is running (KeptLogsums.round)
KEPT: ContextVar[KeptLogsums | None] = ContextVar("kept_logsums", default=None)
