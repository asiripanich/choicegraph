"""What a spec's references and expressions are worth for a set of choosers.

An `Evaluator` reads a model's data: a column of the chooser, of a row a relation leads to or of a zone, a skim along
any leg of the trip, a timetable's feature, the logsum of another model, a coefficient looked up by the chooser's own
values. It hides where each lives (whole matrices or two zone levels, one period or several), and works each out once.

`template` says what is asked for: one value per chooser, or with True one per chooser and alternative, for a spec whose
terms are written once for every row of an alternatives table. Such a value has the shape (choosers, alternatives), or
1 in place of either when it does not vary with it.
"""

from __future__ import annotations

import ast
import copy
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from .data import DataContext, PeriodGroups, Skims
from .errors import DataError, SpecError
from .expressions import apply_numpy
from .kernel_report import computed
from .shadow import ALL, ShadowPrices
from .spec import ChoiceModel
from .spec_tree import (
    ALT,
    LEGS,
    SKIM_NS,
    VIA_NS,
    Ref,
    attribute_key,
    is_param_leaf,
    leg_by_alternative,
    param_read,
)

if TYPE_CHECKING:
    from .engine import CompiledModel


def _has_zone(a: np.ndarray) -> np.ndarray:
    if a.dtype.kind in "iu":
        return np.ones(a.shape, dtype=bool)
    if a.dtype.kind == "f":
        return ~np.isnan(a)
    return np.vectorize(lambda z: z is not None and z == z, otypes=[bool])(a)


def _pinned(ref: Ref, period: PeriodGroups, shape: tuple[int, ...]) -> PeriodGroups:
    """The periods a skim reference reads: the model's own, or its one fixed period (`od.CAR_TIME__MD`)."""
    if ref.pinned is None:
        return period
    return PeriodGroups([ref.pinned], np.zeros(shape, dtype=np.int64))


def _leg_lookup(skims: Skims, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
    """A skim between two ends, NaN where an end has no zone (a tour without a lot)."""
    ok = _has_zone(np.asarray(o)) & _has_zone(np.asarray(d))
    if ok.all():
        return skims.lookup(name, o, d, period)
    out = np.full(np.shape(o), np.nan)
    if ok.any():
        per = PeriodGroups.of(period, ok.shape)
        o_ok, d_ok = np.asarray(o)[ok].astype(np.int64), np.asarray(d)[ok].astype(np.int64)
        out[ok] = skims.lookup(name, o_ok, d_ok, PeriodGroups(per.labels, per.codes[ok]))
    return out


def varies_for(sub: ChoiceModel, given: dict, id_column: str | None = None) -> str | None:
    """ "orig" when a parent's logsum_inputs `given` for sub-model `sub` set only the sub-model's
    origin column to the zone being computed (alt.<id_column>), so its logsum from each zone is
    planned with the origin varying; else None. Without id_column any alternatives column fits."""
    orig = sub.od.get("orig")
    if not (isinstance(orig, Ref) and orig.ns == "chooser" and set(given) == {orig.name}):
        return None
    ref = given[orig.name]
    if isinstance(ref, Ref) and ref.ns == "alt" and (id_column is None or ref.name == id_column):
        return "orig"
    return None


class Evaluator:
    def __init__(self, compiled: CompiledModel, ctx: DataContext, choosers: pl.DataFrame, unit: str | None = None):
        if compiled.spec.alternatives_table is not None:  # the spec's own alternatives (grid:)
            name = compiled.spec.alternatives_from
            assert name is not None
            ctx = ctx.with_table(name, compiled.spec.alternatives_table, name)
        self.compiled, self.spec, self.ctx = compiled, compiled.spec, ctx
        self.choosers = choosers
        self.unit = unit
        self.id_col = ctx.id_column(unit or self.spec.choosers)
        self.ids = choosers[self.id_col].to_numpy()
        self.n = choosers.height
        self._cache: dict[tuple, Any] = {}
        if self.spec.alternatives_from:
            zones = ctx.table(self.spec.alternatives_from)
            self.alt_ids = zones[ctx.id_column(self.spec.alternatives_from)].to_numpy()
            self.alt_names = tuple(self.alt_ids.tolist())
        else:
            self.alt_names = self.spec.alternative_names
        self.J = len(self.alt_names)
        # a model that draws its own sample holds only the zones each chooser drew, as rows
        # of the alternatives table, (n, J) like alt_ids; every_alt_id is the whole table's
        self.drawn: np.ndarray | None = None
        self.every_alt_id: Any = getattr(self, "alt_ids", None)
        self.picks: np.ndarray | None = None  # times each alternative was drawn (sample:)
        self.pick_prob: np.ndarray | None = None  # its probability in the sample model

    def _hold_drawn(self, at: np.ndarray) -> None:
        """Keep only the alternatives drawn: column k of row i is row at[i, k] of the table."""
        self.drawn, self.alt_ids = at, self.alt_ids[at]
        self.J = at.shape[1]
        self.alt_names = tuple(range(self.J))  # columns hold different zones in each row

    def _rows(self, first: int, last: int) -> Evaluator:
        """A view of choosers first..last of this bind, for evaluating references to their data:
        it shares everything else and has a cache of its own (its values are those of these
        choosers only). Its utilities are not computed."""
        return self._take(slice(first, last))

    def _take(self, at: slice | np.ndarray) -> Evaluator:
        """`_rows` for any choosers (their positions)."""
        view = copy.copy(self)
        view.choosers, view.ids = self.choosers[at], self.ids[at]
        view.n = len(view.ids)
        view._cache = {}
        if self.drawn is not None:
            view.drawn, view.alt_ids = self.drawn[at], self.alt_ids[at]
        if self.picks is not None and self.pick_prob is not None:
            view.picks, view.pick_prob = self.picks[at], self.pick_prob[at]
        return view

    def _per_row(self, values: np.ndarray) -> np.ndarray:
        """Values per alternative as (1, J), or the (n, J) of a model that holds only drawn ones."""
        return values if values.ndim == 2 else values[None, :]

    def _warm_skims(self) -> None:
        """Ask a lazy skim store to read, up front, the skims this step declares
        for the periods its choosers use (a no-op for in-memory skims)."""
        warm = getattr(self.ctx.skims, "warm", None)
        if warm is None:
            return
        refs = [r for r in self.spec.requires() if r.ns in SKIM_NS]
        if not refs:
            return
        names = {r.skim for r in refs if r.pinned is None}
        periods: set[str] = set()
        for key in ("period", "back_period"):
            if self.spec.od.get(key) is not None:
                periods.update(str(label) for label in self._od(key).labels)
        if names:
            warm(names, periods or None)
        for period in {r.pinned for r in refs if r.pinned}:  # a skim fixed to one period reads only that one
            warm({r.skim for r in refs if r.pinned == period}, {period})

    def _skim_block(self, ref: Ref, period: PeriodGroups, outbound: bool) -> np.ndarray | None:
        """A skim between every chooser's origin and every row of the alternatives table, shape (choosers,
        alternatives), read as one block of the matrix (its rows, then its columns) instead of a cell at a time.
        The cells are the ones `lookup` reads. None when the read is not that plain: a drawn sample, more than
        one period among the choosers, origins that are not whole numbers, or skims with no whole matrix (two
        zone levels) or that are not `Skims` (a wrapper with its own `lookup`)."""
        skims = self._skims(ref)
        if self.drawn is not None or self.alt_ids.ndim != 1:
            return None
        if not isinstance(skims, Skims) or skims.whole is not skims or not isinstance(period, PeriodGroups):
            return None
        orig = np.asarray(self._od("orig"))
        if orig.ndim != 1 or orig.dtype.kind not in "iu":
            return None
        if ref.pinned is not None:
            label = ref.pinned
        else:
            used = np.unique(period.codes)
            if len(used) != 1:
                return None
            label = str(period.labels[used[0]])
        o, d = skims.positions(orig), skims.positions(np.asarray(self.alt_ids))
        block = skims.block(ref.skim, label, o, d) if outbound else skims.block(ref.skim, label, d, o).T
        return np.asarray(block, dtype=float)

    def _skims(self, ref: Ref) -> Skims:
        if self.ctx.skims is None:
            raise DataError(f"{self.spec.name}: {ref} reads a skim, but the data context has no skims")
        return self.ctx.skims

    def _od(self, key: str):
        if key in ("period", "back_period"):  # tuned: grouped once, reused per skim
            ck = ("od_groups", key)
            if ck not in self._cache:
                value = self.spec.od.get(key)
                raw = self._resolve(value, template=False) if isinstance(value, Ref) else np.full(self.n, value)
                labels, codes = np.unique(np.asarray(raw).astype(str), return_inverse=True)
                self._cache[ck] = PeriodGroups(labels, codes.ravel())
            return self._cache[ck]
        value = self.spec.od.get(key)
        if isinstance(value, Ref):
            return self._resolve(value, template=False)
        return np.full(self.n, value, dtype=object)

    def _leg(self, ref: Ref, template: bool) -> np.ndarray:
        """The skim `ref` between the ends of its leg, for each chooser or for each of their alternatives."""
        frm, to, key = leg_by_alternative(ref.ns, self.spec.od) if template else LEGS[ref.ns]
        period = self._od(key)
        if {frm, to} == {"orig", ALT} and (block := self._skim_block(ref, period, frm == "orig")) is not None:
            return block
        shape = (self.n, self.J) if template else (self.n,)

        def zones(end: str) -> np.ndarray:
            if end == ALT:
                return np.broadcast_to(self._per_row(self.alt_ids), shape)
            own = self._od(end)
            return np.broadcast_to(own[:, None] if template else own, shape)

        o, d = zones(frm), zones(to)
        skims, period = self._skims(ref), _pinned(ref, period.broadcast(shape) if template else period, shape)
        if ref.ns in VIA_NS:
            return _leg_lookup(skims, ref.skim, o, d, period)
        return skims.lookup(ref.skim, o, d, period)

    def _resolve(self, ref: Ref, template: bool) -> np.ndarray:
        key = (ref, template)
        if key in self._cache:
            return self._cache[key]
        col = (lambda a: a[:, None]) if template else (lambda a: a)
        ctx = self.ctx
        if ref.ns == "chooser":
            out = col(self.choosers[ref.name].to_numpy())
        elif ref.ns in ctx.relations:
            out = col(ctx.related(self.choosers, ref.ns, ref.name))
        elif ref.ns == "orig":
            out = col(ctx.zone_values(ref.name, self._od("orig")))
        elif ref.ns == "dest":
            if template:
                out = self._per_row(ctx.zone_values(ref.name, self.alt_ids))
            else:
                out = ctx.zone_values(ref.name, self._od("dest"))
        elif ref.ns in LEGS:
            out = self._leg(ref, template)
        elif ref.ns == "alt":  # a column of the alternatives table
            if not self.spec.alternatives_from:
                raise SpecError(f"{ref} needs alternatives_from")
            vals = ctx.table(self.spec.alternatives_from)[ref.name].to_numpy()
            vals = vals[None, :] if self.drawn is None else vals[self.drawn]
            out = vals if template else np.broadcast_to(vals, (self.n, self.J))
        elif ref.ns in getattr(ctx, "timetables", {}):  # chooser x alternative timetable feature
            tt, owner = ctx.timetables[ref.ns]
            if not template:
                raise SpecError(f"{ref} needs an alternatives table (alternatives_from)")
            if len(tt.alt_ids) != self.J or (np.asarray(tt.alt_ids) != np.asarray(self.alt_ids)).any():
                raise DataError(f"{ref}: the timetable's alternatives differ from {self.spec.alternatives_from}")
            out = tt.feature(ref.name, self.choosers[owner].to_numpy())
        elif ref.ns == "logsum":
            out = self._submodel_logsum(ref.name, template)
        else:
            raise DataError(f"cannot resolve {ref}")
        self._cache[key] = out
        return out

    def _table_rows(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The row of the alternatives table in each (row, column)."""
        return cols if self.drawn is None else self.drawn[rows, cols]

    def _ids_at(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The alternative's id in each (row, column)."""
        return self.alt_ids[cols] if self.drawn is None else self.alt_ids[rows, cols]

    def _submodel_logsum(self, name: str, template: bool) -> np.ndarray:
        sub = self.compiled.submodels[name]
        given = getattr(self.spec, "logsum_inputs", {}).get(name) or {}
        inputs = {col: v for col, v in given.items() if isinstance(v, Ref)}
        fixed = {col: v for col, v in given.items() if not isinstance(v, Ref)}
        choosers = self.choosers.with_columns(pl.lit(v).alias(col) for col, v in fixed.items())
        if not template:
            computed(sub.spec.name, choosers.height, kernel=False)
            return sub.bind(self.ctx, choosers, apply_filter=False, unit=self.spec.choosers).logsums()
        if inputs:  # logsum per alternative attributes
            return self._submodel_logsum_by_inputs(sub, inputs, choosers)
        dest = sub.spec.od.get("dest")
        if not (isinstance(dest, Ref) and dest.ns == "chooser"):
            raise SpecError(f"sub-model {name!r} needs od.dest as a chooser column to be used per destination")
        # with a sample the drawn pairs only: the rest are unavailable
        pairs = np.divmod(np.arange(self.n * self.J), self.J) if self.picks is None else np.nonzero(self.picks)
        out = np.zeros((self.n, self.J))
        out[pairs] = sub.pair_logsums(
            self.ctx, choosers, pairs[0], self.every_alt_id, self._table_rows(*pairs), self.spec.choosers
        )
        return out

    def _submodel_logsum_by_inputs(self, sub, inputs: dict, choosers: pl.DataFrame) -> np.ndarray:
        """Port addition. The sub-model sees each chooser once per distinct combination of
        the alternative columns in `inputs` (sub-model chooser column -> alt.<column>),
        e.g. tour mode logsums per (out_period, in_period) of a departure-duration choice.
        With a sample: it sees each chooser once per drawn alternative."""
        assert self.spec.alternatives_from is not None
        alts = self.ctx.table(self.spec.alternatives_from)
        if self.picks is not None:
            out, pairs = np.zeros((self.n, self.J)), np.nonzero(self.picks)
            rows, at = pairs[0], self._table_rows(*pairs)
            if varies_for(sub.spec, inputs, self.ctx.id_column(self.spec.alternatives_from)):
                # the zone is the sub-model's origin
                out[pairs] = sub.pair_logsums(
                    self.ctx, choosers, rows, self.every_alt_id, at, self.spec.choosers, varies="orig"
                )
                return out
            base = choosers.drop([c for c in inputs if c in choosers.columns])
            drawn = lambda s: base[rows[s]].with_columns(
                pl.Series(c, alts[ref.name].to_numpy()[at[s]]) for c, ref in inputs.items()
            )
            out[pairs] = sub.row_logsums(self.ctx, rows.size, drawn, self.spec.choosers)
            return out
        keys = pl.DataFrame({col: alts[ref.name] for col, ref in inputs.items()})
        uniq = keys.unique(maintain_order=True)
        inverse = (
            keys.with_row_index("_j")
            .join(uniq.with_row_index("_k"), on=list(keys.columns), how="left", nulls_equal=True)
            .sort("_j")["_k"]
            .to_numpy()
        )
        K = uniq.height
        base = choosers.drop([c for c in keys.columns if c in choosers.columns])

        def each(s: slice) -> pl.DataFrame:
            pair = np.arange(s.start, s.stop)
            return base[pair // K].with_columns([pl.Series(c, uniq[c].to_numpy()[pair % K]) for c in uniq.columns])

        return sub.row_logsums(self.ctx, self.n * K, each).reshape(self.n, K)[:, inverse]

    def _eval(self, node: ast.AST, template: bool):
        key = attribute_key(node)  # an attribute is evaluated once per bind
        if key is not None:
            ck = ("local", key, template)
            if ck not in self._cache:
                self._cache[ck] = self._eval_node(node, template)
            return self._cache[ck]
        return self._eval_node(node, template)

    def _eval_node(self, node: ast.AST, template: bool):
        ev = lambda n: self._eval(n, template)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.List):  # after in and not in
            return ast.literal_eval(node)
        if is_param_leaf(node):
            return self._param(node, template)
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            return self._resolve(Ref(node.value.id, node.attr), template)
        if isinstance(node, ast.BinOp | ast.UnaryOp | ast.BoolOp | ast.Compare | ast.Call):
            return apply_numpy(node, ev)  # operators and functions: one table, expressions.py
        raise SpecError(f"unsupported node {type(node).__name__}")

    def _param(self, node, template: bool):
        """Parameter values per chooser: p.name, or p.name[i, ...] indexed by
        alternatives (constants) and data (looked up per chooser)."""
        read = param_read(node)
        name = read.name
        cache_key = ("param", read.text)
        if cache_key not in self._cache:
            idx = [
                self._factor(k) if isinstance(k, Ref) else (np.array([str(k)]), np.zeros(self.n, dtype=np.int64))
                for k in read.index
            ]
            if not idx:
                values = np.broadcast_to(self.compiled.parameter(name, ()), (self.n,))
            else:
                # tuned: mixed-radix integer code per chooser, one parameter lookup per distinct key
                code = np.zeros(self.n, dtype=np.int64)
                for labels, inv in idx:
                    code = code * len(labels) + inv
                size = int(np.prod([len(labels) for labels, _ in idx], dtype=float))
                if size <= max(self.n, 1024):  # few possible keys: index a table of them, no sort
                    uniq, inverse = np.flatnonzero(np.bincount(code, minlength=size)), code
                    lookup = np.empty(size)
                    at = uniq
                else:
                    uniq, inverse = np.unique(code, return_inverse=True)
                    lookup = np.empty(len(uniq))
                    at = np.arange(len(uniq))
                for i, c in zip(at.tolist(), uniq.tolist()):
                    key = []
                    for labels, _ in reversed(idx):
                        c, r = divmod(int(c), len(labels))
                        key.append(str(labels[r]))
                    lookup[i] = self.compiled.parameter(name, tuple(reversed(key)))
                values = lookup[inverse.ravel()] if self.n else np.empty(0)
            self._cache[cache_key] = values
        values = self._cache[cache_key]
        return values[:, None] if template else values

    def _factor(self, ref: Ref):
        """(labels, codes) for a data reference, computed once per bind (tuned)."""
        key = ("factor", ref)
        if key not in self._cache:
            values = np.asarray(self._resolve(ref, template=False))
            if values.dtype.kind in "iub":  # sort the numbers, then write out only the distinct ones
                labels, codes = np.unique(values, return_inverse=True)
                labels = labels.astype(str)
            else:
                labels, codes = np.unique(values.astype(str), return_inverse=True)
            self._cache[key] = (labels, codes.ravel())
        return self._cache[key]

    def _coef(self, name: str) -> np.ndarray:
        """One effective coefficient per chooser (a view of one number where it doesn't vary)."""
        key = ("coef", name)
        if key not in self._cache:
            value = np.asarray(self._eval(self.spec.effective[name].tree, False), dtype=float)
            self._cache[key] = np.broadcast_to(value, (self.n,))
        return self._cache[key]

    def _segments(self) -> tuple[np.ndarray, np.ndarray]:
        """(the shadow price segment labels of these choosers, which of them each has); "*" when unsegmented."""
        sp = self.spec.shadow_pricing
        if sp is None:
            raise SpecError(f"{self.spec.name}: the spec has no shadow_pricing block")
        if sp.segment is None:
            return np.array([ALL]), np.zeros(self.n, dtype=np.int64)
        return self._factor(sp.segment)

    def shadow_segments(self) -> np.ndarray:
        """Shadow price segment label of every chooser ("*" when unsegmented)."""
        labels, codes = self._segments()
        return labels.astype(object)[codes]

    def _price_rows(self, prices: ShadowPrices) -> np.ndarray:
        """The row of `prices` for each chooser, by their segment."""
        labels, codes = self._segments()
        return prices.segment_codes(labels)[codes]

    def shadow_supply_rows(self, segments) -> np.ndarray:
        """The spec's shadow_pricing.supply per segment and zone, shape (segments, zones),
        unscaled. The supply is evaluated for one chooser of each segment, since it may
        differ only by segment and zone; a segment with no chooser gets zeros."""
        sp = self.spec.shadow_pricing
        if sp is None:
            raise SpecError(f"{self.spec.name}: the spec has no shadow_pricing block")
        labels, codes = self._segments()
        out = np.zeros((len(segments), len(self.every_alt_id)))
        first = dict(zip(labels.tolist(), np.unique(codes, return_index=True)[1].tolist()))
        rows = [first[str(s)] for s in segments if str(s) in first]
        if rows:
            one = Evaluator(self.compiled, self.ctx, self.choosers[rows], self.unit)
            T = np.broadcast_to(np.asarray(one._eval(sp.supply.tree, True), float), (len(rows), one.J))
            at = [i for i, s in enumerate(segments) if str(s) in first]
            out[at] = T
        if not np.isfinite(out).all() or (out < 0).any():
            raise DataError(f"{self.spec.name}: shadow price supply {sp.supply.source!r} must be finite and >= 0")
        return out
