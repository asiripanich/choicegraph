"""Time windows for scheduling models.

A scheduling choice picks one start-end alternative (a "tdd") per tour from an
alternatives table. Three things in such a model are not plain data:

1. *Availability* depends on what the owner has already scheduled: a tour may
   not overlap the middle of another tour (it may share its start or end hour).
2. *Utility terms* read the owner's day plan at the alternative's hours: is
   there free time just before the start, does an earlier tour end in this
   start hour, how many hours stay free.
3. *Order*: tours are chosen round by round (first tours, then second tours),
   and each round sees the choices of the rounds before.

This module covers all three with one data object and one driver:

* `Timetable` holds one window row per owner (a person, a joint tour, a
  parent work tour), with ActivitySim's period states, and the footprint of
  every alternative. `feature(name, owners)` returns a (rows x alternatives)
  array. A DataContext exposes it to specs as a namespace (`tt.fits`,
  `tt.adjacent_before`, ...) through `DataContext.timetables`; the spec says
  nothing about where the windows come from (person, joint tour, parent tour).
* `schedule_rounds(...)` chooses round by round: after each round the chosen
  footprints are written to the timetable and the `<col>_previous` columns of
  the next round are filled from the previous choice in the same chain.
  Joint tours read the union of their members' windows and write to every
  member (`members=`).

The states follow ActivitySim's core/timetable.py so results can be compared
period by period:

    0 empty, 2 tour starts here, 4 tour ends here, 6 starts and ends here,
    7 middle of a tour (unavailable)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, cast

import numpy as np
import polars as pl

I_EMPTY, I_START, I_END, I_START_END, I_MIDDLE = 0, 2, 4, 6, 7

# (footprint state, window state) pairs that may not meet in one period
_COLLISIONS = [
    (I_START, I_START),
    (I_END, I_END),
    (I_MIDDLE, I_MIDDLE),
    (I_START, I_MIDDLE),
    (I_MIDDLE, I_START),
    (I_END, I_MIDDLE),
    (I_MIDDLE, I_END),
    (I_START_END, I_MIDDLE),
    (I_MIDDLE, I_START_END),
]
_COLLIDE = np.zeros((8, 8), dtype=bool)
for _f, _w in _COLLISIONS:
    _COLLIDE[_f, _w] = True
_COLLIDING = [f for f in range(8) if _COLLIDE[f].any()]  # the footprint states that collide with some window state
_FITS_ROWS = 8192  # rows of `fits` worked out at once

FEATURES = {
    "fits": "the alternative fits the owner's free time (availability)",
    "adjacent_before": "free periods just before the start (not counting the start)",
    "adjacent_after": "free periods just after the end",
    "ends_at_start": "an earlier tour ends in the alternative's start period",
    "begins_at_end": "an earlier tour begins in the alternative's end period",
    "longest_free": "periods in the owner's longest stretch with no middle of a tour, before this alternative",
    "remaining": "periods not in the middle of a tour once this alternative is scheduled",
}


def footprints(starts, ends, periods) -> np.ndarray:
    """State of every period for each alternative, shape (alternatives, periods)."""
    starts, ends, periods = np.asarray(starts), np.asarray(ends), np.asarray(periods)
    p = periods[None, :]
    s, e = starts[:, None], ends[:, None]
    fp = np.where((p > s) & (p < e), I_MIDDLE, I_EMPTY)
    fp = np.where(p == s, np.where(s == e, I_START_END, I_START), fp)
    fp = np.where((p == e) & (s != e), I_END, fp)
    return fp.astype(np.int8)


@dataclass
class Timetable:
    """Window rows per owner and footprints per alternative."""

    owners: np.ndarray  # owner id per row
    alt_ids: np.ndarray  # alternative ids, in alternatives-table order
    starts: np.ndarray
    ends: np.ndarray
    periods: np.ndarray  # window columns, padded by one period at both ends
    windows: np.ndarray = cast(np.ndarray, None)  # (owners, periods) int8
    _index: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        self.owners = np.asarray(self.owners)
        if self.windows is None:
            self.windows = np.zeros((len(self.owners), len(self.periods)), dtype=np.int8)
        self.fp = footprints(self.starts, self.ends, self.periods)
        # for `fits`: 1.0 where an alternative has a colliding state in a period, shape (states x periods, alternatives)
        self._fp_states = np.ascontiguousarray(
            np.concatenate([self.fp == f for f in _COLLIDING], axis=1).astype(np.float32).T
        )
        self._col = {int(p): i for i, p in enumerate(self.periods)}
        self._sorted = np.argsort(self.owners, kind="stable")
        self._sorted_ids = self.owners[self._sorted]

    @classmethod
    def from_alternatives(
        cls, alts: pl.DataFrame, owners, id_col: str = "tdd", start: str = "start", end: str = "end"
    ) -> "Timetable":
        s, e = alts[start].to_numpy(), alts[end].to_numpy()
        periods = np.arange(int(s.min()) - 1, int(e.max()) + 2)
        return cls(np.asarray(owners), alts[id_col].to_numpy(), s, e, periods)

    def empty_like(self, owners) -> "Timetable":
        return Timetable(np.asarray(owners), self.alt_ids, self.starts, self.ends, self.periods)

    def copy(self) -> "Timetable":
        return Timetable(self.owners.copy(), self.alt_ids, self.starts, self.ends, self.periods, self.windows.copy())

    def fork(self) -> "Timetable":
        """A scratch copy a call fills without touching this one: the windows are copied, the owners'
        index and the footprints (the larger part) are shared, as nothing changes them."""
        out = object.__new__(Timetable)
        out.__dict__.update(self.__dict__)
        out.windows = self.windows.copy()
        return out

    # ---- rows -----------------------------------------------------------
    def rows(self, owner_ids) -> np.ndarray:
        keys = np.asarray(owner_ids)
        pos = np.clip(np.searchsorted(self._sorted_ids, keys), 0, len(self._sorted_ids) - 1)
        if len(keys) and (self._sorted_ids[pos] != keys).any():
            raise KeyError(f"{int((self._sorted_ids[pos] != keys).sum())} owners have no window row")
        return self._sorted[pos]

    def alt_positions(self, alt_ids) -> np.ndarray:
        order = np.argsort(self.alt_ids)
        pos = order[np.searchsorted(self.alt_ids[order], np.asarray(alt_ids))]
        if (self.alt_ids[pos] != np.asarray(alt_ids)).any():
            raise KeyError("unknown alternative ids")
        return pos

    def set_windows(self, owner_ids, windows) -> None:
        self.windows[self.rows(owner_ids)] = np.asarray(windows, dtype=np.int8)

    # ---- updates --------------------------------------------------------
    def assign(self, owner_ids, alt_pos) -> None:
        """Write the footprints of chosen alternatives (positions) into the owners' windows."""
        r = self.rows(owner_ids)
        if len(np.unique(r)) != len(r):
            raise ValueError("one owner can get only one tour per assign (schedule in rounds)")
        self.windows[r] |= self.fp[np.asarray(alt_pos)]

    def union(self, group_ids, member_group, member_owner, source: "Timetable") -> "Timetable":
        """A timetable with one row per group whose window is the union (bitwise or) of its
        members' windows in `source` (ActivitySim joint tours)."""
        out = self.empty_like(np.asarray(group_ids))
        rows = out.rows(member_group)
        np.bitwise_or.at(out.windows, rows, source.windows[source.rows(member_owner)])
        return out

    def mask_outside(self, owner_ids, alt_pos) -> None:
        """Only the chosen alternative's span is free (ActivitySim subtour mask): periods
        outside the parent tour become the middle of a tour, the parent's span is empty."""
        self.windows[self.rows(owner_ids)] = np.where(self.fp[np.asarray(alt_pos)] == 0, I_MIDDLE, I_EMPTY)

    # ---- features -------------------------------------------------------
    def feature(self, name: str, owner_ids) -> np.ndarray:
        """(rows x alternatives) array of one timetable feature for the given owners."""
        if name not in FEATURES:
            raise KeyError(f"unknown timetable feature {name!r}; known: {sorted(FEATURES)}")
        W = self.windows[self.rows(owner_ids)]
        return getattr(self, "_" + name)(W)

    def _cols(self, hours) -> np.ndarray:
        return np.array([self._col[int(h)] for h in hours])

    def _fits(self, W):
        # An alternative fits when no period of its footprint collides with the owner's window. The collisions of
        # every (row, alternative) are counted in one matrix product over (footprint state, period): whole numbers,
        # at most one a period, so float32 holds them exactly. A slice of the rows at a time, because a count is
        # 4 bytes a cell and the answer 1.
        out = np.empty((W.shape[0], len(self.alt_ids)), dtype=bool)
        for first in range(0, W.shape[0], _FITS_ROWS):
            w = W[first : first + _FITS_ROWS]
            hits = np.concatenate([_COLLIDE[f][w] for f in _COLLIDING], axis=1).astype(np.float32)
            np.equal(hits @ self._fp_states, 0, out=out[first : first + _FITS_ROWS])
        return out

    def _free(self, W):
        free = W != I_MIDDLE
        free[:, 0] = False
        free[:, -1] = False
        return free

    def _adjacent_before(self, W):
        free = self._free(W)
        T = W.shape[1]
        idx = np.arange(T)
        last_busy = np.maximum.accumulate(np.where(~free, idx, 0), axis=1)  # last busy at or before c
        prev_busy = np.concatenate([np.zeros((W.shape[0], 1), dtype=int), last_busy[:, :-1]], axis=1)
        run = idx[None, :] - prev_busy - 1
        return run[:, self._cols(self.starts)]

    def _adjacent_after(self, W):
        free = self._free(W)
        T = W.shape[1]
        idx = np.arange(T)
        nxt = np.minimum.accumulate(np.where(~free, idx, T)[:, ::-1], axis=1)[:, ::-1]  # first busy at or after c
        next_busy = np.concatenate([nxt[:, 1:], np.full((W.shape[0], 1), T)], axis=1)
        run = next_busy - idx[None, :] - 1
        return run[:, self._cols(self.ends)]

    def _ends_at_start(self, W):
        v = W[:, self._cols(self.starts)]
        return (v == I_END) | (v == I_START_END)

    def _begins_at_end(self, W):
        v = W[:, self._cols(self.ends)]
        return (v == I_START) | (v == I_START_END)

    def _remaining(self, W):
        avail = (W != I_MIDDLE).sum(axis=1) - 2
        block = np.maximum(self.ends - self.starts - 1, 0)
        return avail[:, None] - block[None, :]

    def _longest_free(self, W):
        free = self._free(W)
        run, best = np.zeros(len(W), dtype=int), np.zeros(len(W), dtype=int)
        for c in range(W.shape[1]):
            run = np.where(free[:, c], run + 1, 0)
            best = np.maximum(best, run)
        return np.broadcast_to(best[:, None], (len(W), len(self.alt_ids)))


# ---------------------------------------------------------------- rounds
def schedule_rounds(
    choosers: pl.DataFrame,
    *,
    id_col: str,
    rounds: str,
    owner: str,
    previous_by: str,
    timetable: Timetable,
    alts: pl.DataFrame,
    choose: Callable,
    members: pl.DataFrame | None = None,
    carry=("start", "end"),
    initial_previous: int = 0,
) -> pl.DataFrame:
    """Choose one alternative per chooser, round by round.

    choosers     one row per tour, with `rounds` (e.g. tour_num), `owner` (the window row
                 the tour reads, e.g. person_id) and `previous_by` (the chain whose last
                 choice fills `<carry>_previous`, e.g. person_id or household_id).
    choose       f(round_choosers, timetable) -> chosen alternative positions; it binds the
                 model with the timetable exposed in the data context.
    members      for joint tours: rows (owner, member) where `owner` is the joint tour and
                 `member` a person row of `timetable`; the round reads the union of the
                 members' windows and writes the choice to every member.
    initial_previous  alternative position used as "previous" before a chain's first choice
                 (ActivitySim uses the first alternative).
    Returns id_col, alt position and alternative id per chooser.
    """
    alt_cols = {c: alts[c].to_numpy() for c in carry}
    last: dict = {}
    out_ids, out_pos = [], []
    for r in sorted(choosers[rounds].unique().to_list()):
        df = choosers.filter(pl.col(rounds) == r)
        keys = df[previous_by].to_numpy()
        prev = np.array([last.get(k, initial_previous) for k in keys.tolist()], dtype=np.int64)
        df = df.with_columns(**{f"{c}_previous": pl.Series(v[prev]) for c, v in alt_cols.items()})
        if members is None:
            tt = timetable
        else:
            m = members.filter(pl.col("owner").is_in(df[owner].implode()))
            tt = timetable.union(df[owner].to_numpy(), m["owner"].to_numpy(), m["member"].to_numpy(), timetable)
        pos = np.asarray(choose(df, tt), dtype=np.int64)
        if members is None:
            timetable.assign(df[owner].to_numpy(), pos)
        else:
            by_owner = dict(zip(df[owner].to_list(), pos.tolist()))
            timetable.assign(m["member"].to_numpy(), np.array([by_owner[o] for o in m["owner"].to_list()]))
        for k, p in zip(keys.tolist(), pos.tolist()):
            last[k] = p
        out_ids.append(df[id_col].to_numpy())
        out_pos.append(pos)
    ids = np.concatenate(out_ids) if out_ids else np.array([], dtype=np.int64)
    pos = np.concatenate(out_pos) if out_pos else np.array([], dtype=np.int64)
    return pl.DataFrame({id_col: ids, "alt_pos": pos, "alt_id": timetable.alt_ids[pos]})
