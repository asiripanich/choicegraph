"""The likelihood of a destination model over every zone (core.fit), from its bundle's files.

15,000 tours over 1,454 zones are 22 million rows of utilities, too many to hold with their derivatives. So the rows
stay on disk: each look at the likelihood reads utilities/ again, a file at a time and several files at once. Reading
costs less than the exponentials, and what is held is a file for each thread. There are no nests, so the sums over the
zones need only the few columns a destination model has: with D the columns less their mean over the chooser's zones,

    the score of a chooser by the coefficients    D of the chosen zone
    expected information                          the sum over the zones of P D D'

and the parameters behind each coefficient (its slopes, `Choosers.reads`) come in after them. The numbers are those of
`fit.Data`. The files are added up in their order, whichever thread is done first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from .. import _cores
from ..data import DataError
from .bundle import Bundle
from .fit import ROUNDING, Choosers, Data, Point, Support

BLOCK = 1 << 17  # rows worked on at a time, so that they stay near the processor
COPIES = 2.5  # what a thread holds, in sizes of the columns of its file


def open_data(bundle: Bundle, takes: np.ndarray, n_parameters: int, budget_gb: float | None = None) -> Choosers:
    """The bundle for the likelihood, the way that fits it. budget_gb: the memory it may use, None: no limit."""
    listed = isinstance(bundle.about["alternatives"], list)
    if listed or bundle.about["nests"]:
        return Data(bundle, takes, n_parameters)
    return Zones(bundle, takes, n_parameters, budget_gb)


@dataclass
class _File:
    """One file of utilities/."""

    path: Path
    first: int  # its first chooser
    starts: np.ndarray  # where the rows of each of its choosers begin, and the end
    chosen: np.ndarray  # the row each of them chose


@dataclass
class _Rows:
    """Some choosers of a file, with their rows."""

    who: slice  # among all the choosers
    pattern: np.ndarray
    starts: np.ndarray
    count: np.ndarray
    chosen: np.ndarray
    fixed: np.ndarray
    x: dict[int, np.ndarray]  # coefficient -> its column

    def spread(self, value: np.ndarray) -> Any:
        """A number per chooser, for their rows."""
        return value[0] if (value == value[0]).all() else np.repeat(value, self.count)

    def add(self, column: np.ndarray) -> np.ndarray:
        return np.add.reduceat(column, self.starts)


class Zones(Choosers):
    """One bundle of a model without nests, read from its files each time."""

    def __init__(self, bundle: Bundle, takes: np.ndarray, n_parameters: int, budget_gb: float | None = None):
        super().__init__(bundle, takes, n_parameters, order=np.arange(bundle.choosers.height))
        self.files: list[_File] = []
        self.columns: list[int] = []  # the coefficients that multiply something
        keys, done = bundle.choosers[bundle.key].to_numpy(), 0
        for path in bundle.files():
            schema = pl.read_parquet_schema(path)
            self.columns = [k for k, name in enumerate(self.names) if name in schema]
            rows = pl.read_parquet(path, columns=[bundle.key, "chosen"])
            if rows.is_empty():
                continue  # everyone in it was left out
            key = rows[bundle.key].to_numpy()
            starts = np.flatnonzero(np.r_[True, key[1:] != key[:-1], True])
            chosen = np.flatnonzero(rows["chosen"].to_numpy())
            here = keys[done : done + len(starts) - 1]
            if not np.array_equal(key[starts[:-1]], here) or not np.array_equal(
                np.searchsorted(starts, chosen, side="right"), np.arange(1, len(starts))
            ):
                raise DataError(f"{path}: its choosers are not those of choosers.parquet, each with one choice")
            self.files.append(_File(path, done, starts, chosen))
            done += len(here)
        if done != self.n:
            raise DataError(f"{bundle.folder}: utilities/ holds {done:,} choosers, choosers.parquet {self.n:,}")
        held = 8 * COPIES * (len(self.columns) + 1) * max((int(f.starts[-1]) for f in self.files), default=0) / 1e9
        most = _cores.available() if budget_gb is None or not held else int(budget_gb / held)
        self.threads = max(1, min(most, _cores.available(), len(self.files)))

    # ------------------------------------------------------------ reading
    def _rows(self, file: _File) -> Iterator[_Rows]:
        """The choosers of a file, a block at a time."""
        table = pl.read_parquet(file.path, columns=["fixed", *(self.names[k] for k in self.columns)])
        fixed = table["fixed"].to_numpy()
        x = {k: table[self.names[k]].to_numpy() for k in self.columns}
        n, a = len(file.starts) - 1, 0
        while a < n:
            b = max(a + 1, int(np.searchsorted(file.starts, file.starts[a] + BLOCK, side="right")) - 1)
            i, j = file.starts[a], file.starts[b]
            who = slice(file.first + a, file.first + b)
            starts = file.starts[a:b] - i
            yield _Rows(
                who, self.pattern[who], starts, np.diff(file.starts[a : b + 1]), file.chosen[a:b] - i, fixed[i:j],
                {k: column[i:j] for k, column in x.items()},
            )  # fmt: skip
            a = b

    def _over(self, work: Callable[[_File], Any]) -> Iterator[Any]:
        """work(file) of every file, in order, several at once."""
        if self.threads == 1:
            yield from map(work, self.files)
            return
        with ThreadPoolExecutor(self.threads, thread_name_prefix="choicegraph-fit") as pool:
            yield from pool.map(work, self.files)

    # ------------------------------------------------------------ the likelihood
    def evaluate(self, x: np.ndarray, second: bool = False) -> Point:
        N = self.n_parameters
        beta, slopes, _ = self._coefficients(x)
        fitted = list(dict.fromkeys(k for k, _, _ in self.reads))  # the coefficients that move
        at = {k: i for i, k in enumerate(fitted)}
        reads = [(at[k], which, slope) for (k, _, which), slope in zip(self.reads, slopes)]

        def one(file: _File):
            m, K = len(file.starts) - 1, len(fitted)
            logp, g, H = np.empty(m), np.empty((m, K)), np.empty((m, K, K))
            for rows in self._rows(file):
                me = slice(rows.who.start - file.first, rows.who.stop - file.first)
                logp[me], g[me], H[me] = _logit(rows, beta, fitted)
            return self._by_parameter(file.first, logp, g, H, reads)

        out = Point(0.0, np.zeros(N), np.zeros((N, N)), None, [])
        residual = np.zeros((len(self.names), len(self.patterns)))
        for value, gradient, information, by_pattern, scores in self._over(one):
            out.value += value
            out.gradient += gradient
            out.information += information
            residual[fitted] += by_pattern
            out.scores.append(scores)
        if second:  # without nests the expected information is minus the second derivatives by the coefficients
            out.curvature = out.information.copy()
            self._bend(out.curvature, residual, x)
        return out

    def _by_parameter(self, first: int, logp: np.ndarray, g: np.ndarray, H: np.ndarray, reads: list):
        """What a file adds: the log-likelihood, its gradient and the expected information by the parameters, the
        derivative by each coefficient a pattern at a time, and the scores."""
        N, who = self.n_parameters, slice(first, first + len(logp))
        w, pattern = self.weight[who], self.pattern[who]
        here = np.unique(np.concatenate([which[pattern] for _, which, _ in reads] or [np.empty(0, np.int64)]))
        here = here[here >= 0]
        score = np.zeros((len(logp), len(here)))
        for k, which, slope in reads:
            r = np.flatnonzero(which[pattern] >= 0)
            score[r, np.searchsorted(here, which[pattern[r]])] += (slope[pattern[r]] * w[r]) * g[r, k]
        gradient, information = np.zeros(N), np.zeros((N, N))
        gradient[here] = score.sum(axis=0)
        some, of = np.unique(pattern, return_inverse=True)
        K = g.shape[1]
        alike = np.zeros((K, K, len(some)))  # the choosers of a pattern move the same parameters
        for i in range(K):
            for j in range(K):
                alike[i, j] = np.bincount(of, w * H[:, i, j], len(some))
        for i, a, by_a in reads:
            for j, b, by_b in reads:
                ok = (a[some] >= 0) & (b[some] >= 0)
                p = some[ok]
                np.add.at(information, (a[p], b[p]), alike[i, j][ok] * by_a[p] * by_b[p])
        residual = np.zeros((K, len(self.patterns)))
        for k in range(K):
            residual[k] = np.bincount(pattern, w * g[:, k], len(self.patterns))
        return float(w @ logp), gradient, information, residual, (self.households[who], here, score)

    def equal_shares(self) -> float:
        return float(-(self.weight @ np.log(np.concatenate([np.diff(f.starts) for f in self.files]))))

    def support(self, x: np.ndarray) -> Support:
        N = self.n_parameters
        slopes = self._coefficients(x)[1]
        # what each parameter adds to a row, `which` it is by pattern: the sum of its columns times their slopes
        which: list[np.ndarray] = []
        made: list[dict[int, np.ndarray]] = []
        for (k, _, there), slope in zip(self.reads, slopes):
            left, s = there >= 0, 0
            while left.any():
                if s == len(which):
                    which.append(np.full(len(self.patterns), -1, np.int64))
                    made.append({})
                hit = left & ((which[s] == there) | (which[s] < 0))
                which[s][hit] = there[hit]
                made[s][k] = made[s].get(k, 0.0) + np.where(hit, slope, 0.0)
                left &= ~hit
                s += 1

        def one(file: _File) -> Support:
            out = Support(np.zeros(N, np.int64), np.zeros(N, np.int64), np.zeros(N, np.int64), np.zeros(N))
            for rows in self._rows(file):
                w = self.weight[rows.who]
                for parameter, columns in zip(which, made):
                    j = parameter[rows.pattern]
                    d: Any = 0.0
                    for k, slope in columns.items():
                        if (by := slope[rows.pattern]).any():
                            d = d + rows.x[k] * rows.spread(by)
                    if np.ndim(d) == 0:
                        continue  # nobody here reads it, or it moves nothing
                    top, low = np.maximum.reduceat(d, rows.starts), np.minimum.reduceat(d, rows.starts)
                    mine = d[rows.chosen]
                    least = ROUNDING * np.maximum(np.maximum(np.abs(top), np.abs(low)), 1e-300)
                    for total, says in ((out.up, mine - low), (out.down, top - mine), (out.reached, top - low)):
                        total += np.bincount(j[(j >= 0) & (says > least)], minlength=N)
                    ok = j >= 0
                    out.spread += np.bincount(j[ok], ((top - low) ** 2 * w)[ok], N)
            return out

        found = list(self._over(one))
        return sum(found[1:], found[0])


def _logit(rows: _Rows, beta: np.ndarray, fitted: list[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Of each chooser: log P(chosen), its derivative by each of the coefficients `fitted`, and their expected
    information."""
    V = rows.fixed.copy()
    for k, column in rows.x.items():
        V += column * rows.spread(beta[k, rows.pattern])
    V -= np.repeat(np.maximum.reduceat(V, rows.starts), rows.count)
    logp = V[rows.chosen]
    P = np.exp(V, out=V)
    total = rows.add(P)
    logp -= np.log(total)
    P /= np.repeat(total, rows.count)
    D = [rows.x[k] - np.repeat(rows.add(P * rows.x[k]), rows.count) for k in fitted]
    g = np.empty((len(logp), len(D)))
    H = np.empty((len(logp), len(D), len(D)))
    for i, d in enumerate(D):
        g[:, i] = d[rows.chosen]
        weighted = P * d
        for j in range(i, len(D)):
            H[:, i, j] = H[:, j, i] = rows.add(weighted * D[j])
    return logp, g, H
