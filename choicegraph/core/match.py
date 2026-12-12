"""Two-sided matching: pairing choosers with alternatives that choose them back.

A choice among entities with a `match:` block gives each alternative to one
chooser at most, and only if the alternative would choose that chooser too:
partners, flatmates, a worker and a vacancy::

    model: partner_match
    chooser: persons[seeking and female]
    alternatives: persons[seeking and not female]
    utility:
      - p.age_gap * abs(chooser.age - age)
    available: household != chooser.household
    match: {by: [region]}

Each side scores the other with its own utility plus a Gumbel error drawn for
the pair (keyed by both keys, so a pair's draw doesn't depend on who else is in
the market). `utility:` is the choosers' view; `match.reply:` is the
alternatives' view, written the same way round (chooser.x is the one replying,
bare names the one it looks at), and defaults to the same formula. A pair is
possible only where `available:` holds both ways.

The pairs are a stable matching (deferred acceptance, Gale and Shapley): no
chooser and alternative would both rather have each other than the partners
they got. The choosers propose, so each gets the best partner any stable
matching could give them. Choosers left without an acceptable partner stay
unmatched.

`by:` splits the market into groups with equal values of those columns on both
sides, so the pair table is groups of n x m instead of one big one.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..spec import SpecError


@dataclass(frozen=True)
class Match:
    reply: object = None              # the alternatives' utility as written; None: the same as utility:
    by: tuple[str, ...] = ()          # columns on both sides; pairs only within equal values
    spec: object = None               # the reply, parsed (a ChoiceModel with the sides swapped)
    measures: tuple = ()              # measures the reply reads

    @classmethod
    def parse(cls, raw, where: str) -> "Match":
        if not isinstance(raw, dict):
            raise SpecError(f"{where}.match: write a mapping, such as match: {{}} or match: {{by: [region]}}")
        unknown = set(raw) - {"reply", "by"}
        if unknown:
            raise SpecError(f"{where}.match: unknown keys {sorted(unknown)}; use reply and by")
        by = raw.get("by") or []
        if isinstance(by, str):
            by = [by]
        return cls(raw.get("reply"), tuple(str(b) for b in by))


def stable_match(UA: np.ndarray, UB: np.ndarray) -> np.ndarray:
    """Deferred acceptance with side A proposing.

    UA (n, m) is each proposer's utility of each reviewer, UB (m, n) each
    reviewer's utility of each proposer; -inf marks a pair one side won't
    accept. Returns, for each proposer, the reviewer's column or -1. Each
    round every free proposer offers to its best reviewer not yet tried, and
    each reviewer keeps the best offer it holds; so a round is a few array
    operations, and there are at most m rounds.
    """
    n, m = UA.shape
    if UB.shape != (m, n):
        raise ValueError(f"UB has shape {UB.shape}, expected {(m, n)}")
    ok = np.isfinite(UA) & np.isfinite(UB.T)          # both sides must accept the pair
    order = np.argsort(np.where(ok, -UA, np.inf), axis=1, kind="stable")
    n_ok = ok.sum(axis=1)
    tried = np.zeros(n, np.int64)
    holder = np.full(m, -1, np.int64)                 # proposer each reviewer holds
    partner = np.full(n, -1, np.int64)
    free = np.flatnonzero(n_ok > 0)
    while free.size:
        rev = order[free, tried[free]]
        tried[free] += 1
        held = np.unique(rev)
        held = held[holder[held] >= 0]
        # offers: the new ones and the ones each reviewer already holds
        p = np.concatenate([free, holder[held]])
        r = np.concatenate([rev, held])
        score = UB[r, p]
        keep = np.lexsort((-score, r))                # by reviewer, best offer first
        r, p = r[keep], p[keep]
        first = np.r_[True, r[1:] != r[:-1]]
        winners, losers = p[first], p[~first]
        holder[r[first]] = winners
        partner[winners] = r[first]
        partner[losers] = -1
        free = losers[tried[losers] < n_ok[losers]]
    return partner
