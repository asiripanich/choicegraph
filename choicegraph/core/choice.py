"""Running choice models on a dated snapshot, and the entity choice grammar.

Two kinds of model run here:

* named alternatives (tour mode, car ownership, survive or die): any spec the
  engine already reads;
* choices among entities (firms choosing buildings, households choosing
  zones), written in the plan's grammar:

      model: firm_location
      chooser: firms[relocating]
      alternatives: buildings[vacant_floorspace > 0]
      utility:
        - p.access * travel.logsum(zone, purpose=work)
        - p.rent   * price
      capacity: {supply: vacant_floorspace, demand: space_need, balance: price}

  Bare names are attributes of the alternative (price is the building's
  price), chooser.x is the chooser's, and package.measure(attr, by=value)
  looks up a measure another package published, at the alternative's attr.
  This compiles to the same IR as a destination model (one template
  alternative over the entity table), so the engine, explain and estimation
  export are shared.

Both log every choice; micro runs draw with keyed random streams, fractional
runs log probabilities.
"""

from __future__ import annotations

import ast
import functools
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from .._yaml import load_yaml
from ..data import DataError
from ..engine import BIND_GATE, OPEN, CompiledModel, compile_model, keeping_sample_rows
from ..rng import RandomStreams, alt_keys, pick, pick_with_errors
from ..yaml_lines import at_file
from ..spec import (
    AT,
    FUNCTIONS,
    PARAM,
    Alternative,
    ChoiceModel,
    Expr,
    SpecError,
    Term,
    _is_one,
    _linearise,
    _param_key,
    _parse_expr,
    load_spec,
    reused,
    utility_terms,
)
from . import expr as cexpr
from .extensions import find_spec_type
from .capacity import Capacity, CapacityResult, balance
from .match import Match, stable_match
from .reasons import keep_mask
from ..no_alternative import BlankUtilities
from .skip import SKIPPER, skip_choosers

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
    capacity: Capacity | None = None
    source: str = ""
    match: Match | None = None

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
        if self.capacity:
            alt.add(self.capacity.supply)
            if self.capacity.demand:
                chooser.add(self.capacity.demand)
        measures = list(self.measures)
        if self.match is not None:  # the reply reads the other way round
            assert isinstance(self.match.spec, ChoiceModel)
            for r in self.match.spec.requires():
                if r.ns == "dest":
                    if not r.name.startswith("_m"):
                        chooser.add(r.name)
                elif r.ns == "chooser":
                    alt.add(r.name)
                else:
                    other.add(str(r))
            chooser |= {m.at for m in self.match.measures} | set(self.match.by)  # by: splits both sides
            alt |= set(self.match.by)
            measures += self.match.measures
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
        self.bare: set[str] = set()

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
            self.bare.add(ref.at)
            return ast.copy_location(ast.Attribute(ast.Name("dest", ast.Load()), ref.column, ast.Load()), node)
        return self.generic_visit(node)

    def visit_Attribute(self, node):
        return node  # p.x, chooser.x, person.x stay as they are

    def visit_Name(self, node):
        if node.id in FUNCTIONS or node.id == PARAM:
            return node
        self.bare.add(node.id)
        return ast.copy_location(ast.Attribute(ast.Name("dest", ast.Load()), node.id, ast.Load()), node)


def _entity_spec(
    name: str, chooser: str, alts: str, utility, available, coefficients: str | None, where: str
) -> tuple[ChoiceModel, list[MeasureRef]]:
    """One template alternative over the alternatives' rows: bare names read the
    alternative, chooser.x the chooser, package.measure(attr) a published measure."""
    text = " + ".join(f"({u})" for u in utility_terms(utility, where))
    try:
        tree = ast.parse(" ".join(text.split()), mode="eval").body
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse: {exc.msg}") from None
    rw = _Rewrite(where)
    tree = ast.fix_missing_locations(rw.visit(tree))
    body = _parse_expr(ast.unparse(tree), where, {}, None, set())
    avail = None
    if available is not None:
        a_where = f"{name}.available"
        try:
            a_tree = ast.parse(" ".join(str(available).split()), mode="eval").body
        except SyntaxError as exc:
            raise SpecError(f"{a_where}: cannot parse: {exc.msg}") from None
        a_tree = ast.fix_missing_locations(rw.visit(a_tree))
        a_node = _parse_expr(ast.unparse(a_tree), a_where, {}, None, set())
        avail = Expr(ast.unparse(a_node), a_node)
    effective: dict[str, Expr] = {}
    grouped: dict[str | None, list[ast.expr]] = {}
    for p_node, d_node in _linearise(body):
        key = None
        if p_node is not None:
            key = _param_key(p_node)
            effective.setdefault(key, Expr(key, p_node))
        grouped.setdefault(key, []).append(d_node)
    terms = []
    for key, parts in grouped.items():
        data = parts[0]
        for extra in parts[1:]:
            data = ast.BinOp(data, ast.Add(), extra)
        data = ast.fix_missing_locations(data)
        shown = ast.unparse(data) if key is None else (key if _is_one(data) else f"{key} * {ast.unparse(data)}")
        terms.append(Term(key, Expr(ast.unparse(data), data), shown))
    spec = ChoiceModel(
        name=name,
        choosers=chooser,
        alternatives=(Alternative(ALT, tuple(terms), avail, Expr(ast.unparse(body), body)),),
        alternatives_from=alts,
        coefficients=coefficients,
        effective=effective,
    )
    return spec, rw.measures


def parse_entity_choice(raw: dict, source: str = "") -> EntityChoice:
    name = raw["model"]
    unknown = set(raw) - {
        "model",
        "chooser",
        "alternatives",
        "utility",
        "available",
        "capacity",
        "match",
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
    cap = Capacity.parse(raw["capacity"], name) if raw.get("capacity") else None
    match = None
    if raw.get("match") is not None:
        if cap is not None:
            raise SpecError(
                f"{name}: capacity: and match: don't go together; a match gives each alternative to one chooser at most"
            )
        match = Match.parse(raw["match"], name)
        # the other side's view: the alternatives choose among the choosers, in the same words
        reply, reply_measures = _entity_spec(
            name,
            alts,
            chooser,
            match.reply or raw["utility"],
            raw.get("available"),
            coefficients,
            f"{name}.match.reply",
        )
        match = Match(match.reply, match.by, reply, tuple(reply_measures))
    if "reasons" in raw:
        from .reasons import parse_reasons

        spec = replace(spec, reasons=parse_reasons(raw["reasons"], name))
    return EntityChoice(spec, chooser, cfilter, alts, afilter, measures, cap, source, match)


class ExtensionModel:
    """A spec of `type: <extension>.<type>`: a model the core cannot run itself. The
    extension names the type in its `SPEC_TYPES` and the class loads it (`load`), says
    what the core needs to check and compile it, and runs it through a model kind."""

    name: str
    choosers: str
    SCHEMA: dict  # JSON Schema of the spec file, for `choicegraph schema` and the file checks

    @classmethod
    def load(cls, path: Path) -> "ExtensionModel":
        raise NotImplementedError

    def compile(self):
        """The compiled model."""
        raise NotImplementedError

    def parts(self) -> list[ChoiceModel]:
        """The named-alternative models this one is built from, to check their expressions."""
        return []

    def specs(self) -> list:
        """Every spec object that names a coefficients file, for a project's overlay."""
        return []

    def filled_by_kind(self) -> set[str]:
        """Columns of the choosers that the model kind fills in before the model runs."""
        return set()

    def check(self, known: set[str] | None, key: str | None) -> tuple[list[str], list[str], set[str]]:
        """For `lint` and the graph: lines describing the model, problems with the spec
        against the chooser entity's columns (`known`) and its `key` (None when the
        entity is not declared), and the chooser columns the spec reads."""
        return [], [], set()


def load_model(path: str | Path, filter: str | None = None, name: str | None = None):
    """An EntityChoice (plan grammar), an extension's model (type: <extension>.<type>) or a
    ChoiceModel (named alternatives).
    filter and name: an extension model's chooser filter and name, for a ChoiceModel only.
    A spec error names the file and line it points at."""
    path = Path(path)
    with at_file(path):
        return reused("model", path, filter, name, lambda: _load_model(path, filter, name))


def _load_model(path: Path, filter: str | None, name: str | None):
    raw = load_yaml(path.read_text())
    own = isinstance(raw, dict) and "." in str(raw.get("type", ""))  # an extension's own type of spec
    if (filter is not None or name is not None) and (own or ("chooser" in raw and "utility" in raw)):
        raise SpecError(f"{path.name}: filter: from the extension's model needs a spec with named alternatives")
    if own:
        return find_spec_type(raw["type"]).load(path)
    if "chooser" in raw and "utility" in raw:
        model = parse_entity_choice(raw, str(path))
        if not model.spec.coefficients and model.spec.parameter_names():
            names = ", ".join("p." + n for n in sorted(model.spec.parameter_names()))
            raise SpecError(
                f"{model.name}: the utility uses {names}; give their values in a coefficient CSV: "
                f"coefficients: {model.name}.csv (columns name, index, value)"
            )
        if model.spec.coefficients:
            object.__setattr__(model.spec, "coefficients", str((path.parent / model.spec.coefficients).resolve()))
        return model
    return load_spec(path, filter, name)


def overlay_constants(model, constants) -> None:
    """Every spec of a loaded model reads the project's constants (c.name): the project, or lint, calls this before
    it compiles the model."""
    if isinstance(model, ExtensionModel):
        specs = model.specs()
    elif isinstance(model, EntityChoice):
        match = model.match.spec if model.match is not None and isinstance(model.match.spec, ChoiceModel) else None
        specs = [model.spec, *([match] if match is not None else [])]
    else:
        specs = [model]
    for spec in specs:
        object.__setattr__(spec, "constants", constants)


def compile_any(model, submodels: dict | None = None):
    if isinstance(model, ExtensionModel):
        return model.compile()
    if isinstance(model, EntityChoice):
        return compile_model(model.spec)
    return compile_model(model, submodels=submodels or None)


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
    reasons: pl.DataFrame | None = None  # None: this kind of model records none; empty: log: reasons: kept none
    capacity: CapacityResult | None = None
    alt_ids: np.ndarray | None = None
    groups: pl.DataFrame | None = None  # a model that chooses for groups: each group's pick
    shadow: pl.DataFrame | None = None  # shadow pricing: segment, zone, target, modelled, value, iterations, converged
    margin: np.ndarray | None = None  # method: eet: how far ahead of the runner-up each choice came
    kept: pl.DataFrame | None = None  # run_prepared(keep=...): the key and the named chooser columns, one row per key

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


def _reasons(bound, fixed, P, rows, cols, fixed_name: str, extra: dict | None = None) -> pl.DataFrame:
    """Per logged row, each term's value at the option minus its expected value.
    Only the choosers in rows are summed over, so a sampled log costs a sample's work.
    A term that adds nothing to a row is left out of it, whatever it does in other rows,
    so the rows do not depend on which choosers run together (chunked).
    fixed_name: what to call fixed, the terms without a coefficient (_fixed_name)."""
    cols_out = {_strip(k): v for k, v in bound.contrasts(P, rows, cols).items()}
    if fixed is not None and np.any(fixed):
        need, inv = np.unique(rows, return_inverse=True)
        Pn = P[need]
        cols_out[fixed_name] = fixed[rows, cols] - np.einsum("nj,nj->n", np.where(Pn > 0, fixed[need], 0), Pn)[inv]
    for n, (vals, by_alt) in (extra or {}).items():  # e.g. the capacity constant, or shadow prices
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
    names = _term_names(bound.compiled)  # the first term names a bare row, whichever terms the chunk has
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


def _term_names(compiled: CompiledModel) -> list[str]:
    return [k[len(PARAM) + 1 :] if k.startswith(PARAM + ".") else k for k in compiled.coef_names]


def _fixed_name(compiled: CompiledModel) -> str:
    """What reasons call the terms without a coefficient: the term as the spec writes it,
    such as a zone size log(1 + p.size * dest.jobs), when the alternatives have the same one."""
    found = {t.source.split(AT)[0] for a in compiled.spec.alternatives for t in a.terms if t.coef is None} - {"0"}
    return found.pop() if len(found) == 1 else "terms without a coefficient"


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
    """A call (core.replay) looking over a model step's shoulder as it runs.

    see(bound) is given the BoundModel of every chooser group run_named computes utilities for (a round, a chunk of
    one), before anything is drawn. logged, a table of key and option, makes micro choices come
    out as those the log holds in place of a draw (a finished run's choices, so the rounds after
    them see what the run saw); a chooser it has no row for is drawn as usual."""

    see: Callable[[Any], None] | None = None
    logged: pl.DataFrame | None = None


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
    """The column of option_values each chooser's logged option is, -1 where the log has none."""
    if tap.logged is None or option_values.ndim != 1 or not len(ids):
        return None
    got = pl.DataFrame({"key": ids}).join(tap.logged, on="key", how="left", maintain_order="left")["option"]
    order = np.argsort(option_values, kind="stable")
    at = np.clip(np.searchsorted(option_values[order], got.fill_null(0).to_numpy()), 0, len(order) - 1)
    pos = order[at]
    return np.where(got.is_null().to_numpy() | (option_values[pos] != got.fill_null(0).to_numpy()), -1, pos)


def _finish(
    model,
    chooser,
    bound_ids,
    P,
    LS,
    w,
    kind,
    streams,
    bound,
    fixed,
    fixed_name: str,
    option_values,
    extra=None,
    redraw=None,
    stream: str | None = None,
    errors=None,
    **kw,
) -> ChoiceResult:
    """errors: (stream, rows) -> (columns, margins), the model's pick with explicit error
    terms for those rows (all of them when rows is None). It is used for a micro choice
    under method: eet. redraw(again, choices, ids, P) -> choices lets a kind draw some
    choices again: again(name, rows) gives those rows' choices from the stream `name`,
    by the method in use; P is the choice probabilities, for what is available."""
    margin = None
    if kind == "micro":
        eet = errors is not None and METHOD.get() == "eet"
        tap = TAP.get()
        forced = None if tap is None else _logged_positions(tap, bound_ids, np.asarray(option_values))
        if forced is not None:  # the run's own choices, as a call on a finished run replays it
            j = forced
            if (forced < 0).any():  # no logged choice: drawn, as the run would
                j = np.where(forced < 0, _draw(P, bound_ids, streams, stream or model), forced)
        elif eet:
            j, margin = errors(streams.step(model), None)  # one stream, whatever the iteration
        else:
            j = _draw(P, bound_ids, streams, stream or model)
        if redraw is not None:  # a kind draws some choices again (participation retries)

            def again(name: str, rows: np.ndarray) -> np.ndarray:
                draws = streams.step(name)
                if not eet:
                    return pick(P[rows], draws.uniform(bound_ids[rows])[:, 0])
                assert margin is not None
                picked, margin[rows] = errors(draws, rows)
                return picked

            j = redraw(again, j, bound_ids, P)
        rows = np.arange(len(bound_ids))
        weight = w
    elif kind == "fractional":
        rows, j = np.nonzero(P > 0)
        weight = w[rows] * P[rows, j]
    else:
        raise ValueError("mode must be 'micro' or 'fractional'")
    keep = keep_mask(chooser, bound_ids[rows])  # whose reasons the log keeps (log: reasons:)
    rr, jr = (rows, j) if keep is None else (rows[keep], j[keep])
    # (choosers, columns) when each chooser holds alternatives of their own (two zone levels)
    value = lambda r, c: option_values[c] if option_values.ndim == 1 else option_values[r, c]
    r = _reasons(bound, fixed, P, rr, jr, fixed_name, extra)
    reasons = r.with_columns(
        key=pl.Series(bound_ids[rr]).gather(r["row"]), option=pl.Series(value(rr, jr)).gather(r["row"])
    ).drop("row")
    return ChoiceResult(
        model,
        chooser,
        bound_ids[rows],
        value(rows, j),
        P[rows, j],
        LS[rows],
        weight,
        kind,
        reasons=reasons,
        margin=margin,
        **kw,
    )


# A model step's memory budget in MB (project.yaml chunk_mb:, or the step's own),
# set by the project around the whole step, so every kind that runs run_named chunks.
CHUNK_MB: ContextVar[float | None] = ContextVar("chunk_mb", default=None)
_WORKING_COPIES = 12  # choosers x alternatives arrays: utilities, probabilities, sample, products


@contextmanager
def chunked(mb: float | None) -> Iterator[None]:
    """Run what is inside with model steps chunked to `mb` megabytes (None: one chunk)."""
    token = CHUNK_MB.set(mb)
    try:
        yield
    finally:
        CHUNK_MB.reset(token)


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


def chunk_rows(compiled: CompiledModel, ctx, choosers: pl.DataFrame, mb: float, **bind) -> int:
    """How many choosers fit in `mb` megabytes: what one chooser holds (its data and terms,
    and a few numbers per alternative) is measured on two choosers, because on one every term
    array broadcasts (stride 0) and would pass for a constant. Logsum models compute utilities
    for their pairs in blocks of their own (engine.LOGSUM_ROWS). The choosers are the prepared
    ones, and a prepared row's own columns are counted too."""
    k = min(2, choosers.height)
    head = choosers.head(k)
    probe = compiled.bind(
        ctx, head, **{**bind, "skip_stranded": True}
    )  # a probe only measures: stranded rows are not its error
    held = (
        sum(v.size for v in probe._cache.values() if isinstance(v, np.ndarray) and v.shape[:1] == (k,) and v.strides[0])
        / k
    )
    per = 8 * (held + probe.J * _WORKING_COPIES) + head.estimated_size() / k
    return max(int(mb * 2**20 // per), 1)


def _chunks(choosers: pl.DataFrame, rows: int, together: str | None) -> Iterator[pl.DataFrame]:
    """The choosers, `rows` at a time. Choosers next to each other with the same value of the
    column `together` stay in one chunk, which goes over `rows` when they alone do."""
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
        yield choosers.slice(i, end - i)
        i = end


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
    computation that needs them all together (capacity balancing, a stable match). The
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


def _concat_results(parts: list[ChoiceResult]) -> ChoiceResult:
    """Chunks of one model's choices as one result (same alternatives in every chunk)."""
    first = parts[0]
    reasons = [p.reasons for p in parts if p.reasons is not None]
    return ChoiceResult(
        first.model,
        first.chooser,
        np.concatenate([p.keys for p in parts]),
        np.concatenate([p.options for p in parts]),
        np.concatenate([p.prob for p in parts]),
        np.concatenate([p.logsum for p in parts]),
        np.concatenate([p.weight for p in parts]),
        first.kind,
        labels=first.labels,
        alternatives=first.alternatives,
        reasons=pl.concat(reasons) if reasons else None,
        alt_ids=first.alt_ids,
        margin=np.concatenate([p.margin for p in parts]) if first.margin is not None else None,
        kept=pl.concat([p.kept for p in parts if p.kept is not None]) if first.kept is not None else None,
    )


def _chunker(run: Callable) -> Callable:
    """A function of core's chunker: the binds inside are its own (engine.BIND_GATE)."""

    @functools.wraps(run)
    def wrapped(*args, **kw):
        with opened():
            return run(*args, **kw)

    return wrapped


def _stream(compiled: CompiledModel, streams: RandomStreams, kind: str, stream: str | None) -> tuple[bool, str, Any]:
    """(with error terms, the name the draws come from, the sample's draws or None) of a run of the model."""
    # with error terms every run of the model draws from one stream, so a chooser
    # keeps their sample and their errors from one shadow price iteration to the next
    eet = METHOD.get() == "eet" and kind == "micro"
    sname = compiled.spec.name if eet else stream or compiled.spec.name
    sampled = getattr(compiled.spec, "sample", None)
    return eet, sname, streams.step(f"{sname}.sample") if sampled else None


@_chunker
def run_named(
    compiled: CompiledModel,
    ctx,
    choosers: pl.DataFrame,
    *,
    streams: RandomStreams,
    kind: str = "micro",
    weight: str = "weight",
    entity: str | None = None,
    redraw=None,
    together: str | None = None,
    shadow=None,
    stream: str | None = None,
) -> ChoiceResult:
    """A model with named alternatives (any spec the engine reads).

    entity names the table a destination model's alternatives come from
    (alternatives_from: zones). The choice is then logged as that entity's key,
    like a choice among entities, so a step can move each chooser with link:.

    redraw(again, choices, ids, P) -> choices lets a model kind draw some micro choices
    again before they are logged and explained: again(name, rows) gives those rows'
    choices from the stream `name`, by Monte Carlo or with error terms as the run does.
    A redraw that looks at several choosers at once needs them in one chunk: together
    names the chooser column they share (a joint tour's candidates: tour), with their
    rows next to each other.

    shadow: shadow prices (choicegraph.shadow.ShadowPrices) for a spec with a
    shadow_price block, added to the utilities of the model and its sample model
    and explained as the term shadow_price. stream: the name the draws come from,
    when a kind runs the model more than once (each shadow price iteration).

    Inside chunked(mb), the choosers run in chunks that fit mb megabytes. Every draw is
    keyed by chooser, so the choices are the same for any chunk size.
    """
    eet, sname, draws = _stream(compiled, streams, kind, stream)
    mb = CHUNK_MB.get()
    if mb and choosers.height > 1:
        rows = chunk_rows(compiled, ctx, choosers, mb, draws=draws, shadow=shadow)
        if rows < choosers.height:
            with chunked(None), keeping_sample_rows():
                parts = [
                    run_named(
                        compiled,
                        ctx,
                        part,
                        streams=streams,
                        kind=kind,
                        weight=weight,
                        entity=entity,
                        redraw=redraw,
                        shadow=shadow,
                        stream=stream,
                    )
                    for part in _chunks(choosers, rows, together)
                ]
            return _concat_results(parts)
    # with error terms a sample that names no method is a Poisson sample: a zone stays in
    # or out of a chooser's sample whatever happens to the other zones
    # a chunk none of whose choosers has reasons kept asks for no term values, so a model over an
    # alternatives table computes its utilities in a compiled kernel (keep_mask is None outside a project: all kept)
    zero = compiled.spec.allow_zero_probs  # stranded choosers make no choice and are left out
    skips = zero or (SKIPPER.get() is not None and not compiled.allow_stranded)  # skip_failed_households is on

    def bind(rows: pl.DataFrame):
        keep = keep_mask(compiled.spec.choosers, rows[ctx.id_column(compiled.spec.choosers)].to_numpy())
        return compiled.bind(
            ctx,
            rows,
            draws=draws,
            shadow=shadow,
            sample_method="poisson" if eet else None,
            terms=keep is None or bool(keep.any()),
            skip_stranded=skips,
        )

    bound = bind(choosers)
    while bound.stranded_error is not None:  # their households are skipped: the rest choose as they would have
        if zero and not isinstance(bound.stranded_error, BlankUtilities):
            choosers = _without(choosers, ctx.id_column(compiled.spec.choosers), bound.stranded_error.ids)
        else:
            choosers = skip_choosers(choosers, ctx.id_column(compiled.spec.choosers), bound.stranded_error)
        bound = bind(choosers)  # again, for the other kind of stop (no alternative, blank utilities)
    if (tap := TAP.get()) is not None and tap.see is not None:
        tap.see(bound)
    P, LS = bound.probabilities_and_logsums()
    fixed, extra = bound.fixed, {}
    if bound.corrected:  # a reason of its own, apart from the utility's own fixed terms
        correction = bound.sample_correction()
        fixed, extra["sample_correction"] = fixed - correction, (correction, True)
    if shadow is not None:
        assert bound._sp_term is not None  # binding with shadow prices sets it
        extra["shadow_price"] = (np.where(np.isfinite(bound._sp_term), bound._sp_term, 0.0), True)
    w = bound.choosers[weight].to_numpy().astype(float) if weight in bound.choosers.columns else np.ones(bound.n)
    ids = bound.ids.astype(np.int64)
    if entity is not None:
        alt_ids = bound.alt_ids.astype(np.int64)
        return _finish(
            compiled.spec.name,
            compiled.spec.choosers,
            ids,
            P,
            LS,
            w,
            kind,
            streams,
            bound,
            fixed,
            _fixed_name(compiled),
            alt_ids,
            extra,
            redraw=redraw,
            stream=sname,
            errors=bound.pick_with_errors,
            alternatives=entity,
            alt_ids=bound.every_alt_id.astype(np.int64),
        )
    labels = [str(a) for a in bound.alt_names]
    return _finish(
        compiled.spec.name,
        compiled.spec.choosers,
        ids,
        P,
        LS,
        w,
        kind,
        streams,
        bound,
        fixed,
        _fixed_name(compiled),
        np.arange(len(labels)),
        extra,
        labels=labels,
        redraw=redraw,
        stream=sname,
        errors=bound.pick_with_errors,
    )


def _without(choosers: pl.DataFrame, id_column: str, ids) -> pl.DataFrame:
    """The choosers except those (allow_zero_probs: they make no choice)."""
    return choosers.filter(~pl.col(id_column).is_in(pl.Series(ids).implode()))


# What a model step does to a chunk of its chooser rows before the model sees them: the rows with
# their prepare: columns, and the data context that holds them (core.project.StepContext.run).
Prepare = Callable[[pl.DataFrame], tuple[pl.DataFrame, Any]]


def chunk_slices(
    compiled: CompiledModel, prepare: Prepare, rows: pl.DataFrame, *, together: str | None = None, **bind
) -> list[pl.DataFrame]:
    """The rows cut into chunks that fit the step's chunk_mb (one chunk when it is None). The size of
    a chunk is probed on two prepared rows, so the rows' own columns and what the model works out for
    them are both counted. The cuts are views of the rows, so they cost nothing to hold.
    `together` names a column of the rows (not a prepare: column) whose runs stay in one chunk."""
    mb = CHUNK_MB.get()
    n = rows.height
    per = n
    if mb and n > 1:
        probe, pctx = prepare(rows.head(2))
        per = chunk_rows(compiled, pctx, probe, mb, **bind)
        del probe, pctx
    return list(_chunks(rows, max(per, 1), together)) or [rows]  # no rows: one empty chunk, so the model still runs


def prepared_chunks(
    compiled: CompiledModel, prepare: Prepare, rows: pl.DataFrame, *, together: str | None = None, **bind
) -> Iterator[tuple[pl.DataFrame, Any]]:
    """(prepared choosers, data context) for the rows a chunk at a time; nothing larger than a chunk
    is prepared."""
    for part in chunk_slices(compiled, prepare, rows, together=together, **bind):
        yield prepare(part)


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
        for choosers, ctx in prepared_chunks(compiled, prepare, rows, together=together, **bind):
            kept = choosers.select(ctx.id_column(compiled.spec.choosers), *keep) if keep else None
            for i, values in enumerate(variants or [{}]):
                one = choosers.with_columns(pl.lit(v).alias(c) for c, v in values.items()) if values else choosers
                bound = compiled.bind(ctx, one, **bind)
                bound.kept, bound.variant = kept, i
                yield bound
                del bound, one  # the next is made while no bound model is held here


@_chunker
def run_prepared(
    compiled: CompiledModel,
    prepare: Prepare,
    rows: pl.DataFrame,
    *,
    streams: RandomStreams,
    kind: str = "micro",
    keep: Sequence[str] = (),
    entity: str | None = None,
    redraw=None,
    together: str | None = None,
    shadow=None,
    stream: str | None = None,
) -> ChoiceResult:
    """run_named over chooser rows that are prepared one chunk at a time: each chunk is sliced,
    prepared (`prepare(rows) -> (choosers, context)`), bound and chosen, and what leaves a chunk is
    its choices and the columns in `keep` (prepare: columns too), so nothing the size of the whole
    table is made. Every draw is keyed by chooser, so the choices are the same for any chunk size.
    `result.kept` holds the key and the `keep` columns of the rows that were chosen for."""
    _, _, draws = _stream(compiled, streams, kind, stream)
    slices = chunk_slices(compiled, prepare, rows, together=together, draws=draws, shadow=shadow)
    parts: list[ChoiceResult] = []
    # with more than one chunk, the sample rows of a group of like choosers serve the chunks after the first
    with chunked(None), keeping_sample_rows() if len(slices) > 1 else nullcontext():  # the sizes are decided
        for part in slices:
            choosers, ctx = prepare(part)
            res = run_named(
                compiled,
                ctx,
                choosers,
                streams=streams,
                kind=kind,
                entity=entity,
                redraw=redraw,
                shadow=shadow,
                stream=stream,
            )
            if keep:
                res.kept = _kept_rows(choosers, ctx.id_column(compiled.spec.choosers), res.keys, keep)
            parts.append(res)
            del choosers, ctx
    return parts[0] if len(parts) == 1 else _concat_results(parts)


def _kept_rows(choosers: pl.DataFrame, key: str, keys: np.ndarray, keep: Sequence[str]) -> pl.DataFrame:
    """The key and the `keep` columns of the rows `keys` name, in the order of `keys`."""
    have = choosers.select(key, *keep)
    if have.height == len(keys) and (have[key].to_numpy() == keys).all():  # nobody was skipped
        return have
    return pl.DataFrame({key: keys}).join(have, on=key, how="left", maintain_order="left")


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
) -> ChoiceResult:
    """A choice among entities, with capacity balancing when the spec asks for it."""
    decl = world.decl
    akey = decl.entities[model.alternatives].key
    if model.chooser_filter:
        choosers = choosers.filter(cexpr.to_polars(cexpr.parse(model.chooser_filter), schema=choosers.schema))
    if model.alt_filter:
        alternatives = alternatives.filter(cexpr.to_polars(cexpr.parse(model.alt_filter), schema=alternatives.schema))
    if not alternatives.height:
        raise DataError(f"{model.name}: no {model.alternatives} pass the filter {model.alt_filter!r}")
    alternatives = _with_measures(model.name, model.measures, alternatives, model.alternatives, world)
    if not choosers.height:
        return ChoiceResult(
            model.name,
            model.chooser,
            np.empty(0, np.int64),
            np.empty(0, np.int64),
            np.empty(0),
            np.empty(0),
            np.empty(0),
            kind,
            alternatives=model.alternatives,
            alt_ids=alternatives[akey].to_numpy(),
        )
    ctx = snap.context(
        model.chooser, choosers=choosers, alternatives=model.alternatives, alt_table=alternatives, table=table
    )
    # choosers given: they may be rows of the alternatives' entity
    if model.capacity is None:  # in chunks of choosers that fit the step's chunk_mb
        parts = [
            _entity_part(model, compiled, bound, alternatives, streams, kind)
            for bound in bound_chunks(compiled, ctx, choosers)
        ]
        return parts[0] if len(parts) == 1 else _concat_results(parts)
    with all_at_once("capacity balancing needs every chooser's utilities"):
        return _entity_part(model, compiled, compiled.bind(ctx, choosers), alternatives, streams, kind)


def _entity_part(model: EntityChoice, compiled, bound, alternatives: pl.DataFrame, streams, kind: str) -> ChoiceResult:
    """The choices of the choosers bound (all of them when the model balances capacity)."""
    U0 = bound.utilities()
    alt_ids = bound.alt_ids.astype(np.int64)
    w = bound.choosers["weight"].to_numpy().astype(float)
    cap_result, extra = None, None
    names = _term_names(compiled)
    if model.capacity is not None:
        cap = model.capacity
        size = bound.choosers[cap.demand].to_numpy().astype(float) if cap.demand else np.ones(bound.n)
        supply = alternatives[cap.supply].to_numpy().astype(float)
        cap_result = balance(U0, size * w, supply, cap.balance, damping=cap.damping, tol=cap.tol, max_iter=cap.max_iter)
        c = np.where(np.isfinite(cap_result.constants), cap_result.constants, 0.0)
        if cap.balance == "price":
            cap_result.price_coef = _price_coef(model, compiled, bound, cap.price)
            k = names.index(_strip(_price_key(model, cap.price)))
            extra = {names[k]: (c, True)}  # the premium counts as part of the price term
        else:
            extra = {"capacity": (c, True)}
        U = U0 + cap_result.constants[None, :]
    else:
        U = U0
    m = U.max(axis=1, keepdims=True)
    e = np.exp(U - m)
    s = e.sum(axis=1, keepdims=True)
    P, LS = e / s, (m + np.log(s))[:, 0]
    ids = bound.ids.astype(np.int64)
    return _finish(
        model.name,
        model.chooser,
        ids,
        P,
        LS,
        w,
        kind,
        streams,
        bound,
        bound.fixed,
        _fixed_name(compiled),
        alt_ids,
        extra,
        alternatives=model.alternatives,
        capacity=cap_result,
        alt_ids=alt_ids,
        errors=lambda draws, rows: pick_with_errors(  # an error per chooser and entity, by their keys
            U if rows is None else U[rows], ids if rows is None else ids[rows], alt_keys(alt_ids), draws
        ),
    )


MAX_PAIRS = 25_000_000  # chooser x alternative pairs in one market; split bigger ones with match: {by: [...]}


def run_match(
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
) -> ChoiceResult:
    """A choice among entities with match:, solved as a stable matching (core/match.py).

    Logs one row per matched pair, keyed by the chooser, with the chosen
    alternative's key. prob is the chooser's logit probability of that
    alternative before the match (its own utility, no errors), logsum the
    chooser's logsum over the alternatives it could pair with."""
    m = model.match
    assert m is not None and isinstance(m.spec, ChoiceModel)
    where = f"{model.name}.match"
    if kind != "micro":
        raise SpecError(f"{where}: a match pairs single rows, so it runs in micro mode only")
    decl = world.decl
    ckey, akey = decl.entities[model.chooser].key, decl.entities[model.alternatives].key
    if model.chooser_filter:
        choosers = choosers.filter(cexpr.to_polars(cexpr.parse(model.chooser_filter), schema=choosers.schema))
    if model.alt_filter:
        alternatives = alternatives.filter(cexpr.to_polars(cexpr.parse(model.alt_filter), schema=alternatives.schema))
    for side, df in (("choosers", choosers), ("alternatives", alternatives)):
        if df.height and (df["weight"] != 1).any():
            raise DataError(f"{where}: the {side} have weights other than 1; a match pairs single rows")
        if df.height and int(df[ckey if side == "choosers" else akey].max()) >= 2**32:
            raise DataError(f"{where}: keys of 2**32 or more can't key the pair draws")
        missing = [b for b in m.by if b not in df.columns]
        if missing:
            raise DataError(f"{where}: by: names {missing}, which the {side} lack")
    if model.chooser == model.alternatives and choosers.height and alternatives.height:
        both = np.intersect1d(choosers[ckey].to_numpy(), alternatives[akey].to_numpy())
        if both.size:
            raise DataError(
                f"{where}: {both.size} {model.chooser} are both choosers and alternatives "
                f"(e.g. {both[:3].tolist()}); a match needs two sides that don't overlap"
            )
    alternatives = _with_measures(model.name, model.measures, alternatives, model.alternatives, world)
    choosers = _with_measures(model.name, m.measures, choosers, model.chooser, world)
    reply = compile_model(m.spec, model.spec.coefficients)
    for c in (compiled, reply):
        c.allow_stranded = True  # a row may have nobody it would pair with
    stream = streams.step(f"{model.name}.match")
    if m.by:
        groups = choosers.select(m.by).unique().join(alternatives.select(m.by).unique(), on=list(m.by)).rows()
    else:
        groups = [()]
    parts = []
    for g in groups:
        ch, al = choosers, alternatives
        for col, v in zip(m.by, g):
            ch, al = ch.filter(pl.col(col) == v), al.filter(pl.col(col) == v)
        if not (ch.height and al.height):
            continue
        if ch.height * al.height > MAX_PAIRS:
            raise DataError(
                f"{where}: {ch.height} choosers x {al.height} alternatives is more than "
                f"{MAX_PAIRS:,} pairs; split the market with match: {{by: [...]}}"
            )
        ctx = snap.context(model.chooser, choosers=ch, alternatives=model.alternatives, alt_table=al, table=table)
        with all_at_once("a stable match needs every pair in its market (match: by: splits markets)"):
            bound = compiled.bind(ctx, ch)
            back = reply.bind(
                snap.context(model.alternatives, choosers=al, alternatives=model.chooser, alt_table=ch, table=table),
                al,
            )
        UA, UB = bound.utilities(), back.utilities()
        a_ids, b_ids = bound.ids.astype(np.int64), bound.alt_ids.astype(np.int64)
        pair = (a_ids.astype(np.uint64)[:, None] << np.uint64(32)) | b_ids.astype(np.uint64)[None, :]
        e = stream.gumbel(pair.ravel(), 2).reshape(len(a_ids), len(b_ids), 2)
        partner = stable_match(UA + e[:, :, 0], UB + e[:, :, 1].T)
        rows = np.flatnonzero(partner >= 0)
        if not rows.size:
            continue
        cols = partner[rows]
        top = np.max(np.where(np.isfinite(UA), UA, -np.inf), axis=1, keepdims=True)
        with np.errstate(invalid="ignore"):
            ex = np.exp(UA - top)
            P = ex / ex.sum(axis=1, keepdims=True)
            LS = (top + np.log(ex.sum(axis=1, keepdims=True)))[:, 0]
        keep = keep_mask(model.chooser, a_ids[rows])  # whose reasons the log keeps (log: reasons:)
        rr, cr = (rows, cols) if keep is None else (rows[keep], cols[keep])
        r = _reasons(bound, bound.fixed, np.nan_to_num(P), rr, cr, _fixed_name(compiled))
        reasons = r.with_columns(
            key=pl.Series(a_ids[rr]).gather(r["row"]), option=pl.Series(b_ids[cr]).gather(r["row"])
        ).drop("row")
        w = bound.choosers["weight"].to_numpy().astype(float)
        parts.append(
            ChoiceResult(
                model.name,
                model.chooser,
                a_ids[rows],
                b_ids[cols],
                P[rows, cols],
                LS[rows],
                w[rows],
                kind,
                alternatives=model.alternatives,
                reasons=reasons,
            )
        )
    if not parts:
        return ChoiceResult(
            model.name,
            model.chooser,
            np.empty(0, np.int64),
            np.empty(0, np.int64),
            np.empty(0),
            np.empty(0),
            np.empty(0),
            kind,
            alternatives=model.alternatives,
        )
    rparts = [p.reasons for p in parts if p.reasons is not None]
    cat = lambda f: np.concatenate([getattr(p, f) for p in parts])
    return ChoiceResult(
        model.name,
        model.chooser,
        cat("keys"),
        cat("options"),
        cat("prob"),
        cat("logsum"),
        cat("weight"),
        kind,
        alternatives=model.alternatives,
        reasons=pl.concat(rparts) if rparts else None,
    )


def _strip(k: str) -> str:
    return k[len(PARAM) + 1 :] if k.startswith(PARAM + ".") else k


def _price_key(model: EntityChoice, price: str) -> str:
    for t in model.spec.alternatives[0].terms:
        if t.coef is not None and t.expr.source == f"dest.{price}":
            return t.coef
    raise SpecError(f"{model.name}: balance: price needs a term p.<name> * {price} in the utility")


def _price_coef(model: EntityChoice, compiled: CompiledModel, bound, price: str) -> float:
    key = _price_key(model, price)
    b = bound.beta[:, compiled.coef_names.index(key)]
    if b.size and not np.allclose(b, b[0]):
        raise SpecError(
            f"{model.name}: the price coefficient varies by chooser, so one market price per "
            f"alternative cannot be found; use balance: shadow"
        )
    b0 = float(b[0]) if b.size else -1.0
    if b0 >= 0:
        raise SpecError(f"{model.name}: the price coefficient {key} must be negative for balance: price")
    return b0
