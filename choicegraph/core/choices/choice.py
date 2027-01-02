"""Running choice models on prepared choosers: the choices, how they are drawn, and their reasons.

`run_prepared` runs any spec the engine reads, named alternatives or the rows of a table, a chunk of choosers at a time
(core.choices.chunks). A choice among entities (core.choices.entity_choice) draws and explains its choices with the same
functions. A micro run draws with keyed random streams; a fractional run gives each alternative its probability.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from ...data import RowIndex
from ...destination_sampling import keeping_sample_rows
from ...engine import BoundModel, CompiledModel
from ...expression_values import Evaluator, has_zone
from ...kept_logsums import KeptLogsums
from ...large_skims import Ends, Find, gathering
from ...no_alternative import BlankUtilities
from ...random_draws import RandomStreams, pick
from ...spec_expressions import Ref
from ..reporting.progress import counted
from .chunks import Prepare, chunk_slices, chunked, opened, skims_held
from .entity_shadow_prices import CapacityResult
from .reasons import keep_mask
from .skip_households import SKIPPER, skip_choosers


# ================================================================ results
@dataclass(frozen=True)
class ChoiceSummary:
    """What Project.results keeps of a step once its rows are logged: the parts that are small
    (shadow prices, capacity, one value per alternative) and how many rows there were. The rows
    themselves are in the choice log: project.log.choices(model)."""

    model: str
    chooser: str
    kind: str
    rows: int
    labels: list | None = None
    alternatives: str | None = None
    capacity: CapacityResult | None = None
    alt_ids: np.ndarray | None = None
    shadow: pl.DataFrame | None = None


@dataclass
class ChoiceResult:
    model: str
    chooser: str
    keys: np.ndarray  # one per logged row
    options: np.ndarray  # option index (named) or alternative entity key
    prob: np.ndarray
    logsum: np.ndarray
    weight: np.ndarray  # micro: chooser weight; fractional: weight x prob
    kind: str
    labels: list | None = None
    alternatives: str | None = None
    reasons: pl.DataFrame | None = None  # None: this kind of model records none; empty: save: reasons: kept none
    capacity: CapacityResult | None = None
    alt_ids: np.ndarray | None = None
    groups: pl.DataFrame | None = None  # a model that chooses for groups: each group's pick
    shadow: pl.DataFrame | None = None  # shadow pricing: segment, zone, target, modelled, value, iterations, converged
    margin: np.ndarray | None = None  # method: eet: how far ahead of the runner-up each choice came
    kept: pl.DataFrame | None = None  # run_prepared(keep=...): the key and the named chooser columns, one row per key
    rounds: int | None = (
        None  # a model that chooses in rounds: which round each chooser was in (core.world.choice_log.round_mark)
    )
    read: pl.DataFrame | None = None  # and the numbers it read that a later step writes again: the key and the columns

    @classmethod
    def empty(cls, model: str, chooser: str, kind: str = "micro", **fields: Any) -> ChoiceResult:
        """The result of a model that nobody chose in."""
        ids, values = np.empty(0, np.int64), np.empty(0)
        return cls(model, chooser, ids, ids, values, values, values, kind, **fields)

    @classmethod
    def joined(cls, parts: list[ChoiceResult]) -> ChoiceResult:
        """The choices of one model's chunks or rounds as one result (same alternatives in every part)."""
        first = parts[0]
        if len(parts) == 1:
            return first
        rows = lambda name: np.concatenate([getattr(p, name) for p in parts])
        reasons = [p.reasons for p in parts if p.reasons is not None]
        kept = [p.kept for p in parts if p.kept is not None]
        groups = [p.groups for p in parts if p.groups is not None]
        return cls(
            first.model,
            first.chooser,
            rows("keys"),
            rows("options"),
            rows("prob"),
            rows("logsum"),
            rows("weight"),
            first.kind,
            labels=first.labels,
            alternatives=first.alternatives,
            reasons=pl.concat(reasons) if reasons else None,
            alt_ids=first.alt_ids,
            margin=rows("margin") if all(p.margin is not None for p in parts) else None,
            kept=pl.concat(kept) if kept else None,
            groups=pl.concat(groups) if groups else None,
        )

    def after(self, first: ChoiceResult | None) -> ChoiceResult:
        """This chunk's result, holding the alternatives of the `first` chunk in place of its own copy: a step can have
        thousands of chunks, and a region tens of thousands of zones."""
        if first is not None:
            self.alt_ids, self.labels = first.alt_ids, first.labels
        return self

    def summary(self) -> ChoiceSummary:
        """The part Project.results keeps after the rows are logged."""
        return ChoiceSummary(
            model=self.model,
            chooser=self.chooser,
            kind=self.kind,
            rows=len(self.keys),
            labels=self.labels,
            alternatives=self.alternatives,
            capacity=self.capacity,
            alt_ids=self.alt_ids,
            shadow=self.shadow,
        )

    def frame(self) -> pl.DataFrame:
        opt = (
            pl.Series(self.labels, dtype=pl.String).gather(self.options)
            if self.labels is not None
            else pl.Series(self.options)
        )
        return pl.DataFrame(
            {"key": self.keys, "option": opt, "prob": self.prob, "logsum": self.logsum, "weight": self.weight}
        )


# a reason smaller than this is round-off, not a term at work
NOTHING = 1e-12


def _reasons(bound: BoundModel, P, rows, cols, extra: dict | None = None) -> pl.DataFrame:
    """Per logged row, each term's value at the option minus its expected value.
    Only the choosers in rows are summed over, so a sampled log costs a sample's work.
    A term that adds nothing to a row is left out of it, whatever it does in other rows,
    so the rows do not depend on which choosers run together (chunked).
    extra: what was added to the bound model's utilities, by the name it goes by: (values, whether each is
    an alternative's)."""
    fixed, own = _apart(bound)
    fixed_name = _fixed_name(bound.compiled)
    cols_out = bound.contrasts(P, rows, cols)
    if fixed is not None and np.any(fixed):
        need, inv = np.unique(rows, return_inverse=True)
        Pn = P[need]
        cols_out[fixed_name] = fixed[rows, cols] - np.einsum("nj,nj->n", np.where(Pn > 0, fixed[need], 0), Pn)[inv]
    for n, (vals, by_alt) in {**own, **(extra or {})}.items():  # e.g. the capacity constant, or shadow prices
        if by_alt and np.ndim(vals) == 2:  # per chooser and alternative
            v = vals[rows, cols] - np.einsum("nj,nj->n", P[rows], vals[rows])
        else:
            v = vals[cols] - P[rows] @ vals if by_alt else vals
        cols_out[n] = cols_out.get(n, 0) + v
    # round-off (1e-17 where the sum runs in another order) adds nothing either
    found = [(np.flatnonzero(np.abs(v) > NOTHING), v) for v in cols_out.values()]
    # a chooser with one alternative has zeros only: it keeps one, so it counts as explained
    bare = np.ones(len(rows), dtype=bool)
    for at_, _ in found:
        bare[at_] = False
    found.append((np.flatnonzero(bare), np.zeros(len(rows))))
    names = bound.compiled.coef_names  # the first term names a bare row, whichever terms the chunk has
    terms = [*cols_out, names[0] if names else fixed_name]
    return pl.DataFrame(
        {
            "row": np.concatenate([at_ for at_, _ in found]),
            # gathered from the few names: string views share one buffer, where a numpy
            # string array would hold n copies at the longest name's width
            "term": pl.Series(terms, dtype=pl.String).gather(
                np.repeat(np.arange(len(terms)), [len(at_) for at_, _ in found])
            ),
            "value": np.concatenate([v[at_] for at_, v in found]),
        }
    )


def _apart(bound: BoundModel) -> tuple[Any, dict]:
    """(the utility's own terms without a coefficient, the reasons that go by a name of their own): the correction
    of a sample and the shadow prices."""
    fixed, extra = bound.fixed, {}
    if bound.corrected:
        correction = bound.sample_correction()
        fixed, extra["sample_correction"] = fixed - correction, (correction, True)
    if bound._sp_term is not None:
        extra[bound.beside or "shadow_price"] = (np.where(np.isfinite(bound._sp_term), bound._sp_term, 0.0), True)
    return fixed, extra


def reasons_of(bound, choices: pl.DataFrame) -> pl.DataFrame:
    """key, option, term, value: the reasons of these logged choices (key, option), as a run that keeps them logs
    them, for the choosers `bound` holds."""
    ids = bound.ids.astype(np.int64)
    here = choices.join(
        pl.DataFrame({"key": ids, "__row": np.arange(len(ids))}), on="key", how="inner", maintain_order="left"
    )
    rows, option = here["__row"].to_numpy(), here["option"].to_numpy()
    values = bound.option_values()
    is_it = (values[rows] if values.ndim == 2 else values[None, :]) == option[:, None]
    has = is_it.any(axis=1)  # an option the model does not have now is left out
    here, rows, cols = here.filter(pl.Series(has)), rows[has], is_it[has].argmax(axis=1)
    if not len(rows):
        return pl.DataFrame(schema={"key": pl.Int64, "option": pl.Int64, "term": pl.String, "value": pl.Float64})
    P, _ = bound.probabilities_and_logsums()
    r = _reasons(bound, P, rows, cols)
    at = r["row"].to_numpy()
    return pl.DataFrame({"key": here["key"].gather(at), "option": here["option"].gather(at)}).with_columns(
        r["term"], r["value"]
    )


def _fixed_name(compiled: CompiledModel) -> str:
    """What reasons call the terms without a coefficient: the term as the spec writes it,
    such as a zone size log(1 + p.size * dest.jobs), when the alternatives have the same one."""
    found = {t.source for a in compiled.spec.alternatives for t in a.terms if t.coef is None} - {"0"}
    return found.pop() if len(found) == 1 else "terms without a coefficient"


def weights_of(bound: BoundModel) -> np.ndarray:
    """The weight of each chooser of a bound model: 1 where their table has no weight column."""
    choosers = bound.choosers
    return choosers["weight"].to_numpy().astype(float) if "weight" in choosers.columns else np.ones(bound.n)


def _draw(P: np.ndarray, keys: np.ndarray, streams: RandomStreams, model: str) -> np.ndarray:
    return pick(P, streams.step(model).uniform(keys)[:, 0])


# How micro choices are drawn (project.yaml method:), set by the project around each model step.
METHODS = ("monte_carlo", "eet")
METHOD: ContextVar[str] = ContextVar("method", default="eet")


@contextmanager
def choosing(method: str) -> Iterator[None]:
    """Model steps inside draw their micro choices with `method`."""
    token = METHOD.set(method)
    try:
        yield
    finally:
        METHOD.reset(token)


@dataclass
class Tap:
    """A call (core.steps.call_with_rounds) looking over a model step's shoulder as it runs.

    see(bound) is given the BoundModel of every chooser group a model computes utilities for (a round, a chunk of
    one), before anything is drawn; a kind that binds a model of its own hands over that one. logged, a table of key
    and option, makes micro choices come out as those the log holds in place of a draw (a finished run's choices, so the
    rounds after them see what the run saw); a chooser it has no row for is drawn as usual. without(ids) is given the
    choosers that no alternative is open to, where they make no choice (allow_zero_probs) and so are not in `bound`."""

    see: Callable[[Any], None] | None = None
    logged: pl.DataFrame | None = None
    without: Callable[[np.ndarray], None] | None = None


TAP: ContextVar[Tap | None] = ContextVar("tap", default=None)


@contextmanager
def tapping(tap: Tap) -> Iterator[None]:
    """Model steps run inside are seen by `tap`."""
    token = TAP.set(tap)
    try:
        yield
    finally:
        TAP.reset(token)


def _logged_positions(tap: Tap, ids: np.ndarray, option_values: np.ndarray) -> np.ndarray | None:
    """The column of option_values each chooser's logged option is, -1 where the log has none or the chooser's
    alternatives do not hold it."""
    if tap.logged is None or not len(ids):
        return None
    logged = tap.logged["option"].to_numpy()
    row = RowIndex(tap.logged["key"].to_numpy()).find(ids)
    if option_values.ndim == 1:
        column = RowIndex(option_values).find(logged)
        return np.append(column, -1)[row]  # row -1, a chooser with no logged choice, is the one at the end
    if not len(logged):
        return np.full(len(ids), -1)
    found = (option_values == logged[row][:, None]) & (row >= 0)[:, None]  # alternatives of the chooser's own
    return np.where(found.any(axis=1), found.argmax(axis=1), -1)


def choices_from(
    bound: BoundModel,
    P: np.ndarray,
    LS: np.ndarray,
    *,
    kind: str,
    streams: RandomStreams,
    option_values: np.ndarray,
    errors: Callable,
    extra: dict | None = None,
    redraw: Callable | None = None,
    stream: str | None = None,
    **fields: Any,
) -> ChoiceResult:
    """The bound choosers' choices from their probabilities P and logsums LS, drawn (micro) or not (fractional).
    option_values: what each alternative is logged as, (alternatives,) or (choosers, alternatives).
    errors: (stream, rows) -> (columns, margins), the model's pick with explicit error
    terms for those rows (all of them when rows is None). It is used for a micro choice
    under method: eet. redraw(again, choices, ids, P) -> choices lets a kind draw some
    choices again: again(name, rows) gives those rows' choices from the stream `name`,
    by the method in use; P is the choice probabilities, for what is available.
    stream: where the draws come from (the model's name when None). extra: see _reasons.
    fields: what else the ChoiceResult says."""
    model, chooser = bound.spec.name, bound.spec.choosers
    ids, w = bound.ids.astype(np.int64), weights_of(bound)
    margin = None
    if kind == "micro":
        eet = METHOD.get() == "eet"
        tap = TAP.get()
        forced = None if tap is None else _logged_positions(tap, ids, option_values)
        if forced is not None:  # the run's own choices, as a call on a finished run replays it
            j = forced
            if (forced < 0).any():  # no logged choice: drawn, as the run would
                j = np.where(forced < 0, _draw(P, ids, streams, stream or model), forced)
        elif eet:
            j, margin = errors(streams.step(model), None)  # one stream, whatever the iteration
        else:
            j = _draw(P, ids, streams, stream or model)
        if redraw is not None:  # a kind draws some choices again (participation retries)

            def again(name: str, rows: np.ndarray) -> np.ndarray:
                draws = streams.step(name)
                if not eet:
                    return pick(P[rows], draws.uniform(ids[rows])[:, 0])
                assert margin is not None
                picked, margin[rows] = errors(draws, rows)
                return picked

            j = redraw(again, j, ids, P)
        rows = np.arange(len(ids))
        weight = w
    elif kind == "fractional":
        rows, j = np.nonzero(P > 0)
        weight = w[rows] * P[rows, j]
    else:
        raise ValueError("mode must be 'micro' or 'fractional'")
    keep = keep_mask(chooser, ids[rows])  # whose reasons the log keeps (save: reasons:)
    rr, jr = (rows, j) if keep is None else (rows[keep], j[keep])
    # (choosers, columns) when each chooser holds alternatives of their own (two zone levels)
    value = lambda r, c: option_values[c] if option_values.ndim == 1 else option_values[r, c]
    r = _reasons(bound, P, rr, jr, extra)
    reasons = r.with_columns(
        key=pl.Series(ids[rr]).gather(r["row"]), option=pl.Series(value(rr, jr)).gather(r["row"])
    ).drop("row")
    return ChoiceResult(
        model,
        chooser,
        ids[rows],
        value(rows, j),
        P[rows, j],
        LS[rows],
        weight,
        kind,
        reasons=reasons,
        margin=margin,
        **fields,
    )


def combine(parts: list[ChoiceResult], spec, labels=None, alternatives=None) -> ChoiceResult:
    """One model's choices made in parts (chunks of its choosers, or rounds) as one result: every part chose among
    the same alternatives. No parts: a result with no choices, of `labels` or `alternatives`."""
    if not parts:
        return ChoiceResult.empty(spec.name, spec.choosers, labels=labels, alternatives=alternatives)
    return ChoiceResult.joined(parts)


def _stream(compiled: CompiledModel, streams: RandomStreams, kind: str, stream: str | None) -> tuple[bool, str, Any]:
    """(with error terms, the name the draws come from, the sample's draws or None) of a run of the model."""
    # with error terms every run of the model draws from one stream, so a chooser
    # keeps their sample and their errors from one shadow price iteration to the next
    eet = METHOD.get() == "eet" and kind == "micro"
    sname = compiled.spec.name if eet else stream or compiled.spec.name
    sampled = getattr(compiled.spec, "sample", None)
    return eet, sname, streams.step(f"{sname}.sample") if sampled else None


def _run_chunk(
    compiled: CompiledModel,
    ctx,
    choosers: pl.DataFrame,
    *,
    streams: RandomStreams,
    kind: str,
    entity: str | None,
    redraw: Callable | None,
    stream: str,
    **bind,
) -> ChoiceResult:
    """run_prepared for one chunk of prepared choosers. bind: what the model is bound with (engine.CompiledModel.bind)."""
    id_column = ctx.id_column(compiled.spec.choosers)
    zero = compiled.spec.allow_zero_probs  # stranded choosers make no choice and are left out
    skips = zero or SKIPPER.get() is not None  # skip_failed_households is on

    def bound_to(rows: pl.DataFrame) -> BoundModel:
        # a chunk none of whose choosers has reasons kept asks for no term values, so a model over an
        # alternatives table computes its utilities in a compiled kernel (keep_mask is None outside a project: all kept)
        keep = keep_mask(compiled.spec.choosers, rows[id_column].to_numpy())
        return compiled.bind(ctx, rows, terms=keep is None or bool(keep.any()), skip_stranded=skips, **bind)

    tap = TAP.get()
    bound = bound_to(choosers)
    while bound.stranded_error is not None:  # their households are skipped: the rest choose as they would have
        if zero and not isinstance(bound.stranded_error, BlankUtilities):
            if tap is not None and tap.without is not None:
                tap.without(np.asarray(bound.stranded_error.ids))
            choosers = _without(choosers, id_column, bound.stranded_error.ids)
        else:
            choosers = skip_choosers(choosers, id_column, bound.stranded_error)
        bound = bound_to(choosers)  # again, for the other kind of stop (no alternative, blank utilities)
    if tap is not None and tap.see is not None:
        tap.see(bound)
    P, LS = bound.probabilities_and_logsums()
    if entity is not None:
        options = bound.alt_ids.astype(np.int64)
        fields = {"alternatives": entity, "alt_ids": bound.every_alt_id.astype(np.int64)}
    else:
        options = np.arange(bound.J)
        fields = {"labels": [str(a) for a in bound.alt_names]}
    return choices_from(
        bound,
        P,
        LS,
        kind=kind,
        streams=streams,
        option_values=options,
        errors=bound.pick_with_errors,
        redraw=redraw,
        stream=stream,
        **fields,
    )


def _without(choosers: pl.DataFrame, id_column: str, ids) -> pl.DataFrame:
    """The choosers except those (allow_zero_probs: they make no choice)."""
    return choosers.filter(~pl.col(id_column).is_in(pl.Series(ids).implode()))


def trip_ends(chooses: CompiledModel, chunks: Callable[[], Iterable[pl.DataFrame]], prepare: Prepare) -> Find:
    """What the choosers of the chunks go between by the od: of the model that `chooses`, or of one whose logsum it reads,
    which is worked out for every period."""

    def of(part: pl.DataFrame, model: CompiledModel, unit: str | None, keys: Collection[str]) -> Ends | None:
        choosers, ctx = prepare(part)
        ends = (model.spec.od.get(end) for end in ("orig", "dest"))
        if any(isinstance(end, Ref) and end.ns == "chooser" and end.name not in choosers.columns for end in ends):
            return None  # the model that chooses gives the zone, as of a sample
        if chooses.spec.filter is not None and choosers.height:
            choosers = choosers.filter(pl.Series(chooses.keeps(ctx, choosers)))
        if not choosers.height:
            return Ends(np.empty(0, np.int64), np.empty(0, np.int64))
        at = Evaluator(model, ctx, choosers, unit)
        zones = [np.asarray(at.od(end)) for end in ("orig", "dest")]
        there = has_zone(zones[0]) & has_zone(zones[1])
        orig, dest = (ctx.skims.positions(z[there].astype(np.int64)) for z in zones)
        if model is not chooses:
            return Ends(orig, dest)

        def label(key: str) -> np.ndarray:
            groups = at.od(key) if key in keys else None
            return np.full(len(orig), "") if groups is None else groups.labels[groups.codes[there]].astype(str)

        return Ends(orig, dest, (label("period"), label("back_period")))

    def ends(model: CompiledModel, unit: str | None, keys: Collection[str]) -> list[Ends]:
        found = []
        with opened():
            for part in chunks():
                if (one := of(part, model, unit, keys)) is None:
                    return []
                found.append(one)
        return found

    return ends


@opened()
def run_prepared(
    compiled: CompiledModel,
    prepare: Prepare,
    rows: pl.DataFrame,
    *,
    streams: RandomStreams,
    kind: str = "micro",
    keep: Sequence[str] = (),
    entity: str | None = None,
    redraw: Callable | None = None,
    together: str | None = None,
    shadow=None,
    stream: str | None = None,
    kept: KeptLogsums | None = None,
) -> ChoiceResult:
    """The choices of a model with named alternatives (any spec the engine reads), over chooser rows that
    are prepared one chunk at a time: each chunk (one that fits the step's chunk_mb) is sliced,
    prepared (`prepare(rows) -> (choosers, context)`), bound and chosen, and what leaves a chunk is
    its choices and the columns in `keep` (prepare: columns too), so nothing the size of the whole
    table is made. Every draw is keyed by chooser, so the choices are the same for any chunk size.
    `result.kept` holds the key and the `keep` columns of the rows that were chosen for.

    entity names the table a destination model's alternatives come from
    (alternatives_from: zones). The choice is then logged as that entity's key,
    like a choice among entities, so a step can move each chooser with link:.

    redraw(again, choices, ids, P) -> choices lets a model kind draw some micro choices
    again before they are logged and explained: again(name, rows) gives those rows'
    choices from the stream `name`, by Monte Carlo or with error terms as the run does.
    A redraw that looks at several choosers at once needs them in one chunk: together
    names the chooser column they share (a joint tour's candidates: tour), with their
    rows next to each other.

    shadow: shadow prices (choicegraph.shadow_prices.ShadowPrices) for a spec with a
    shadow_pricing block, added to the utilities of the model and its sample model
    and explained as the term shadow_price. stream: the name the draws come from,
    when a kind runs the model more than once (each shadow price iteration). kept: the logsums that such a
    kind's rounds hand on, when every round runs the same rows (kept_logsums)."""
    eet, stream, draws = _stream(compiled, streams, kind, stream)
    slices = kept.slices if kept is not None else None
    if slices is None:
        slices = chunk_slices(compiled, prepare, rows, together=together, draws=draws, shadow=shadow)
    if kept is not None:
        kept.slices = slices
    parts: list[ChoiceResult] = []
    # with more than one chunk, the sample rows of a group of like choosers serve the chunks after the first
    sample_rows = keeping_sample_rows() if len(slices) > 1 else nullcontext()
    rounds = kept.round() if kept is not None else nullcontext()
    trips = gathering(trip_ends(compiled, lambda: slices, prepare), skims_held())
    with chunked(None), sample_rows, rounds, trips:  # the sizes are decided
        for part in counted(slices):
            choosers, ctx = prepare(part)
            res = _run_chunk(
                compiled,
                ctx,
                choosers,
                streams=streams,
                kind=kind,
                entity=entity,
                redraw=redraw,
                stream=stream,
                draws=draws,
                shadow=shadow,
                # with error terms a sample that names no method is a Poisson sample: a zone stays in
                # or out of a chooser's sample whatever happens to the other zones
                sample_method="poisson" if eet else None,
            )
            if keep:
                res.kept = _kept_rows(choosers, ctx.id_column(compiled.spec.choosers), res.keys, keep)
            parts.append(res.after(parts[0] if parts else None))
            del choosers, ctx
    return ChoiceResult.joined(parts)


def _kept_rows(choosers: pl.DataFrame, key: str, keys: np.ndarray, keep: Sequence[str]) -> pl.DataFrame:
    """The key and the `keep` columns of the rows `keys` name, in the order of `keys`."""
    have = choosers.select(key, *keep)
    if have.height == len(keys) and (have[key].to_numpy() == keys).all():  # nobody was skipped
        return have
    return pl.DataFrame({key: keys}).join(have, on=key, how="left", maintain_order="left")
