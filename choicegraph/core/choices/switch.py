"""Choices made again with the random draws of the run, and a part of the utility that counts for more or less: who
switches, and how far a part must move before a choice changes. `choicegraph explain --what-if` puts it into words
(core.saved.what_if).

Nothing is drawn. With explicit error terms a choice is the option with the highest utility plus error, and an error
belongs to a chooser and an option, so the same errors on other utilities give the choice that the chooser would have
made. A part that counts `f` times as much adds `(f - 1)` times what it adds now, a straight line in `f`, so where two
options change places is worked out and not searched for.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from ...engine import BoundModel
from ...labels import amounts
from ...rng import StepStream
from .weigh import draw_again

TIMES = (0.0, 0.5, 2.0)  # what a part counts for when no change is asked for
MOST_TIMES = 3.0  # how far a part is moved to find where a choice changes
MOVED = {"label": pl.String, "times": pl.Float64, "key": pl.Int64, "option": pl.Int64}


@dataclass(frozen=True)
class Switches:
    """Some choosers of a model, and what they take when a part of the utility counts for more or less."""

    choosers: pl.DataFrame  # key, drawn: whether the draws made again are the run's; the others are left out below
    moved: (
        pl.DataFrame
    )  # label, times, key, option: those that take another option; one label, "", for a change asked for
    turns: pl.DataFrame  # the same, where each chooser's choice first changes: up to twice a label, below 1 and above
    labels: list[str]  # the labels that have an amount

    @classmethod
    def together(cls, found: list[Switches]) -> Switches:
        choosers, moved, turns = (pl.concat([getattr(s, k) for s in found]) for k in ("choosers", "moved", "turns"))
        return cls(choosers, moved, turns, list(dict.fromkeys(label for s in found for label in s.labels)))


def switches(
    b: BoundModel,
    asked: pl.DataFrame,
    stream: StepStream,
    change: dict[str, float] | None = None,
    turns: bool = False,
    stops: Sequence[float] = TIMES,
) -> Switches:
    """The logged choices in asked (key, option, prob, margin) that `b` holds, made again. change: label -> how many times as
    much it counts, all at once (None: each label by itself, at each of `stops`); turns: also where each choice changes."""
    ids = b.ids.astype(np.int64)
    logged = pl.DataFrame({"key": ids}).join(asked, on="key", how="left", maintain_order="left")
    U, rows = b.utilities(), np.arange(b.n)
    named = np.broadcast_to(b.option_values(), U.shape)
    has = np.isfinite(U)
    took = has & (named == logged["option"].fill_null(-1).to_numpy()[:, None])
    draws, same = draw_again(b, logged, took, stream)
    total = np.where(has, U + draws, -np.inf)
    at = took.argmax(axis=1)
    moved: list[pl.DataFrame] = []
    turned: list[pl.DataFrame] = []
    labels: list[str] = []

    def add(to: list, label: str, times, cols: np.ndarray, which: np.ndarray) -> None:
        """The choosers in which, that take these columns."""
        which = which & same
        n = int(which.sum())
        times = np.broadcast_to(times, which.shape)[which].astype(float)
        frame = {"label": [label] * n, "times": times, "key": ids[which], "option": named[rows, cols][which]}
        to.append(pl.DataFrame(frame, schema=MOVED))

    def adds() -> Iterator[tuple[str, np.ndarray]]:
        for label, value in amounts(b):
            labels.append(label)
            yield label, np.where(has, value, 0.0)

    if change is not None:
        less = np.zeros(U.shape)
        for label, value in adds():
            less += (change.get(label, 1.0) - 1.0) * value
        cols = (total + less).argmax(axis=1)
        add(moved, "", np.nan, cols, cols != at)
    else:
        for label, value in adds():
            if turns:
                for times, cols in turning_points(total, value, at):
                    add(turned, label, times, cols, np.isfinite(times))
                continue
            for f in stops:
                cols = (total + (f - 1.0) * value).argmax(axis=1)
                add(moved, label, f, cols, cols != at)
    keep = logged["option"].is_not_null()
    return Switches(
        pl.DataFrame({"key": ids, "drawn": same}).filter(keep),
        pl.concat([pl.DataFrame(schema=MOVED), *moved]),
        pl.concat([pl.DataFrame(schema=MOVED), *turned]),
        labels,
    )


def turning_points(total: np.ndarray, value: np.ndarray, at: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """How many times as much a part must count before another column passes the one taken, and which: as it counts for
    less, down to nothing, and for more. NaN where none does."""
    rows = np.arange(len(total))
    with np.errstate(all="ignore"):
        ahead = total[rows, at][:, None] - total
        gains = value - value[rows, at][:, None]  # on the option taken, as the part counts for more
        out = []
        for sign, most in ((-1, 1.0), (1, MOST_TIMES - 1.0)):
            by = np.where(np.isfinite(ahead) & (sign * gains > 0), ahead / (sign * gains), np.inf)
            cols = by.argmin(axis=1)
            nearest = by[rows, cols]
            out.append((np.where(nearest <= most, 1.0 + sign * nearest, np.nan), cols))
    return out
