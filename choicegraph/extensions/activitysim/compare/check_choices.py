"""Looking on as one of the project's models chooses, and noting what ActivitySim's random numbers make it choose.

A `Watch` is handed every group of choosers a model step binds (core.choices.choice.Tap). For each chooser it notes the
alternative our probabilities give with ActivitySim's number, the one ActivitySim chose, and how far the number lies
from the edge of ActivitySim's alternative. The step itself goes on with ActivitySim's choices, so a difference in one
round makes none in the next.

A mode choice of ActivitySim's, and a model that reads the logsum of one, draws waits before the choice, which the importer
replaces by their mean. How many is read off the choices (`Watch.waits`): of every count up to activitysim_draws.AHEAD, the one under
which they are likeliest. It has to be likelier by far than every other, or the model has too few choices to be compared;
once a model has shown it, it holds for every later one of the same mode choice. No other model draws any, and nothing is
read off: with few choices, some other count would make a wrong one look right.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from choicegraph.data import RowIndex
from choicegraph.random_draws import pick
from choicegraph.two_zone_skims import TwoZoneSkims

from ..joint_choice import BoundJoint
from .activitysim_draws import AHEAD, Draws

WRONG = 0.02  # how often a choice may differ and its numbers still be the right ones, in telling how many were taken
CLEAR = 5.0  # how much likelier the count of waits has to make the choices than any other, as a logarithm: 150 times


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
    the alternatives' table, not its place among the alternatives. counts: how many counts of waits to weigh, 1 for a model
    that draws none. usual: the count that a model before it showed. fault: our bound model as a known fault of
    ActivitySim's has it. explain: how many differing choosers to work out the utilities of."""

    draws: Draws
    stream: str
    theirs: pl.DataFrame | None
    by_key: bool = False
    counts: int = AHEAD
    usual: int | None = None
    orders: list[np.ndarray] = field(default_factory=list)  # that ActivitySim may have the alternatives in, not ours
    fault: Callable[[Any], Any | None] = lambda bound: None
    in_rounds: bool = False  # the step chooses again for some, on its own choices: `usual` waits each time
    explain: int = 0
    explained: list[tuple[int, pl.DataFrame]] = field(default_factory=list)  # chooser, BoundModel.explain's rows
    logsums: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)
    unable: list[np.ndarray] = field(default_factory=list)  # those with no alternative open to them on either side
    limit: str = ""  # why its choices cannot be compared, though ActivitySim's tables say them
    _looks: list[list[_Seen]] = field(default_factory=list)  # for our order of the alternatives, then for each other
    _chosen: list[Choices] = field(default_factory=list)

    def see(self, bound: Any) -> None:
        if isinstance(bound, BoundJoint):
            self._see_joint(bound)
            return
        if self.in_rounds and bound.spec.name != self.stream:
            return  # another choice that the rounds make again
        ids = bound.ids.astype(np.int64)
        P, LS = bound.probabilities_and_logsums()
        options = bound.alt_ids.astype(np.int64) if self.by_key else np.arange(bound.J)
        self.logsums.append((ids, LS))
        if bound.picks is not None and isinstance(bound.ctx.skims, TwoZoneSkims):
            self.limit = "ActivitySim draws a sample of small zones in two steps, choicegraph in one: other zones"
        if self.in_rounds and self.theirs is None:
            self.draws.take_up_to(self.stream, ids, self.draws.taken(self.stream, ids) + (self.usual or 0))
        if not len(ids) or self.theirs is None or self.limit:
            return
        if bound.picks is not None:  # its zones were drawn first: one number for each that it may choose, 30 at most
            sampled = self.draws.first(f"{self.stream}.sample", ids) + bound.picks.sum(axis=1).astype(np.int64)
            self.draws.take_up_to(self.stream, ids, sampled)
        numbers = self.draws.ahead(self.stream, ids, self.counts)
        taken = self.draws.taken(self.stream, ids)
        orders = [np.arange(P.shape[1]), *self.orders]
        if not self._looks:
            self._looks = [[] for _ in orders]
        looks = [self._look(ids, P, options, numbers, order) for order in orders]
        wrong = [bool((seen.ours != seen.theirs[:, None]).any()) for seen in looks]
        if any(wrong) and (as_theirs := self.fault(bound)) is not None:
            for seen, order in zip(looks, orders):
                theirs_with = self._look(ids, as_theirs.probabilities(), options, numbers, order)
                seen.known = theirs_with.ours == seen.theirs[:, None]
        for so_far, seen in zip(self._looks, looks):
            so_far.append(seen)
        waits = self.waits()
        self.draws.take_up_to(self.stream, ids, taken + waits + 1)
        if any(wrong) and len(self.explained) < self.explain:
            self._explain(bound, looks[self._order()], options, waits)

    def without(self, ids: np.ndarray) -> None:
        """Choosers that make no choice here, as no alternative is open to them. Where ActivitySim made one for them, they
        are not told of: that is a difference."""
        ids = ids.astype(np.int64)
        self.unable.append(ids if self.theirs is None else ids[self._their_options(ids) < 0])

    def _order(self) -> int:
        """The order of the alternatives under which ActivitySim's choices are likeliest, over all choosers seen."""
        return int(np.argmax([gains.max() for gains in map(self._gains, self._looks)])) if self._looks else 0

    @property
    def _seen(self) -> list[_Seen]:
        return self._looks[self._order()] if self._looks else []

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

    def waits(self) -> int:
        """How many numbers ActivitySim took between those the step knows of and the choice."""
        return self._waits()[0]

    def _waits(self) -> tuple[int, bool]:
        """(that count, whether these choices show it, or those of a model before did)."""
        if self.counts == 1 or not self._looks:
            return 0, True
        if self.usual is not None:
            return self.usual, True
        gains = self._gains(self._seen)
        best, second = np.argsort(-gains, kind="stable")[:2]
        return int(best), bool(gains[best] - gains[second] >= CLEAR)

    @property
    def shows(self) -> int | None:
        """The count of waits, where it is known."""
        count, shown = self._waits()
        return count if shown else None

    @property
    def doubt(self) -> bool:
        """Whether nothing says how many waits there were, and no choice differs under some counts but not under others.
        Those who had no choice in ActivitySim differ under all of them and say nothing."""
        if self._waits()[1]:
            return False
        agrees = np.all([(s.ours == s.theirs[:, None])[s.theirs >= 0].all(axis=0) for s in self._seen], axis=0)
        return bool(agrees.any() and not agrees.all())

    @property
    def gain(self) -> float:
        """How much likelier ActivitySim's numbers make its choices than numbers of no relation to them, as a logarithm."""
        return float(self._gains(self._seen)[self.waits()]) if self._looks else 0.0

    def _gains(self, seen: list[_Seen]) -> np.ndarray:
        """That logarithm for each count of waits."""
        return sum((self._gain(s) for s in seen), np.zeros(self.counts))

    @staticmethod
    def _gain(s: _Seen) -> np.ndarray:
        """And from one group."""
        p = np.clip(s.p_theirs, 1e-9, 1 - 1e-9)[:, None]
        told = np.where(s.ours == s.theirs[:, None], np.log((1 - WRONG) / p), np.log(WRONG / (1 - p)))
        return told[(s.p_theirs > 0) & (s.p_theirs < 1) & (s.theirs >= 0)].sum(axis=0)

    def choices(self) -> Choices | None:
        """Every choice seen; None when the step showed none."""
        k = self.waits()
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
