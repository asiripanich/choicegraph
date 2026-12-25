"""Which choosers a model has no utilities for because a key of theirs is empty: a link it follows (a tour without a
person), a zone or a period its skims are read by (a tour without a destination), or a key of its coefficients that no
row covers (`p.asc[chooser.tour_type]` without a tour type). A bind stops at such a key; an estimation asks here before,
and leaves the choosers out. An empty value in a term is no key: the utility is blank then (no_alternative)."""

from __future__ import annotations

import ast
import functools
from typing import Any

import numpy as np
import polars as pl

from .data import DataContext, DataError
from .engine import SAMPLE_KEY, CompiledModel, _param_nodes
from .narrow import wide_numpy
from .spec import VIA_NS, Ref

_OUT, _BACK = ("orig", "dest", "period"), ("orig", "dest", "back_period")
# the entries of od: a namespace is read by; a leg through od.via may lack a zone, and is blank then
_READ_BY: dict[str, tuple[str, ...]] = {
    "od": _OUT,
    "do_out": _OUT,
    "do": _BACK,
    "od_back": _BACK,
    "dp": ("dest", "primary", "period"),
}
_READ_BY |= {"orig": ("orig",), "dest": ("dest",)} | {ns: (period,) for ns, (_, _, period) in VIA_NS.items()}


def blank_keys(
    compiled: CompiledModel, ctx: DataContext, choosers: pl.DataFrame, unit: str, given: frozenset[str] = frozenset()
) -> dict[str, np.ndarray]:
    """`table.column` -> which of the choosers have it empty, for each key that this model, a model whose logsum it
    reads or its sample model needs. unit: the table the choosers are rows of. given: their columns that the reader of
    a logsum fills in."""
    spec, no = compiled.spec, np.zeros(choosers.height, bool)
    found: dict[str, np.ndarray] = {}

    def place(ref: Ref) -> tuple[str, Ref | None]:
        """The table a column is in, and the key to the chooser's row of it (None: the row is theirs)."""
        if ref.ns in ("orig", "dest"):
            return ctx.zones, spec.od[ref.ns]
        way = ctx.relations.get(ref.ns, "chooser")
        if isinstance(way, str):
            return unit, None
        table, key = way
        return table, Ref(*key.split(".")) if "." in key else Ref("chooser", key)

    def note(ref: Ref, rows: np.ndarray) -> None:
        table, link = place(ref)
        if link is not None:  # without the row there is no column to be empty: the link is noted
            rows = rows & ~_empty(read(link))
        if rows.any():
            name = f"{table}.{ref.name}"
            found[name] = found.get(name, no) | rows

    @functools.cache
    def read(ref: Ref) -> pl.Series:
        """The column for each chooser, empty where a link on the way to it is, which is noted."""
        table, link = place(ref)
        if link is None:
            return choosers[ref.name]
        keys = read(link)
        has = ~_empty(keys)
        note(link, ~has)
        at = np.zeros(len(has), np.int64)
        at[has] = ctx.positions(table, wide_numpy(keys.filter(pl.Series(has))))
        rows = pl.select(pl.when(pl.lit(pl.Series(has))).then(pl.lit(pl.Series(at)))).to_series()
        return ctx.table(table)[ref.name].gather(rows)

    def is_given(ref: Ref) -> bool:
        return ref.ns == "chooser" and ref.name in given

    def has_row(ref: Ref) -> bool:
        """Whether it is a column of the chooser's own row, or of one a link or od: leads to."""
        if ref.ns in ("orig", "dest"):
            return isinstance(spec.od.get(ref.ns), Ref) and not is_given(spec.od[ref.ns])
        return (ref.ns == "chooser" and not is_given(ref)) or ref.ns in ctx.relations

    needs = {r for r in spec.requires() if not is_given(r)}
    for ref in needs:
        if ref.ns in ctx.relations:
            read(ref)
        for end in _READ_BY.get(ref.ns, ()):
            key = spec.od.get(end)
            if not isinstance(key, Ref) or is_given(key) or (end == "dest" and spec.alternatives_from):
                continue  # one period or zone for all, or the alternatives
            if not (end.endswith("period") and (ref.pinned or _has_no_periods(ctx, ref))):
                note(key, _empty(read(key)))
    for node in _param_nodes(spec):
        if not isinstance(node, ast.Subscript):
            continue
        assert isinstance(node.value, ast.Attribute)
        keys: list[Any] = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        refs = [Ref(k.value.id, k.attr) for k in keys if isinstance(k, ast.Attribute) and isinstance(k.value, ast.Name)]
        if not all(map(has_row, refs)):
            continue
        blank = {ref: _empty(read(ref)) for ref in refs}
        some = np.flatnonzero(np.any([no, *blank.values()], axis=0))
        if not len(some):
            continue
        columns = iter(refs)
        texts = [  # the keys of each, as the bind writes them
            [str(k.value)] * len(some)
            if isinstance(k, ast.Constant)
            else wide_numpy(read(next(columns)))[some].astype(str).tolist()
            for k in keys
        ]
        lost = no.copy()
        lost[some] = [compiled._match(node.value.attr, key) is None for key in zip(*texts)]
        for ref, rows in blank.items():
            note(ref, rows & lost)
    logsums = {r.name for r in needs if r.ns == "logsum"}
    for name, sub in compiled.submodels.items():
        filled = given
        if name in logsums:
            dest = sub.spec.od.get("dest")
            filled = given | set(spec.logsum_inputs.get(name) or ())
            filled |= {dest.name} if spec.alternatives_from and isinstance(dest, Ref) else set()
        elif name != SAMPLE_KEY:
            continue
        for column, rows in blank_keys(sub, ctx, choosers, unit, filled).items():
            found[column] = found.get(column, no) | rows
    return found


def _empty(values: pl.Series) -> np.ndarray:
    return (values.fill_nan(None) if values.dtype.is_float() else values).is_null().to_numpy()


def _has_no_periods(ctx: DataContext, ref: Ref) -> bool:
    """Whether the skim is one matrix for every period, which a chooser without one can be served from."""
    if ctx.skims is None:
        return False
    try:
        ctx.skims.whole.matrix(ref.skim, "")
    except DataError:
        return False
    return True
