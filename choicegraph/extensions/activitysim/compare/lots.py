"""The random numbers with which ActivitySim draws a park and ride lot for each destination, or each departure time, of a
logsum (include_pnr_for_logsums).

The tours of such a logsum have several rows each, so ActivitySim gives every row an id and a stream of its own:

    the chooser's id * the most rows that a chooser of the segment has, rounded up to a multiple of ten
      + the row's place among the chooser's: 0, 1, 2 ...

A step's logsums are worked out a block at a time here, so a row's id is known only once the step has been seen whole.
A check runs it twice: `LotDraws` notes the rows of the first run, and gives the numbers in the second.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
import polars as pl

CHANNEL = "pnr_lot_choice"  # ActivitySim's name of these rows' streams
_OF = ["stream", "id"]
_ROW = [*_OF, "times", "trip"]


class LotDraws:
    """uniform: the first number of each id's stream, in ActivitySim's step. by: the columns of the rows that hold the
    segment ActivitySim works the logsums out for at once, those of them that a model has. open_to: whether each row is
    one that ActivitySim has too, for a model with rows that it leaves out."""

    def __init__(self, uniform: Callable[[np.ndarray], np.ndarray], periods: Sequence[str]):
        self._uniform, self._periods = uniform, list(periods)
        self.by: list[str] = []
        self.open_to: Callable[[pl.DataFrame], np.ndarray] | None = None
        self._seen: list[pl.DataFrame] = []
        self._ids: pl.DataFrame | None = None
        self._times: dict[tuple, int] = {}

    def draw(self, stream: str, ids: np.ndarray, trips: np.ndarray, rows: pl.DataFrame) -> np.ndarray:
        """A number for each row, (rows, 1)."""
        each = self._rows(stream, ids, trips, rows)
        if self._ids is None:
            self._seen.append((each if self.open_to is None else each.filter(self.open_to(rows))).unique())
            return np.full((len(ids), 1), 0.5)
        found = each.join(self._ids, on=[*_ROW, "segment"], how="left", maintain_order="left")["theirs"]
        alike, of = np.unique(
            found.fill_null(0).to_numpy(), return_inverse=True
        )  # null: one that ActivitySim leaves out
        return self._uniform(alike)[of.ravel()][:, None]

    def settle(self) -> None:
        """All the rows have been seen: each has its id from now on."""
        rows = (
            pl.concat(self._seen).unique()
            if self._seen
            else self._rows("", *[np.empty(0, np.int64)] * 2, pl.DataFrame())
        )
        most = pl.len().over(_OF).max().over("stream", "segment")
        self._ids = (
            rows.sort(_ROW)
            .with_columns(most=(most + 9) // 10 * 10, place=pl.int_range(pl.len()).over(_OF))
            .select(*_ROW, "segment", theirs=pl.col("id") * pl.col("most") + pl.col("place"))
        )

    def _rows(self, stream: str, ids: np.ndarray, trips: np.ndarray, rows: pl.DataFrame) -> pl.DataFrame:
        by, periods = ([c for c in some if c in rows.columns] for some in (self.by, self._periods))
        segment = pl.concat_str([pl.col(c).cast(pl.String) for c in by], separator="|", ignore_nulls=True)
        times = [tuple(row) for row in rows.select(periods).unique(maintain_order=True).iter_rows()] if periods else []
        for one in times:  # in the order of the hours, as the first chooser has them all
            self._times.setdefault(one, len(self._times))
        given = rows.select(periods).rows() if len(times) > 1 else times * len(ids)
        return pl.DataFrame(
            {
                "stream": pl.Series([stream] * len(ids), dtype=pl.String),
                "id": np.asarray(ids).astype(np.int64),
                "times": pl.Series([self._times[one] for one in given] or [0] * len(ids), dtype=pl.Int64),
                "trip": np.asarray(trips).astype(np.uint64),
                "segment": rows.select(segment).to_series() if by else pl.Series([""] * len(ids), dtype=pl.String),
            }
        )
