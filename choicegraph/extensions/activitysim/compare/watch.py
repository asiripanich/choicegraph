"""Looking on as one of the project's models chooses, and noting what ActivitySim's random numbers make it choose.

A `Watch` is handed every group of choosers a model step binds (core.choices.choice.Tap). For each chooser it notes the
alternative our probabilities give with ActivitySim's number, the one ActivitySim chose, and how far the number lies
from the edge of ActivitySim's alternative. The step itself goes on with ActivitySim's choices, so a difference in one
round makes none in the next.

How many numbers ActivitySim took before the choice (the waits a mode choice draws, which the importer replaces by their
mean) is read off the choices: of every count up to draws.AHEAD, the one under which they are likeliest.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from choicegraph.data import RowIndex
from choicegraph.rng import pick
from choicegraph.twozone import TwoZoneSkims

from ..joint import BoundJoint
from .draws import AHEAD, Draws

WRONG = 0.02  # how often a choice may differ and its numbers still be the right ones, in telling how many were taken


@dataclass
class Choices:
    """The choices of one model, a row per chooser: ours and ActivitySim's as the option's index or key."""

    ids: np.ndarray
    ours: np.ndarray
    theirs: np.ndarray  # -1: ActivitySim made no choice for it
    p_ours: np.ndarray  # the probability we give to each
    p_theirs: np.ndarray
    draw: np.ndarray
    distance: np.ndarray  # from the draw to the nearest edge of ActivitySim's alternative; 0 where they agree
    known: np.ndarray  # whether a known fault of ActivitySim's makes its choice (compare.known)

    @classmethod
    def joined(cls, parts: list[Choices]) -> Choices:
        return cls(*(np.concatenate([getattr(p, f) for p in parts]) for f in cls.__dataclass_fields__))


@dataclass
class _Seen:
    """What a group of choosers would choose after each number of waits: (choosers, waits)."""

    ids: np.ndarray
    ours: np.ndarray
    p_ours: np.ndarray
    draws: np.ndarray
    theirs: np.ndarray  # (choosers,): the option ActivitySim chose
    p_theirs: np.ndarray
    low: np.ndarray  # the edges of ActivitySim's alternative
    high: np.ndarray
    known: np.ndarray  # (choosers, waits): whether a known fault of ActivitySim's makes its choice


@dataclass
class Watch:
    """draws: ActivitySim's numbers. theirs: ActivitySim's choices (key, option), which the step takes in place of its own;
    None where it goes on with its own (a kind that draws again until a party fits). by_key: an option is the key of a row of
    the alternatives' table, not its place among the alternatives. fault: our bound model as a known fault of
    ActivitySim's has it. explain: how many differing choosers to work out the utilities of."""

    draws: Draws
    stream: str
    theirs: pl.DataFrame | None
    by_key: bool = False
    orders: list[np.ndarray] = field(default_factory=list)  # that ActivitySim may have the alternatives in, not ours
    fault: Callable[[Any], Any | None] = lambda bound: None
    explain: int = 0
    explained: list[tuple[int, pl.DataFrame]] = field(default_factory=list)  # chooser, BoundModel.explain's rows
    logsums: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    untold: str = ""  # why its choices cannot be compared, though ActivitySim's tables say them
    _seen: list[_Seen] = field(default_factory=list)
    _chosen: list[Choices] = field(default_factory=list)

    def see(self, bound: Any) -> None:
        if isinstance(bound, BoundJoint):
            self._see_joint(bound)
            return
        ids = bound.ids.astype(np.int64)
        P, LS = bound.probabilities_and_logsums()
        options = bound.alt_ids.astype(np.int64) if self.by_key else np.arange(bound.J)
        self.logsums.append((ids, LS))
        if bound.picks is not None and isinstance(bound.ctx.skims, TwoZoneSkims):
            self.untold = "ActivitySim draws a sample of small zones in two steps, choicegraph in one: other zones"
        if not len(ids) or self.theirs is None or self.untold:
            return
        if bound.picks is not None:  # its zones were drawn first: one number for each that it may choose, 30 at most
            sampled = self.draws.first(f"{self.stream}.sample", ids) + bound.picks.sum(axis=1).astype(np.int64)
            self.draws.take_up_to(self.stream, ids, sampled)
        numbers = self.draws.ahead(self.stream, ids)
        taken = self.draws.taken(self.stream, ids)
        order = np.arange(P.shape[1])
        seen = self._look(ids, P, options, numbers, order)
        for other in self.orders:  # the one under which ActivitySim's choices are likeliest
            as_other = self._look(ids, P, options, numbers, other)
            if self._gain(as_other).max() > self._gain(seen).max():
                order, seen = other, as_other
        wrong = (seen.ours != seen.theirs[:, None]).any()
        if wrong and (as_theirs := self.fault(bound)) is not None:
            theirs_with = self._look(ids, as_theirs.probabilities(), options, numbers, order)
            seen.known = theirs_with.ours == seen.theirs[:, None]
        self._seen.append(seen)
        waits = self.waits()[0]
        self.draws.take_up_to(self.stream, ids, taken + waits + 1)
        if wrong and len(self.explained) < self.explain:
            self._explain(bound, seen, options, waits)

    @property
    def took_theirs(self) -> bool:
        """Whether the step went on with ActivitySim's choices, all of them."""
        return bool(self._seen) and not any(np.isnan(s.low).any() for s in self._seen)

    def _their_options(self, ids: np.ndarray) -> np.ndarray:
        assert self.theirs is not None
        row = RowIndex(self.theirs["key"].to_numpy()).find(ids)
        return np.append(self.theirs["option"].to_numpy(), -1)[row]

    def _look(
        self, ids: np.ndarray, P: np.ndarray, options: np.ndarray, numbers: np.ndarray, order: np.ndarray
    ) -> _Seen:
        P, options = P[:, order], options[..., order]
        rows = np.arange(len(ids))
        value = (lambda c: options[c]) if options.ndim == 1 else (lambda c: options[rows, c])
        picked = [pick(P, numbers[:, k]) for k in range(numbers.shape[1])]
        theirs = self._their_options(ids)
        found = (options if options.ndim == 2 else options[None, :]) == theirs[:, None]
        at, has = found.argmax(axis=1), found.any(axis=1)
        up_to = np.cumsum(P, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            up_to /= up_to[:, -1:]
        low = np.where(at > 0, up_to[rows, at - 1], 0.0)
        return _Seen(
            ids,
            np.stack([value(c) for c in picked], axis=1),
            np.stack([P[rows, c] for c in picked], axis=1),
            numbers,
            theirs,
            np.where(has, P[rows, at], 0.0),
            np.where(has, low, np.nan),
            np.where(has, up_to[rows, at], np.nan),
            np.zeros(numbers.shape, dtype=bool),
        )

    def _explain(self, bound: Any, seen: _Seen, options: np.ndarray, waits: int) -> None:
        """The utilities of both sides' alternatives, for the first choosers whose choice differs."""
        for i in np.flatnonzero(seen.ours[:, waits] != seen.theirs)[: self.explain - len(self.explained)]:
            mine = options if options.ndim == 1 else options[i]
            names = np.asarray(bound.alt_names if bound.drawn is None else bound.alt_ids[i]).astype(str)
            both = [
                str(names[at[0]]) for o in (seen.theirs[i], seen.ours[i, waits]) if len(at := np.flatnonzero(mine == o))
            ]
            why = bound.explain(bound.ids[i]).filter(pl.col("alternative").is_in(both))
            order = pl.col("alternative").replace_strict(both, range(len(both)))
            self.explained.append((int(seen.ids[i]), why.sort(order, maintain_order=True)))

    def waits(self) -> tuple[int, float]:
        """(how many numbers ActivitySim took between those the step knows of and the choice, how much likelier that
        makes its choices than numbers of no relation to them, as a logarithm)."""
        gain = sum((self._gain(s) for s in self._seen), np.zeros(AHEAD))
        best = int(np.argmax(gain))
        return (best if gain[best] > gain[0] else 0), float(gain[best])

    @staticmethod
    def _gain(s: _Seen) -> np.ndarray:
        """That logarithm for each count, from one group."""
        p = np.clip(s.p_theirs, 1e-9, 1 - 1e-9)[:, None]
        told = np.where(s.ours == s.theirs[:, None], np.log((1 - WRONG) / p), np.log(WRONG / (1 - p)))
        return told[(s.p_theirs > 0) & (s.p_theirs < 1) & (s.theirs >= 0)].sum(axis=0)

    def choices(self) -> Choices | None:
        """Every choice seen; None when the step showed none."""
        k = self.waits()[0]
        parts = list(self._chosen)
        for s in self._seen:
            u = s.draws[:, k]
            out = np.maximum(np.maximum(s.low - u, u - s.high), 0.0)
            out = np.where(np.isnan(out), 1.0, out)
            parts.append(Choices(s.ids, s.ours[:, k], s.theirs, s.p_ours[:, k], s.p_theirs, u, out, s.known[:, k]))
        return Choices.joined(parts) if parts else None

    def _see_joint(self, bound: BoundJoint) -> None:
        """A household's pattern, in ActivitySim's order of patterns (H, M, N member by member, those with a joint tour
        last; M, N, H for a household of one), and the choice of each member beyond those modelled together."""
        sp = bound.spec
        names = [str(a) for a in sp.member_alternatives]
        place = np.argsort(np.argsort(names))  # H, M, N
        members = bound.modelled[sp.member].to_numpy().astype(np.int64)
        for s, c in bound.classes.items():
            P, alts, rows = bound.probabilities(s), c["alts"], c["rows"]
            rank = np.ravel_multi_index(place[alts].T, (len(names),) * s) if s > 1 else alts[:, 0]
            order = np.lexsort((rank, c["option"]))
            theirs = self._their_options(members[rows].ravel()).reshape(rows.shape)
            groups = c["groups"].astype(np.int64)
            u = self.draws.step(self.stream).uniform(groups)
            pattern = (theirs[:, None, :] == alts[None, order, :]).all(axis=2)
            seen = self._interval(P[:, order], pattern, u[:, 0], c["option"][order])
            mine = alts[order][seen["picked"]]
            for i in range(s):
                self._chosen.append(
                    Choices(
                        members[rows[:, i]],
                        mine[:, i].astype(np.int64),
                        theirs[:, i],
                        seen["p_ours"],
                        seen["p_theirs"],
                        u[:, 0],
                        np.where(mine[:, i] == theirs[:, i], 0.0, seen["distance"]),
                        np.zeros(len(rows), dtype=bool),
                    )
                )
        if bound.overflow_members.height:
            ids = bound.overflow_members[sp.member].to_numpy().astype(np.int64)
            u = self.draws.step(self.stream).apart().uniform(ids)[:, 0]
            theirs = self._their_options(ids)
            P = bound._overflow_bound().probabilities()
            seen = self._interval(P, theirs[:, None] == np.arange(len(names)), u, np.zeros(len(names), bool))
            self._chosen.append(
                Choices(ids, seen["picked"], theirs, seen["p_ours"], seen["p_theirs"], u, seen["distance"], u < 0)
            )

    @staticmethod
    def _interval(P: np.ndarray, is_theirs: np.ndarray, u: np.ndarray, option: np.ndarray) -> dict[str, np.ndarray]:
        """Our pick, both probabilities and the distance of the draw from ActivitySim's pattern: the nearest one, where
        the pattern is there with and without the household's joint tour."""
        rows, picked = np.arange(len(P)), pick(P, u)
        high = np.cumsum(P, axis=1)
        high /= high[:, -1:]
        low = np.hstack([np.zeros((len(P), 1)), high[:, :-1]])
        away = np.where(is_theirs, np.maximum(np.maximum(low - u[:, None], u[:, None] - high), 0.0), np.inf)
        at = away.argmin(axis=1)
        return {
            "picked": picked,
            "p_ours": P[rows, picked],
            "p_theirs": np.where(is_theirs, P, 0.0)[rows, at],
            "distance": np.where(np.isfinite(away[rows, at]), away[rows, at], 1.0),
        }
