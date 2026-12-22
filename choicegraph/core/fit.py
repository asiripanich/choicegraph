"""Fitting coefficients to bundles (core.bundle): the values that make what a survey's people chose most likely.

A bundle gives each chooser's utilities as sums of columns times coefficients, so the likelihood needs neither the
project nor the skims. `Data` holds one bundle for it, `fit` finds the values, and `Data.support` and `dependent` say
beforehand which of them the survey cannot tell. A parameter here is one number; which cells of coefficients.csv it
fills is `Data`'s `takes`.

The probabilities are the engine's (engine.BoundModel.probabilities), nest by nest. For a nest q with scale mu and the
members c (the root is a nest of scale 1):

    IV_q = mu * log(sum over c of exp(V_c / mu))          p(c|q) = exp((V_c - IV_q) / mu)
    log P(chosen) = the sum, over the nests from the root to the choice, of (V_c - IV_q) / mu

so with d_c the derivatives of V_c by the parameters and d_q = sum p(c|q) d_c, every derivative is made of the
deviations D_c = d_c - d_q:

    the score of a chooser   sum over the path of D_c / mu
    expected information     sum over nests of P_q / mu^2 * sum over c of p(c|q) D_c D_c'
    second derivatives       sum over nests of a_q / mu * sum over c of p(c|q) D_c D_c' + the residuals times V''

(a_q is the derivative of log P(chosen) by IV_q.) A step solves the expected information, which never points down: for a
plain logit it is Newton's step. The standard errors come from the second derivatives at the solution. Both are exact.

The scores are added up by household before their products are, so the tours of one household do not count as
independent, and weights are allowed for ("robust", "sandwich" or clustered errors).
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ..expressions import apply_numpy
from .bundle import Bundle

CHUNK = 4_000_000  # numbers in the array of derivatives of one chunk of choosers (32 MB)
LARGE = 20_000  # rows of a chunk from which others join it only when they add no parameter
FLAT = 1e-9  # what is left of a coefficient's information once the others' is taken out, below which it is none
NEARLY_FLAT = 1e-6
ROUNDING = 1e-10  # a difference of derivatives this small, relative to their size, is none
DONE = 1e-8  # the log-likelihood a step still promises, in choosers of average weight, at which the fit stops
ROOT = -1
_LEAF = (ast.Attribute, ast.Subscript)  # p.name, p.name[...]


@dataclass
class _Nest:
    """A nest, or the root. members: the places of its alternatives; nests: those of the nests in it."""

    scale: int | None  # the coefficient that scales it; None: 1
    members: np.ndarray
    nests: list[int]
    parent: int = ROOT
    at: int = 0  # its place among its parent's children


class Choosers:
    """The choosers of one bundle and the values they read: what every way to its likelihood shares. order: the
    choosers' places in the bundle, as they are kept here; None sorts those that read the same values together. takes:
    as `take` has it."""

    def __init__(self, bundle: Bundle, takes: np.ndarray, n_parameters: int, order: np.ndarray | None = None):
        self.n_parameters = n_parameters
        self.values = bundle.coefficients["value"].to_numpy().astype(float)
        about = bundle.about
        self.names = list(about["coefficients"])
        texts = [c for c in bundle.parameters.columns if c != bundle.key]
        rows = bundle.parameters.select(texts).to_numpy().reshape(bundle.choosers.height, len(texts))
        # choosers that read the same values share their coefficients (and derivatives): a pattern
        self.patterns, pattern = np.unique(rows, axis=0, return_inverse=True)
        self.order = np.argsort(pattern.ravel(), kind="stable") if order is None else order
        self.n, self.pattern = len(self.order), pattern.ravel()[self.order]
        self._column = {t: j for j, t in enumerate(texts)}
        self._trees = [ast.parse(t, mode="eval").body for t in about["coefficients"].values()]
        texts_of = (
            (node, ast.unparse(node)) for tree in self._trees for node in ast.walk(tree) if isinstance(node, _LEAF)
        )
        self._text = {id(node): text for node, text in texts_of if text in self._column}  # the parameters in the trees
        self.take(takes)
        self.weight = bundle.choosers["weight"].to_numpy()[self.order].astype(float)
        self.households = _codes(bundle.choosers["household"])[self.order]

    def evaluate(self, x: np.ndarray, second: bool = False) -> Point:
        """The log-likelihood at x, its gradient, the expected information, and the scores by household; with second,
        minus the second derivatives as well."""
        raise NotImplementedError

    def equal_shares(self) -> float:
        """The log-likelihood when everyone takes each alternative they have with the same chance."""
        raise NotImplementedError

    def support(self, x: np.ndarray) -> Support:
        """How many choosers each parameter can be told from, with the parameters at x."""
        raise NotImplementedError

    # ------------------------------------------------------------ the coefficients and their derivatives
    def take(self, takes: np.ndarray) -> None:
        """Say which parameter fills each row of coefficients.csv, -1 for a row that keeps its value."""
        self.takes = np.asarray(takes, np.int64)
        # (coefficient, the parameter text it reads, the parameter there per pattern) where one is fitted
        self.reads: list[tuple[int, str, np.ndarray]] = []
        for k, tree in enumerate(self._trees):
            for text in dict.fromkeys(self._text[id(n)] for n in ast.walk(tree) if id(n) in self._text):
                which = self.takes[self.patterns[:, self._column[text]]]
                if (which >= 0).any():
                    self.reads.append((k, text, which))

    def with_values(self, x: np.ndarray) -> np.ndarray:
        """The rows of coefficients.csv with the parameters at x."""
        return np.where(self.takes >= 0, np.asarray(x, float)[self.takes], self.values) if len(x) else self.values

    def _work_out(self, k: int, read: dict[str, np.ndarray]) -> np.ndarray:
        def value(node: ast.AST):
            if isinstance(node, ast.Constant):
                return node.value
            text = self._text.get(id(node))
            return apply_numpy(node, value) if text is None else read[text]

        return np.broadcast_to(np.asarray(value(self._trees[k]), float), (len(self.patterns),))

    def _coefficients(self, x: np.ndarray, second: bool = False):
        """(coefficients, slopes, curves): each coefficient per pattern; the derivative of the coefficient of each of
        self.reads by the value it reads; and, with second, (the two reads, the second derivative by both). The
        coefficients are short expressions, so differences of them are exact but for rounding."""
        values = self.with_values(x)
        read = {t: values[self.patterns[:, j]] for t, j in self._column.items()}
        beta = np.stack([self._work_out(k, read) for k in range(len(self.names))])

        def moved(k: int, steps: dict[str, np.ndarray]) -> np.ndarray:
            return self._work_out(k, {**read, **{t: read[t] + h for t, h in steps.items()}})

        def size(text: str, power: float) -> np.ndarray:
            return np.finfo(float).eps ** power * np.maximum(np.abs(read[text]), 1.0)

        slopes, curves = [], []
        for k, text, _ in self.reads:
            if self._text.get(id(self._trees[k])) == text:
                slopes.append(np.ones(len(self.patterns)))
                continue
            h = size(text, 1 / 3)
            slopes.append((moved(k, {text: h}) - moved(k, {text: -h})) / (2 * h))
        for i, (k, a, _) in enumerate(self.reads) if second else ():
            for j, (other, b, _) in enumerate(self.reads):
                if other != k or j < i or self._text.get(id(self._trees[k])) == a:
                    continue
                h, g = size(a, 1 / 4), size(b, 1 / 4)
                if a == b:
                    curve = (moved(k, {a: h}) - 2 * beta[k] + moved(k, {a: -h})) / h**2
                else:
                    curve = (
                        moved(k, {a: h, b: g})
                        - moved(k, {a: h, b: -g})
                        - moved(k, {a: -h, b: g})
                        + moved(k, {a: -h, b: -g})
                    ) / (4 * h * g)
                curves.append((i, j, curve))
        return beta, slopes, curves

    def _bend(self, curvature: np.ndarray, residual: np.ndarray, x: np.ndarray) -> None:
        """Add to minus the second derivatives what bends the coefficients themselves: products of values. residual: the
        derivative of the log-likelihood by each coefficient, a pattern at a time."""
        for i, j, curve in self._coefficients(x, second=True)[2]:
            (k, _, a), (_, _, b) = self.reads[i], self.reads[j]
            ok = (a >= 0) & (b >= 0)
            amount = (residual[k] * curve)[ok]
            np.add.at(curvature, (a[ok], b[ok]), -amount)
            if i != j:
                np.add.at(curvature, (b[ok], a[ok]), -amount)


class Data(Choosers):
    """One bundle, all of it in memory, its nests as they are."""

    def __init__(self, bundle: Bundle, takes: np.ndarray, n_parameters: int):
        super().__init__(bundle, takes, n_parameters)  # alike together, so a chunk has few parameters to look at
        self._read_rows(bundle, np.argsort(self.order))
        self._set_nests(bundle.about["nests"])

    # ------------------------------------------------------------ reading
    def _read_rows(self, bundle: Bundle, place: np.ndarray) -> None:
        """The rows of utilities/ in the order of the choosers here, and what each coefficient multiplies in them."""
        keys = pl.DataFrame({bundle.key: bundle.choosers[bundle.key], "_at": place})
        of = {name: k for k, name in enumerate(self.names)}
        chooser, alternative, fixed, chosen, cell, coefficient, x = [], [], [], [], [], [], []
        done = 0
        for part in bundle.parts():
            part = part.join(keys, on=bundle.key, how="left", maintain_order="left")
            chooser.append(part["_at"].to_numpy().astype(np.int32))
            alternative.append(part["alternative"])
            fixed.append(part["fixed"].to_numpy())
            chosen.append(part["chosen"].to_numpy())
            for name in (c for c in part.columns if c in of):
                column = part[name].to_numpy()
                at = np.flatnonzero(column)
                cell.append(at + done)
                coefficient.append(np.full(len(at), of[name], np.int32))
                x.append(column[at])
            done += part.height
        listed = bundle.about["alternatives"]
        alts = pl.concat(alternative)
        self.alternatives = listed if isinstance(listed, list) else alts.unique().sort().to_list()
        self.J = len(self.alternatives)
        codes = pl.DataFrame({"a": pl.Series(self.alternatives, dtype=alts.dtype), "j": np.arange(self.J)})
        col = pl.DataFrame({"a": alts}).join(codes, on="a", how="left", maintain_order="left")["j"].to_numpy()
        row = np.concatenate(chooser)
        picked = np.concatenate(chosen)
        self.chosen = np.empty(self.n, np.int64)
        self.chosen[row[picked]] = col[picked]
        self.cell = row.astype(np.int64) * self.J + col  # of a (chooser, alternative) table
        self.fixed = np.concatenate(fixed)
        at = np.concatenate(cell) if cell else np.empty(0, np.int64)
        k = np.concatenate(coefficient) if cell else np.empty(0, np.int32)
        values = np.concatenate(x) if cell else np.empty(0)
        order = np.argsort(self.cell, kind="stable")
        back = np.empty(len(order), np.int64)
        back[order] = np.arange(len(order))
        self.cell, self.fixed = self.cell[order], self.fixed[order]
        by = np.argsort(back[at], kind="stable")
        self.x_cell, self.x_of, self.x = self.cell[back[at]][by], k[by], values[by]
        self.x_first = np.searchsorted(self.x_cell, np.arange(self.n + 1) * self.J)  # where each chooser's begin

    def _set_nests(self, nests: list[dict]) -> None:
        """self.nests: the root last and every nest after those in it."""
        place = {str(a): j for j, a in enumerate(self.alternatives)}
        named = {n["name"]: n for n in nests}
        inside = {m for n in nests for m in n["members"]}
        self.nests: list[_Nest] = []

        def add(scale: int | None, members: list) -> int:
            below = [add(self.names.index(named[m]["scale"]), named[m]["members"]) for m in members if m in named]
            leaves = np.array([place[str(m)] for m in members if m not in named], np.int64)
            self.nests.append(_Nest(scale, leaves, below))
            me = len(self.nests) - 1
            for i, q in enumerate(below):
                self.nests[q].parent, self.nests[q].at = me, len(leaves) + i
            return me

        top = [m for m in named if m not in inside]
        self.root = add(None, [a for a in self.alternatives if str(a) not in inside] + top)
        self.nest_of = np.empty(self.J, np.int64)  # the nest an alternative is in, and its place among the members
        self.at_in_nest = np.empty(self.J, np.int64)
        for q, nest in enumerate(self.nests):
            self.nest_of[nest.members], self.at_in_nest[nest.members] = q, np.arange(len(nest.members))

    # ------------------------------------------------------------ the likelihood
    def _chunks(self, x: np.ndarray, second: bool = False):
        """(first, last, the parameters its choosers read, V, dV) a chunk of choosers at a time: the utilities, minus
        infinity where there is no alternative, and their derivatives by those parameters."""
        beta, slopes, _ = self._coefficients(x)
        # by coefficient: the reads that change it, a layer for the first of them, the second, ...
        layers: list[tuple[np.ndarray, np.ndarray]] = []
        seen: dict[int, int] = {}
        for (k, _, which), slope in zip(self.reads, slopes):
            layer = seen.get(k, 0)
            seen[k] = layer + 1
            if layer == len(layers):
                layers.append((np.full(beta.shape, -1, np.int64), np.zeros(beta.shape)))
            layers[layer][0][k], layers[layer][1][k] = which, slope
        every = np.concatenate([which for which, _ in layers]) if layers else np.full((1, beta.shape[1]), -1)
        used = [np.unique(w[w >= 0]) for w in every.T]  # the parameters of each pattern
        first = 0
        while first < self.n:
            # as many choosers as fit, given the parameters of the patterns they have
            here: np.ndarray = np.empty(0, np.int64)
            last: int = first
            while last < self.n:
                p = self.pattern[last]
                both = np.union1d(here, used[p])
                end = int(np.searchsorted(self.pattern, p, side="right"))
                room = CHUNK // (self.J * max(len(both), 1))
                more = len(both) > len(here) and (last - first) * self.J > LARGE
                if last > first and (more or last + 1 - first > room):
                    break
                here = both
                last = int(min(end, first + max(room, 1)))
                if last < end:
                    break
            m, K = last - first, len(here)
            a, b = np.searchsorted(self.cell, [first * self.J, last * self.J]).tolist()
            V = np.full(m * self.J, -np.inf)
            V[self.cell[a:b] - first * self.J] = self.fixed[a:b]
            a, b = np.searchsorted(self.x_cell, [first * self.J, last * self.J]).tolist()
            cell, which_x, times = self.x_cell[a:b] - first * self.J, self.x_of[a:b], self.x[a:b]
            # where each number finds its coefficient: (coefficient, pattern), as one index
            of = which_x * len(self.patterns) + np.repeat(
                self.pattern[first:last], np.diff(self.x_first[first : last + 1])
            )
            V += np.bincount(cell, times * beta.take(of), m * self.J)
            local = np.full(self.n_parameters + 1, -1, np.int64)
            local[here] = np.arange(K)
            dV = np.zeros(m * self.J * K)
            for which, slope in layers:
                to, by = local[which].take(of), times * slope.take(of)
                if len(to) and to.min() < 0:
                    hit = np.flatnonzero(to >= 0)
                    dV += np.bincount(cell[hit] * K + to[hit], by[hit], m * self.J * K)
                elif len(to):
                    dV += np.bincount(cell * K + to, by, m * self.J * K)
            scales = [None if q.scale is None else beta[q.scale, self.pattern[first:last]] for q in self.nests]
            yield first, last, here, V.reshape(m, self.J), dV.reshape(m, self.J, K), scales
            first = last

    def evaluate(self, x: np.ndarray, second: bool = False) -> Point:
        N = self.n_parameters
        out = Point(0.0, np.zeros(N), np.zeros((N, N)), np.zeros((N, N)) if second else None, [])
        residual = np.zeros((len(self.names), len(self.patterns)))  # d log-likelihood / d coefficient
        for first, last, here, V, dV, scales in self._chunks(x):
            w = self.weight[first:last]
            iv: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            dev: list[np.ndarray] = [np.empty(0)] * len(self.nests)  # (chooser, child, parameter): D
            slope: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            p: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            value: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            mu = [np.ones(last - first) if s is None else s for s in scales]
            for q, nest in enumerate(self.nests):  # from the innermost nests up
                whole = len(nest.members) == self.J and not nest.nests
                value[q] = V if whole else np.column_stack([V[:, nest.members], *[iv[c] for c in nest.nests]])
                d = dV if whole else np.concatenate([dV[:, nest.members], *[slope[c][:, None] for c in nest.nests]], 1)
                A = value[q] / mu[q][:, None]
                top = A.max(axis=1)
                some = np.isfinite(top)
                e = np.exp(A - np.where(some, top, 0.0)[:, None])
                total = e.sum(axis=1)
                p[q] = e / np.where(some, total, 1.0)[:, None]
                iv[q] = np.where(some, mu[q] * (top + np.log(np.where(some, total, 1.0))), -np.inf)
                slope[q] = np.matmul(p[q][:, None, :], d)[:, 0]
                dev[q] = np.subtract(d, slope[q][:, None], out=None if whole else d)
            # down the path from the choice to the root
            score, logp = np.zeros((last - first, len(here))), np.zeros(last - first)
            on = np.zeros((len(self.nests), last - first), bool)
            step = np.zeros((len(self.nests), last - first))  # d log P / d IV, from the paths
            chosen = self.chosen[first:last]
            nest_of, at = self.nest_of[chosen], self.at_in_nest[chosen]
            into = [np.zeros_like(p[q]) for q in range(len(self.nests))]  # d log P / d the value of each child
            for q, nest in enumerate(self.nests):
                r = np.flatnonzero(nest_of == q)
                on[q, r] = True
                logp[r] += (value[q][r, at[r]] - iv[q][r]) / mu[q][r]
                score[r] += dev[q][r, at[r]] / mu[q][r][:, None]
                into[q][r, at[r]] += 1 / mu[q][r]
                step[q, r] -= 1 / mu[q][r]
                nest_of[r], at[r] = nest.parent, nest.at
            P = np.zeros_like(step)
            P[self.root] = 1.0
            for q in reversed(range(len(self.nests))):  # from the root down
                nest = self.nests[q]
                into[q] += step[q][:, None] * p[q]
                for i, c in enumerate(nest.nests):
                    P[c] = P[q] * p[q][:, len(nest.members) + i]
                    step[c] += into[q][:, len(nest.members) + i]
                flat = dev[q].reshape(p[q].size, len(here))
                here2 = np.ix_(here, here)
                expected = w * P[q] / mu[q] ** 2
                out.information[here2] += flat.T @ (flat * (expected[:, None] * p[q]).ravel()[:, None])
                if out.curvature is not None:
                    seen = -w * step[q] / mu[q]
                    out.curvature[here2] += flat.T @ (flat * (seen[:, None] * p[q]).ravel()[:, None])
            out.value += float(w @ logp)
            score *= w[:, None]
            out.gradient[here] += score.sum(axis=0)
            out.scores.append((self.households[first:last], here, score))
            if out.curvature is not None and self.reads:
                R = np.zeros((last - first, self.J))
                for q, nest in enumerate(self.nests):
                    R[:, nest.members] = into[q][:, : len(nest.members)]
                a, b = np.searchsorted(self.x_cell, [first * self.J, last * self.J]).tolist()
                cell, k = self.x_cell[a:b] - first * self.J, self.x_of[a:b]
                r = cell // self.J
                np.add.at(residual, (k, self.pattern[first:last][r]), self.x[a:b] * R.ravel()[cell] * w[r])
        if out.curvature is not None:
            self._bend(out.curvature, residual, x)
        return out

    def equal_shares(self) -> float:
        return float(-(self.weight @ np.log(np.bincount(self.cell // self.J, minlength=self.n))))

    def support(self, x: np.ndarray) -> Support:
        N = self.n_parameters
        out = Support(np.zeros(N, np.int64), np.zeros(N, np.int64), np.zeros(N, np.int64), np.zeros(N))
        for first, last, here, V, dV, _ in self._chunks(x):
            if not len(here):
                continue
            there = np.isfinite(V)[:, :, None]
            top = np.where(there, dV, -np.inf).max(axis=1)
            low = np.where(there, dV, np.inf).min(axis=1)
            mine = dV[np.arange(last - first), self.chosen[first:last]]
            least = ROUNDING * np.maximum(np.maximum(np.abs(top), np.abs(low)), 1e-300)
            out.up[here] += (mine - low > least).sum(axis=0)
            out.down[here] += (top - mine > least).sum(axis=0)
            out.reached[here] += (top - low > least).sum(axis=0)
            out.spread[here] += ((top - low) ** 2 * self.weight[first:last, None]).sum(axis=0)
        return out


def _codes(households: pl.Series) -> np.ndarray:
    """A number per household; a chooser with none is one of its own."""
    ids = households.to_numpy().astype(float) if households.null_count() else households.to_numpy()
    none = np.isnan(ids) if ids.dtype.kind == "f" else np.zeros(len(ids), bool)
    out = np.where(none, 0, ids).astype(np.int64)
    out[none] = -1 - np.flatnonzero(none)
    return out


@dataclass
class Point:
    """The likelihood at one set of values."""

    value: float
    gradient: np.ndarray
    information: np.ndarray  # expected
    curvature: np.ndarray | None  # minus the second derivatives
    scores: list[tuple[np.ndarray, np.ndarray, np.ndarray]]  # (household, parameters, score) of each chunk

    def grouped(self) -> tuple[np.ndarray, int]:
        """(the sum over households of s s', how many households): s is the sum of a household's scores."""
        N = len(self.gradient)
        ids = np.concatenate([h for h, _, _ in self.scores]) if self.scores else np.empty(0, np.int64)
        known, code = np.unique(ids, return_inverse=True)
        total = np.zeros((len(known), N))
        done = 0
        for h, here, score in self.scores:
            at = code[done : done + len(h)]
            done += len(h)
            for j, column in enumerate(here):
                total[:, column] += np.bincount(at, score[:, j], len(known))
        return total.T @ total, len(known)


@dataclass
class Support:
    """What the survey says of each parameter. A constant's `up` are the choosers who took its alternative and its `down`
    those who could have and did not; without either the likelihood grows for ever as the constant does."""

    up: np.ndarray  # choosers whose choice asks for a higher value: it adds less to another alternative they have
    down: np.ndarray
    reached: np.ndarray  # choosers whose choice depends on it
    spread: np.ndarray  # the sum of (the most it adds - the least)^2 over choosers

    def __add__(self, other: Support) -> Support:
        return Support(
            self.up + other.up, self.down + other.down, self.reached + other.reached, self.spread + other.spread
        )


def evaluate(data: Sequence[Choosers], x: np.ndarray, second: bool = False) -> Point:
    """The likelihood of several bundles together."""
    out = data[0].evaluate(x, second)
    for d in data[1:]:
        p = d.evaluate(x, second)
        out.value += p.value
        out.gradient += p.gradient
        out.information += p.information
        if out.curvature is not None and p.curvature is not None:
            out.curvature += p.curvature
        # a chooser of no household has a number below 0: another in each bundle
        below = min((int(h.min()) for h, _, _ in out.scores), default=0)
        out.scores += [(np.where(h < 0, h + min(below, 0), h), here, score) for h, here, score in p.scores]
    return out


# ---------------------------------------------------------------- what cannot be told
def dependent(H: np.ndarray, free: np.ndarray) -> dict[int, list[int]]:
    """The parameters of `free` that only move together with earlier ones, by the information H: which -> those."""
    d = np.sqrt(np.maximum(np.diag(H), 0.0))
    left = np.flatnonzero(free)
    out: dict[int, list[int]] = {int(j): [] for j in left if d[j] == 0}
    left = left[d[left] > 0]
    C = H[np.ix_(left, left)] / np.outer(d[left], d[left])
    M = C.copy()
    kept: list[int] = []
    for j in range(len(left)):
        if M[j, j] < FLAT:
            pull = np.linalg.lstsq(C[np.ix_(kept, kept)], C[kept, j], rcond=None)[0] if kept else np.empty(0)
            out[int(left[j])] = [int(left[kept[i]]) for i in np.argsort(-np.abs(pull)) if abs(pull[i]) > 1e-3]
            M[j] = M[:, j] = 0.0
            continue
        kept.append(j)
        M[j + 1 :, j + 1 :] -= np.outer(M[j + 1 :, j], M[j, j + 1 :]) / M[j, j]
    return out


# ---------------------------------------------------------------- the fit
@dataclass
class Fitted:
    x: np.ndarray
    value: float  # the log-likelihood there
    start: float  # and at the start
    converged: bool
    steps: int
    se: np.ndarray  # nan for a parameter that is held, at a limit or flat
    at_limit: np.ndarray
    households: int = 0
    flat: dict[int, list[int]] = field(default_factory=dict)  # at the solution: which -> those it moves with
    weak: list[int] = field(default_factory=list)  # parameters that nearly only move together
    loose: list[int] = field(default_factory=list)  # parameters the solution says next to nothing of: they run away


def _step(H: np.ndarray, g: np.ndarray, x: np.ndarray, lo: np.ndarray, hi: np.ndarray, damp: float) -> np.ndarray:
    """The damped step from x within the limits: a parameter the step would take past a limit stops there, and the
    others are solved again for what is left."""
    d = np.sqrt(np.maximum(np.diag(H), 0.0))
    d[d == 0] = 1.0
    A = H / np.outer(d, d) + damp * np.eye(len(x))
    b = g / d
    step = np.zeros(len(x))
    free = ~(((x <= lo) & (g < 0)) | ((x >= hi) & (g > 0))) & (lo < hi)
    while free.any():
        rest = b[free] - A[np.ix_(free, ~free)] @ step[~free]
        try:
            step[free] = np.linalg.solve(A[np.ix_(free, free)], rest)
        except np.linalg.LinAlgError:
            step[free] = np.linalg.lstsq(A[np.ix_(free, free)], rest, rcond=None)[0]
        to = x + step / d
        out = free & ((to < lo) | (to > hi))
        if not out.any():
            break
        step[out] = ((np.clip(to, lo, hi) - x) * d)[out]
        free &= ~out
    return np.clip(x + step / d, lo, hi) - x


def fit(
    data: Sequence[Choosers],
    x: np.ndarray,
    lo: np.ndarray,
    hi: np.ndarray,
    free: np.ndarray,
    max_steps: int = 100,
    say: Callable[[str], None] = lambda text: None,
) -> Fitted:
    """The values of the parameters of `free`, from x and within [lo, hi], that make the choices of the bundles most
    likely. The others stay at x."""
    x, free = np.asarray(x, float).copy(), np.asarray(free, bool)
    low, high = np.where(free, lo, x), np.where(free, hi, x)
    now = evaluate(data, x)
    start, damp, converged, steps = now.value, 0.0, False, 0
    average = sum(float(d.weight.sum()) for d in data) / sum(d.n for d in data)
    while steps < max_steps:
        move = _step(now.information, now.gradient, x, low, high, 0.0)
        promised = float(now.gradient @ move) / average
        if promised < DONE:
            converged = True
            break
        while True:
            move = move if damp == 0 else _step(now.information, now.gradient, x, low, high, damp)
            then = evaluate(data, x + move)
            if then.value > now.value:
                break
            damp = max(10 * damp, 1e-3)
            if damp > 1e8:
                break
        if damp > 1e8:  # no step is better: the top, to rounding, or a fit that failed
            converged = promised < 1e-5
            break
        steps += 1
        say(f"step {steps}: log-likelihood {then.value:,.2f}, up {then.value - now.value:.3g}")
        x, now = x + move, then
        damp = damp / 10 if damp > 1e-6 else 0.0
    end = evaluate(data, x, second=True)
    assert end.curvature is not None
    limit = free & ((x <= low) | (x >= high))
    inside = free & ~limit
    out = Fitted(x, end.value, start, converged, steps, np.full(len(x), np.nan), limit)
    out.flat = dependent(end.curvature, inside)
    told = np.flatnonzero(inside & ~np.isin(np.arange(len(x)), list(out.flat)))
    middle, out.households = end.grouped()
    if len(told):
        H = end.curvature[np.ix_(told, told)]
        d = np.sqrt(np.diag(H))
        C = H / np.outer(d, d)
        size, vectors = np.linalg.eigh(C)
        if size[0] < NEARLY_FLAT:
            out.weak = [int(told[i]) for i in np.argsort(-np.abs(vectors[:, 0])) if abs(vectors[i, 0]) > 0.1]
        half = np.linalg.solve(C, (middle[np.ix_(told, told)] / np.outer(d, d)))
        cov = np.linalg.solve(C, half.T)
        groups = out.households
        out.se[told] = np.sqrt(np.maximum(np.diag(cov), 0.0) * groups / max(groups - 1, 1)) / d
        support = sum((s.support(x) for s in data[1:]), data[0].support(x))
        mean = support.spread[told] / np.maximum(support.reached[told], 1)
        out.loose = [int(j) for j, h, m in zip(told, np.diag(H), mean) if 4 * h < m]
    return out
