"""ActivitySim's random numbers, handed to choicegraph's steps in place of their own.

ActivitySim gives every row of a table its own stream in every step, seeded with

    (base seed + hash(the table) + hash(the step) + the row's id) mod 2**32

and a step takes the numbers of a row's stream one after another: 30 for a sample of zones, one for the choice. Its
`Draws` answer to choicegraph's streams (`RandomStreams`): the first stream a step asks for a row gets the row's first
numbers, the next one those after them. A stream asked again gives the same numbers, as choicegraph's do.

ActivitySim also takes numbers that choicegraph's steps do not know of: the waits of a mode choice are drawn before the
choice, and the importer writes their mean. So a check looks some numbers ahead (`Draws.ahead`), finds how many were
taken from the choices themselves (check_choices.py) and says so (`Draws.take_up_to`).
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Callable, Sequence

import numpy as np
import polars as pl

from choicegraph.data import RowIndex
from choicegraph.random_draws import RandomStreams, StepStream

from .lot_draws import CHANNEL, LotDraws

AHEAD = 24  # how far a check looks ahead: no ActivitySim example draws more numbers before a choice
_BLOCK = 64  # numbers made for a row at a time


def _hash32(text: str) -> int:
    return int(hashlib.md5(text.encode("utf8")).hexdigest(), 16) & 0xFFFFFFFF


def _seeds(base: int, table: str, step: str, ids: np.ndarray) -> np.ndarray:
    return (np.asarray(ids, dtype=np.int64) + base + _hash32(table) + _hash32(step)) % (1 << 32)


def uniforms(base: int, table: str, step: str, ids: np.ndarray, n: int) -> np.ndarray:
    """The first n numbers of each row's stream, (rows, n)."""
    out, rng = np.empty((len(ids), n)), np.random.RandomState()
    for row, seed in enumerate(_seeds(base, table, step, ids).tolist()):
        rng.seed(seed)
        out[row] = rng.random_sample(n)
    return out


def normals(base: int, table: str, step: str, ids: np.ndarray, place: int) -> np.ndarray:
    """The standard normal number each row's stream gives when it has given `place` numbers before."""
    out, rng = np.empty(len(ids)), np.random.RandomState()
    for row, seed in enumerate(_seeds(base, table, step, ids).tolist()):
        rng.seed(seed)
        rng.random_sample(place)
        out[row] = rng.standard_normal()
    return out


class _Rows:
    """The streams of one table's rows in one ActivitySim step: their numbers and how many of them were taken."""

    def __init__(self, make: Callable[[np.ndarray, int], np.ndarray]):
        self._make = make
        self._ids = np.empty(0, np.int64)
        self._index = RowIndex(self._ids)
        self._numbers = np.empty((0, _BLOCK))
        self.taken = np.empty(0, np.int64)

    def at(self, ids: np.ndarray) -> np.ndarray:
        """The rows' places here, those new to it added."""
        new = np.unique(ids[self._index.find(ids) < 0])
        if len(new):
            self._ids = np.concatenate([self._ids, new])
            self._index = RowIndex(self._ids)
            self._numbers = np.concatenate([self._numbers, self._make(new, self._numbers.shape[1])])
            self.taken = np.concatenate([self.taken, np.zeros(len(new), np.int64)])
        return self._index.find(ids)

    def numbers(self, at: np.ndarray, first: np.ndarray, n: int) -> np.ndarray:
        """The n numbers from each row's place `first` on."""
        need = int(first.max(initial=0)) + n
        if need > self._numbers.shape[1]:
            self._numbers = self._make(self._ids, max(need, 2 * self._numbers.shape[1]))
        return self._numbers[at[:, None], first[:, None] + np.arange(n)]


class Draws(RandomStreams):
    """The random numbers of one ActivitySim step. table_of: the ActivitySim table whose rows a stream's keys are, by
    the stream's name; id_of: the ids those rows have there."""

    def __init__(self, base: int, step: str, table_of: Callable[[str], str], id_of: Callable = lambda ids: ids):
        super().__init__(base)
        self.base, self.step_name, self._table_of, self._id_of = base, step, table_of, id_of
        self._rows: dict[str, _Rows] = {}
        self._first: dict[str, dict[int, int]] = {}  # stream -> row id -> the place of its first number
        self.lots: LotDraws | None = None  # of a step whose logsums draw a park and ride lot

    def _of(self, stream: str) -> _Rows:
        table = self._table_of(stream)
        if table not in self._rows:
            self._rows[table] = _Rows(lambda ids, n: uniforms(self.base, table, self.step_name, self._id_of(ids), n))
        return self._rows[table]

    def step(self, name: str) -> StepStream:
        return _Stream(self, name + self.suffix)

    def for_trips(self, name: str, ids: np.ndarray, trips: np.ndarray, rows: pl.DataFrame) -> np.ndarray:
        assert self.lots is not None
        return self.lots.draw(name, ids, trips, rows)

    def take(self, stream: str, ids: np.ndarray, n: int) -> np.ndarray:
        """The stream's first n numbers for these rows, (rows, n)."""
        rows, given = self._of(stream), self._first.setdefault(stream, {})
        at = rows.at(ids)
        first = np.array([given.get(i, -1) for i in ids.tolist()], dtype=np.int64)
        fresh = first < 0
        if fresh.any():
            first[fresh] = rows.taken[at[fresh]]
            given.update(zip(ids[fresh].tolist(), first[fresh].tolist()))
        rows.taken[at] = np.maximum(rows.taken[at], first + n)
        return rows.numbers(at, first, n)

    def ahead(self, stream: str, ids: np.ndarray, n: int = AHEAD) -> np.ndarray:
        """The next n numbers of each row, (rows, n), which stay to be taken."""
        rows = self._of(stream)
        at = rows.at(ids)
        return rows.numbers(at, rows.taken[at], n)

    def taken(self, stream: str, ids: np.ndarray) -> np.ndarray:
        """How many numbers each row has given."""
        rows = self._of(stream)
        at = rows.at(ids)  # which adds those that are new to it
        return rows.taken[at]

    def first(self, stream: str, ids: np.ndarray) -> np.ndarray:
        """The place of the first number each row gave this stream."""
        given = self._first.get(stream, {})
        return np.array([given.get(i, 0) for i in ids.tolist()], dtype=np.int64)

    def take_up_to(self, stream: str, ids: np.ndarray, taken: np.ndarray) -> None:
        """These rows have now given `taken` numbers each, some of them to what choicegraph does not draw for."""
        rows = self._of(stream)
        rows.taken[rows.at(ids)] = taken

    def apart(self, suffix: str) -> Draws:
        """The streams of the same names with `suffix`, over the same rows' numbers."""
        other = copy.copy(self)
        other.suffix = suffix
        return other


def lot_draws(base: int, step: str, periods: Sequence[str]) -> LotDraws:
    """The numbers of the lots that ActivitySim draws for the logsums of a step."""
    return LotDraws(lambda ids: uniforms(base, CHANNEL, step, ids, 1)[:, 0], periods)


class _Stream(StepStream):
    """One of choicegraph's streams, answered with ActivitySim's numbers."""

    def __init__(self, draws: Draws, name: str):
        self._draws, self._name = draws, name

    def uniform(self, ids, k: int | np.ndarray = 1) -> np.ndarray:
        if not isinstance(k, int | np.integer):
            raise NotImplementedError("explicit error terms are not ActivitySim's Monte Carlo draws")
        return self._draws.take(self._name, np.asarray(ids).astype(np.int64), int(k))

    def apart(self) -> StepStream:
        return _Stream(self._draws, f"{self._name}.apart")
