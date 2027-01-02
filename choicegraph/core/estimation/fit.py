"""Fitting coefficients to bundles (core.estimation.estimation_data): the values that make what a survey's people chose most likely.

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

(a_q is the derivative of log P(chosen) by IV_q.) A scale that is fitted changes little of this: with l_c = log p(c|q),
d_c - l_c mu' takes the place of d_c, so that d_q is still the derivative of IV_q, and the second derivatives get, for the
nests on the way to the choice, (D_c mu' + mu' D_c') / mu^2 more. A scale lies between 0 and that of the nest around
its own, which a step takes as a limit like any other (`_step`).

A step solves the expected information, which never points down: for a plain logit it is Newton's step. Where few choices
tell a number (the scale of a nest that hardly anyone chooses in) the choices that were made can bend the likelihood up to
twice as much as is expected of them, or half, and such steps go to and fro for ever. So near the top, when a step gives
not about half of what its slope promised, the next ones solve the second derivatives. The standard errors come from those
at the solution. Both are exact.

Utilities linear in a cost c and in c v, its product with a value of time v, are not linear in v: a step that takes c past
0 would leave v at the wrong end. So the product takes the step (`fit`'s `go`), and until the end the second derivatives
leave out how the product bends (`straight`), which is Newton's step in c and c v. That needs a v read only times one c;
one that several costs share, as by income, takes plain steps. And a c with a limit of 0 only nears it, as v has no slope
there: when it is all but there and the likelihood would fall at 0 itself, the choices want it on the other side
(`Fitted.beyond`).

The scores are added up by household before their products are, so the tours of one household do not count as
independent, and weights are allowed for ("robust", "sandwich" or clustered errors).

The weights of a size term (core.estimation.fit_destinations) are above 0, so `fit` looks for their logs (`logs`): every value it takes and
gives is the weight itself, and its error that of the log times the weight.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, fields

import numpy as np
import polars as pl

from ...expressions import apply_numpy
from .estimation_data import Bundle

CHUNK = 4_000_000  # numbers in the array of derivatives of one chunk of choosers (32 MB)
LARGE = 20_000  # rows of a chunk from which others join it only when they add no parameter
FLAT = 1e-9  # what is left of a coefficient's information once the others' is taken out, below which it is none
NEARLY_FLAT = 1e-6
ROUNDING = 1e-10  # a difference of derivatives this small, relative to their size, is none
DONE = 1e-8  # the log-likelihood a step still promises, in choosers of average weight, at which the fit stops
# the least unit, one over the error expected of a parameter, a step is damped in: where the choices tell next to nothing
# of one (a constant of -70 no one is expected to take) its own unit would be too small for any damping to hold the step
LEAST_UNIT = 1e-3
SHORT = 2  # steps to a tenth of itself, each of little gain, after which a cost is taken to be on its way past its limit of 0
# how far the last step may still move the utilities that a coefficient is in, before the fit asks whether it grows for
# ever: then a step moves them by 1 or more, and at a top by their error times the root of DONE
STILL_MOVES = 0.01
LOG_STEP = 2.0  # the furthest the log of a weight goes in one step
NEAR = 1.0  # the same promise, below which the fit is near the top
LEAST_SCALE = 0.01  # a nest's scale stops here: below it only the best of the nest counts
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
        # choosers that read the same values share their coefficients (and derivatives): a pattern
        self.patterns, pattern = _alike(bundle.parameters.select(texts), bundle.choosers.height)
        self.order = np.argsort(pattern, kind="stable") if order is None else order
        self.n, self.pattern = len(self.order), pattern[self.order]
        self._column = {t: j for j, t in enumerate(texts)}
        self._trees = [ast.parse(t, mode="eval").body for t in about["coefficients"].values()]
        texts_of = (
            (node, ast.unparse(node)) for tree in self._trees for node in ast.walk(tree) if isinstance(node, _LEAF)
        )
        self._text = {id(node): text for node, text in texts_of if text in self._column}  # the parameters in the trees
        self.take(takes)
        self.weight = bundle.choosers["weight"].to_numpy()[self.order].astype(float)
        self.households = _codes(bundle.choosers["household"])[self.order]

    def evaluate(self, x: np.ndarray, second: bool = False, straight: np.ndarray | None = None) -> Point:
        """The log-likelihood at x, its gradient, the expected information, and the scores by household; with second,
        minus the second derivatives as well, straight marking the parameters whose products they leave out. A plain logit
        whose utilities are linear in the parameters has them in any case: they are what is expected."""
        raise NotImplementedError

    def equal_shares(self) -> float:
        """The log-likelihood when everyone takes each alternative they have with the same chance."""
        raise NotImplementedError

    def support(self, x: np.ndarray, scales: bool = True) -> Support:
        """How many choosers each parameter can be told from, with the parameters at x. scales: whether those of the
        nests are asked about too, which takes a look at the likelihood."""
        raise NotImplementedError

    def scales(self) -> list[tuple[int, float, int, float]]:
        """(parameter, value) of each nest's scale and of that of the nest around it, which it cannot pass; the
        parameter is -1 for one that keeps its value, and for the root, whose scale is 1."""
        return []

    def size_weights(self) -> list[list[tuple[int, float]]]:
        """(parameter, value) of the weights of each size term, for every set of them that choosers read together; the
        parameter is -1 for one that keeps its value. Without those terms whose size has a part no weight multiplies and
        that differs by zone: that part is the unit the weights are told in."""
        return []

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

    def multiplied(self) -> Iterator[tuple[int, tuple[int, ...]]]:
        """(parameter, the fitted ones its coefficient multiplies it by) wherever one is read: none where it stands alone
        or in what is no plain product."""
        for k, text, which in self.reads:
            others = _factors(self._trees[k], self._text)
            if text in others:
                others.remove(text)
            by = [self.takes[self.patterns[:, self._column[t]]] for t in others]
            for j, *those in set(zip(which.tolist(), *(b.tolist() for b in by))):
                if j >= 0:
                    yield j, tuple(b for b in those if b >= 0)

    def _linear(self) -> bool:
        """Whether every coefficient that is fitted is one parameter, so that `_bend` has nothing to add."""
        return all(self._text.get(id(self._trees[k])) == text for k, text, _ in self.reads)

    def _bend(
        self, curvature: np.ndarray, residual: np.ndarray, x: np.ndarray, straight: np.ndarray | None = None
    ) -> None:
        """Add to minus the second derivatives what bends the coefficients themselves: products of values, but for those
        of the parameters `straight` marks. residual: the derivative of the log-likelihood by each coefficient, a
        pattern at a time."""
        for i, j, curve in self._coefficients(x, second=True)[2]:
            (k, _, a), (_, _, b) = self.reads[i], self.reads[j]
            ok = (a >= 0) & (b >= 0)
            if straight is not None:
                ok &= ~(straight[a] | straight[b])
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
        self.observed = np.bincount(self.chosen, self.weight, self.J)  # as Point.shares, of what they chose
        self.nest_of = np.empty(self.J, np.int64)  # the nest an alternative is in, and its place among the members
        self.at_in_nest = np.empty(self.J, np.int64)
        for q, nest in enumerate(self.nests):
            self.nest_of[nest.members], self.at_in_nest[nest.members] = q, np.arange(len(nest.members))

    def _scale(self, q: int) -> tuple[int, float]:
        """The parameter of a nest's scale, -1 when it keeps its value, and that value. A scale is p.mu[<the nest>]: one
        number for every chooser."""
        k = self.nests[q].scale
        if k is None:
            return -1, 1.0
        value = self.values[self.patterns[0, self._column[self._text[id(self._trees[k])]]]]
        return next((int(which[0]) for of, _, which in self.reads if of == k), -1), float(value)

    def scales(self) -> list[tuple[int, float, int, float]]:
        inner = [(q, nest.parent) for q, nest in enumerate(self.nests) if nest.parent != ROOT and self.n]
        return [(*self._scale(q), *self._scale(parent)) for q, parent in inner]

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

    def evaluate(self, x: np.ndarray, second: bool = False, straight: np.ndarray | None = None) -> Point:
        N, plain, linear = self.n_parameters, len(self.nests) == 1, self._linear()
        out = Point(0.0, np.zeros(N), np.zeros((N, N)), None, [], [np.zeros(self.J)], [np.empty(self.n)])
        if second and not plain:
            out.curvature = np.zeros((N, N))
        residual = np.zeros((len(self.names), len(self.patterns)))  # d log-likelihood / d coefficient
        moving = [self._scale(q)[0] for q in range(len(self.nests))] if self.n else []
        for first, last, here, V, dV, scales in self._chunks(x):
            w = self.weight[first:last]
            iv: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            dev: list[np.ndarray] = [np.empty(0)] * len(self.nests)  # (chooser, child, parameter): D
            slope: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            p: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            value: list[np.ndarray] = [np.empty(0)] * len(self.nests)
            mu = [np.ones(last - first) if s is None else s for s in scales]
            for q, nest in enumerate(self.nests):  # from the innermost nests up
                whole = not nest.nests and np.array_equal(nest.members, np.arange(self.J))  # V as it is, in its order
                value[q] = V if whole else np.column_stack([V[:, nest.members], *[iv[c] for c in nest.nests]])
                d = dV if whole else np.concatenate([dV[:, nest.members], *[slope[c][:, None] for c in nest.nests]], 1)
                A = value[q] / mu[q][:, None]
                top = A.max(axis=1)
                some = np.isfinite(top)
                e = np.exp(A - np.where(some, top, 0.0)[:, None])
                total = e.sum(axis=1)
                p[q] = e / np.where(some, total, 1.0)[:, None]
                iv[q] = np.where(some, mu[q] * (top + np.log(np.where(some, total, 1.0))), -np.inf)
                if moving[q] >= 0:  # a scale that is fitted: d_c - l_c mu'
                    log_p = np.subtract(A, (iv[q] / mu[q])[:, None], out=np.zeros_like(A), where=np.isfinite(A))
                    d[:, :, np.searchsorted(here, moving[q])] -= log_p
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
                D = dev[q][r, at[r]] / mu[q][r][:, None]
                score[r] += D
                if out.curvature is not None and moving[q] >= 0:
                    bends = (w[r] / mu[q][r]) @ D
                    out.curvature[moving[q], here] += bends
                    out.curvature[here, moving[q]] += bends
                into[q][r, at[r]] += 1 / mu[q][r]
                step[q, r] -= 1 / mu[q][r]
                nest_of[r], at[r] = nest.parent, nest.at
            P = np.zeros_like(step)
            P[self.root] = 1.0
            for q in reversed(range(len(self.nests))):  # from the root down
                nest = self.nests[q]
                out.shares[0][nest.members] += (w * P[q]) @ p[q][:, : len(nest.members)]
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
            out.logs[0][first:last] = logp
            score *= w[:, None]
            out.gradient[here] += score.sum(axis=0)
            out.scores.append((self.households[first:last], here, score))
            if second and not linear:
                R = np.zeros((last - first, self.J))
                for q, nest in enumerate(self.nests):
                    R[:, nest.members] = into[q][:, : len(nest.members)]
                a, b = np.searchsorted(self.x_cell, [first * self.J, last * self.J]).tolist()
                cell, k = self.x_cell[a:b] - first * self.J, self.x_of[a:b]
                r = cell // self.J
                np.add.at(residual, (k, self.pattern[first:last][r]), self.x[a:b] * R.ravel()[cell] * w[r])
        if plain and (second or linear):
            out.curvature = out.information.copy()
        if out.curvature is not None and not linear:
            self._bend(out.curvature, residual, x, straight)
        return out

    def equal_shares(self) -> float:
        return float(-(self.weight @ np.log(np.bincount(self.cell // self.J, minlength=self.n))))

    def support(self, x: np.ndarray, scales: bool = True) -> Support:
        out = Support.none(self.n_parameters)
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
            w = self.weight[first:last, None]
            out.spread[here] += ((top - low) ** 2 * w).sum(axis=0)
            out.chosen[here] += (mine * w).sum(axis=0)
        # a scale adds nothing to a utility: its choosers are told by which way it would make their choice likelier
        those = [j for j in {self._scale(q)[0] for q in range(len(self.nests))} if j >= 0] if scales and self.n else []
        for _, here, score in self.evaluate(x).scores if those else ():
            for j in np.intersect1d(those, here):
                says = score[:, np.searchsorted(here, j)]
                out.up[j] += (says > ROUNDING).sum()
                out.down[j] += (says < -ROUNDING).sum()
                out.reached[j] += (np.abs(says) > ROUNDING).sum()
        return out


def _factors(tree: ast.AST, texts: dict[int, str]) -> list[str]:
    """The parameters that a formula multiplies with each other and with numbers, none when it does anything else."""
    out, todo = [], [tree]
    while todo:
        node = todo.pop()
        if id(node) in texts:
            out.append(texts[id(node)])
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            todo += [node.left, node.right]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.right, ast.Constant):
            todo.append(node.left)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            todo.append(node.operand)
        elif not isinstance(node, ast.Constant):
            return []
    return out


def _alike(rows: pl.DataFrame, n: int) -> tuple[np.ndarray, np.ndarray]:
    """The different rows of a table in their order, and which of them each of its n rows is."""
    if not rows.width:
        return np.empty((min(n, 1), 0)), np.zeros(n, np.int64)
    each = rows.unique().sort(rows.columns)
    which = rows.join(each.with_row_index("_which"), on=rows.columns, how="left", maintain_order="left")["_which"]
    return each.to_numpy(), which.to_numpy().astype(np.int64)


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
    curvature: np.ndarray | None  # minus the second derivatives, where they were asked for or cost nothing
    scores: list[tuple[np.ndarray, np.ndarray, np.ndarray]]  # (household, parameters, score) of each chunk
    # by bundle, the sum over its choosers of weight x the chance of each of Data.alternatives; none for Zones
    shares: list[np.ndarray] = field(default_factory=list)
    logs: list[np.ndarray] = field(default_factory=list)  # by bundle, of each chooser: the log of their choice's chance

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
    chosen: np.ndarray  # the sum of what it adds to the alternatives chosen

    @staticmethod
    def none(n: int) -> Support:
        """Of n parameters and no choosers."""
        return Support(np.zeros(n, np.int64), np.zeros(n, np.int64), np.zeros(n, np.int64), np.zeros(n), np.zeros(n))

    def __add__(self, other: Support) -> Support:
        return Support(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))


def evaluate(
    data: Sequence[Choosers], x: np.ndarray, second: bool = False, straight: np.ndarray | None = None
) -> Point:
    """The likelihood of several bundles together."""
    out = data[0].evaluate(x, second, straight)
    for d in data[1:]:
        p = d.evaluate(x, second, straight)
        out.value += p.value
        out.gradient += p.gradient
        out.information += p.information
        out.curvature = None if out.curvature is None or p.curvature is None else out.curvature + p.curvature
        # a chooser of no household has a number below 0: another in each bundle
        below = min((int(h.min()) for h, _, _ in out.scores), default=0)
        out.scores += [(np.where(h < 0, h + min(below, 0), h), here, score) for h, here, score in p.scores]
        out.shares += p.shares
        out.logs += p.logs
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
    at_limit: np.ndarray  # also of a scale that ended at that of the nest around its own, whose error it has
    households: int = 0
    cov: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))  # of the errors, 0 for a parameter without one
    # at the solution: which -> those it moves with, for ever or as far as the likelihood tells
    flat: dict[int, list[int]] = field(default_factory=dict)
    weak: list[int] = field(default_factory=list)  # parameters that nearly only move together
    loose: list[int] = field(default_factory=list)  # parameters the solution says next to nothing of: they run away
    beyond: list[int] = field(default_factory=list)  # those the choices want past their limit of 0: it did not settle
    shares: list[np.ndarray] = field(default_factory=list)  # Point.shares at the solution
    logs: list[np.ndarray] = field(default_factory=list)  # and Point.logs


class ScaleOrder(ValueError):
    """The scales a fit would start from are not in order: `parameter` is larger than that of the nest around it, or not
    above 0."""

    def __init__(self, parameter: int):
        super().__init__(f"parameter {parameter} is no scale to start from")
        self.parameter = parameter


def _in_order(data: Sequence[Choosers], x: np.ndarray, lo: np.ndarray, hi: np.ndarray, free: np.ndarray):
    """The limits with those of the nests' scales put in, and the pairs (inner, outer) of scales that are both fitted,
    the outermost first."""
    lo, hi = lo.copy(), hi.copy()
    pairs: dict[tuple[int, int], None] = {}
    for d in data:
        for c, c_value, p, p_value in reversed(d.scales()):
            if c >= 0 and not free[c]:
                c, c_value = -1, float(x[c])
            if p >= 0 and not free[p]:
                p, p_value = -1, float(x[p])
            if c == p:
                continue
            if c >= 0:
                lo[c] = max(lo[c], min(LEAST_SCALE, x[c]))
                if not 0 < x[c] <= (x[p] if p >= 0 else p_value):
                    raise ScaleOrder(c)
                if p >= 0:
                    pairs[c, p] = None
                else:
                    hi[c] = min(hi[c], p_value)
            else:
                lo[p] = max(lo[p], c_value)
                if x[p] < c_value:
                    raise ScaleOrder(p)
    return lo, hi, list(pairs)


def _products(data: Sequence[Choosers]) -> tuple[dict[int, int], set[int]]:
    """(v -> c of each parameter v that is read only times one other: a value of time times the cost; the parameters that
    some other is read only times of, which has no slope where they are 0)."""
    by: dict[int, set[tuple[int, ...]]] = {}
    for d in data:
        for j, others in d.multiplied():
            by.setdefault(j, set()).add(others)
    one = {j: min(those)[0] for j, those in by.items() if len(those) == 1 and len(min(those)) == 1}
    needed = {b for those in by.values() if all(those) for others in those for b in others}
    return {v: c for v, c in one.items() if c not in one}, needed


def _step(
    H: np.ndarray, g: np.ndarray, x: np.ndarray, lo: np.ndarray, hi: np.ndarray, damp: float, pairs: Sequence = ()
) -> np.ndarray:
    """The damped step from x that promises most, g m - m H m / 2, within [lo, hi] and with x[a] <= x[b] for each of
    the pairs (a, b). It goes from x to the best of the limits it is at now (none at first), stops at the first other
    limit in the way, and leaves a limit that holds it back from better: the active set method."""
    d = np.maximum(np.sqrt(np.maximum(np.diag(H), 0.0)), LEAST_UNIT)
    free = np.flatnonzero(lo < hi)
    place = {int(j): i for i, j in enumerate(free)}
    n = len(free)
    A = (H / np.outer(d, d) + max(damp, 1e-12) * np.eye(len(x)))[np.ix_(free, free)]  # never singular
    b = (g / d)[free]
    rows, room = [], []  # row @ y <= room, with y the step times d
    for i, j in enumerate(free):
        for limit, sign in ((hi[j], 1.0), (lo[j], -1.0)):
            if np.isfinite(limit):
                rows.append(sign * np.eye(1, n, i)[0])
                room.append(max(sign * (limit - x[j]), 0.0) * d[j])
    for inner, outer in pairs:
        if inner in place and outer in place:
            row = np.zeros(n)
            row[place[inner]], row[place[outer]] = 1 / d[inner], -1 / d[outer]
            size = np.linalg.norm(row)
            rows.append(row / size)
            room.append(max(x[outer] - x[inner], 0.0) / size)
    C, r = np.array(rows).reshape(-1, n), np.array(room)
    y = np.zeros(n)
    at: list[int] = []  # the rows it is at
    for _ in range(20 + 5 * len(C)):
        k = len(at)
        whole = np.block([[A, C[at].T], [C[at], np.zeros((k, k))]])
        right = np.concatenate([b, r[at]])
        try:
            best = np.linalg.solve(whole, right)
        except np.linalg.LinAlgError:
            best = np.linalg.lstsq(whole, right, rcond=None)[0]
        way, pull = best[:n] - y, best[n:]
        rate = C @ way
        rate[at] = 0.0
        ahead = np.flatnonzero(rate > 1e-12 * max(1.0, float(np.abs(way).max(initial=0.0))))
        reach: np.ndarray = np.maximum(r[ahead] - C[ahead] @ y, 0.0) / rate[ahead]
        if len(ahead) and np.min(reach) < 1:
            y = y + np.min(reach) * way
            at.append(int(ahead[np.argmin(reach)]))
            continue
        y = y + way
        if not k or np.min(pull) >= -1e-12 * max(1.0, float(np.abs(b).max())):
            break
        at.pop(int(np.argmin(pull)))
    move = np.zeros(len(x))
    move[free] = y / d[free]
    return _within(x + move, lo, hi, pairs) - x


def _bends_down(curvature: np.ndarray, free: np.ndarray) -> bool:
    """Whether the likelihood bends down in every direction of the parameters of `free`."""
    H = curvature[np.ix_(free, free)]
    d = np.diag(H)
    return bool(d.min() > 0) and bool(np.linalg.eigvalsh(H / np.outer(np.sqrt(d), np.sqrt(d)))[0] > FLAT)


def _within(x: np.ndarray, lo: np.ndarray, hi: np.ndarray, pairs: Sequence) -> np.ndarray:
    """x on the limits it is at but for rounding."""

    def near(limit: np.ndarray) -> np.ndarray:
        with np.errstate(invalid="ignore"):
            return np.isfinite(limit) & (np.abs(x - limit) <= 1e-12 * np.maximum(1.0, np.abs(limit)))

    x = np.clip(np.where(near(hi), hi, np.where(near(lo), lo, x)), lo, hi)
    for inner, outer in pairs:
        if x[inner] > x[outer] - 1e-12:
            x[inner] = x[outer]
    return x


def fit(
    data: Sequence[Choosers],
    x: np.ndarray,
    lo: np.ndarray,
    hi: np.ndarray,
    free: np.ndarray,
    logs: np.ndarray | None = None,
    max_steps: int = 100,
    say: Callable[[str], None] = lambda text: None,
    at: Point | None = None,
) -> Fitted:
    """The values of the parameters of `free`, from x and within [lo, hi], that make the choices of the bundles most
    likely. The others stay at x. logs: those above 0 that are looked for by their logs. at: the likelihood at x, where it
    is known. Raises ScaleOrder when the nests' scales are not in order at x."""
    x, free = np.asarray(x, float).copy(), np.asarray(free, bool)
    logs = np.zeros(len(x), bool) if logs is None else np.asarray(logs, bool) & free
    low, high, pairs = _in_order(data, x, np.where(free, lo, x), np.where(free, hi, x), free)

    def log(v: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore"):
            return np.where(logs, np.log(np.where(logs, np.maximum(v, 0.0), 1.0)), v)

    def value(z: np.ndarray) -> np.ndarray:
        return np.where(logs, np.exp(np.where(logs, np.minimum(z, 100.0), 0.0)), z)

    products, needed = _products(data)
    products = {v: c for v, c in products.items() if not logs[v] and not logs[c]}
    V, C = np.array(list(products), np.int64), np.array(list(products.values()), np.int64)
    straight = np.isin(np.arange(len(x)), V)
    keeps = np.array([b for b in needed if not logs[b] and 0 in (low[b], high[b])], np.int64)

    def look(z: np.ndarray, second: bool = False, straight: np.ndarray | None = None) -> Point:
        v = value(z)
        at = evaluate(data, v, second, straight)
        return _by_logs(at, v, logs) if logs.any() else at

    def go(x: np.ndarray, move: np.ndarray) -> np.ndarray:
        """Where a step ends. The utilities are linear in a cost and in its product with a value of time, so the product
        takes the step and the value of time follows: the cost can cross 0."""
        to = x + move
        ok = (x[C] != 0) & (to[C] != 0)
        v, c = V[ok], C[ok]
        to[v] = x[v] + move[v] * x[c] / to[c]
        return _within(to, low, high, pairs)

    def bent(at: Point) -> np.ndarray:
        """What a step solves: the second derivatives, where they are there and bend down, or what is expected of them."""
        there = at.curvature
        return at.information if there is None or not _bends_down(there, low < high) else there

    def held_up(x: np.ndarray, to: np.ndarray) -> np.ndarray:
        """Those of `keeps` that a step takes as near their limit of 0 as it may."""
        return keeps[(x[keeps] != 0) & (np.abs(to[keeps]) < 0.1001 * np.abs(x[keeps]))]

    def leave_0(x: np.ndarray, now: Point) -> np.ndarray:
        """x with the costs that are at 0 a little away from it, where a value of time on the other side of its own 0
        makes that better: at 0 itself it has no slope, so nothing there says so. x when there is none."""
        out = x.copy()
        for v, c in products.items():
            if c not in keeps or x[c] != 0 or c in left_0:
                continue
            slope = look(x + np.eye(1, len(x), v)[0]).gradient[c] - now.gradient[c]  # by their product
            side = 1.0 if low[c] == 0 else -1.0
            to = side * np.sign(slope) * max(abs(first[v]), 1.0)
            if slope and low[v] <= to <= high[v]:
                out[v], out[c] = to, first[c] / 1000
        left_0.update(np.flatnonzero(out != x).tolist())
        return out

    x, low, high = log(x), log(low), log(high)
    first, now = x, look(x) if at is None or logs.any() else at
    left_0: set[int] = set()  # the costs that `leave_0` took away from 0: once each
    start, damp, converged, steps, last = now.value, 0.0, False, 0, np.zeros(len(x))
    average = sum(float(d.weight.sum()) for d in data) / sum(d.n for d in data)
    H, newton = now.information, False
    short = np.zeros(len(x), np.int64)  # how often each stopped short of its limit of 0 since it last left it
    beyond: list[int] = []
    while steps < max_steps:
        # a weight far from its best says little of where that is: one step further it may no longer count at all
        near_low = np.where(logs, np.maximum(low, x - LOG_STEP), low)
        near_high = np.where(logs, np.minimum(high, x + LOG_STEP), high)
        # at 0 whatever is read only times this one has no slope, which looks like the top: stop short of it
        near_low[keeps] = np.where(x > 0, np.maximum(low, x / 10), low)[keeps]
        near_high[keeps] = np.where(x < 0, np.minimum(high, x / 10), high)[keeps]
        move = last = _step(H, now.gradient, x, near_low, near_high, 0.0, pairs)
        promised = float(now.gradient @ move) / average
        if abs(promised) < DONE:
            short[held_up(x, x + move)] = SHORT
        if (ends := np.flatnonzero(short >= SHORT)).size:
            there = np.where(np.isin(np.arange(len(x)), ends), 0.0, x)
            then = look(there, newton, straight)
            if then.value < now.value - 1e-6 * average:  # its products hold the likelihood up, with others that grow
                beyond = ends.tolist()
                break
            x, now, H, short[ends] = there, then, then.information, 0
            continue
        if abs(promised) < DONE:  # a promise well below 0 is a step lost in rounding, which damping mends
            if ((there := leave_0(x, now)) != x).any():
                x, now = there, look(there, newton, straight)
                H, damp = now.information, 0.0
                continue
            converged = True
            break
        while True:
            move = move if damp == 0 else _step(H, now.gradient, x, near_low, near_high, damp, pairs)
            there = go(x, move)
            then = look(there, newton, straight)
            tiny = not (np.abs(move) > 1e-9 * np.maximum(1.0, np.abs(x))).any()
            if then.value > now.value or tiny:
                break
            damp = max(10 * damp, 1e-3)
        if not then.value > now.value:  # no step is better: the top, to rounding, or a fit that failed
            converged = abs(promised) < 1e-5
            break
        steps += 1
        say(f"step {steps}: log-likelihood {then.value:,.2f}, up {then.value - now.value:.3g}")
        gave = (then.value - now.value) / average
        if gave < NEAR:  # while the likelihood still climbs fast, a short step says nothing of where the cost ends
            short[held_up(x, there)] += 1
        short[np.abs(there) > np.abs(x)] = 0
        x, now = there, then
        damp = damp / 10 if damp > 1e-6 else 0.0
        if not newton and promised < NEAR and not 0.4 < gave / promised < 0.6:
            newton, now = True, now if now.curvature is not None else look(x, True, straight)
        H = bent(now) if newton else now.information
    end = now if now.scores and now.curvature is not None and not straight.any() else look(x, second=True)
    assert end.curvature is not None
    N = len(x)
    limit = free & ((x <= low) | (x >= high))
    # a scale at that of the nest around its own moves with it: one of them stands for both
    stands = np.arange(N)
    for inner, outer in pairs:  # the outermost first
        if x[inner] == x[outer]:
            stands[stands == inner] = stands[outer]
    stuck = np.isin(stands, stands[limit])
    out = Fitted(value(x), end.value, start, converged, steps, np.full(N, np.nan), stuck, beyond=beyond)
    out.shares, out.logs = end.shares, end.logs
    out.cov = np.zeros((N, N))
    out.at_limit = stuck | (stands != np.arange(N))
    alone = np.unique(stands[free & ~stuck])
    T = (stands[:, None] == alone).astype(float)
    H = T.T @ end.curvature @ T
    out.flat = {
        int(alone[j]): [int(alone[i]) for i in those] for j, those in dependent(H, np.ones(len(alone), bool)).items()
    }
    told = np.flatnonzero(~np.isin(alone, list(out.flat)))
    middle, out.households = end.grouped()
    if len(told):
        T, H = T[:, told], H[np.ix_(told, told)]
        d = np.sqrt(np.diag(H))
        scaled = H / np.outer(d, d)
        size, vectors = np.linalg.eigh(scaled)

        def peak(way: np.ndarray, h: float) -> bool:
            """Whether the likelihood falls on both sides, two errors away along `way`, whose information is h: by about
            2 when all is well."""
            step = way * 2 / np.sqrt(max(h, 1e-12) / average)
            return all((end.value - look(x + s * step).value) / average >= 0.5 for s in (1, -1))

        if size[0] < NEARLY_FLAT:
            out.weak = [int(alone[told[i]]) for i in np.argsort(-np.abs(vectors[:, 0])) if abs(vectors[i, 0]) > 0.1]
            scales = {j for d in data for c, _, p, _ in d.scales() for j in (c, p)}
            if not scales & set(out.weak) and not peak(T @ (vectors[:, 0] / d), size[0]):
                out.flat[out.weak[0]] = out.weak[1:]  # they run away together
                out.weak = []
        half = np.linalg.solve(scaled, (T.T @ middle @ T) / np.outer(d, d))
        cov = np.linalg.solve(scaled, half.T) / np.outer(d, d)
        groups = out.households
        stretch = np.where(logs, out.x, 1.0)
        out.cov = (T @ cov @ T.T) * (groups / max(groups - 1, 1)) * np.outer(stretch, stretch)
        known = T.any(axis=1)
        out.se[known] = np.sqrt(np.maximum(np.diag(out.cov)[known], 0.0))
        support = sum((s.support(out.x, scales=False) for s in data[1:]), data[0].support(out.x, scales=False))
        mean = support.spread * stretch**2 / np.maximum(support.reached, 1)

        out.loose = [
            int(j) for j, h in zip(alone[told], np.diag(H)) if 4 * h < mean[j] and not peak(np.eye(1, N, j)[0], h)
        ]
        # Several can settle the choices between them, for ever better as they grow, though each has its peak while the
        # others stay. Then the last step promises nothing and yet moves the utilities, and so do the steps after it.
        units = np.sqrt(mean / average)  # how far a step of 1 moves the utilities, whatever the unit of the weights
        moves = np.abs(last) * units
        grow = [int(j) for j in np.argsort(-moves) if moves[j] > STILL_MOVES and j not in out.loose]
        if converged and not out.flat and len(grow) > 1:

            def ahead(x: np.ndarray, at: Point) -> np.ndarray:
                """The step from x by the second derivatives: near a top each is far shorter than the one before. A step by
                what is expected of them can be nearly as long."""
                return _step(bent(at), at.gradient, x, low, high, 0.0, pairs)

            one = ahead(x, now if now.curvature is not None else look(x, True, straight))
            there = go(x, one)
            two = ahead(there, look(there, True, straight))
            if (np.abs(two) * units)[grow].max() > 0.75 * (np.abs(one) * units)[grow].max():
                # those of another segment may grow too, but apart from these: name the ones it moves with
                d = np.sqrt(np.maximum(np.diag(end.curvature), 0.0))
                tied = np.abs(end.curvature[grow[0]]) > 0.1 * d[grow[0]] * d
                out.flat[grow[0]] = [j for j in grow[1:] if tied[j]] or grow[1:]
                out.weak = []
    return out


def _by_logs(p: Point, v: np.ndarray, logs: np.ndarray) -> Point:
    """The derivatives by the logs of the parameters `logs` marks, whose values are v."""
    by = np.where(logs, v, 1.0)
    p.scores = [(h, here, score * by[here]) for h, here, score in p.scores]
    p.information = p.information * np.outer(by, by)
    p.gradient = p.gradient * by
    if p.curvature is not None:
        p.curvature = p.curvature * np.outer(by, by) - np.diag(np.where(logs, p.gradient, 0.0))
    return p
