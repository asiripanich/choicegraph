"""The likelihood of a destination model over every zone (core.estimation.fit), from its bundle's files.

15,000 tours over 1,454 zones are 22 million rows of utilities, too many to hold with their derivatives. So the rows
stay on disk: each look at the likelihood reads utilities/ again, a file at a time and several files at once. Reading
costs less than the exponentials, and what is held is a file for each thread. There are no nests, so the sums over the
zones need only the few columns a destination model has: with D the columns less their mean over the chooser's zones,

    the score of a chooser by the coefficients    D of the chosen zone
    expected information                          the sum over the zones of P D D'

and the parameters behind each coefficient (its slopes, `Choosers.reads`) come in after them. The numbers are those of
`fit.Data`.

The size of a zone, log(base + the sum of weight x what the zone has), is not in the files: it is the same for all the
choosers of a pattern, so a table of patterns x zones is made at each look (`_Sizes`), with the share that each weight has
in a size: the derivative of its log by the weight, times the weight. Its second derivatives, minus the products of two
of the shares, are zero for no one, so they are added to minus the information. The files are added up in their order, whichever thread is done first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ...errors import DataError
from ...machine import cores
from .estimation_data import CORRECTION, Bundle
from .fit import ROUNDING, Choosers, Data, Point, Support

BLOCK = 1 << 17  # rows worked on at a time, so that they stay near the processor
MANY = 15  # coefficients, above which a table of alternatives is held in memory where it fits
HELD_GB = 2.0
COPIES = 2.5  # what a thread holds, in sizes of the columns of its file


def open_data(bundle: Bundle, takes: np.ndarray, n_parameters: int, budget_gb: float | None = None) -> Choosers:
    """The bundle for the likelihood, the way that fits it. budget_gb: the memory it may use, None: no limit.

    A model with many coefficients over a short table (the hours of a tour) goes in memory like one with named
    alternatives: `Zones` adds up each two of its columns, one after the other."""
    listed = isinstance(bundle.about["alternatives"], list)
    if listed or bundle.about["nests"]:
        return Data(bundle, takes, n_parameters)
    if bundle.about.get("sample") is None and not bundle.sizes and len(bundle.about["coefficients"]) > MANY:
        rows = pl.scan_parquet(bundle.files()).select(pl.len()).collect().item() if bundle.files() else 0
        if 24 * rows * len(bundle.about["coefficients"]) / 1e9 <= min(HELD_GB, budget_gb or HELD_GB):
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
    cell: np.ndarray  # its place in a table of patterns x alternatives; none when the model has no size terms

    def spread(self, value: np.ndarray) -> Any:
        """A number per chooser, for their rows."""
        return value[0] if (value == value[0]).all() else np.repeat(value, self.count)

    def add(self, column: np.ndarray) -> np.ndarray:
        return np.add.reduceat(column, self.starts)


@dataclass
class _Sizes:
    """The size terms at some values, each a table of patterns x alternatives, flat."""

    logs: list[tuple[np.ndarray, int | None]]  # the log of the size, and the coefficient that multiplies it
    slopes: dict[int, tuple[int, np.ndarray]]  # weight -> (its size term, the derivative of the log)

    def times(self, rows: _Rows, beta: np.ndarray, term: int) -> Any:
        """What multiplies the log of a size term, for each row."""
        k = self.logs[term][1]
        return 1.0 if k is None else rows.spread(beta[k, rows.pattern])

    def column(self, rows: _Rows, beta: np.ndarray, k: int) -> np.ndarray:
        """The derivative of each row's utility by coefficient k."""
        out: Any = rows.x.get(k, 0.0)
        if k in self.slopes:
            term, slope = self.slopes[k]
            out = out + self.times(rows, beta, term) * slope.take(rows.cell)
        for log, by in self.logs:
            if by == k:
                out = out + log.take(rows.cell)
        return out if np.ndim(out) else np.zeros(len(rows.fixed))


class Zones(Choosers):
    """One bundle of a model without nests, read from its files each time."""

    def __init__(self, bundle: Bundle, takes: np.ndarray, n_parameters: int, budget_gb: float | None = None):
        super().__init__(bundle, takes, n_parameters, order=np.arange(bundle.choosers.height))
        self.files: list[_File] = []
        self.columns: list[int] = []  # the coefficients that multiply something
        self.sizes = bundle.sizes
        self.sampled = bundle.about.get("sample")
        if bundle.alternatives is not None:
            self.alternatives = bundle.alternatives.sort("alternative")
            self._ids = self.alternatives["alternative"].to_numpy()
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
        weights = sum(len(s["weights"]) for s in self.sizes)
        held = (
            8
            * COPIES
            * (len(self.columns) + weights + 1)
            * max((int(f.starts[-1]) for f in self.files), default=0)
            / 1e9
        )
        most = cores.available() if budget_gb is None or not held else int(budget_gb / held)
        self.threads = max(1, min(most, cores.available(), len(self.files)))

    def size_weights(self) -> list[list[tuple[int, float]]]:
        out = []
        formula = dict(zip(self.names, self._trees))
        for s in self.sizes:
            if self.alternatives[s["base"]].n_unique() > 1:
                continue
            columns = [self._column[self._text[id(formula[name])]] for name in s["weights"]]
            for rows in np.unique(self.patterns[:, columns], axis=0):
                out.append([(int(self.takes[row]), float(self.values[row])) for row in rows])
        return out

    # ------------------------------------------------------------ reading
    def _rows(self, file: _File, block: int = BLOCK) -> Iterator[_Rows]:
        """The choosers of a file, a block at a time."""
        ids = ["alternative"] if self.sizes else []
        table = pl.read_parquet(file.path, columns=["fixed", *ids, *(self.names[k] for k in self.columns)])
        place = np.searchsorted(self._ids, table["alternative"].to_numpy()) if self.sizes else None
        fixed = table["fixed"].to_numpy()
        x = {k: table[self.names[k]].to_numpy() for k in self.columns}
        n, a = len(file.starts) - 1, 0
        while a < n:
            b = max(a + 1, int(np.searchsorted(file.starts, file.starts[a] + block, side="right")) - 1)
            i, j = file.starts[a], file.starts[b]
            who = slice(file.first + a, file.first + b)
            starts, count, pattern = file.starts[a:b] - i, np.diff(file.starts[a : b + 1]), self.pattern[who]
            cell = np.empty(0, np.int64) if place is None else np.repeat(pattern * len(self._ids), count) + place[i:j]
            yield _Rows(
                who, pattern, starts, count, file.chosen[a:b] - i, fixed[i:j],
                {k: column[i:j] for k, column in x.items()}, cell,
            )  # fmt: skip
            a = b

    def _over(self, work: Callable[[_File], Any]) -> Iterator[Any]:
        """work(file) of every file, in order, several at once."""
        if self.threads == 1:
            yield from map(work, self.files)
            return
        with ThreadPoolExecutor(self.threads, thread_name_prefix="choicegraph-fit") as pool:
            yield from pool.map(work, self.files)

    def _sized(self, beta: np.ndarray) -> _Sizes:
        """The size terms with these coefficients (by pattern)."""
        out, k_of = _Sizes([], {}), {name: k for k, name in enumerate(self.names)}
        for i, s in enumerate(self.sizes):
            total = np.tile(self.alternatives[s["base"]].to_numpy(), (len(self.patterns), 1))
            has = {k_of[name]: self.alternatives[column].to_numpy() for name, column in s["weights"].items()}
            for k, column in has.items():
                total += np.outer(beta[k], column)
            with np.errstate(divide="ignore", invalid="ignore"):  # a zone of no size is in no one's rows
                out.logs.append((np.log(total).ravel(), None if s["coefficient"] is None else k_of[s["coefficient"]]))
                for k, column in has.items():
                    out.slopes[k] = i, (column / total).ravel()
        return out

    # ------------------------------------------------------------ the likelihood
    def evaluate(self, x: np.ndarray, second: bool = False, straight: np.ndarray | None = None) -> Point:
        N = self.n_parameters
        beta, slopes, _ = self._coefficients(x)
        fitted = list(dict.fromkeys(k for k, _, _ in self.reads))  # the coefficients that move
        at = {k: i for i, k in enumerate(fitted)}
        reads = [(at[k], which, slope) for (k, _, which), slope in zip(self.reads, slopes)]
        sizes = self._sized(beta)

        def one(file: _File):
            m, K = len(file.starts) - 1, len(fitted)
            logp, g, H = np.empty(m), np.empty((m, K)), np.empty((m, K, K))
            bends = np.zeros((m, K, K)) if second and self.sizes else None
            for rows in self._rows(file):
                me = slice(rows.who.start - file.first, rows.who.stop - file.first)
                logp[me], g[me], H[me], bent = _logit(rows, beta, fitted, sizes, bends is not None)
                if bends is not None:
                    bends[me] = bent
            some, of = np.unique(self.pattern[file.first : file.first + m], return_inverse=True)
            w = self.weight[file.first : file.first + m]

            def alike(H: np.ndarray) -> np.ndarray:  # the choosers of a pattern move the same parameters
                out = np.zeros((len(some), K, K))
                for i in range(K):
                    for j in range(K):
                        out[:, i, j] = np.bincount(of, w * H[:, i, j], len(some))
                return out

            return self._by_parameter(file.first, logp, g, alike(H), None if bends is None else alike(bends), reads)

        def many(file: _File):
            """`one` where the coefficients are many: every two of them at once, a block of rows and a pattern at a
            time, and nothing by chooser that is a table of them."""
            m, K = len(file.starts) - 1, len(fitted)
            logp, g = np.empty(m), np.empty((m, K))
            some = np.unique(self.pattern[file.first : file.first + m])
            H = np.zeros((len(some), K, K))
            for rows in self._rows(file, BLOCK * MANY // K):
                me = slice(rows.who.start - file.first, rows.who.stop - file.first)
                logp[me], P, columns = _parts(rows, beta, fitted, sizes)
                table = np.stack(columns, axis=1)
                table -= np.repeat(np.add.reduceat(table * P[:, None], rows.starts, axis=0), rows.count, axis=0)
                g[me] = table[rows.chosen]
                table *= np.sqrt(P * np.repeat(self.weight[rows.who], rows.count))[:, None]
                here = np.repeat(rows.pattern, rows.count)
                for s in np.unique(rows.pattern):
                    those = table if (rows.pattern == s).all() else table[here == s]
                    H[np.searchsorted(some, s)] += those.T @ those
            return self._by_parameter(file.first, logp, g, H, None, reads)

        out = Point(
            0.0,
            np.zeros(N),
            np.zeros((N, N)),
            np.zeros((N, N)) if second else None,
            [],
            [np.empty(0)],
            [np.empty(self.n)],
        )
        residual = np.zeros((len(self.names), len(self.patterns)))
        done = 0
        for logp, gradient, information, bends, by_pattern, scores in self._over(
            many if len(fitted) > MANY and not (second and self.sizes) else one
        ):
            who = slice(done, done + len(logp))
            done = who.stop
            out.logs[0][who] = logp
            out.value += float(self.weight[who] @ logp)
            out.gradient += gradient
            out.information += information
            if (
                out.curvature is not None
            ):  # without sizes the coefficients' second derivatives are minus the information
                out.curvature += information if bends is None else information + bends
            residual[fitted] += by_pattern
            out.scores.append(scores)
        if out.curvature is not None:
            self._bend(out.curvature, residual, x, straight)
        elif not self.sizes and self._linear():
            out.curvature = out.information.copy()
        return out

    def _by_parameter(
        self, first: int, logp: np.ndarray, g: np.ndarray, H: np.ndarray, bends: np.ndarray | None, reads: list
    ):
        """What a file adds: the log-likelihood of each chooser, its gradient, the expected information and `bends` by the parameters,
        the derivative by each coefficient a pattern at a time, and the scores. H and bends: the sums over the choosers
        of each pattern of the file, in the order of the patterns."""
        N, who = self.n_parameters, slice(first, first + len(logp))
        w, pattern = self.weight[who], self.pattern[who]
        here = np.unique(np.concatenate([which[pattern] for _, which, _ in reads] or [np.empty(0, np.int64)]))
        here = here[here >= 0]
        score = np.zeros((len(logp), len(here)))
        for k, which, slope in reads:
            r = np.flatnonzero(which[pattern] >= 0)
            score[r, np.searchsorted(here, which[pattern[r]])] += (slope[pattern[r]] * w[r]) * g[r, k]
        gradient = np.zeros(N)
        gradient[here] = score.sum(axis=0)
        some, K = np.unique(pattern), g.shape[1]
        # of each pattern here and each of `reads`: the parameter, whether there is one, and the slope by it
        of = np.array([k for k, _, _ in reads], np.int64)
        moves = np.empty((len(some), len(reads)), np.int64)
        by = np.empty(moves.shape)
        for i, (_, which, slope) in enumerate(reads):
            moves[:, i], by[:, i] = which[some], slope[some]
        taken = moves >= 0

        def by_parameter(H: np.ndarray) -> np.ndarray:
            pair = H[:, of[:, None], of] * by[:, :, None] * by[:, None, :]
            there = np.broadcast_to(taken[:, :, None] & taken[:, None, :], pair.shape)
            cells = (moves[:, :, None] * N + moves[:, None, :])[there]
            return np.bincount(cells, pair[there], N * N).reshape(N, N)

        residual = np.zeros((K, len(self.patterns)))
        for k in range(K):
            residual[k] = np.bincount(pattern, w * g[:, k], len(self.patterns))
        bent = None if bends is None else by_parameter(bends)
        return logp, gradient, by_parameter(H), bent, residual, (self.households[who], here, score)

    def equal_shares(self) -> float:
        if self.sampled is None:
            return float(-(self.weight @ np.log(np.concatenate([np.diff(f.starts) for f in self.files]))))

        def one(file: _File) -> float:  # every zone alike, of which the sample has some more often than others
            times = np.exp(pl.read_parquet(file.path, columns=[CORRECTION])[CORRECTION].to_numpy())
            share = times[file.chosen] / np.add.reduceat(times, file.starts[:-1])
            return float(self.weight[file.first : file.first + len(share)] @ np.log(share))

        return sum(self._over(one))

    def support(self, x: np.ndarray, scales: bool = True) -> Support:
        N = self.n_parameters
        beta, slopes, _ = self._coefficients(x)
        sizes = self._sized(beta)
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
            out = Support.none(N)
            for rows in self._rows(file):
                w = self.weight[rows.who]
                for parameter, columns in zip(which, made):
                    j = parameter[rows.pattern]
                    d: Any = 0.0
                    for k, slope in columns.items():
                        if (by := slope[rows.pattern]).any():
                            d = d + sizes.column(rows, beta, k) * rows.spread(by)
                    if np.ndim(d) == 0:
                        continue  # nobody here reads it, or it moves nothing
                    top, low = np.maximum.reduceat(d, rows.starts), np.minimum.reduceat(d, rows.starts)
                    mine = d[rows.chosen]
                    least = ROUNDING * np.maximum(np.maximum(np.abs(top), np.abs(low)), 1e-300)
                    for total, says in ((out.up, mine - low), (out.down, top - mine), (out.reached, top - low)):
                        total += np.bincount(j[(j >= 0) & (says > least)], minlength=N)
                    ok = j >= 0
                    out.spread += np.bincount(j[ok], ((top - low) ** 2 * w)[ok], N)
                    out.chosen += np.bincount(j[ok], (mine * w)[ok], N)
            return out

        found = list(self._over(one))
        return sum(found[1:], found[0])


def _parts(
    rows: _Rows, beta: np.ndarray, fitted: list[int], sizes: _Sizes
) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Each chooser's log P(chosen), and each row's P and what each of the coefficients `fitted` multiplies in it."""
    V = rows.fixed.copy()
    for k, column in rows.x.items():
        V += column * rows.spread(beta[k, rows.pattern])
    for term, (log, _) in enumerate(sizes.logs):
        V += sizes.times(rows, beta, term) * log.take(rows.cell)
    V -= np.repeat(np.maximum.reduceat(V, rows.starts), rows.count)
    logp = V[rows.chosen]
    P = np.exp(V, out=V)
    total = rows.add(P)
    logp -= np.log(total)
    P /= np.repeat(total, rows.count)
    return logp, P, [sizes.column(rows, beta, k) if sizes.logs else rows.x[k] for k in fitted]


def _logit(
    rows: _Rows, beta: np.ndarray, fitted: list[int], sizes: _Sizes, bend: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
    """Of each chooser: log P(chosen), its derivative by each of the coefficients `fitted`, their expected information
    and, with bend, what minus the second derivatives by them have beside it."""
    logp, P, columns = _parts(rows, beta, fitted, sizes)
    D = [x - np.repeat(rows.add(P * x), rows.count) for x in columns]
    g = np.empty((len(logp), len(D)))
    H = np.empty((len(logp), len(D), len(D)))
    for i, d in enumerate(D):
        g[:, i] = d[rows.chosen]
        weighted = P * d
        for j in range(i, len(D)):
            H[:, i, j] = H[:, j, i] = rows.add(weighted * D[j])
    if not bend:
        return logp, g, H, None
    bends, at = np.zeros_like(H), {k: i for i, k in enumerate(fitted)}

    def left(column: np.ndarray) -> np.ndarray:
        """The sum over the rows of (1 for the chosen one, less P) x column."""
        return column[rows.chosen] - rows.add(P * column)

    weights = {k: slope for k, slope in sizes.slopes.items() if k in at}
    for a, (term, slope) in weights.items():
        mine, by = slope.take(rows.cell), sizes.logs[term][1]
        times = sizes.times(rows, beta, term)
        for b, (other, its) in weights.items():
            if other == term:
                bends[:, at[a], at[b]] += left(mine * its.take(rows.cell) * times)
        if by is not None and by in at:
            with_log = left(mine)
            bends[:, at[a], at[by]] -= with_log
            bends[:, at[by], at[a]] -= with_log
    return logp, g, H, bends
