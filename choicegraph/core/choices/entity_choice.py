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
import warnings
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ... import group_values
from ...data import DataContext, key_text, key_texts
from ...engine import BoundModel, CompiledModel, probabilities_and_logsums
from ...errors import DataError, SpecError
from ...group_values import Reader
from ...no_alternative import closed_by_prices
from ...random_draws import RandomStreams, alt_keys, pick_with_errors
from ...shadow_prices import for_takers
from ...spec import ChoiceModel, model_name, template_alternative, utility_terms
from ...spec_expressions import FUNCTIONS, PARAM
from ..tables import table_formulas as cexpr
from .choice import ChoiceResult, ChoiceSummary, choices_from, weights_of
from .chunks import all_at_once, bound_chunks
from .entity_shadow_prices import CapacityResult, EntityShadowPrice, Solve, balance

if TYPE_CHECKING:
    from ..steps.step_context import StepContext

_TARGET = re.compile(r"^\s*([A-Za-z_]\w*)(?:\s*\[(.*)\])?\s*$")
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
        """What the model reads, for check and the graph: chooser and alternative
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
    if f is not None and (counts := cexpr.aggregates(cexpr.parse(f, where))):
        raise SpecError(
            f"{where}: a filter cannot count or sum other rows: {ast.unparse(counts[0])!r}; make it a derived column of "
            f"{m.group(1)} in entities.yaml and filter on that"
        )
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
            return ast.Attribute(ast.Name("dest", ast.Load()), ref.column, ast.Load())
        return self.generic_visit(node)

    def visit_Attribute(self, node):
        return node  # p.x, chooser.x, person.x stay as they are

    def visit_Name(self, node):
        if node.id in FUNCTIONS or node.id == PARAM:
            return node
        return ast.Attribute(ast.Name("dest", ast.Load()), node.id, ast.Load())


def _entity_spec(
    name: str, chooser: str, alts: str, utility, available, coefficients: str | None, where: str, own: Reader | None
) -> tuple[ChoiceModel, list[MeasureRef]]:
    """One template alternative over the alternatives' rows: bare names read the
    alternative, chooser.x the chooser, package.measure(attr) a published measure."""
    rw = _Rewrite(where)

    def rewritten(text: str, at: str) -> str:
        try:
            tree = ast.parse(cexpr.one_line(text), mode="eval").body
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
        own,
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
    name, numbers = model_name(raw), group_values.now()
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
    own = None if numbers is None else numbers.of(chooser)
    cfilter = own.formula(cfilter) if own is not None and cfilter is not None else cfilter
    alts, afilter = _split_target(raw["alternatives"], f"{name}.alternatives")
    coefficients = raw.get("coefficients")
    if coefficients is not None and not isinstance(coefficients, str):
        raise SpecError(f"{name}.coefficients: name a coefficient CSV file, e.g. coefficients: {name}.csv")
    spec, measures = _entity_spec(
        name, chooser, alts, raw["utility"], raw.get("available"), coefficients, f"{name}.utility", own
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
            values = values.filter(key_texts(values[k]) == key_text(v))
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


def _passing(ctx: StepContext, entity: str, table: pl.DataFrame, keep: str | None) -> pl.DataFrame:
    """The rows of the entity that pass a filter, which may read through links (home.cbd == 1)."""
    if keep is None:
        return table
    world, tree = ctx.project.world, cexpr.parse(keep)
    read = table.with_columns(world.snapshot().path_values(entity, table, cexpr.paths(tree), ctx.table).values())
    kept = read.filter(cexpr.condition(tree, schema=read.schema, constants=world.decl.constants))
    return kept.select(table.columns)


def inputs(
    ctx: StepContext, model: EntityChoice, only: pl.DataFrame | None = None
) -> tuple[DataContext, pl.DataFrame, pl.DataFrame]:
    """(data context, choosers, alternatives): what the model computes utilities for, the two tables after their filters,
    with the measures the utilities read as columns of the alternatives. The choosers are bound as they are given, not
    read from the context, since they may be rows of the alternatives' table.
    only: a table with the keys of the choosers wanted (default: all)."""
    world = ctx.project.world
    choosers, alternatives = ctx.table(model.chooser), ctx.table(model.alternatives)
    if only is not None:
        choosers = choosers.join(only, on=world.decl.entities[model.chooser].key, how="semi", maintain_order="left")
    choosers = _passing(ctx, model.chooser, choosers, model.chooser_filter)
    alternatives = _passing(ctx, model.alternatives, alternatives, model.alt_filter)
    if not alternatives.height:
        raise DataError(f"{model.name}: no {model.alternatives} pass the filter {model.alt_filter!r}")
    alternatives = _with_measures(model.name, model.measures, alternatives, model.alternatives, world)
    data = world.snapshot().context(
        model.chooser, choosers=choosers, alternatives=model.alternatives, alt_table=alternatives, table=ctx.table
    )
    return data, choosers, alternatives


def _amounts(told: str, column: str, table: pl.DataFrame, entity: str, ids: np.ndarray) -> np.ndarray:
    """The column of a shadow_pricing: demand or supply, which has an amount for every row."""
    amounts = table[column].to_numpy().astype(float)
    bad = ids[~(np.isfinite(amounts) & (amounts >= 0))]
    if len(bad):
        some = ", ".join(map(str, bad[:5].tolist())) + (", ..." if len(bad) > 5 else "")
        raise DataError(f"{told}: {column} is missing, infinite or below 0 for {len(bad):,} {entity}, e.g. ids {some}")
    return amounts


def prices(
    model: EntityChoice, bound: BoundModel, alternatives: pl.DataFrame, how: Solve, start: np.ndarray | None = None
) -> CapacityResult:
    """The constant of each alternative that makes the demand of all the choosers, bound together, fit its supply
    (the spec's shadow_pricing:). start: the constants to start from (default: 0)."""
    cap = model.shadow_pricing
    assert cap is not None  # the caller asks only for a spec that has the block
    where, size = f"{model.name}.shadow_pricing", np.ones(len(bound.ids))
    if cap.demand:
        size = _amounts(f"{where}.demand", cap.demand, bound.choosers, model.chooser, bound.ids)
    found = balance(
        bound.utilities(),
        size * weights_of(bound),
        _amounts(f"{where}.supply", cap.supply, alternatives, model.alternatives, bound.alt_ids),
        cap.balance,
        damping=how.damping,
        tol=how.tolerance,
        max_iter=how.max_iterations,
        start=start,
    )
    if not found.converged:
        said = how.not_settled(model.name, cap.balance, bound.alt_ids, found.supply, found.demand, found.takers)
        warnings.warn(said, stacklevel=2)
    return found


def choose(ctx: StepContext, model: EntityChoice, compiled: CompiledModel) -> ChoiceResult:
    """The choices of the step's choice among entities, with shadow prices when the spec has a shadow_pricing: block.
    The step's own block says how they are solved, and a loop's iteration starts from the prices of the one before, so
    it needs few rounds."""
    how = Solve.of_step(ctx.step.options, model.name)
    data, choosers, alternatives = inputs(ctx, model)
    if not choosers.height:
        ids = alternatives[ctx.project.declarations.entities[model.alternatives].key].to_numpy()
        return ChoiceResult.empty(model.name, model.chooser, ctx.mode, alternatives=model.alternatives, alt_ids=ids)
    if model.shadow_pricing is None:  # in chunks of choosers that fit the step's chunk_mb
        parts: list[ChoiceResult] = []
        for bound in bound_chunks(compiled, data, choosers):
            parts.append(_choices(model, bound, ctx.streams, ctx.mode).after(parts[0] if parts else None))
        return ChoiceResult.joined(parts)
    with all_at_once("shadow pricing needs every chooser's utilities"):
        bound = compiled.bind(data, choosers)
        found = prices(model, bound, alternatives, how, _start(ctx.iteration_before(model.name), bound.alt_ids))
        return _choices(model, bound, ctx.streams, ctx.mode, found)


def _start(before: ChoiceSummary | None, alt_ids: np.ndarray) -> np.ndarray | None:
    """The prices these alternatives had in the loop's iteration before, 0 for one that was not there; None in the first
    iteration and outside a loop."""
    cap = None if before is None else before.capacity
    if before is None or cap is None or before.alt_ids is None or len(before.alt_ids) != len(cap.constants):
        return None
    was = dict(zip(before.alt_ids.astype(np.int64).tolist(), cap.constants.tolist(), strict=True))
    return np.array([was.get(a, 0.0) for a in alt_ids.astype(np.int64).tolist()])


def _choices(
    model: EntityChoice, bound: BoundModel, streams: RandomStreams, kind: str, found: CapacityResult | None = None
) -> ChoiceResult:
    """The choices of the choosers bound, at the shadow prices found."""
    U, extra = bound.utilities(), None
    if found is not None:
        U = U + for_takers(U, found.constants)
        extra = {"shadow_price": (np.where(np.isfinite(found.constants), found.constants, 0.0), True)}
    P, LS = probabilities_and_logsums(U)
    closed = np.isneginf(LS)
    if closed.any():  # the bind stopped for utilities of -inf, so prices closed what was left
        assert found is not None
        raise closed_by_prices(bound, closed, found.constants)
    ids, alt_ids = bound.ids.astype(np.int64), bound.alt_ids.astype(np.int64)
    return choices_from(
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
        capacity=found,
        alt_ids=alt_ids,
    )
