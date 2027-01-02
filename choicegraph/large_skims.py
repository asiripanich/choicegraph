"""Skims larger than the memory, read once for a step: each matrix from end to end, of which only the values between the
zones that its trips go between are kept.

A model of a few hundred matrices works through its choosers a chunk at a time, and every chunk reads a few cells of every
matrix. With skims that do not fit in memory, each chunk waits for the disk again (`ahead`). The zones that the choosers of a
whole step go between are known before its first chunk, though, and they are few beside the cells of a matrix. So the first
chunk that asks for a matrix has all of it read, in one go, and the values of every trip of the step are kept for the chunks
and the rounds after it.

A kernel reads these values as a matrix of its own, with a row for each trip and one column, or for the way back one row and a
column for each trip (`Trips.legs`), so it is the same kernel.

A model with a sample of zones for each chooser goes between far more pairs than a step can hold, so there the values are kept
for the pairs of one chunk and period alone (`apart`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial
from typing import Any, NamedTuple

import numpy as np

from .data import CodedMatrix, PeriodGroups, Skims
from .skim_read_ahead import Cells
from .two_zone_skims import TwoZoneSkims

CELL = 3  # bytes of a value of a skim, a little above the mean: codes take 1 or 2 and the others 4
SLAB = 2**26  # bytes of memory that are asked for at once, to hold values in
EVERY = ("", "")  # the periods of trips that are read for every period


class Ends(NamedTuple):
    """What the choosers of a step go between: positions of zones in the skims, and the labels of the periods they leave
    and come back in (None when the model is computed for every period)."""

    orig: np.ndarray
    dest: np.ndarray
    periods: tuple[np.ndarray, np.ndarray] | None = None


class Read(NamedTuple):
    """One skim that a kernel reads for trips."""

    name: str
    label: str  # the period of the matrix, "" for every one that the trips go in
    key: str  # the od: key that names the period, "" when the skim is fixed to one
    back: bool  # from the destination to the origin


class _Slabs:
    """Many small arrays in a few large blocks of memory, which the system has back as soon as they are forgotten. On
    their own they would leave holes among what a step works with, and the process would hold on to all of it."""

    def __init__(self) -> None:
        self._block, self._used = np.empty(0, np.uint8), 0

    def keep(self, a: np.ndarray) -> np.ndarray:
        """A copy of the array."""
        start = -(-self._used // 64) * 64
        if start + a.nbytes > len(self._block):
            self._block, start = np.empty(max(SLAB, a.nbytes), np.uint8), 0
        self._used = start + a.nbytes
        kept = self._block[start : self._used].view(a.dtype).reshape(a.shape)
        kept[...] = a
        return kept


class Trips:
    """The pairs of zones that the choosers of a step go between, by the periods they go in, and the skims between them.
    at_dest: a kernel reads a trip's values by its destination, not by its origin."""

    def __init__(self, skims: Skims, ends: Ends, at_dest: bool = False):
        self.skims, self._zones, self._at_dest = skims, len(skims.zone_ids), at_dest
        keys = ends.orig * self._zones + ends.dest
        self._keys: dict[tuple[str, str], np.ndarray] = {}  # by the periods of the trips: each pair once, in order
        if ends.periods is None:
            self._keys[EVERY] = np.unique(keys)
        else:
            out, of_out = np.unique(ends.periods[0], return_inverse=True)
            into, of_into = np.unique(ends.periods[1], return_inverse=True)
            both = of_out * len(into) + of_into
            for k in np.unique(both).tolist():
                periods = str(out[k // len(into)]), str(into[k % len(into)])
                self._keys[periods] = np.unique(keys[both == k])
        self._held: dict[tuple[Read, tuple[str, str]], Any] = {}
        self._slabs = _Slabs()
        self._shared: dict[tuple[int, bool], np.ndarray] = {}
        self._every: np.ndarray | None = None

    def group(self, labels: Mapping[str, str]) -> tuple[str, str]:
        """Which of the trips go in the periods with these labels, by their od: keys."""
        if EVERY in self._keys:
            return EVERY
        out, back = (any(group[k] for group in self._keys) for k in (0, 1))  # whether the trips are told apart by it
        return labels.get("period", "") if out else "", labels.get("back_period", "") if back else ""

    def find(self, group: tuple[str, str], orig: np.ndarray, dest: np.ndarray) -> np.ndarray | None:
        """The place of each of these pairs among the trips of the group, or None when one is not there."""
        have, keys = self._keys.get(group), orig * self._zones + dest
        if have is None:
            return None
        at = np.minimum(np.searchsorted(have, keys), len(have) - 1)
        return at if (have[at] == keys).all() else None

    def __len__(self) -> int:
        return sum(len(keys) for keys in self._keys.values())

    def has(self, orig: np.ndarray, dest: np.ndarray) -> bool:
        """Whether every one of these pairs is among the trips, in some period."""
        if self._every is None:
            self._every = np.unique(np.concatenate(list(self._keys.values())))
        keys = orig * self._zones + dest
        return bool((self._every[np.minimum(np.searchsorted(self._every, keys), len(self._every) - 1)] == keys).all())

    def legs(self, group: tuple[str, str], reads: Sequence[Read]) -> tuple:
        """What a kernel reads these skims from for the trips of the group, as `kernels.plan.by_periods` gives matrices."""
        new = [read for read in dict.fromkeys(reads) if (read, group) not in self._held]
        if new:
            self._load(new)
        return tuple(self._held[read, group] for read in reads)

    def values(self, read: Read, group: tuple[str, str], place: np.ndarray) -> np.ndarray:
        """One skim for some of the trips of a group, by their place in it."""
        leg = self._held[read, group]
        pairs = None
        if isinstance(self.skims, TwoZoneSkims):
            (leg,), pairs = leg[0], leg[1]
        cells = (leg[0] if isinstance(leg, tuple) else leg).ravel()
        at = place if pairs is None else (pairs[0] if isinstance(pairs, tuple) else pairs)[place]
        found = (leg[1][cells[at]] if isinstance(leg, tuple) else cells[at]).astype(float)
        if isinstance(pairs, tuple):  # the pairs of small zones that the skim has go before the large zones
            _, start, dest, value = pairs
            if read.back != self._at_dest:
                first = np.searchsorted(dest, place)
                has = np.append(dest, -1)[first] == place
            else:
                first = start[place]
                has = start[place + 1] > first
            found[has] = value[first[has]]
        return found

    def _load(self, reads: list[Read]) -> None:
        """Read these skims for every trip that goes in their period."""
        groups = {read: self._groups(read) for read in reads}
        wanted, whole = [], self.skims.whole
        places: dict[
            tuple[tuple[tuple[str, str], ...], bool], Cells
        ] = {}  # shared by the skims read for the same trips
        for read in reads:
            if isinstance(self.skims, TwoZoneSkims) and not self.skims.between_large(read.name):
                for group in groups[read]:
                    self._held[read, group] = self._leg(read, group, None)
                continue
            of = tuple(groups[read]), read.back
            if of not in places:
                keys = np.concatenate([self._keys[g] for g in groups[read]])
                places[of] = Cells(partial(_ends, self.skims, keys, read.back))
            wanted.append((read, read.name, read.label, places[of]))
        for read, cells in whole.cells_of(wanted):
            coded, at = isinstance(cells, CodedMatrix), 0
            found = self._slabs.keep(np.asarray(cells.codes if coded else cells))
            table = np.asarray(cells.values) if coded else None
            for group in groups[read]:
                n = len(self._keys[group])
                values = found[at : at + n].reshape(
                    (1, -1) if read.back != self._at_dest else (-1, 1)
                )  # one row or column
                self._held[read, group] = self._leg(read, group, (_closed(values), table) if coded else _closed(values))
                at += n

    def _groups(self, read: Read) -> list[tuple[str, str]]:
        every = list(self._keys)
        if not read.key or every == [EVERY]:
            return every
        return [g for g in every if g[read.key == "back_period"] == read.label]

    def _leg(self, read: Read, group: tuple[str, str], matrix: Any) -> Any:
        """The values as a kernel reads them: with two zone levels, its small zones are the trips."""
        if not isinstance(self.skims, TwoZoneSkims):
            return matrix
        keys, pairs = self._keys[group], self.skims.small.pairs.get(read.name)
        at = self._at(len(keys), matrix is not None)
        if matrix is None:
            matrix = _closed(np.zeros((1, 1), dtype=np.float32))
        if pairs is None:
            return (matrix,), at
        values = np.full(len(keys), np.nan)
        pairs.overlay(*_ends(self.skims, keys, read.back, small=True), values)
        has = ~np.isnan(values)
        if read.back != self._at_dest:  # they are the pairs of the one row
            start, dest = np.full(len(keys) + 1, has.sum()), np.flatnonzero(has)
            start[0] = 0
        else:
            start, dest = np.append(0, np.cumsum(has)), np.zeros(int(has.sum()), dtype=np.int64)
        own = [start.astype(np.int64), dest.astype(np.int32), values[has].astype(np.float32)]
        return (matrix,), (at, *(_closed(a) for a in own))

    def _at(self, n: int, of_each: bool) -> np.ndarray:
        """Where n trips are among the values of a skim that has some for each, or that has none. Its legs share them, as
        they take more than the values."""
        if (n, of_each) not in self._shared:
            self._shared[n, of_each] = _closed(np.arange(n) if of_each else np.zeros(n, dtype=np.int64))
        return self._shared[n, of_each]


def _closed(a: Any) -> np.ndarray:
    a.flags.writeable = False
    return a


def _ends(skims: Skims, keys: np.ndarray, back: bool, small: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """The zones that a skim is read from and to for these trips, as positions in its matrices."""
    orig, dest = np.divmod(keys, len(skims.zone_ids))
    if isinstance(skims, TwoZoneSkims) and not small:
        orig, dest = skims.large_at[orig], skims.large_at[dest]
    return (dest, orig) if back else (orig, dest)


class TripRows:
    """The trips of some rows of choosers, for a model computed with NumPy: `leg` gives a skim for each row. orig, dest:
    their zones, as positions in the skims; periods: by their od: key; wanted: every skim that the model reads."""

    def __init__(
        self,
        trips: Trips,
        wanted: Collection[Read],
        orig: np.ndarray,
        dest: np.ndarray,
        periods: Mapping[str, PeriodGroups],
    ):
        self._trips, self._wanted, self._n = trips, wanted, len(orig)
        self._groups: list[tuple[tuple[str, str], np.ndarray, np.ndarray]] = []  # each with its rows and their places
        combo = np.zeros(self._n, dtype=np.int64)
        for of in periods.values():
            combo = combo * len(of.labels) + of.codes
        rows_of: dict[tuple[str, str], list[np.ndarray]] = {}
        for c in np.unique(combo):
            rows = np.flatnonzero(combo == c)
            labels = {key: str(of.labels[of.codes[rows[0]]]) for key, of in periods.items()}
            rows_of.setdefault(trips.group(labels), []).append(rows)
        for group, some in rows_of.items():
            rows = np.concatenate(some)
            place = trips.find(group, orig[rows], dest[rows])
            if place is None:
                raise KeyError(group)
            self._groups.append((group, rows, place))

    def leg(self, name: str, key: str, back: bool, period: PeriodGroups) -> np.ndarray:
        """A skim for each row in its period. The first to ask for a period has all that the model reads in it read."""
        out = np.empty(self._n)
        for group, rows, place in self._groups:
            codes = period.codes[rows]
            for c in np.unique(codes):
                label, at = str(period.labels[c]), codes == c
                same = [r if r.label else r._replace(label=label) for r in self._wanted if not r.key or r.key == key]
                read = Read(name, label, key, back)
                self._trips.legs(group, [*same, read])
                out[rows[at]] = self._trips.values(read, group, place[at])
        return out


def apart(
    skims: Skims, orig: np.ndarray, dest: np.ndarray, legs: int, limit: float
) -> Iterator[tuple[Any, Trips, Any]]:
    """The skims between these pairs of zones, for a kernel that reads `legs` of them: (which of the pairs, their trips, the
    place of each among them), as many at a time as `limit` bytes hold. The memory of one part goes before the next."""
    keys = orig * len(skims.zone_ids) + dest
    every = np.unique(keys)
    room = max(int(limit / (CELL * legs)), 1)
    for start in range(0, len(every), room):
        some: Any = slice(None)
        if len(every) > room:
            last = every[min(start + room, len(every)) - 1]
            some = np.flatnonzero((keys >= every[start]) & (keys <= last))
        trips = Trips(skims, Ends(orig[some], dest[some]), at_dest=True)
        yield some, trips, trips.find(EVERY, orig[some], dest[some])


Find = Callable[[Any, str | None, Collection[str]], list[Ends]]


class Gathering:
    """The trips of a step, found when a kernel first asks for a model's. ends(model, unit, keys): what the choosers of the
    step go between, a chunk of them after another, by that model's od:, of whose periods the skims are read by `keys`; an
    empty list when it can't tell.
    limit: the bytes of skims to hold at once; the chunks of a step with more take turns, a few after another."""

    def __init__(self, ends: Find, limit: float | None):
        self._ends, self.limit = ends, limit
        self._parts: dict[int, tuple[Any, list[list[Ends]]]] = {}  # of each model, the chunks that are held together
        self._now: dict[int, tuple[int, Trips]] = {}

    def trips(self, compiled: Any, skims: Skims, reads: Collection[Read], unit: str | None, orig, dest) -> Trips | None:
        """The trips that hold all of these pairs of zones. None when the matrices of these skims stay in memory, which is
        as quick, or no part of the step has them all. reads: with "" as the label of each that is not fixed to a period."""
        of = id(compiled)
        if of not in self._parts:
            self._parts[of] = compiled, self._cut(compiled, skims, set(reads), unit)
        parts = self._parts[of][1]
        at, now = self._now.get(of, (0, None))
        if now is not None and now.has(orig, dest):
            return now
        for k in (*range(at, len(parts)), *range(at)):  # most often the next
            keys = np.concatenate([e.orig * len(skims.zone_ids) + e.dest for e in parts[k]])
            if np.isin(orig * len(skims.zone_ids) + dest, keys).all():
                self._now.pop(of, None)  # the memory of the last goes first
                self._now[of] = k, Trips(skims, _joined(parts[k]))
                return self._now[of][1]
        return None

    def _cut(self, compiled: Any, skims: Skims, reads: set[Read], unit: str | None) -> list[list[Ends]]:
        if skims.whole.stay({read.name for read in reads}):
            return []
        chunks = [e for e in self._ends(compiled, unit, {read.key for read in reads if read.key}) if len(e.orig)]
        if not chunks:
            return []
        periods = 1 if chunks[0].periods is not None else len(skims.periods())
        each = sum(CELL * (periods if read.key else 1) for read in reads)
        room = np.inf if self.limit is None else self.limit / each
        parts, held = [[chunks[0]]], len(chunks[0].orig)
        for chunk in chunks[1:]:
            held += len(chunk.orig)
            if held > room:
                parts.append([])
                held = len(chunk.orig)
            parts[-1].append(chunk)
        return parts


def _joined(chunks: list[Ends]) -> Ends:
    whole = lambda arrays: np.concatenate(list(arrays))
    periods = None
    if chunks[0].periods is not None:
        periods = whole(e.periods[0] for e in chunks if e.periods), whole(e.periods[1] for e in chunks if e.periods)
    return Ends(whole(e.orig for e in chunks), whole(e.dest for e in chunks), periods)


GATHERING: ContextVar[Gathering | None] = ContextVar("gathering", default=None)


@contextmanager
def gathering(ends: Find, limit: float | None = None) -> Iterator[None]:
    """Inside, a step reads each skim once when they do not fit in memory. ends, limit: as in `Gathering`."""
    if GATHERING.get() is not None:  # a round, inside a step that has them for every round
        yield
        return
    token = GATHERING.set(Gathering(ends, limit))
    try:
        yield
    finally:
        GATHERING.reset(token)
