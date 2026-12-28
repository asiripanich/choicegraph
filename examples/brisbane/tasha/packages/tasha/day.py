"""The day planner: finds room in people's days for one activity after another, as TASHA does.

What someone does away from home comes in outings: from home to one or more activities and back. An outing alone, or one that several
make together, goes where everyone on it is at home, as near as can be to the hour that was drawn for it. Something on the way to or
from another activity makes that outing longer. Where there is too little room, it takes less time, down to half. Less than that, and
it does not fit.

Times are minutes from midnight, and a day goes from four to four. Zones are their numbers."""

from __future__ import annotations

import numpy as np
import polars as pl
from numba import njit

SLOTS = 8  # outings that a day has room for: two to work or school, two together, four alone
AT_HOME = 15  # minutes between two outings, at least: with less, one would not go home
LEAST = 0.5  # of the time it was to take, what is left of an activity at least
AT_LEAST = 15  # minutes that work or school takes
START, END = 240.0, 1680.0


class Shares:
    """A table of inputs/: for each combination of its keys, the share of each band of something."""

    def __init__(self, path, edges: list[float] | None = None):
        table, self.name = pl.read_csv(path), path
        *self.keys, of = table.columns[:-2]
        self.rows = table.filter(pl.col(of) == 0).select(self.keys).with_row_index("row")
        self.cum = table["share"].to_numpy().reshape(len(self.rows), -1).cumsum(axis=1)
        self.edges = None if edges is None else np.asarray(edges, np.float64)

    def draw(self, of: pl.DataFrame, u: np.ndarray) -> np.ndarray:
        """For each row of `of`, which has the keys: a number between the edges, or the band where the table has none."""
        found = np.empty(len(of))
        _drawn(self.cum, self.edges if self.edges is not None else np.empty(0), self._at(of), u, found)
        return found

    def below(self, of: pl.DataFrame, x: np.ndarray) -> np.ndarray:
        """For each row of `of`, the share that lies below this number."""
        cum = np.c_[np.zeros(len(self.cum)), self.cum]
        k = np.clip(np.searchsorted(self.edges, x, side="right"), 1, len(self.edges) - 1)
        low, high, part = (
            cum[self._at(of), k - 1],
            cum[self._at(of), k],
            (x - self.edges[k - 1]) / np.diff(self.edges)[k - 1],
        )
        return (low + (high - low) * np.clip(part, 0, 1)) / cum[self._at(of), -1]

    def _at(self, of: pl.DataFrame) -> np.ndarray:
        found = of.select(self.keys).join(self.rows, on=self.keys, how="left", maintain_order="left")
        if found["row"].null_count():
            raise ValueError(
                f"{self.name} has no shares for {found.filter(pl.col('row').is_null()).row(0, named=True)}"
            )
        return found["row"].to_numpy().astype(np.int64)


@njit(cache=True, nogil=True)
def _drawn(cum, edges, at, u, found) -> None:
    for i in range(at.size):
        row, k, below = cum[at[i]], 0, 0.0
        x = u[i] * row[-1]
        while k < row.size - 1 and row[k] <= x:
            below, k = row[k], k + 1
        if edges.size:  # every minute of a band is as likely
            found[i] = edges[k] + (edges[k + 1] - edges[k]) * (x - below) / max(row[k] - below, 1e-12)
        else:
            found[i] = k


class Days:
    """The outings of each person so far. Of one: when it leaves and is back, and the first and last activity, which something on the
    way there or back is put before or after: where, and when it begins or ends."""

    def __init__(self, people: int):
        self.n = np.zeros(people, np.int8)
        self.leave, self.back, self.begin, self.end = (np.zeros((people, SLOTS), np.float32) for _ in range(4))
        self.first, self.last = (np.zeros((people, SLOTS), np.int32) for _ in range(2))

    def add(self, who, leave, back, begin, end, first, last) -> np.ndarray:
        """Outings that are known to fit, one for each of `who` (who may come more than once). Gives the slot of each."""
        slot = np.empty(len(who), np.int64)
        times = (np.asarray(x, np.float64) for x in (leave, back, begin, end))
        zones = (np.asarray(x, np.int64) for x in (first, last))
        _add(
            np.asarray(who, np.int64),
            *times,
            *zones,
            self.n,
            self.leave,
            self.back,
            self.begin,
            self.end,
            self.first,
            self.last,
            slot,
        )
        return slot

    def room(self, first, who, leave, back, lasts, reach) -> tuple[np.ndarray, np.ndarray]:
        """How far each outing has to move from `leave` to `back` to where all of its people (who[first[i]:first[i + 1]]) are at home, and
        how many of the minutes that its activity `lasts` it loses. nan where there is no room within `reach` minutes."""
        move, less = np.empty(len(leave)), np.empty(len(leave))
        _room(
            np.asarray(first, np.int64),
            np.asarray(who, np.int64),
            leave,
            back,
            lasts,
            reach,
            self.n,
            self.leave,
            self.back,
            move,
            less,
        )
        return move, less

    def stretch(self, first, who, slot, before, lasts, there, on, zone) -> np.ndarray:
        """Put an activity on an outing, `before` its first activity or after its last one. who: its people, as in room, and slot: which
        of their outings it is. there: the minutes between home and the new place, on: between that and the activity it is next to.
        Gives how long the activity can last, 0 where it does not fit. The outing is changed."""
        left = np.zeros(len(lasts))
        _stretch(np.asarray(first, np.int64), np.asarray(who, np.int64), np.asarray(slot, np.int64), before, lasts, there, on,
                 np.asarray(zone, np.int64), self.n, self.leave, self.back, self.begin, self.end, self.first, self.last, left)  # fmt: skip
        return left


@njit(cache=True, nogil=True)
def _add(who, a, b, c, d, y, z, n, leave, back, begin, end, first, last, slot) -> None:
    for i in range(who.size):
        p = who[i]
        s = min(n[p], SLOTS - 1)
        leave[p, s], back[p, s], begin[p, s], end[p, s], first[p, s], last[p, s] = a[i], b[i], c[i], d[i], y[i], z[i]
        n[p], slot[i] = s + 1, s


@njit(cache=True, nogil=True)
def _room(first, who, a, b, lasts, reach, n, leave, back, move, less) -> None:
    for i in range(a.size):
        move[i] = less[i] = np.nan
        need, best = b[i] - a[i], np.inf
        g = START  # where a gap begins, in which everyone is at home
        while g < END:
            # the gap goes to the first outing of anyone that ends after its start
            h, on = END, END
            for m in range(first[i], first[i + 1]):
                p = who[m]
                for s in range(n[p]):
                    if back[p, s] + AT_HOME > g and leave[p, s] - AT_HOME < h:
                        h, on = leave[p, s] - AT_HOME, back[p, s] + AT_HOME
            cut = max(need - (h - g), 0.0)
            if cut <= lasts[i] * (1 - LEAST):
                far = min(max(a[i], g), h - need + cut) - a[i]
                if abs(far) < best and abs(far) <= reach:
                    best, move[i], less[i] = abs(far), far, cut
            g = max(on, g + 1e-3)


@njit(cache=True, nogil=True)
def _stretch(
    first_of, who, slot, before, lasts, there, on, zone, n, leave, back, begin, end, first, last, left
) -> None:
    for i in range(lasts.size):
        limit = START if before[i] else END
        for m in range(first_of[i], first_of[i + 1]):
            p, s = who[m], slot[m]
            for o in range(n[p]):
                if o != s and before[i] and back[p, o] <= leave[p, s]:
                    limit = max(limit, back[p, o] + AT_HOME)
                if o != s and not before[i] and leave[p, o] >= back[p, s]:
                    limit = min(limit, leave[p, o] - AT_HOME)
        p, s = who[first_of[i]], slot[first_of[i]]
        have = (begin[p, s] - limit if before[i] else limit - end[p, s]) - there[i] - on[i]
        if have < lasts[i] * LEAST:
            continue
        left[i] = min(have, lasts[i])
        for m in range(first_of[i], first_of[i + 1]):
            p, s = who[m], slot[m]
            if before[i]:
                begin[p, s] -= on[i] + left[i]
                leave[p, s], first[p, s] = begin[p, s] - there[i], zone[i]
            else:
                end[p, s] += on[i] + left[i]
                back[p, s], last[p, s] = end[p, s] + there[i], zone[i]
