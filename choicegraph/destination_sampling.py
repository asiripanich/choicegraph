"""Draw the alternatives that a model with sample: chooses among, by the probabilities of its sample model.

`draw` is the one way in. It hides how the sample comes about without holding the utilities of every zone for
every chooser at once, in whichever of three ways the model and its data allow:

- by large zones, with two zone levels (below);
- in a compiled kernel that works out the utilities of every zone and draws from them in the same pass
  (utility_numba.sample_kernel);
- in NumPy, a block of choosers at a time.

The last two compute the sample model once for each group of choosers who get the same utilities from it. The draws
are keyed by chooser, so a chooser has the same sample in any chunk of choosers.

By large zones: when every term of the sample model reads either skims between large
zones or columns of the destination, and never both, the utility of small zone j in large zone T is

    A(chooser, T) + B(group, j)

where a group is the choosers who share the few values B's terms read. The sample model's
own probability of j is then P(T) x P(j | T), with

    P(T) ~ exp(A) x S(group, T),   P(j | T) = exp(B) / S(group, T),   S = sum of exp(B) over T.

It is the same probability, not an approximation, worked out from one number per large
zone (docs/two-zone.md).
"""

from __future__ import annotations

import contextlib
import warnings
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from . import no_alternative
from .data import factorise
from .errors import DataError
from .expression_values import Evaluator
from .kernels.engine_used import computed
from .kernels.when_to_use import pays
from .no_alternative import BlankUtilities, NoAlternative, blank_availability
from .random_draws import PARALLEL_PICK_MIN, StepStream, alt_keys, sample_rows, tally
from .shadow_prices import ShadowPrices
from .spec import SAMPLE_METHODS, ChoiceModel
from .spec_expressions import ALT, SKIM_NS, Expr, Ref, of_alternative
from .two_zone_skims import TwoZoneSkims

if TYPE_CHECKING:
    from .engine import CompiledModel

BLOCK_MB = 64  # working memory of one block of choosers who draw by large zones
SAMPLE_BLOCK_MB = 128  # the same when NumPy computes the utilities of every zone; also what a run keeps of them
SAMPLE_FUSED_ROWS = 1 << 15  # groups of like choosers the sample kernel draws for at a time: its memory is theirs
MOST_CORRECTION = 60.0  # the correction for a sample goes no higher, as in ActivitySim
# the sample model's rows kept from one chunk of choosers to the next (keeping_sample_rows)
_SAMPLE_ROWS: ContextVar[dict | None] = ContextVar("sample_rows", default=None)


@contextlib.contextmanager
def keeping_sample_rows():
    """Inside, a model run in chunks keeps the rows its sample model worked out: the
    probabilities of every zone for one group of like choosers (the same home zone and
    segment, say). A later chunk with choosers of that group draws from the row kept, so
    the sample model computes utilities for a group once in the run, not once in each chunk. Only for one
    model on one set of data and shadow prices; it keeps up to SAMPLE_BLOCK_MB."""
    token = _SAMPLE_ROWS.set({})
    try:
        yield
    finally:
        _SAMPLE_ROWS.reset(token)


@dataclass
class Split:
    """The sample model's terms as (coefficient key, data), and its availability: by
    large zone, and by small zone."""

    large: list[tuple[str | None, Expr]]
    small: list[tuple[str | None, Expr]]
    large_available: Expr | None
    small_available: Expr | None


def split(spec: ChoiceModel, skims: TwoZoneSkims) -> Split | str:
    """The sample model's terms by zone level, or why they can't be told apart."""

    def side(expr: Expr) -> str | None:
        large = [r for r in expr.refs if r.ns in SKIM_NS]
        small = [r for r in expr.refs if of_alternative(r, spec.od)]
        pairs = [r for r in large if r.skim in skims.small.pairs]
        if pairs:
            return f"{pairs[0]} is a skim between pairs of small zones"
        if large and small:
            return f"{expr.source!r} mixes {large[0]} with {small[0]}"
        return "small" if small else "large"

    alt = spec.alternatives[0]
    out = Split([], [], None, None)
    for t in alt.terms:
        s = side(t.expr)
        if s not in ("large", "small"):
            return str(s)
        (out.large if s == "large" else out.small).append((t.coef, t.expr))
    if alt.available is not None:
        s = side(alt.available)
        if s == "large":
            out.large_available = alt.available
        elif s == "small":
            out.small_available = alt.available
        else:
            return str(s)
    other = {r.ns for r in spec.requires()} & {"logsum"}
    return "it reads a logsum" if other else out


@dataclass
class Drawn:
    """The alternatives each chooser holds: one drawn several times has one column with its count, and a spare
    column has count 0."""

    at: np.ndarray | None  # (choosers, size) rows of the alternatives table, in its order; None: column j is row j
    counts: np.ndarray  # how many times each was drawn
    prob: np.ndarray  # its probability in the sample model
    to_fit: bool = False  # it has the observed alternative, to fit coefficients to
    stops: list[NoAlternative] = field(default_factory=list)  # of choosers left without a sample, when to_fit

    def take(self, rows: np.ndarray) -> Drawn:
        """The draws of these choosers (their positions)."""
        at = None if self.at is None else self.at[rows]
        return Drawn(at, self.counts[rows], self.prob[rows], self.to_fit)


def draw(
    main: Evaluator,
    sampler: CompiledModel,
    draws: StepStream,
    method: str | None = None,
    shadow: ShadowPrices | None = None,
    skip_stranded: bool = False,
    observed: np.ndarray | None = None,
) -> Drawn:
    """Each chooser of `main`, the model the sample is for, draws sample.size alternatives, with
    replacement, from the probabilities of `sampler`, its sample model, never more than there are alternatives.
    With sample.cap_at_available, never more than the alternatives the sample model
    makes available to them (ActivitySim drops zones with no size before it sets
    the sample size).

    With the poisson method each alternative is in the sample on its own draw, keyed
    by the chooser and the alternative, with the probability it had of being drawn at
    least once: q = 1 - (1 - prob) ** draws. Its count is then 1 and its probability q, so
    the correction is -log(q). A chooser left with an empty sample takes the
    alternatives the sample model likes best, as many as they would have drawn.

    method: how a spec whose sample: names none draws. shadow: prices the sample model draws with too, as in
    ActivitySim, whose sample spec carries the same shadow price terms.
    skip_stranded: choosers with nothing to draw from get an empty sample instead of stopping the draw.

    observed: the row of the alternatives table each chooser is known to have chosen, for a sample to fit
    coefficients to (`_with_observed`). It has sample.size draws with replacement, whatever the spec says of the way
    to draw: the correction for the observed alternative is that of such draws. With skip_stranded, a missing value in
    the sample model leaves a chooser with an empty sample too."""
    sampling = _Sampling(main, sampler, draws, method, shadow, skip_stranded, observed is not None)
    drawn = sampling.sample()
    # a chooser with nothing to draw from draws the first column, with probability 0: that is no draw
    drawn.counts = np.where(drawn.prob > 0, drawn.counts, 0)
    if observed is not None:
        drawn = _with_observed(main, sampler, observed, drawn)
        drawn.stops = sampling.stops
    return drawn


def _with_observed(main: Evaluator, sampler: CompiledModel, observed: np.ndarray, drawn: Drawn) -> Drawn:
    """The sample with the alternative each chooser was observed to choose, for a fit.

    The observed one is put in once more, whether it was drawn or not. The chance that a chooser who chose i has
    this sample is then in proportion to (times i is in it) / (probability of i), so with log of that added to the
    utilities (`BoundModel.sample_correction`) the choice among the sample tells the coefficients of the choice among
    them all. Put in only when it was not drawn, the ones drawn would count too little.

    One the sample model gives no chance stays out: no draw could have shown it beside another choice."""
    from .engine import BoundModel

    at, counts, prob = drawn.at, drawn.counts, drawn.prob
    assert at is not None
    hit = (at == observed[:, None]) & (counts > 0)
    extra, chance = np.zeros(main.n, np.int64), np.zeros(main.n)
    todo = np.flatnonzero(~hit.any(axis=1) & (counts > 0).any(axis=1))
    if len(todo):
        # its probability comes from that of one that was drawn: their ratio is exp of the difference in utility
        one = prob[todo].argmax(axis=1)
        rows = np.stack([at[todo, one], observed[todo]], axis=1)
        both = Drawn(rows, np.ones(rows.shape, np.int64), np.ones(rows.shape))  # as if certain: no correction
        bound = BoundModel(
            sampler, main.ctx, main.choosers[todo], main.unit, both, skip_stranded=True, past_blanks=True
        )
        U = bound.utilities()
        q = prob[todo, one] * np.exp(U[:, 1] - U[:, 0])
        chance[todo] = np.where(q > np.exp(-MOST_CORRECTION), q, 0.0)
        extra = (chance > 0).astype(np.int64)
    return Drawn(np.c_[at, observed], np.c_[counts + hit, extra], np.c_[prob, chance], to_fit=True)


@dataclass
class _Groups:
    """The choosers who get the same utilities from the sample model."""

    first: np.ndarray  # one chooser of each group
    order: np.ndarray  # the choosers, group by group
    ends: np.ndarray  # where each group starts in `order`, and the end of the last
    names: list[tuple] | None  # the values that name each group in any chunk of choosers; None when nothing does

    def members(self, lo: int, hi: int) -> tuple[np.ndarray, np.ndarray]:
        """The choosers of groups lo to hi, group by group, and where each group starts among them."""
        ends = self.ends[lo : hi + 1]
        return self.order[ends[0] : ends[-1]], ends - ends[0]

    def every(self, which: np.ndarray) -> np.ndarray:
        """The choosers of the groups with these numbers, in order."""
        return np.sort(np.concatenate([self.order[self.ends[g] : self.ends[g + 1]] for g in which]))


class _Sampling:
    """One call of `draw`: what its three ways share."""

    def __init__(
        self,
        main: Evaluator,
        sampler: CompiledModel,
        draws: StepStream,
        method: str | None,
        shadow: ShadowPrices | None,
        skip_stranded: bool,
        to_fit: bool,
    ):
        spec = main.spec.sample
        assert spec is not None
        self.main, self.sampler, self.draws, self.skip_stranded = main, sampler, draws, skip_stranded
        self.poisson = (spec.method or method or SAMPLE_METHODS[0]) == "poisson" and not to_fit
        self.most, self.cap = spec.size, spec.cap_at_available and not to_fit
        self.past_blanks = to_fit and skip_stranded
        self.stops: list[NoAlternative] = []  # those it went on past
        self.size = min(main.J, spec.size)
        # the prices, (segments, zones), and each chooser's row of them: no row of prices per chooser is held
        self.prices = None if shadow is None else (shadow.aligned(main.alt_ids), main.price_rows(shadow))

    def sample(self) -> Drawn:
        main, spec = self.main, self.sampler.spec
        if isinstance(main.ctx.skims, TwoZoneSkims) and main.spec.alternatives_from == main.ctx.zones:
            # a Poisson sample draws every zone on its own, so it computes utilities for every small zone
            parts = "a Poisson sample draws each zone on its own" if self.poisson else split(spec, main.ctx.skims)
            if isinstance(parts, Split):
                return self.by_large_zones(parts, main.ctx.skims)
            warnings.warn(
                f"{main.spec.name}: its sample model {spec.name} computes utilities for all {main.J} zones for every "
                f"chooser, not the large zones: {parts}",
                stacklevel=2,
            )
        groups = self.like_choosers()
        blocks = self.compiled(groups)
        if blocks is None:
            blocks = self.in_blocks(groups)
        width = max((part[1].shape[1] for part in blocks), default=self.size)
        shape = main.n, width
        out = np.zeros(shape, np.int64), np.zeros(shape, np.int64), np.zeros(shape)
        for rows, *block in blocks:
            for whole, part in zip(out, block, strict=True):
                whole[rows, : part.shape[1]] = part
        return Drawn(out[0], out[1], out[2])

    def stop(self, rows: np.ndarray, blank: np.ndarray, closed: np.ndarray, groups: _Groups | None, lo: int) -> None:
        """Stop for the choosers at `rows` (`blank` and `closed` are masks over them) whose utilities in the sample
        model are blank, or who have nothing to draw, unless those are skipped. groups: when each of the rows stands
        for a group of them, from group `lo`."""
        kind: type[NoAlternative]
        if no_alternative.BLANK_STOPS and blank.any():
            these, kind = blank, BlankUtilities
        elif closed.any() and not (self.skip_stranded or self.sampler.allow_stranded):
            these, kind = closed, NoAlternative
        else:
            return
        at, main = rows[these], self.main
        some = main.choosers[at[: no_alternative.STOP_ROWS]]
        error = self.sampler.stop_for(main.ctx, main.unit, main.ids[at], some, kind)
        self.go_past(error, at if groups is None else groups.every(lo + np.flatnonzero(these)))

    def go_past(self, error: DataError, rows: np.ndarray) -> None:
        """Raise the error, or leave the choosers at `rows` an empty sample when a missing value does not stop the
        draw."""
        if isinstance(error, NoAlternative):  # of every chooser, not of one for each group
            error = type(error)(error.model, error.unit, self.main.ids[rows], error.rows)
            if self.past_blanks and isinstance(error, BlankUtilities):
                self.stops.append(error)
                return
        raise error

    # ---- every zone, once for a group of like choosers ---------------------
    def like_choosers(self) -> _Groups:
        """The choosers with the same value of every chooser column the sample model reads (and the same shadow price
        segment). A sample model that reads a logsum or a timetable computes utilities for each chooser on their
        own, and its groups have no names."""
        main = self.main
        values = Evaluator(self.sampler, main.ctx, main.choosers, main.unit)
        if not np.array_equal(values.every_alt_id, main.alt_ids):
            raise DataError(f"{main.spec.name}: the sample model's alternatives differ from the model's")
        columns = [] if self.prices is None else [self.prices[1]]
        for ref in sorted(self.sampler.spec.requires(), key=str):
            if ref.ns in ("dest", "orig", ALT, *SKIM_NS):  # by zone, or by the origin and period od: names
                continue
            if ref.ns != "chooser" and ref.ns not in main.ctx.relations:
                every = np.arange(main.n)
                return _Groups(every, every, np.arange(main.n + 1), None)
            columns.append(np.asarray(values.resolve(ref, template=False)))
        code = np.zeros(main.n, dtype=np.int64)
        for column in columns:
            found, at = np.unique(column, return_inverse=True) if column.dtype.kind == "f" else factorise(column)
            code = np.unique(code * max(len(found), 1) + at.ravel(), return_inverse=True)[1].ravel()
        _, first, group = np.unique(code, return_index=True, return_inverse=True)
        names = list(zip(*[c[first].tolist() for c in columns], strict=True)) if columns else [()] * len(first)
        order = np.argsort(group.ravel(), kind="stable")
        return _Groups(first, order, np.searchsorted(group.ravel()[order], np.arange(len(first) + 1)), names)

    def compiled(self, groups: _Groups) -> list[tuple[np.ndarray, ...]] | None:
        """The sample, from the compiled kernel that computes the sample model over every zone and
        draws in the same pass (utility_numba.sample_kernel): for each block of groups of like
        choosers, (their rows, the zones drawn, how many times each and its probability). Nothing of size
        (choosers, zones) is held. None when the sample model has no such kernel, there are too few cells
        to pay, or the data has none (`in_blocks` then computes it, which tells the run why)."""
        main, sampler, cells = self.main, self.sampler, len(groups.first) * self.main.J
        if not sampler.worth_a_kernel(cells):
            return None
        sampler.check_data(main.ctx, main.choosers)
        keys = alt_keys(main.alt_ids)
        blocks: list[tuple[np.ndarray, ...]] = []
        for lo in range(0, len(groups.first), SAMPLE_FUSED_ROWS):
            one = groups.first[lo : lo + SAMPLE_FUSED_ROWS]
            values = Evaluator(sampler, main.ctx, main.choosers[one], main.unit)
            values.warm_skims()
            blank = np.zeros(len(one), bool)
            if (error := blank_availability(values.take(slice(None)))) is not None:  # its columns are not kept
                blank = np.isin(values.ids, error.ids)
                self.go_past(error, groups.every(lo + np.flatnonzero(blank)))
            found = sampler.kernel_inputs("sample", values, report=False)
            if found is None:
                return None
            from .kernels.utility_numba import PoissonDraws  # only now: Numba is loaded for a kernel alone

            _, run, inputs = found
            rows, starts = groups.members(lo, lo + len(one))
            ids = main.ids[rows]
            navail, at, counts, prob = run(
                inputs,
                starts,
                PoissonDraws(ids, keys, self.draws.key) if self.poisson else self.draws.uniform(ids, self.size),
                self.cap,
                self.most,
                None if self.prices is None else (self.prices[0], self.prices[1][one]),
            )
            # the kernel counts -1 for a chooser with a blank or infinite utility, and 0 for one with nothing
            # available, or nothing with a utility above -inf
            self.stop(one, (navail < 0) & ~blank, (navail == 0) & ~blank, groups, lo)
            prob[np.repeat(blank | (navail < 0), np.diff(starts))] = 0.0  # those it went on past draw nothing
            blocks.append((rows, at, counts, prob))
        computed(sampler.spec.name, cells, kernel=True)
        return blocks

    def in_blocks(self, groups: _Groups) -> list[tuple[np.ndarray, ...]]:
        """The sample as `compiled` gives it, from a bind of the sample model for a block of groups at a time."""
        main, sampler, J = self.main, self.sampler, self.main.J
        kept, room = _SAMPLE_ROWS.get(), int(SAMPLE_BLOCK_MB * 2**20 // (8 * J))  # rows the run may keep
        if kept is None or groups.names is None:
            kept, room = {}, 0
        # named with the sample model too: a logsum model inside may draw a sample of its own
        names = [(id(sampler), *name) for name in groups.names or [()] * len(groups.first)]
        step = max(int(SAMPLE_BLOCK_MB * 2**20 // (8 * 10 * J)), 1)
        blocks: list[tuple[np.ndarray, ...]] = []
        for lo in range(0, len(groups.first), step):
            one = groups.first[lo : lo + step]
            Q, k = np.empty((len(one), J)), np.empty(len(one), dtype=np.int64)
            new = []
            for i, name in enumerate(names[lo : lo + step]):
                if name in kept:
                    Q[i], k[i] = kept[name]
                else:
                    new.append(i)
            if new:
                Q[new], k[new] = self.probabilities(groups, lo + np.array(new))
                for i in new[: max(room - len(kept), 0)]:
                    kept[names[lo + i]] = (Q[i].copy(), int(k[i]))
            rows, starts = groups.members(lo, lo + len(one))
            mine = np.repeat(np.arange(len(one)), np.diff(starts))
            if not self.poisson:
                uniform = self.draws.uniform(main.ids[rows], self.size)
                blocks.append((rows, *sample_rows(Q, mine, uniform, k[mine])))
                continue
            for b in range(0, len(rows), step):  # one number per chooser and zone: a block of choosers
                r, g = rows[b : b + step], mine[b : b + step]
                take, q = self.poisson_draws(Q[g], k[g], main.ids[r])
                at_row, zone = np.nonzero(take)
                place = np.arange(len(zone)) - np.searchsorted(at_row, np.arange(len(r)))[at_row]
                shape = len(r), int(np.max(place, initial=0)) + 1
                za, zc, zq = np.zeros(shape, np.int64), np.zeros(shape, np.int64), np.zeros(shape)
                za[at_row, place], zc[at_row, place], zq[at_row, place] = zone, 1, q[at_row, zone]
                blocks.append((r, za, zc, zq))
        return blocks

    def probabilities(self, groups: _Groups, which: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(the sample model's probability of every zone, how many draws) for the groups with these numbers."""
        main, choosers = self.main, groups.first[which]
        try:
            bound = self.sampler.bind(
                main.ctx,
                main.choosers[choosers],
                apply_filter=False,
                unit=main.unit,
                terms=False,
                skip_stranded=self.skip_stranded,  # they get an empty sample, and the model's own bind says so
            )
        except NoAlternative as exc:
            self.go_past(exc, groups.every(which[np.isin(main.ids[choosers], exc.ids)]))
            raise
        for error in bound.stops:
            if isinstance(error, BlankUtilities):
                self.go_past(error, groups.every(which[np.isin(bound.ids, error.ids)]))
        count = bound.avail.sum(axis=1) if self.cap else np.full(bound.n, main.J)  # none: one draw, of nothing
        if self.prices is not None:  # the model's prices, by its own segments
            values, segment = self.prices
            bound = bound.priced(values[segment[choosers]])
        P = bound.probabilities()
        P[bound.blank] = 0.0
        return P, np.clip(count, 1, self.most)

    def poisson_draws(self, Q: np.ndarray, k: np.ndarray, ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(whether each alternative is in each chooser's Poisson sample, 0 or 1; its probability of that), for the
        probability Q of a draw and k draws."""
        keys, draws = alt_keys(self.main.alt_ids), self.draws
        if pays(Q.size, PARALLEL_PICK_MIN):  # compiled, on all cores: the same draws without (n, J) temporaries
            from .kernels import explicit_error_terms

            take, q = np.empty(Q.shape, dtype=np.int64), np.empty(Q.shape)
            Q64 = np.ascontiguousarray(Q, dtype=np.float64)
            flags = np.empty(len(Q), dtype=np.uint8)
            explicit_error_terms.poisson_take(
                Q64, np.asarray(k, dtype=np.int64), np.asarray(ids).astype(np.uint64), keys, draws.key, take, q, flags
            )
            empty = np.flatnonzero(flags)
        else:
            with np.errstate(divide="ignore"):  # Q of 1: log(0), and q comes out 1
                q = -np.expm1(k[:, None] * np.log1p(-np.minimum(Q, 1.0)))  # 1 - (1 - Q) ** k; exact for small Q
            q = np.where(Q >= 1.0, 1.0, q)
            take = (draws.uniform(ids, keys) < q).astype(np.int64)
            empty = np.flatnonzero(~take.any(axis=1) & (Q > 0).any(axis=1))
        if len(empty):  # rare: no draw passed. Take the k most likely, as if they were certain
            order = np.argsort(-Q[empty], axis=1, kind="stable")
            top = np.arange(Q.shape[1]) < k[empty, None]
            top &= np.take_along_axis(Q[empty], order, axis=1) > 0
            fallback = np.zeros(top.shape, dtype=bool)
            np.put_along_axis(fallback, order, top, axis=1)
            take[empty] = fallback
            q[empty] = np.where(fallback, 1.0, q[empty])
        return take, q

    # ---- by large zones -----------------------------------------------------
    def by_large_zones(self, parts: Split, skims: TwoZoneSkims) -> Drawn:
        main = self.main
        at_large = skims.large_at[skims.positions(main.alt_ids)]
        _, first, inverse = np.unique(at_large, return_index=True, return_inverse=True)
        rank = np.argsort(np.argsort(first))[inverse.ravel()]  # large zones in the order the table meets them
        order = np.argsort(rank, kind="stable")
        first = np.sort(first)  # a small zone of each large one: all read the same large-zone skims
        starts = np.searchsorted(rank[order], np.arange(len(first) + 1))
        step = max(int(BLOCK_MB * 2**20 // (8 * 6 * len(first))), 1)
        out = [np.empty((main.n, self.size), t) for t in (np.int64, np.int64, np.float64)]
        for lo in range(0, main.n, step):
            rows = slice(lo, min(lo + step, main.n))
            A, B, group, open_large, seats, top = self.level_utilities(parts, rows, first, order, starts)
            blank = ~(top < np.inf)
            self.stop(np.arange(main.n)[rows], blank, np.isneginf(top), None, lo)
            A[blank], open_large[blank] = -np.inf, False  # those it went on past draw nothing
            count = np.einsum(
                "nt,nt->n", open_large, np.add.reduceat(seats, starts[:-1], axis=1)[group], dtype=np.int64
            )
            drawn = np.where(count > 0, count if self.cap else main.J, 1).clip(max=self.size)
            found = _pick(A, B, group, starts, self.draws.uniform(main.ids[rows], self.size))
            for a, b in zip(out, tally(order[found[0]], found[1], drawn, main.J), strict=True):
                a[rows] = b
        return Drawn(out[0], out[1], out[2])

    def level_utilities(
        self, parts: Split, rows: slice, first: np.ndarray, order: np.ndarray, starts: np.ndarray
    ) -> tuple[np.ndarray, ...]:
        """(A by chooser and large zone, B by group and small zone in `order`, each chooser's
        group, the large zones available to each chooser, the small ones to each group, each chooser's largest
        utility before the prices); -inf where unavailable."""
        main, sampler = self.main, self.sampler

        def total(values: Evaluator, terms: list, available: Expr | None) -> tuple[np.ndarray, np.ndarray]:
            U = np.zeros((values.n, values.J))
            for coef, expr in terms:
                x = np.asarray(values.eval(expr.tree, True), dtype=float)
                U += x if coef is None else x * values.coef(coef)[:, None]
            ok = np.ones(U.shape, dtype=bool)
            if available is not None:
                error = blank_availability(values)
                if error is not None and not self.past_blanks:
                    raise error
                ok &= np.asarray(values.eval(available.tree, True), dtype=bool)
                if error is not None:  # `stop` names it
                    blank = np.isin(values.ids, error.ids)
                    U[blank], ok[blank] = np.nan, True
            return np.where(ok, U, -np.inf), ok

        choosers = main.choosers[rows]
        by_large = Evaluator(sampler, main.ctx, choosers, main.unit, drawn=first)
        with np.errstate(invalid="ignore", divide="ignore"):
            A, open_large = total(by_large, parts.large, parts.large_available)
        # the choosers who share every value the small-zone terms read get the same utilities for every zone
        refs: set[Ref] = set()
        for coef, expr in parts.small:
            refs |= expr.refs | (sampler.spec.effective[coef].refs if coef is not None else frozenset())
        refs |= parts.small_available.refs if parts.small_available is not None else frozenset()
        codes = [by_large.factor(r)[1] for r in sorted(refs, key=str) if not of_alternative(r, sampler.spec.od)]
        if self.prices is not None:
            codes.append(self.prices[1][rows])
        codes.append(np.zeros(choosers.height, np.int64))
        _, one, group = np.unique(np.stack(codes, axis=1), axis=0, return_index=True, return_inverse=True)
        by_small = Evaluator(sampler, main.ctx, choosers[one], main.unit)
        with np.errstate(invalid="ignore", divide="ignore"):
            B, seats = (a[:, order] for a in total(by_small, parts.small, parts.small_available))
        group = group.ravel()
        with np.errstate(invalid="ignore"):
            U = A + np.maximum.reduceat(B, starts[:-1], axis=1)[group]  # of the best small zone in each large one
        top = U.max(axis=1)
        if not (top < np.inf).all():  # a blank in one level is none where the other closes the zone
            shut = ~(open_large & np.logical_or.reduceat(seats, starts[:-1], axis=1)[group])
            top = np.where(shut, -np.inf, U).max(axis=1)
            A[shut], B[~(B < np.inf)] = -np.inf, -np.inf
        if self.prices is not None:
            values, segment = self.prices
            B = B + values[:, order][segment[rows][one]]
        return A, B, group, open_large, seats, top


def _first_above(c: np.ndarray, row: np.ndarray, lo: np.ndarray, hi: np.ndarray, x: np.ndarray) -> np.ndarray:
    """The first column in [lo, hi) of c[row], which rises along it, with a value above x."""
    while (looking := lo < hi).any():
        mid = (lo + hi) >> 1
        up = c[row, np.minimum(mid, c.shape[1] - 1)] > x
        lo, hi = np.where(looking & ~up, mid + 1, lo), np.where(looking & up, mid, hi)
    return lo


def _pick(A, B, group, starts, U) -> tuple[np.ndarray, np.ndarray]:
    """Each draw's small zone, as a column of B, and that zone's probability. A draw
    picks the large zone, and what is left of it picks the small zone inside."""
    width = np.diff(starts)
    top = np.maximum.reduceat(B, starts[:-1], axis=1)
    shift = np.where(np.isfinite(top), top, 0.0)
    E = np.exp(B - np.repeat(shift, width, axis=1))
    S = np.add.reduceat(E, starts[:-1], axis=1)
    with np.errstate(divide="ignore"):
        V = A + (shift + np.log(S))[group]
    best = V.max(axis=1, keepdims=True)
    P = np.exp(V - np.where(np.isfinite(best), best, 0.0))
    within = np.concatenate([np.zeros((len(E), 1)), np.cumsum(E, axis=1)], axis=1)
    across = np.concatenate([np.zeros((len(P), 1)), np.cumsum(P, axis=1)], axis=1)
    total = across[:, -1]

    n, T = P.shape
    row = np.broadcast_to(np.arange(n)[:, None], U.shape)
    none = total == 0  # nothing available: the first column, as one zone level draws
    x = np.minimum(U * total[:, None], np.nextafter(total, 0.0)[:, None])
    t = _first_above(across, row, np.ones(U.shape, np.int64), np.full(U.shape, T + 1), x) - 1
    t[none] = 0
    g = np.broadcast_to(group[:, None], U.shape)
    before, s = within[g, starts[t]], S[g, t]
    with np.errstate(divide="ignore", invalid="ignore"):
        left = np.where(none[:, None], 0.0, (x - across[row, t]) / P[row, t])
        y = np.minimum(before + left * s, np.nextafter(within[g, starts[t + 1]], -np.inf))
        j = _first_above(within, g, starts[t] + 1, starts[t + 1] + 1, np.maximum(y, before)) - 1
        j = np.minimum(j, len(B[0]) - 1)
        prob = np.where(none[:, None], 0.0, P[row, t] / total[:, None] * E[g, j] / s)
    j[none] = 0
    return j, prob
