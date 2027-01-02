"""The via zone of a logsum: which park and ride lot a trip goes through, for every destination a model looks at.

A mode choice through a lot reads the lot its tour chose (`od: {via: chooser.pnr_zone}`). A location model works out the
logsum of that mode choice for many destinations, before any tour has chosen a lot, and each destination has a lot of its
own. So the mode choice names the model that chooses the lot (`logsum_via: lot_choice.yaml`), and wherever another model
reads its logsum, `with_via` draws a lot for each row from that model's probabilities. A row the lot model's `filter:`
leaves out, or that finds no lot open, has none.

The draw belongs to the chooser and the two ends of the trip: it is the same in any chunk, in a base and a project run,
and for every departure time. Rows that the lot model cannot tell apart share one row of probabilities, and zones that
are no lot for anyone are left out before any utility is computed.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .compact_columns import wide_numpy
from .data import DataContext
from .destination_sampling import Drawn
from .errors import DataError
from .expression_values import Evaluator
from .no_alternative import BlankUtilities, clauses
from .random_draws import sample_rows
from .spec_expressions import Expr, Ref

if TYPE_CHECKING:
    from .engine import CompiledModel

VIA_KEY = "@via"  # the model of logsum_via: among a compiled model's sub-models
_CELLS = 2**21  # utilities worked out at once, a row by a lot


def with_via(
    mode: CompiledModel,
    ctx: DataContext,
    rows: pl.DataFrame,
    unit: str | None,
    stop: Callable[[DataError], None],
) -> pl.DataFrame:
    """`rows`, whom the logsum of `mode` is worked out for, with the zone each goes through as their od.via. stop: called
    with the error of choosers whose lots have a blank utility."""
    lots = mode.submodels[VIA_KEY]
    spec, column = lots.spec, mode.spec.od["via"].name
    lots.check_data(ctx, rows.head(0))
    zones = str(spec.alternatives_from)
    ids = np.asarray(ctx.every_row(zones)[ctx.id_column(zones)].to_numpy())
    chosen = np.full(rows.height, -1, dtype=np.int64)  # the row of the lot in its table
    if rows.height:
        alike, of = _alike(rows, _reads(ctx, spec))
        lot = _lots(lots, ctx, alike[:1], unit)
        ids_of = rows[ctx.id_column(unit or mode.spec.choosers)].to_numpy()
        draws = ctx.streams.for_trips(f"{spec.name}.logsum", ids_of, _trips(mode, rows), rows)
        order = np.argsort(of, kind="stable")
        ends = np.cumsum(np.bincount(of, minlength=alike.height))
        size = max(1, _CELLS // max(len(lot), 1))
        for lo in range(0, alike.height if len(lot) else 0, size):
            some = alike[lo : lo + size]
            at = order[(ends[lo - 1] if lo else 0) : ends[lo + some.height - 1]]
            P = _probabilities(lots, ctx, some, unit, lot, stop)
            mine = of[at] - lo
            drawn = sample_rows(P, mine, draws[at], np.ones(len(at), np.int64))[0][:, 0]
            chosen[at] = np.where(P[mine, drawn] > 0, lot[drawn], -1)
    none = pl.Series(chosen < 0)
    through = pl.Series(ids[np.maximum(chosen, 0)] if len(ids) else chosen)
    return rows.with_columns(pl.when(none).then(None).otherwise(through).alias(column))


def _probabilities(
    lots: CompiledModel,
    ctx: DataContext,
    rows: pl.DataFrame,
    unit: str | None,
    lot: np.ndarray,
    stop: Callable[[DataError], None],
) -> np.ndarray:
    """(rows, lots): the probability of each lot, all 0 for a row that has none to go through."""
    from .engine import BoundModel

    out = np.zeros((rows.height, len(lot)))
    kept = np.flatnonzero(lots.keeps(ctx, rows, unit))
    if len(kept):
        shape = (len(kept), len(lot))
        held = Drawn(np.broadcast_to(lot, shape), np.ones(shape, np.int64), np.ones(shape))  # every lot, once
        bound = BoundModel(lots, ctx, rows[kept], unit, held, terms=False, skip_stranded=True)
        for error in bound.stops:
            if isinstance(error, BlankUtilities):
                stop(error)
        out[kept] = bound.probabilities()
    return out


def _lots(lots: CompiledModel, ctx: DataContext, one: pl.DataFrame, unit: str | None) -> np.ndarray:
    """The rows of the table that can be a lot: those not closed to everyone by a condition of the availability that
    reads the table alone (`alt.pnr_spaces > 0`)."""
    table = ctx.every_row(str(lots.spec.alternatives_from))
    is_open = np.ones(table.height, dtype=bool)
    rule = lots.spec.alternatives[0].available
    each = Evaluator(lots, ctx, one, unit)
    for clause in [] if rule is None else clauses(rule.tree):
        expr = Expr.of(clause)
        if expr.refs and not expr.params and all(ref.ns == "alt" for ref in expr.refs):
            is_open &= np.broadcast_to(np.asarray(each.eval(clause, True), dtype=bool), (1, table.height))[0]
    return np.flatnonzero(is_open)


def _reads(ctx: DataContext, spec) -> list[str]:
    """The choosers' own columns that decide a lot: those the spec reads, and the keys of the tables it reads."""

    def column(ref: Ref) -> str | None:
        way = "chooser" if ref.ns == "chooser" else ctx.relations.get(ref.ns)
        if way is None:
            return None  # a zone's column, or a skim: its ends are among od:
        if isinstance(way, str):
            return ref.name
        key = way[1]
        return column(Ref(*key.split("."))) if "." in key else key

    return sorted({c for c in map(column, spec.requires()) if c is not None})


def _alike(rows: pl.DataFrame, columns: list[str]) -> tuple[pl.DataFrame, np.ndarray]:
    """(one of the rows for each combination of values in the columns, the place of each row's combination there)."""
    if not columns:
        return rows[:1], np.zeros(rows.height, np.int64)
    keys = rows.select(columns)
    first = keys.with_row_index("@first").unique(columns, keep="first", maintain_order=True)
    of = keys.join(first.with_row_index("@of"), on=columns, how="left", nulls_equal=True, maintain_order="left")
    return rows[first["@first"]], of["@of"].to_numpy().astype(np.int64)


def _trips(mode: CompiledModel, rows: pl.DataFrame) -> np.ndarray:
    """A number for the two ends of each row's trip, as far as the row says them."""
    out = np.zeros(rows.height, dtype=np.uint64)
    for end in ("orig", "dest"):
        ref = mode.spec.od.get(end)
        if isinstance(ref, Ref) and ref.ns == "chooser":
            with np.errstate(over="ignore"):
                out = out * np.uint64(1 << 32) + wide_numpy(rows[ref.name]).astype(np.int64).astype(np.uint64)
    return out
