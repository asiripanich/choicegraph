"""Chooser rows a chunk at a time, within a step's memory budget.

A step's budget (chunk_mb) is set around it with `chunked`. A model is bound to its choosers only by the functions
here, which cut the rows so that what a chunk holds fits the budget: a bind anywhere else inside a step is refused
(`gated`, engine.BIND_GATE). A kind that needs every row together says why with `all_at_once`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import numpy as np
import polars as pl

from ...engine import BIND_GATE, OPEN, CompiledModel
from ..reporting.progress import counted

# A model step's memory budget in MB (project.yaml chunk_mb:, or the step's own),
# set by the project around the whole step, so the models of every kind run in chunks.
CHUNK_MB: ContextVar[float | None] = ContextVar("chunk_mb", default=None)
# What `chunk_slices` measured in this step: (the model, how many choosers fit). The rounds and segments of a step run one
# model, and measuring takes longer than a small round. The model is kept so that no other takes its id.
_FITS: ContextVar[dict[tuple, tuple[CompiledModel, int]]] = ContextVar("fits")
WORKING_COPIES = 12  # choosers x alternatives arrays: utilities, probabilities, sample, products


@contextmanager
def chunked(mb: float | None) -> Iterator[None]:
    """Run what is inside with model steps chunked to `mb` megabytes (None: one chunk)."""
    token, fits = CHUNK_MB.set(mb), _FITS.set({})
    try:
        yield
    finally:
        CHUNK_MB.reset(token)
        _FITS.reset(fits)


def skims_held() -> float | None:
    """The most bytes of its trips' skims that a step holds (`gathered`), beside a chunk: as many as a chunk may take."""
    mb = CHUNK_MB.get()
    return None if mb is None else mb * 2**20


@contextmanager
def opened() -> Iterator[None]:
    """Binds inside are core's chunker's own (engine.BIND_GATE)."""
    token = BIND_GATE.set(OPEN)
    try:
        yield
    finally:
        BIND_GATE.reset(token)


@contextmanager
def gated(step: str) -> Iterator[None]:
    """Inside, a model step named `step`: a bind outside core's chunker is refused (engine.BIND_GATE)."""
    token = BIND_GATE.set(step)
    try:
        yield
    finally:
        BIND_GATE.reset(token)


def chunk_rows(compiled: CompiledModel, ctx, choosers: pl.DataFrame, mb: float, copies: int = 0, **bind) -> int:
    """How many choosers fit in `mb` megabytes: what one chooser holds (its data and terms,
    and a few numbers per alternative) is measured on two choosers, because on one every term
    array broadcasts (stride 0) and would pass for a constant. Logsum models compute utilities
    for their pairs in blocks of their own (engine.LOGSUM_ROWS). The choosers are the prepared
    ones, and a prepared row's own columns are counted too. copies: the numbers per alternative that the
    caller makes of the bound model, over the few a choice makes."""
    return _measured(compiled, ctx, choosers, mb, copies, **bind)[0]


def _measured(compiled: CompiledModel, ctx, choosers: pl.DataFrame, mb: float, copies=0, **bind) -> tuple[int, bool]:
    """What `chunk_rows` says, and whether it was measured on two choosers: the spec's filter: may leave out one or both,
    and the terms are then not counted."""
    k = min(2, choosers.height)
    head = choosers.head(k)
    probe = compiled.bind(
        ctx, head, **{**bind, "skip_stranded": True}
    )  # a probe only measures: stranded rows are not its error
    held = sum(v.size for v in probe.held() if v.shape[:1] == (k,) and v.strides[0]) / k
    per = 8 * (held + probe.J * (WORKING_COPIES + copies)) + head.estimated_size() / k
    return max(int(mb * 2**20 // per), 1), probe.n == 2


def _chunks(choosers: pl.DataFrame, rows: int, together: str | None) -> Iterator[pl.DataFrame]:
    """The choosers, `rows` at a time (`cut`), the run told which chunk is worked on."""
    return counted(cut(choosers, rows, together))


def cut(choosers: pl.DataFrame, rows: int, together: str | None) -> list[pl.DataFrame]:
    """The choosers in chunks of `rows`, views of them. Choosers next to each other with the same value of the
    column `together` stay in one chunk, which goes over `rows` when they alone do."""
    parts = []
    n = choosers.height
    if together is None:
        starts = np.arange(n)
    else:
        starts = np.flatnonzero(choosers[together].rle_id().diff().fill_null(1).to_numpy())
    i = 0
    while i < n:
        k = int(np.searchsorted(starts, i + rows, side="right")) - 1  # the last cut that fits
        end = n if i + rows >= n else int(starts[k])
        if end <= i:  # one group larger than a chunk
            end = int(starts[k + 1]) if k + 1 < len(starts) else n
        parts.append(choosers.slice(i, end - i))
        i = end
    return parts


def bound_chunks(
    compiled: CompiledModel, ctx, choosers: pl.DataFrame, *, together: str | None = None, **bind
) -> Iterator:
    """The model bound to the choosers a chunk at a time (chunks fit the step's chunk_mb; one
    chunk when it is None), for a kind that binds the model itself. Choosers next to each other
    with the same value of the column `together` stay in one chunk. Each bound model is dropped
    before the next is made, so keep only small arrays of it, never the model."""
    with opened():  # while each chunk is worked on, too: its sub-models bind as utilities are asked for
        mb = CHUNK_MB.get()
        rows = chunk_rows(compiled, ctx, choosers, mb, **bind) if mb and choosers.height > 1 else choosers.height
        for part in _chunks(choosers, max(rows, 1), together):
            yield compiled.bind(ctx, part, **bind)


def row_chunks(frame: pl.DataFrame, bytes_per_row: float, *, together: str | None = None) -> Iterator[pl.DataFrame]:
    """The rows of `frame` in chunks that fit the step's chunk_mb (one chunk when it is None),
    for a kind whose memory is not one plain bind of a model: `bytes_per_row` is what one row
    costs while its chunk is worked on. `together` as in bound_chunks."""
    mb = CHUNK_MB.get()
    rows = max(int(mb * 2**20 // max(bytes_per_row, 1)), 1) if mb else max(frame.height, 1)
    with opened():  # the kind binds its model to each chunk while it works on it
        yield from _chunks(frame, rows, together)


# Why the steps that ran all their rows at once did so (all_at_once()), collected around a step for its progress row
ALL_AT_ONCE: ContextVar[list[str] | None] = ContextVar("all_at_once", default=None)


@contextmanager
def all_at_once(reason: str) -> Iterator[None]:
    """Bind the model to every row at once inside, whatever the step's chunk_mb, for a
    computation that needs them all together (capacity balancing). The
    reason goes on the step's progress row, so a run says which steps ran unbounded and why."""
    if (reasons := ALL_AT_ONCE.get()) is not None and reason not in reasons:
        reasons.append(reason)
    with chunked(None), opened():
        yield


@contextmanager
def noting_all_at_once() -> Iterator[list[str]]:
    """Collect the reasons given to all_at_once() inside (for a step's progress row)."""
    reasons: list[str] = []
    token = ALL_AT_ONCE.set(reasons)
    try:
        yield reasons
    finally:
        ALL_AT_ONCE.reset(token)


# What a model step does to a chunk of its chooser rows before the model sees them: the rows with
# their prepare: columns, and the data context that holds them (core.steps.step_context.StepContext.run).
Prepare = Callable[[pl.DataFrame], tuple[pl.DataFrame, Any]]


def chunk_slices(
    compiled: CompiledModel, prepare: Prepare, rows: pl.DataFrame, *, together: str | None = None, **bind
) -> list[pl.DataFrame]:
    """The rows cut into chunks that fit the step's chunk_mb (one chunk when it is None). The size of
    a chunk is probed on two prepared rows, so the rows' own columns and what the model works out for
    them are both counted; a step probes a model once for rows with the same columns, or again at each call until
    the spec's filter: keeps both rows. The cuts are views of the rows, so they cost nothing to hold.
    `together` names a column of the rows (not a prepare: column) whose runs stay in one chunk."""
    mb = CHUNK_MB.get()
    n = rows.height
    per = n
    if mb and n > 1:
        fits = _FITS.get()
        how = ((k, v if isinstance(v, bool) else v is None) for k, v in sorted(bind.items()))
        about = (id(compiled), tuple(rows.columns), *how)
        if about in fits:
            per = fits[about][1]
        else:
            probe, pctx = prepare(rows.head(2))
            per, right = _measured(compiled, pctx, probe, mb, **bind)
            if right:
                fits[about] = compiled, per
            del probe, pctx
    return cut(rows, max(per, 1), together) or [rows]  # no rows: one empty chunk, so the model still runs


def model_chunks(
    compiled: CompiledModel,
    prepare: Prepare,
    rows: pl.DataFrame,
    *,
    together: str | None = None,
    keep: Sequence[str] = (),
    variants: Sequence[Mapping[str, Any]] = (),
    **bind,
) -> Iterator:
    """The model bound to the prepared rows a chunk at a time, for a kind that binds the model itself
    (bound.choosers is the prepared chunk, without the rows the spec's filter: leaves out). Each bound
    model is dropped before the next is made, so keep only small arrays of it, never the model.
    `keep` names columns of the prepared chunk (prepare: columns too) for `bound.kept`, the key and
    those columns of every row of the chunk, filtered out or not. `variants`: each chunk is bound once
    for each mapping of column to value, set on the prepared chunk (`bound.variant` is its number), so a
    kind that runs the model several ways on the same rows (an occupancy level) prepares them once."""
    with opened():  # while each chunk is worked on, too: its sub-models bind as utilities are asked for
        for part in counted(chunk_slices(compiled, prepare, rows, together=together, **bind)):
            choosers, ctx = prepare(part)
            kept = choosers.select(ctx.id_column(compiled.spec.choosers), *keep) if keep else None
            for i, values in enumerate(variants or [{}]):
                one = choosers.with_columns(pl.lit(v).alias(c) for c, v in values.items()) if values else choosers
                bound = compiled.bind(ctx, one, **bind)
                bound.kept, bound.variant = kept, i
                yield bound
                del bound, one  # the next is made while no bound model is held here
