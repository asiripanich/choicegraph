"""A choice set beside its best rivals: what each label of the utility adds to the option a chooser is asked about and to
the likeliest of the others. It is what `choicegraph explain` puts into words (core.saved.explain_choices)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ...engine import BoundModel
from ...random_draws import StepStream
from ...utility_labels import labelled

PARTS = {"key": pl.Int64, "place": pl.Int64, "label": pl.String, "value": pl.Float64}
SAME = 1e-6  # how near a number of the choice log, which keeps seven digits, the same one worked out again is


@dataclass(frozen=True)
class Weighed:
    """Some choosers of a model, each with one option and its rivals, by place: 0 is the option, 1 the likeliest of the
    others, 2 the next. Options are as the log stores them."""

    # key; taken: the probability of its logged choice (null: not an option it has now); inside: that of the options asked
    # about; options: how many it has; without: the option it would take with no random draw; drawn: whether the draws
    # made again are the run's
    choosers: pl.DataFrame
    places: pl.DataFrame  # key, place, option, prob, utility, draw
    parts: pl.DataFrame  # key, place, label, value
    shares: pl.DataFrame  # option, expected: the weighted probabilities of these choosers added up

    @classmethod
    def together(cls, found: list[Weighed]) -> Weighed:
        shares = (
            pl.concat([w.shares for w in found]).group_by("option", maintain_order=True).agg(pl.col("expected").sum())
        )
        choosers, places, parts = (
            pl.concat([getattr(w, name) for w in found]) for name in ("choosers", "places", "parts")
        )
        return cls(choosers, places, parts, shares)


def draw_again(
    b: BoundModel, logged: pl.DataFrame, took: np.ndarray, stream: StepStream
) -> tuple[np.ndarray, np.ndarray]:
    """The random draws of a run with explicit error terms, one for each chooser and alternative, and whether they are the
    run's: whether the logged choice wins again, by the margin that the run logged or, as a run keeps none unless it is
    asked to, with the probability that it logged. logged: a row for each chooser of `b`; took: its choice. No draws and
    nobody's choice won where the choice is not one with error terms."""
    U, draws = b.utilities(), b.errors(stream)
    if draws is None:
        return np.zeros(U.shape), np.zeros(b.n, dtype=bool)
    total = np.where(np.isfinite(U), U + draws, -np.inf)
    rows, best = np.arange(b.n), total.argmax(axis=1)
    won_by = total[rows, best] - np.where(np.arange(b.J) == best[:, None], -np.inf, total).max(axis=1, initial=-np.inf)
    margin = logged["margin"].fill_null(np.nan).to_numpy()
    if b.beside is not None:  # the run logged by how much the larger choice was won
        margin = np.full(b.n, np.nan)
    same = np.isclose(won_by, margin, rtol=SAME, atol=SAME)  # inf where it had one option only
    if (none := np.isnan(margin)).any():
        prob = logged["prob"].fill_null(np.nan).to_numpy()
        same = np.where(none, np.abs(b.probabilities()[rows, best] - prob) < SAME, same)
    return draws, took[rows, best] & same


def weigh(
    b: BoundModel,
    asked: pl.DataFrame,
    inside: np.ndarray | None = None,
    rivals: int | None = 1,
    stream: StepStream | None = None,
) -> Weighed:
    """The logged choices in asked (key, option, prob, margin, weight) that `b` holds, each with as many `rivals`; None: with
    every other option it had.

    inside: the options asked about, when they are not each chooser's own choice: a chooser that took none of them gets
    its likeliest one as place 0. stream: the draws of a run with explicit error terms, to make again."""
    ids = b.ids.astype(np.int64)
    logged = pl.DataFrame({"key": ids}).join(asked, on="key", how="left", maintain_order="left")
    rows = np.arange(b.n)
    U, P = b.utilities(), b.probabilities()
    names = b.option_values()
    named = np.broadcast_to(names, U.shape)
    has = np.isfinite(U)
    took = has & (named == logged["option"].fill_null(-1).to_numpy()[:, None])
    of = took if inside is None else has & np.isin(named, inside)

    def likeliest(among: np.ndarray) -> np.ndarray:
        """Each chooser's column with the highest probability among these, -1 where there is none."""
        p = np.where(among, P, -1.0)
        at = p.argmax(axis=1) if b.J else np.zeros(b.n, dtype=int)
        return np.where(among.any(axis=1), at, -1)

    own = took & of
    cols = [np.where(own.any(axis=1), own.argmax(axis=1), likeliest(of))]
    left = has & ~of
    if rivals is None:
        order = np.argsort(np.where(left, -P, np.inf), axis=1, kind="stable")
        cols.extend(np.where(np.take_along_axis(left, order, axis=1), order, -1).T)
    for _ in range(rivals or 0):
        cols.append(likeliest(left))
        left[rows, cols[-1]] &= cols[-1] < 0
    at = np.stack(cols, axis=1)
    draws, same = None, np.zeros(b.n, dtype=bool)
    if stream is not None:
        draws, same = draw_again(b, logged, took, stream)
    ask = logged["option"].is_not_null()
    choosers = pl.DataFrame(
        {
            "key": ids,
            "taken": np.where(took.any(axis=1), np.where(took, P, 0.0).sum(axis=1), np.nan),
            "inside": np.where(of, P, 0.0).sum(axis=1),
            "options": has.sum(axis=1),
            "without": named[rows, np.where(has, U, -np.inf).argmax(axis=1)],
            "drawn": same,
        }
    ).with_columns(pl.col("taken").fill_nan(None))
    k = at.shape[1]
    keep = (np.repeat(ask.to_numpy(), k)) & (at.ravel() >= 0)
    pick = lambda a: a[rows[:, None], at].ravel()
    places = pl.DataFrame(
        {
            "key": np.repeat(ids, k),
            "place": np.tile(np.arange(k, dtype=np.int64), b.n),
            "option": pick(named),
            "prob": pick(P),
            "utility": pick(U),
            "draw": pl.repeat(None, b.n * k, dtype=pl.Float64, eager=True) if draws is None else pick(draws),
        }
    )
    parts = [
        places.select("key", "place").with_columns(label=pl.lit(label), value=pl.Series(v.ravel())).filter(keep)
        for label, v in labelled(b, at).items()
    ]
    weight = logged["weight"].fill_null(0.0).to_numpy()
    if names.ndim == 1:
        options, expected = names, weight @ P
    else:  # a sample: each chooser's columns hold options of its own
        options, at_ = np.unique(names, return_inverse=True)
        expected = np.bincount(at_.ravel(), weights=(P * weight[:, None]).ravel(), minlength=len(options))
    return Weighed(
        choosers.filter(ask),
        places.filter(keep),
        pl.concat([pl.DataFrame(schema=PARTS), *parts]),
        pl.DataFrame({"option": options, "expected": expected}, schema_overrides={"option": pl.Int64}),
    )
