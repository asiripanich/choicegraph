"""Choices among entities (firms choosing buildings, households choosing zones): the spec's grammar, and running one.

    model: firm_location
    chooser: firms[relocating]
    alternatives: buildings[vacant_floorspace > 0]
    utility:
      - p.access * travel.logsum(zone, purpose=work)
      - p.rent   * price
    shadow_pricing: {supply: vacant_floorspace, demand: space_need, balance: ceiling}

Bare names are attributes of the alternative (price is the building's price), chooser.x is the chooser's, and
package.measure(attr, by=value) looks up a measure another package published, at the alternative's attr. This compiles
to the same IR as a destination model (one template alternative over the entity table), so the engine, explain and
estimation export are shared.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field, replace

import numpy as np
import polars as pl

from ..errors import DataError, SpecError
from ..engine import (
    BoundModel,
    CompiledModel,
    probabilities_and_logsums,
)
from ..rng import RandomStreams, alt_keys, pick_with_errors
from ..spec import ChoiceModel, model_name, template_alternative, utility_terms
from ..spec_tree import FUNCTIONS, PARAM
from . import expr as cexpr
from .choice import ChoiceResult, _finish, weights_of
from .chunks import all_at_once, bound_chunks
from .capacity import EntityShadowPrice, Solve, balance
from ..no_alternative import closed_by_prices

_TARGET = re.compile(r"^\s*([A-Za-z_]\w*)\s*(?:\[(.*)\])?\s*$")
ALT = "_alt"


@dataclass(frozen=True)
class MeasureRef:
    column: str  # column added to the alternatives table
    measure: str  # travel.logsum
    at: str  # attribute of the alternative holding the measure key (zone)
    by: tuple  # (("purpose", "work"),)

    def __str__(self) -> str:
        extra = "".join(f", {k}={v}" for k, v in self.by)
        return f"{self.measure}({self.at}{extra})"


@dataclass
class EntityChoice:
    spec: ChoiceModel
    chooser: str
    chooser_filter: str | None
    alternatives: str
    alt_filter: str | None
    measures: list[MeasureRef] = field(default_factory=list)
    shadow_pricing: EntityShadowPrice | None = None
    source: str = ""

    @property
    def name(self) -> str:
        return self.spec.name

    def reads(self) -> dict[str, set[str]]:
        """What the model reads, for lint and the graph: chooser and alternative
        attributes, namespaces and measures."""
        alt, chooser, other = set(), set(), set()
        for r in self.spec.requires():
            if r.ns == "dest":
                if not r.name.startswith("_m"):
                    alt.add(r.name)
            elif r.ns == "chooser":
                chooser.add(r.name)
            else:
                other.add(str(r))
        for f in (self.chooser_filter,):
            if f:
                chooser |= cexpr.names(cexpr.parse(f))
        if self.alt_filter:
            alt |= cexpr.names(cexpr.parse(self.alt_filter))
        if self.shadow_pricing:
            alt.add(self.shadow_pricing.supply)
            if self.shadow_pricing.demand:
                chooser.add(self.shadow_pricing.demand)
        measures = list(self.measures)
        alt |= {m.at for m in self.measures}
        return {"alternatives": alt, "chooser": chooser, "other": other, "measures": {m.measure for m in measures}}


def _split_target(text: str, where: str) -> tuple[str, str | None]:
    m = _TARGET.match(str(text))
    if not m:
        raise SpecError(f"{where}: expected entity or entity[filter], got {text!r}")
    f = m.group(2)
    if f is not None:
        cexpr.parse(f, where)
    return m.group(1), f


class _Rewrite(ast.NodeTransformer):
    """Bare names -> dest.name; package.measure(...) -> dest._mN."""

    def __init__(self, where: str):
        self.where = where
        self.measures: list[MeasureRef] = []

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if len(node.args) != 1 or not isinstance(node.args[0], ast.Name):
                raise SpecError(
                    f"{self.where}: {ast.unparse(node)!r}: a measure takes the attribute that "
                    f"holds its key, e.g. travel.logsum(zone, purpose=work)"
                )
            by = []
            for kw in node.keywords:
                v = kw.value
                if isinstance(v, ast.Name):
                    val = v.id
                elif isinstance(v, ast.Constant):
                    val = str(v.value)
                else:
                    raise SpecError(f"{self.where}: {ast.unparse(node)!r}: keyword values must be plain words")
                by.append((kw.arg, val))
            ref = MeasureRef(f"_m{len(self.measures)}", f"{f.value.id}.{f.attr}", node.args[0].id, tuple(by))
            for have in self.measures:
                if (have.measure, have.at, have.by) == (ref.measure, ref.at, ref.by):
                    ref = have
                    break
            else:
                self.measures.append(ref)
            return ast.copy_location(ast.Attribute(ast.Name("dest", ast.Load()), ref.column, ast.Load()), node)
        return self.generic_visit(node)

    def visit_Attribute(self, node):
        return node  # p.x, chooser.x, person.x stay as they are

    def visit_Name(self, node):
        if node.id in FUNCTIONS or node.id == PARAM:
            return node
        return ast.copy_location(ast.Attribute(ast.Name("dest", ast.Load()), node.id, ast.Load()), node)


def _entity_spec(
    name: str, chooser: str, alts: str, utility, available, coefficients: str | None, where: str
) -> tuple[ChoiceModel, list[MeasureRef]]:
    """One template alternative over the alternatives' rows: bare names read the
    alternative, chooser.x the chooser, package.measure(attr) a published measure."""
    rw = _Rewrite(where)

    def rewritten(text: str, at: str) -> str:
        try:
            tree = ast.parse(" ".join(text.split()), mode="eval").body
        except SyntaxError as exc:
            raise SpecError(f"{at}: cannot parse: {exc.msg}") from None
        return ast.unparse(rw.visit(tree))

    a_where = f"{name}.available"
    alternative, effective = template_alternative(
        ALT,
        rewritten(" + ".join(f"({u})" for u in utility_terms(utility, where)), where),
        None if available is None else rewritten(str(available), a_where),
        where,
        a_where,
    )
    spec = ChoiceModel(
        name=name,
        choosers=chooser,
        alternatives=(alternative,),
        alternatives_from=alts,
        coefficients=coefficients,
        effective=effective,
    )
    return spec, rw.measures


def parse_entity_choice(raw: dict, source: str = "") -> EntityChoice:
    name = model_name(raw)
    unknown = set(raw) - {
        "model",
        "chooser",
        "alternatives",
        "utility",
        "available",
        "shadow_pricing",
        "coefficients",
        "description",
        "reasons",
    }
    if unknown:
        raise SpecError(f"{name}: unknown keys {sorted(unknown)}")
    chooser, cfilter = _split_target(raw["chooser"], f"{name}.chooser")
    alts, afilter = _split_target(raw["alternatives"], f"{name}.alternatives")
    coefficients = raw.get("coefficients")
    if coefficients is not None and not isinstance(coefficients, str):
        raise SpecError(f"{name}.coefficients: name a coefficient CSV file, e.g. coefficients: {name}.csv")
    spec, measures = _entity_spec(
        name, chooser, alts, raw["utility"], raw.get("available"), coefficients, f"{name}.utility"
    )
    cap = EntityShadowPrice.parse(raw["shadow_pricing"], name) if raw.get("shadow_pricing") else None
    if "reasons" in raw:
        from .reasons import parse_reasons

        spec = replace(spec, reasons=parse_reasons(raw["reasons"], name))
    return EntityChoice(spec, chooser, cfilter, alts, afilter, measures, cap, source)


def _with_measures(name: str, measures, table: pl.DataFrame, entity: str, world) -> pl.DataFrame:
    """The table with a column for each measure a utility reads, looked up at its attribute."""
    for m in measures:
        values = world.measure(m.measure)
        if values is None:
            raise DataError(f"{name}: no package has published {m.measure}; run the package that publishes it first")
        for k, v in m.by:
            if k not in values.columns:
                raise DataError(f"{name}: {m.measure} has no index {k!r}")
            values = values.filter(pl.col(k).cast(pl.String) == v)
        if not values.height:
            raise DataError(f"{name}: {m} has no values")
        if m.at not in table.columns:
            raise DataError(f"{name}: {entity} has no attribute {m.at!r} for {m}")
        looked = table.select(pl.col(m.at).cast(pl.Int64).alias("key")).join(
            values.select("key", "value"), on="key", how="left", maintain_order="left"
        )["value"]
        if looked.null_count():
            raise DataError(f"{name}: {m} is missing for {looked.null_count()} {entity}")
        table = table.with_columns(looked.alias(m.column))
    return table


def run_entity(
    model: EntityChoice,
    compiled: CompiledModel,
    snap,
    choosers: pl.DataFrame,
    alternatives: pl.DataFrame,
    world,
    *,
    streams: RandomStreams,
    kind: str = "micro",
    table=None,
    solve: Solve | None = None,
    start: tuple[np.ndarray, np.ndarray] | None = None,
) -> ChoiceResult:
    """A choice among entities, with shadow prices when the spec has a shadow_pricing: block
    (solved as `solve` says: the block's method: and its settings). `start`: (alternative keys, prices) to start
    from, a loop's iteration before; an alternative it does not hold starts at 0."""
    decl = world.decl
    akey = decl.entities[model.alternatives].key
    if model.chooser_filter:
        choosers = choosers.filter(
            cexpr.to_polars(cexpr.parse(model.chooser_filter), schema=choosers.schema, constants=decl.constants)
        )
    if model.alt_filter:
        alternatives = alternatives.filter(
            cexpr.to_polars(cexpr.parse(model.alt_filter), schema=alternatives.schema, constants=decl.constants)
        )
    if not alternatives.height:
        raise DataError(f"{model.name}: no {model.alternatives} pass the filter {model.alt_filter!r}")
    alternatives = _with_measures(model.name, model.measures, alternatives, model.alternatives, world)
    if not choosers.height:
        return ChoiceResult.empty(
            model.name, model.chooser, kind, alternatives=model.alternatives, alt_ids=alternatives[akey].to_numpy()
        )
    ctx = snap.context(
        model.chooser, choosers=choosers, alternatives=model.alternatives, alt_table=alternatives, table=table
    )
    # choosers given: they may be rows of the alternatives' entity
    if model.shadow_pricing is None:  # in chunks of choosers that fit the step's chunk_mb
        parts = [
            _entity_part(model, bound, alternatives, streams, kind) for bound in bound_chunks(compiled, ctx, choosers)
        ]
        return ChoiceResult.joined(parts)
    with all_at_once("shadow pricing needs every chooser's utilities"):
        return _entity_part(model, compiled.bind(ctx, choosers), alternatives, streams, kind, solve, start)


def _entity_part(
    model: EntityChoice,
    bound: BoundModel,
    alternatives: pl.DataFrame,
    streams,
    kind: str,
    solve: Solve | None = None,
    start: tuple[np.ndarray, np.ndarray] | None = None,
) -> ChoiceResult:
    """The choices of the choosers bound (all of them when the model has shadow prices)."""
    U0 = bound.utilities()
    alt_ids = bound.alt_ids.astype(np.int64)
    cap_result, extra = None, None
    if model.shadow_pricing is not None:
        cap, how = model.shadow_pricing, solve or Solve()
        size = bound.choosers[cap.demand].to_numpy().astype(float) if cap.demand else np.ones(bound.n)
        supply = alternatives[cap.supply].to_numpy().astype(float)
        begin = None
        if start is not None:  # the prices of the loop's iteration before, by alternative key
            was = dict(zip(np.asarray(start[0], np.int64).tolist(), np.asarray(start[1], float).tolist(), strict=True))
            begin = np.array([was.get(int(a), 0.0) for a in alt_ids.tolist()])
        cap_result = balance(
            U0,
            size * weights_of(bound),
            supply,
            cap.balance,
            damping=how.damping,
            tol=how.tolerance,
            max_iter=how.max_iterations,
            start=begin,
        )
        c = np.where(np.isfinite(cap_result.constants), cap_result.constants, 0.0)
        extra = {"shadow_price": (c, True)}
        U = U0 + cap_result.constants[None, :]
    else:
        U = U0
    P, LS = probabilities_and_logsums(U)
    closed = np.isneginf(LS)
    if closed.any():  # the bind stopped for utilities of -inf, so prices closed what was left
        assert cap_result is not None
        raise closed_by_prices(bound, closed, cap_result.constants)
    ids = bound.ids.astype(np.int64)
    return _finish(
        bound,
        P,
        LS,
        kind=kind,
        streams=streams,
        option_values=alt_ids,
        errors=lambda draws, rows: pick_with_errors(  # an error per chooser and entity, by their keys
            U if rows is None else U[rows], ids if rows is None else ids[rows], alt_keys(alt_ids), draws
        ),
        extra=extra,
        alternatives=model.alternatives,
        capacity=cap_result,
        alt_ids=alt_ids,
    )
