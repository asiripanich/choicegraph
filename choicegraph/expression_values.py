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
from collections.abc import Callable, Iterable
from dataclasses import replace
from functools import cached_property
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from .data import DataContext, PeriodGroups, Skims, factorise
from .errors import DataError, SpecError
from .expressions import apply_numpy
from .kept_logsums import KEPT
from .kernels.engine_used import computed
from .large_skims import GATHERING, Read, TripRows
from .no_alternative import BlankUtilities
from .shadow_prices import ALL, ShadowPrices
from .spec import ChoiceModel
from .spec_expressions import (
    ALT,
    LEGS,
    SKIM_NS,
    VIA_NS,
    ParamRead,
    Ref,
    _refs,
    attribute_key,
    is_list_read,
    is_param_leaf,
    leg_by_alternative,
    listed_name,
    own_destination,
    param_read,
)
from .two_zone_skims import TwoZoneSkims

if TYPE_CHECKING:
    from .engine import CompiledModel


def has_zone(a: np.ndarray) -> np.ndarray:
    """Which of these zone ids are there: a tour without a lot has none."""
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
    ok = has_zone(np.asarray(o)) & has_zone(np.asarray(d))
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
    """The values of one model's references and expressions for a set of choosers.

    `eval` gives an expression's value, `resolve` a reference's, `coef` that of one of the spec's coefficients, `od` what
    the spec's od: block names and `factor` a column as labels and codes. Each is worked out when it is first asked for
    and kept; `take` gives an evaluator of some of the choosers that keeps its own."""

    def __init__(
        self,
        compiled: CompiledModel,
        ctx: DataContext,
        choosers: pl.DataFrame,
        unit: str | None = None,
        drawn: np.ndarray | None = None,
        picks: np.ndarray | None = None,
    ):
        """unit names the table the choosers are rows of when it is not the spec's own.

        A model over a table has its rows as alternatives, or only the rows `drawn`: (choosers, alternatives) of
        them, each chooser's own, or (alternatives,), the same for all. picks: (choosers, alternatives), how many
        times each was drawn into a sample; the logsum of another model is worked out only for the ones that were."""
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
        self.picks = picks
        self.every_alt_id: Any = None  # the ids of the whole table
        self.alt_names: tuple = self.spec.alternative_names
        if self.spec.alternatives_from:
            table = ctx.every_row(self.spec.alternatives_from)
            self.alt_ids = self.every_alt_id = table[ctx.id_column(self.spec.alternatives_from)].to_numpy()
            if drawn is None:
                self.alt_names = tuple(self.alt_ids.tolist())
            else:
                self.alt_ids = self.every_alt_id[drawn]
                self.alt_names = tuple(range(drawn.shape[-1]))  # a column holds other rows for each chooser
        self.J = len(self.alt_names)
        self.drawn = None if drawn is None else np.broadcast_to(drawn, (self.n, self.J))
        self.past_blanks = False  # a blank value in a model whose logsum this one reads does not stop it

    @cached_property
    def _large_zones(self) -> _LargeZones | None:
        """What works out expressions of skims between large zones, for a model over every small zone."""
        skims, orig = self.ctx.skims, self.spec.od.get("orig")
        if self.drawn is not None or self.spec.alternatives_from != self.ctx.zones or not isinstance(orig, Ref):
            return None
        if not isinstance(skims, TwoZoneSkims) or np.asarray(self.od("orig")).dtype.kind not in "iu":
            return None
        out = _LargeZones(self, skims)
        return out if 2 * out.between.J <= self.J else None

    def held(self) -> Iterable[np.ndarray]:
        """The arrays of values that are kept."""
        large = self.__dict__.get("_large_zones")
        for cache in (self._cache, {} if large is None else large.between._cache):
            yield from (v for v in cache.values() if isinstance(v, np.ndarray))

    def take(self, at: slice | np.ndarray) -> Evaluator:
        """The same for some of the choosers (their positions), with values of its own: these are not kept here."""
        cut = lambda a: None if a is None else a[at]
        out = Evaluator(self.compiled, self.ctx, self.choosers[at], self.unit, cut(self.drawn), cut(self.picks))
        out.past_blanks = self.past_blanks
        return out

    def repeated(self, given: pl.DataFrame, refs: Iterable[Ref]) -> Evaluator:
        """Each chooser once for each row of `given`, whose values stand in the columns it names. It gives the values
        of `refs` only, as it holds no column that they do not read."""
        times = given.height
        columns = {c for ref in refs for c in self.columns_read(ref)} - set(given.columns)
        row, at = np.repeat(np.arange(self.n), times), np.tile(np.arange(times), self.n)
        frame = self.choosers.select(sorted(columns | {self.id_col}))[row]
        out = Evaluator(self.compiled, self.ctx, frame.with_columns(given[at]), self.unit)
        for c in given.columns:  # the few values, not every row, tell its labels
            labels, codes = factorise(given[c].to_numpy())
            out._cache["factor", Ref("chooser", c)] = labels, codes[at]
        return out

    def columns_read(self, ref: Ref) -> set[str]:
        """The columns of the choosers that the value of a reference depends on."""
        if ref.ns == "chooser":
            return {ref.name}
        if ref.ns in self.ctx.relations:
            relation = self.ctx.relations[ref.ns]
            if isinstance(relation, str):  # the chooser's own row
                return {ref.name}
            ns, _, key = relation[1].rpartition(".")
            return self.columns_read(Ref(ns or "chooser", key))
        ends = [self.spec.od.get(ref.ns)] if ref.ns in ("orig", "dest") else self.spec.od.values()
        return {c for end in ends if isinstance(end, Ref) for c in self.columns_read(end)}

    def _per_row(self, values: np.ndarray) -> np.ndarray:
        """Values per alternative as (1, J), or the (n, J) of a model that holds only drawn ones."""
        return values if values.ndim == 2 else values[None, :]

    def warm_skims(self) -> None:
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
                periods.update(str(label) for label in self.od(key).labels)
        if names:
            warm(names, periods or None)
        for period in {r.pinned for r in refs if r.pinned}:  # a skim fixed to one period reads only that one
            warm({r.skim for r in refs if r.pinned == period}, {period})

    def _skim_block(self, ref: Ref, period: PeriodGroups, outbound: bool) -> np.ndarray | None:
        """A skim between every chooser's origin and every row of the alternatives table, shape (choosers,
        alternatives), read as one block of the matrix (its rows, then its columns) instead of a cell at a time.
        The cells are the ones `lookup` reads. None when the read is not that plain: a drawn sample, more than
        one period among the choosers, origins that are not whole numbers, or skims that are not `Skims` (a wrapper with
        its own `lookup`)."""
        skims = self._skims(ref)
        if self.alt_ids.ndim != 1:
            return None
        if not isinstance(skims, Skims) or not isinstance(period, PeriodGroups):
            return None
        orig = np.asarray(self.od("orig"))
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
        block = (skims.block if outbound else skims.block_back)(ref.skim, label, o, d)
        return np.asarray(block, dtype=float)

    def _skims(self, ref: Ref) -> Skims:
        if self.ctx.skims is None:
            raise DataError(f"{self.spec.name}: {ref} reads a skim, but the data context has no skims")
        return self.ctx.skims

    def od(self, key: str) -> Any:
        """What the spec's od: block gives each chooser for `key`: a zone, or for a period a PeriodGroups."""
        if key in ("period", "back_period"):  # tuned: grouped once, reused per skim
            ck = ("od_groups", key)
            if ck not in self._cache:
                value = self.spec.od.get(key)
                groups = self.factor(value) if isinstance(value, Ref) else factorise(np.full(self.n, value))
                self._cache[ck] = PeriodGroups(*groups)
            return self._cache[ck]
        value = self.spec.od.get(key)
        if isinstance(value, Ref):
            return self.resolve(value, template=False)
        return np.full(self.n, value, dtype=object)

    @cached_property
    def _trips(self) -> TripRows | None:
        """What the step holds of the skims between each chooser's origin and destination, when they do not fit in memory
        (`gathered`)."""
        step, skims = GATHERING.get(), self.ctx.skims
        if step is None or not isinstance(skims, Skims) or not self.n:
            return None
        reads, keys = set(), set()
        for ref in self.spec.requires():
            if ref.ns in LEGS and set(LEGS[ref.ns][:2]) == {"orig", "dest"}:
                frm, _, key = LEGS[ref.ns]
                reads.add(Read(ref.skim, ref.pinned or "", "" if ref.pinned else key, frm == "dest"))
                keys |= set() if ref.pinned else {key}
        zones = [np.asarray(self.od(end)) for end in ("orig", "dest")]
        if not all(z.dtype.kind in "iu" and has_zone(z).all() for z in zones):
            return None
        orig, dest = (skims.positions(z) for z in zones)
        trips = step.trips(self.compiled, skims, reads, self.unit, orig, dest)
        if trips is None:
            return None
        try:
            return TripRows(trips, reads, orig, dest, {key: self.od(key) for key in sorted(keys, reverse=True)})
        except KeyError:  # a trip in periods that the step did not find it in
            return None

    def _leg(self, ref: Ref, template: bool) -> np.ndarray:
        """The skim `ref` between the ends of its leg, for each chooser or for each of their alternatives."""
        frm, to, key = leg_by_alternative(ref.ns, self.spec.od) if template else LEGS[ref.ns]
        period = self.od(key)
        if {frm, to} == {"orig", ALT} and (block := self._skim_block(ref, period, frm == "orig")) is not None:
            return block
        shape = (self.n, self.J) if template else (self.n,)

        def zones(end: str) -> np.ndarray:
            if end == ALT:
                return np.broadcast_to(self._per_row(self.alt_ids), shape)
            own = self.od(end)
            return np.broadcast_to(own[:, None] if template else own, shape)

        if not template and {frm, to} == {"orig", "dest"} and (rows := self._trips) is not None:
            own = "" if ref.pinned else key
            return rows.leg(ref.skim, own, frm == "dest", _pinned(ref, period, shape))
        o, d = zones(frm), zones(to)
        skims, period = self._skims(ref), _pinned(ref, period.broadcast(shape) if template else period, shape)
        if ref.ns in VIA_NS:
            return _leg_lookup(skims, ref.skim, o, d, period)
        return skims.lookup(ref.skim, o, d, period)

    def resolve(self, ref: Ref, template: bool) -> np.ndarray:
        """The value of a reference, such as od.car_time or person.age."""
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
            out = col(ctx.zone_values(ref.name, self.od("orig")))
        elif ref.ns == "dest":
            if template and not own_destination(self.spec.od):
                out = self._per_row(ctx.zone_values(ref.name, self.alt_ids))
            else:
                out = col(ctx.zone_values(ref.name, self.od("dest")))
        elif ref.ns == "via":
            out = col(self._via_values(ref.name))
        elif ref.ns in LEGS:
            out = self._leg(ref, template)
        elif ref.ns == "alt":  # a column of the alternatives table
            if not self.spec.alternatives_from:
                raise SpecError(f"{ref} needs alternatives_from")
            vals = ctx.every_row(self.spec.alternatives_from)[ref.name].to_numpy()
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
            out = self.submodel_logsum(ref.name, template)
        else:
            raise DataError(f"cannot resolve {ref}")
        self._cache[key] = out
        return out

    def _via_values(self, column: str) -> np.ndarray:
        """A column of the zone each chooser goes through, blank for one who has none (a tour without a lot)."""
        zones = np.asarray(self.od("via"))
        there = has_zone(zones)
        if there.all():
            return self.ctx.zone_values(column, zones)
        values = self.ctx.zone_values(column, zones[there].astype(np.int64))
        out = np.full(self.n, np.nan) if values.dtype.kind in "biuf" else np.full(self.n, None, dtype=object)
        out[there] = values
        return out

    def _table_rows(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The row of the alternatives table in each (row, column)."""
        return cols if self.drawn is None else self.drawn[rows, cols]

    def _ids_at(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """The alternative's id in each (row, column)."""
        return self.every_alt_id[self._table_rows(rows, cols)]

    @property
    def _logsum_stop(self) -> Callable[[DataError], None] | None:
        """What is done with the stop of a model whose logsum this one reads: None raises it."""
        return self._stop_in_logsum if self.past_blanks else None

    def _stop_in_logsum(self, error: DataError) -> None:
        """Go on past the choosers whom a missing value keeps from having the logsum."""
        if not isinstance(error, BlankUtilities):
            raise error

    def submodel_logsum(self, name: str, template: bool) -> np.ndarray:
        """The logsum of sub-model `name` for each chooser, or for each of their alternatives: the sub-model's
        destination is then the alternative, or what logsum_inputs: sets is read from it."""
        sub = self.compiled.submodels[name]
        given = getattr(self.spec, "logsum_inputs", {}).get(name) or {}
        inputs = {col: v for col, v in given.items() if isinstance(v, Ref)}
        fixed = {col: v for col, v in given.items() if not isinstance(v, Ref)}
        choosers = self.choosers.with_columns(pl.lit(v).alias(col) for col, v in fixed.items())
        if not template:
            computed(sub.spec.name, choosers.height, kernel=False)
            return sub.numpy_logsums(self.ctx, choosers, self.spec.choosers, self._logsum_stop)
        if inputs:  # logsum per alternative attributes
            return self._submodel_logsum_by_inputs(sub, inputs, choosers)
        dest = sub.spec.od.get("dest")
        if not (isinstance(dest, Ref) and dest.ns == "chooser"):
            raise SpecError(f"sub-model {name!r} needs od.dest as a chooser column to be used per destination")
        # with a sample the drawn pairs only: the rest are unavailable
        pairs = np.divmod(np.arange(self.n * self.J), self.J) if self.picks is None else np.nonzero(self.picks)
        row, zone = pairs[0], self._table_rows(*pairs)

        def logsums(q: np.ndarray | slice) -> np.ndarray:
            return sub.pair_logsums(
                self.ctx,
                choosers,
                row[q],
                self.every_alt_id,
                zone[q],
                self.spec.choosers,
                stop=self._logsum_stop,
                among=len(row),
            )

        out, kept = np.zeros((self.n, self.J)), KEPT.get()
        if kept is None or self.picks is None or self.past_blanks or not sub.many_pairs(len(row)):
            out[pairs] = logsums(slice(None))
        else:
            out[pairs] = kept.read(name, self.ids, row, zone, len(self.every_alt_id), logsums)
        return out

    def _submodel_logsum_by_inputs(self, sub, inputs: dict, choosers: pl.DataFrame) -> np.ndarray:
        """Port addition. The sub-model sees each chooser once per distinct combination of
        the alternative columns in `inputs` (sub-model chooser column -> alt.<column>),
        e.g. tour mode logsums per (out_period, in_period) of a departure-duration choice.
        With a sample: it sees each chooser once per drawn alternative."""
        assert self.spec.alternatives_from is not None
        alts = self.ctx.every_row(self.spec.alternatives_from)
        if self.picks is not None:
            out, pairs = np.zeros((self.n, self.J)), np.nonzero(self.picks)
            rows, at = pairs[0], self._table_rows(*pairs)
            if varies_for(sub.spec, inputs, self.ctx.id_column(self.spec.alternatives_from)):
                # the zone is the sub-model's origin
                out[pairs] = sub.pair_logsums(
                    self.ctx,
                    choosers,
                    rows,
                    self.every_alt_id,
                    at,
                    self.spec.choosers,
                    varies="orig",
                    stop=self._logsum_stop,
                )
                return out
            base = choosers.drop([c for c in inputs if c in choosers.columns])
            drawn = lambda s: base[rows[s]].with_columns(
                pl.Series(c, alts[ref.name].to_numpy()[at[s]]) for c, ref in inputs.items()
            )
            out[pairs] = sub.row_logsums(self.ctx, rows.size, drawn, self.spec.choosers, self._logsum_stop)
            return out
        keys = pl.DataFrame({col: alts[ref.name] for col, ref in inputs.items()})
        uniq = keys.unique(maintain_order=True)
        inverse = (
            keys.with_row_index("_j")
            .join(uniq.with_row_index("_k"), on=list(keys.columns), how="left", nulls_equal=True)
            .sort("_j")["_k"]
            .to_numpy()
        )
        base = choosers.drop([c for c in keys.columns if c in choosers.columns])
        return sub.repeated_logsums(self.ctx, base, uniq, self.spec.choosers, self._logsum_stop)[:, inverse]

    def eval(self, node: ast.AST, template: bool) -> Any:
        """The value of an expression."""
        key = attribute_key(node)  # an attribute is evaluated once per bind
        if key is not None:
            ck = ("local", key, template)
            if ck not in self._cache:
                self._cache[ck] = self._eval_node(node, template)
            return self._cache[ck]
        return self._eval_node(node, template)

    def _eval_node(self, node: ast.AST, template: bool):
        ev = lambda n: self.eval(n, template)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.List):  # after in and not in
            return ast.literal_eval(node)
        if is_list_read(node):
            assert self.spec.constants is not None
            return self.spec.constants.values[listed_name(node)]
        if is_param_leaf(node):
            return self._param(node, template)
        if isinstance(node, ast.Attribute):
            assert isinstance(node.value, ast.Name)
            return self.resolve(Ref(node.value.id, node.attr), template)
        if isinstance(node, ast.BinOp | ast.UnaryOp | ast.BoolOp | ast.Compare | ast.Call):
            if template and self._large_zones is not None and self._large_zones.has(node):
                return self._large_zones.value(node, self)
            return apply_numpy(node, ev)  # operators and functions: one table, expressions.py
        raise SpecError(f"unsupported node {type(node).__name__}")

    def _param(self, node, template: bool):
        """Parameter values per chooser: p.name, or p.name[i, ...] indexed by
        alternatives (constants) and data (looked up per chooser)."""
        read = param_read(node)
        cache_key = ("param", read.text)
        if cache_key not in self._cache:
            self._cache[cache_key] = self._per_key(read, self.compiled.parameter, float)
        values = self._cache[cache_key]
        return values[:, None] if template else values

    def value_rows(self, more: Iterable[ParamRead] = ()) -> dict[str, np.ndarray]:
        """For estimation: each parameter the effective coefficients read, as the spec writes it, and the row of
        `CompiledModel.values` that gives each chooser its value. more: other parameters of the spec to say it of."""
        reads = [r for key in self.compiled.coef_names for r in self.spec.effective[key].param_reads]
        found = {r.text: r for r in (*reads, *more)}
        return {text: self._per_key(r, self.compiled.value_row, np.int64) for text, r in found.items()}

    def _per_key(self, read: ParamRead, value: Callable[[str, tuple], float], dtype: Any) -> np.ndarray:
        """value(name, key) of a parameter, at the key each chooser has."""
        idx = [
            self.factor(k) if isinstance(k, Ref) else (np.array([str(k)]), np.zeros(self.n, dtype=np.int64))
            for k in read.index
        ]
        if not idx:
            return np.broadcast_to(np.asarray(value(read.name, ()), dtype), (self.n,))
        # tuned: mixed-radix integer code per chooser, one parameter lookup per distinct key
        code = np.zeros(self.n, dtype=np.int64)
        for labels, inv in idx:
            code = code * len(labels) + inv
        size = int(np.prod([len(labels) for labels, _ in idx], dtype=float))
        if size <= max(self.n, 1024):  # few possible keys: index a table of them, no sort
            uniq, inverse = np.flatnonzero(np.bincount(code, minlength=size)), code
            lookup = np.empty(size, dtype)
            at = uniq
        else:
            uniq, inverse = np.unique(code, return_inverse=True)
            lookup = np.empty(len(uniq), dtype)
            at = np.arange(len(uniq))
        for i, c in zip(at.tolist(), uniq.tolist()):
            key = []
            for labels, _ in reversed(idx):
                c, r = divmod(int(c), len(labels))
                key.append(str(labels[r]))
            lookup[i] = value(read.name, tuple(reversed(key)))
        return lookup[inverse.ravel()] if self.n else np.empty(0, dtype)

    def factor(self, ref: Ref) -> tuple[np.ndarray, np.ndarray]:
        """(labels, codes) for a data reference, computed once per bind (tuned)."""
        key = ("factor", ref)
        if key not in self._cache:
            self._cache[key] = factorise(np.asarray(self.resolve(ref, template=False)))
        return self._cache[key]

    def coef(self, name: str) -> np.ndarray:
        """One effective coefficient per chooser (a view of one number where it doesn't vary)."""
        key = ("coef", name)
        if key not in self._cache:
            value = np.asarray(self.eval(self.spec.effective[name].tree, False), dtype=float)
            self._cache[key] = np.broadcast_to(value, (self.n,))
        return self._cache[key]

    def _segments(self) -> tuple[np.ndarray, np.ndarray]:
        """(the shadow price segment labels of these choosers, which of them each has); "*" when unsegmented."""
        sp = self.spec.shadow_pricing
        if sp is None:
            raise SpecError(f"{self.spec.name}: the spec has no shadow_pricing block")
        if sp.segment is None:
            return np.array([ALL][: self.n]), np.zeros(self.n, dtype=np.int64)  # no chooser, no segment
        return self.factor(sp.segment)

    def shadow_segments(self) -> np.ndarray:
        """Shadow price segment label of every chooser ("*" when unsegmented)."""
        labels, codes = self._segments()
        return labels.astype(object)[codes]

    def price_rows(self, prices: ShadowPrices) -> np.ndarray:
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
            T = np.broadcast_to(np.asarray(one.eval(sp.supply.tree, True), float), (len(rows), one.J))
            at = [i for i, s in enumerate(segments) if str(s) in first]
            out[at] = T
        if not np.isfinite(out).all() or (out < 0).any():
            raise DataError(f"{self.spec.name}: shadow price supply {sp.supply.source!r} must be finite and >= 0")
        return out


class _LargeZones:
    """The expressions of a model over every small zone that read the zone only through skims from or to the chooser's.

    Small zones in one large zone share the value, but for the pairs that the skims list. So an expression is worked out
    for one small zone of each large one, laid out over them all, and worked out once more at the listed pairs.

    `values` is given to each call and not kept: an evaluator that its own part leads back to would stay in memory with
    all its arrays until Python looks for such circles."""

    def __init__(self, values: Evaluator, skims: TwoZoneSkims):
        self.skims, self.od = skims, values.spec.od
        self.of_chooser = {"chooser", "orig", *values.ctx.relations}
        at = skims.positions(values.alt_ids)
        self.column = np.full(len(skims.zone_ids), -1)  # of each zone of the skims, among the alternatives
        self.column[at] = np.arange(len(at))
        _, first, self.large = np.unique(skims.large_at[at], return_index=True, return_inverse=True)
        ctx = replace(values.ctx, skims=skims.unpaired)
        self.between = Evaluator(values.compiled, ctx, values.choosers, values.unit, drawn=first)

    def has(self, node: ast.AST) -> bool:
        """Whether an expression reads a zone in no other way than through such skims."""
        legs = {r for r in _refs(node) if r.ns in SKIM_NS}
        return (
            bool(legs)
            and all({*leg_by_alternative(r.ns, self.od)[:2]} == {"orig", ALT} for r in legs)
            and all(r in legs or r.ns in self.of_chooser for r in _refs(node))
        )

    def value(self, node: ast.AST, values: Evaluator) -> np.ndarray:
        """The expression for every chooser and small zone."""
        out = np.broadcast_to(self.between.eval(node, True), (values.n, self.between.J))[:, self.large]
        row, column = self._listed(node, values)
        if len(row):
            each = Evaluator(values.compiled, values.ctx, values.choosers[row], values.unit, drawn=column[:, None])
            out[row, column] = np.asarray(each.eval(node, True))[:, 0]
        return out

    def _listed(self, node: ast.AST, values: Evaluator) -> tuple[np.ndarray, np.ndarray]:
        """The (chooser, alternative) that a pair skim the expression reads has a pair for, each once."""
        small, J = self.skims.small, values.J
        orig, found = self.skims.positions(values.od("orig")), [np.empty(0, np.int64)]
        for ref in {r for r in _refs(node) if r.ns in SKIM_NS and r.skim in small.pairs}:
            out = leg_by_alternative(ref.ns, self.od)[0] == "orig"
            row, at = (small.pairs[ref.skim] if out else small.transposed(ref.skim)).of(orig)
            column = self.column[at]
            found.append((row * J + column)[column >= 0])
        row, column = np.divmod(np.unique(np.concatenate(found)), J)
        return row, column
