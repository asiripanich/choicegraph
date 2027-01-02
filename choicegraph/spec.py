"""Model specification layer.

Pure description: no data, no numpy, no I/O but a table of probabilities.
A spec is parsed into an immutable intermediate representation (IR) that the
engine compiles. A spec is a YAML file whose `utilities:` is one list of terms,
one per item, that every alternative has. What differs by alternative is a
coefficient, p.name[alt], with a column per alternative in the coefficients CSV
(a blank cell: the term doesn't enter), or data, a name under `attributes:`:

* p.name, p.name[i, j]   -> parameters, optionally indexed by an alternative
                            or by data (p.asc[alt, person.income_group])
* dotted names           -> data (od.car_time, person.age, hh.cars)
* od.X / do.X            -> skim X from origin to destination at the outbound
                            period / from destination to origin at the return
                            period
* od[alt].fare           -> the skim named "<alt>_fare" (also do[alt], od_back[alt] and do_out[alt])
* bare names             -> loop variables of a template (for alt in pt) or
                            attributes declared under `attributes:`
* functions              -> log, exp, log1p, sin, cos, min, max, where, clip, abs,
                            sqrt, boxcox (the table in expressions.py, shared with
                            entity expressions and the compiled kernels)

A spec may instead draw from a table of probabilities, with `probabilities:`
in place of `utilities:` (see Lookup).

Every utility is reduced to a sum of terms
    effective coefficient x data expression
where an effective coefficient is an expression of parameters (b_cost, or
b_cost * wtp_ivt[train] in willingness-to-pay space) and a data expression
may use parameters that are fixed when the model is bound (Box-Cox lambda).
Utilities stay linear in the effective coefficients, which is what keeps
term-by-term tracing, estimation export and the compiled kernel working.

The expressions themselves are read in `spec_tree`, the files of specs in `spec_files`.
"""

from __future__ import annotations

import ast
import copy
import functools
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ._closest_name import near
from .benefit_units import Benefits, parse_benefits
from .data import key_text
from .errors import SpecError, not_imported
from .group_values import OwnNumbers, Reader
from .spec_expressions import (
    ALT,
    ALT_LEGS,
    CONSTANT,
    FUNCTIONS,
    LOG_SHARE,
    NAMESPACES,
    PARAM,
    SCALE,
    SKIM_NS,
    VIA_NS,
    Expr,
    Key,
    ParamRead,
    Ref,
    Term,
    attribute_tree,
    by_alternative,
    is_constant_name,
    is_zero,
    one_line,
    own_destination,
    parse_expr,
    reads_coefficients,
    terms_at,
    terms_of,
    unparse,
    without,
)
from .utility_labels import parse_labels

if TYPE_CHECKING:
    import polars as pl

    from .core.choices.reasons import Reasons
    from .core.tables.constants import Constants

_MODEL_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
LEG_KEYS = ("orig", "dest", "period", "back_period", "primary", "via")  # of od:; primary: dp.; via: ov. vd. dv. vo.
ROOT = "root"  # under nests:, the alternatives and nests that are in no other
_RESERVED_ALTERNATIVES = ("name", "index", "value", "note", ALT)  # coefficients CSV columns
_TEMPLATE = re.compile(r"for\s+([A-Za-z_]\w*)\s+in\s+([A-Za-z_]\w*)")


@dataclass(frozen=True)
class Alternative:
    name: str
    terms: tuple[Term, ...]
    available: Expr | None = None
    # the tree of each utilities: item here (None where it is 0) and its terms, so prune() redoes only what it changes
    items: tuple = field(default=(), compare=False, repr=False)
    item_terms: tuple[tuple[Term, ...], ...] = field(default=(), compare=False, repr=False)

    @functools.cached_property
    def utility(self) -> Expr:
        """The utility's items for this alternative, summed. Made when first read: nothing in a run or a check
        reads it, and printing hundreds of items for every alternative of a big spec took seconds."""
        trees = [t for t in self.items if t is not None]
        tree: ast.AST = trees[0] if trees else ast.Constant(0.0)
        for extra in trees[1:]:
            tree = ast.BinOp(cast(ast.expr, tree), ast.Add(), cast(ast.expr, extra))
        return Expr.of(tree)


@dataclass(frozen=True)
class Nest:
    name: str
    scale: str  # key into ChoiceModel.effective (0 < mu <= 1)
    members: tuple[str, ...]


@dataclass(frozen=True)
class ShadowPrice:
    """A destination model whose zones can take only so much: the `shadow_pricing:` block.

    The spec names what to fit, not the values: the supply, a formula over the
    zone's columns (dest.<name>) that may read the segment and parameters
    (p.size[chooser.segment]); optionally a chooser attribute that gets its own
    prices; and the balance (match: each zone gets its share of the segment's
    choosers; ceiling: no zone takes more than its supply). The supply may differ only by segment and zone. The engine adds
    shadow_price[zone, segment] to each destination's utility as a separate
    named term. The block also says how the prices are found (method:, max_iterations:
    and the rest of _yaml.SOLVE_KEYS), which the step reads, not the spec.
    """

    supply: Expr  # dest.jobs, or e.g. p.size_jobs[chooser.segment] * dest.jobs
    segment: Ref | None = None  # chooser.<column>, hh.<column>, ...
    balance: str = "match"

    def __str__(self) -> str:
        return f"supply={self.supply.source}" + (f", segment={self.segment}" if self.segment else "")


@dataclass(frozen=True)
class Prepare:
    """Columns one model makes on its choosers before it runs; never saved to the table.

    derived: name -> formula over the chooser's columns and link paths, in any order.
    python: an optional package function that gets the choosers and returns their key
    plus the `adds:` columns, for logic a formula can't say.
    """

    derived: dict = field(default_factory=dict)
    python: str | None = None
    adds: tuple[str, ...] = ()
    lookup: Lookup | None = None  # a probabilities: model's row of its table

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(self.derived) + self.adds + (self.lookup.columns if self.lookup else ())


@dataclass(frozen=True)
class Lookup:
    """`probabilities:` - the model draws from a table instead of a logit:

        probabilities:
          table: trip_purpose_probs.csv           # relative to the spec file
          match: [primary_purpose, outbound]      # columns of both the choosers and the table
          between: {start: [start_from, start_to]}  # chooser column within two table columns

    Every chooser matches exactly one row: the same values in the match: columns
    and, for each between: column, a value from the row's low to its high column,
    both included. The alternatives are the table's other columns (or those listed
    under alternatives:); each row is scaled to sum to 1. Before the model runs, each
    chooser gets its row as columns probability_<alternative>, and each alternative's
    utility is the log of its probability, so the draw, the fractions and the choice
    log work as for any logit."""

    table: str  # the CSV file
    named: str  # as the spec writes it
    match: tuple[str, ...]
    between: tuple[tuple[str, str, str], ...]  # (chooser column, low column, high column)
    alternatives: tuple[str, ...]
    rows: pl.DataFrame = field(compare=False, repr=False)  # match, low, high and probability_<alt> columns

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(f"probability_{a}" for a in self.alternatives)

    @property
    def keys(self) -> tuple[str, ...]:
        """The chooser columns the lookup reads."""
        return self.match + tuple(b[0] for b in self.between)


@dataclass(frozen=True)
class Sequence:
    """`sequence:` - choose round by round, each round seeing the choices before it.

    rounds       chooser column; one round per value, smallest first (e.g. tour_num)
    timetable    chooser column linking to the owner of the time windows each choice
                 reads (tt.fits, tt.adjacent_before, ...) and fills (e.g. person)
    previous_by  chooser column whose last choice fills `<carry>_previous`;
                 defaults to `timetable`
    carry        alternatives columns that the next round sees as `<col>_previous`
    keep         alternatives columns written onto the chooser rows: those the
                 chooser entity declares are stored in the world,
                 others are kept for the run (start, end, duration)
    inside       [start, end] columns of the timetable owner: only the owner's own
                 span is free (at-work subtours inside their parent tour)

    `timetable` may be a link to many rows (a joint tour's participants): each
    round reads the union of their windows and the choice fills every one; then
    `previous_by` must name a chooser column.

    Without `timetable` (a household's vehicles, one at a time), each round makes
    the choosers' prepare: columns afresh and stores its `keep:` columns before the
    next round, so the next round's formulas and aggregates (count(vehicles, ...))
    see the choices before it.
    """

    rounds: str
    timetable: str | None = None
    previous_by: str | None = None
    carry: tuple[str, ...] = ()
    keep: tuple[str, ...] = ()
    inside: tuple[str, ...] = ()

    @property
    def previous_columns(self) -> tuple[str, ...]:
        return tuple(f"{c}_previous" for c in self.carry)


@dataclass(frozen=True)
class Sample:
    """`sample: {size: 30}` on a destination model: each chooser draws `size` alternatives, with replacement, from the
    probabilities of a simpler model, and chooses among the ones drawn, as ActivitySim does. The utility
    gains min(log(pick_count / prob), 60) for each drawn alternative, the correction
    for sampling, and the model's logsums are worked out for drawn pairs only.
    The simpler model is the model itself without the terms that read a logsum, or a coefficient that leave_out: names
    (`own_sample`); or another one, spec: x_sample.yaml.
    cap_at_available: draw no more often than the alternatives the sample model
    makes available to the chooser. correction: false leaves the correction out.

    method: poisson decides each alternative on its own draw instead: it is in the
    chooser's sample with the probability it had of being drawn at least once in the
    chooser's draws, 1 - (1 - prob) ** draws, and the utility gains -log of that. The draw belongs
    to the chooser and the alternative, so a zone stays in or out of a chooser's sample
    when other zones change. Left out, the method is replacement (the draws above), or
    poisson in a project that runs with method: eet."""

    size: int
    spec: str | None = None  # path, resolved relative to the spec file; None: the model's own utility, less leave_out
    leave_out: tuple[str, ...] = ()  # coefficients, or patterns of them (calib_*)
    cap_at_available: bool = False
    correction: bool = True
    method: str | None = None  # replacement, poisson, or None: the run's default

    @property
    def drawn_by(self) -> str:
        """The model that draws it, for a message."""
        if self.spec is not None:
            return Path(self.spec).name
        return " and ".join(["its own utility without its logsums", *self.leave_out])


SAMPLE_METHODS = ("replacement", "poisson")
# the keys each block of a spec takes; schema.py gives editors and check the same ones
GRID_KEYS = ("grid", "columns")
PREPARE_KEYS = ("derived", "python", "adds")
PROBABILITY_KEYS = ("table", "match", "between")
SAMPLE_KEYS = ("size", "leave_out", "spec", "cap_at_available", "correction", "method")
SEQUENCE_KEYS = ("rounds", "timetable", "previous_by", "carry", "keep", "inside")
SHADOW_KEYS = ("supply", "segment", "balance")


@dataclass(frozen=True)
class ChoiceModel:
    name: str
    choosers: str
    alternatives: tuple[Alternative, ...]
    nests: tuple[Nest, ...] = ()
    filter: Expr | None = None
    od: dict = field(default_factory=dict)  # {"orig": Ref, "dest": Ref, "period": Ref | str}
    alternatives_from: str | None = None  # e.g. "zones" for destination choice
    coefficients: str | None = None  # path, resolved relative to the spec file
    effective: dict = field(default_factory=dict)  # key -> Expr over parameters
    notes: tuple[str, ...] = ()  # parse-time warnings
    shadow_pricing: ShadowPrice | None = None  # destination models only
    # sub-model logsums evaluated per alternative (alternatives_from models):
    # sub-model name -> {sub-model chooser column: Ref to an alternatives-table column (alt.x)}
    logsum_inputs: dict = field(default_factory=dict)
    # the alternatives table when the spec builds it itself (alternatives_from: {grid: ...});
    # registered under the name in alternatives_from, with one id column of that name
    alternatives_table: pl.DataFrame | None = field(default=None, compare=False, repr=False)
    sequence: Sequence | None = None  # round-by-round choice (scheduling)
    # allow_zero_probs: a chooser with no available alternative makes no choice (ActivitySim's allow_zero_probs)
    allow_zero_probs: bool = False
    logsums: dict = field(default_factory=dict)  # logsum.<name> -> spec file of that model
    prepare: Prepare | None = None  # columns this model makes on its choosers
    sample: Sample | None = None  # destination models: choose among a sample of zones
    labels: dict = field(default_factory=dict)  # what explain calls the terms: {label: the names it takes}
    reasons: Reasons | None = None  # whose reasons the log keeps for this model (None: the project's setting)
    # files: tables this model reads that come from files kept beside its spec, {table: path};
    # the run reads each file into its table before the first step (an alternatives file)
    files: dict = field(default_factory=dict)
    # the tree of each attribute, {name: {alternative: tree}}; None where it is 0
    attribute_trees: dict = field(default_factory=dict, compare=False, repr=False)
    # the model that draws od.via (a park and ride lot) where another model reads this one's logsum: its spec file
    logsum_via: str | None = None
    # the project's constants (core.tables.constants.Constants) c.name reads; set by the project, None for a spec on its
    # own
    constants: Constants | None = field(default=None, compare=False, repr=False)
    benefits: Benefits | None = (
        None  # how much utility a dollar and a minute are (benefit_units.py); no choice reads it
    )

    # ---- introspection used by the engine and by tooling -----------------
    # the utilities: items as written
    written: tuple[str, ...] = field(default=(), compare=False, repr=False)
    keys: dict[str, Key] = field(default_factory=dict, compare=False)
    # the package's folders the files the spec names were looked up in, nearest first (`named_file`)
    folders: tuple[Path, ...] = field(default=(), compare=False, repr=False)
    # the numbers that groups of people have of their own, which the specs that this one names read too
    own: OwnNumbers | None = field(default=None, compare=False, repr=False)

    @functools.cached_property
    def attributes(self) -> dict[str, dict[str, str]]:
        """attributes: as written out per alternative, {name: {alternative: expression}}; an alternative with no
        entry reads the attribute as 0. Made when first read, as only `choicegraph spec show` reads it."""
        return {
            name: {alt: "0" if tree is None else unparse(tree) for alt, tree in trees.items()}
            for name, trees in self.attribute_trees.items()
        }

    @property
    def kind(self) -> str:
        if self.prepare is not None and self.prepare.lookup is not None:
            return "probabilities"
        return "nested_logit" if self.nests else "mnl"

    @property
    def alternative_names(self) -> tuple[str, ...]:
        return tuple(a.name for a in self.alternatives)

    @property
    def alternatives_entity(self) -> str | None:
        """The project's table whose rows are the alternatives (alternatives_from: zones); None when they are named or
        the spec makes its own table (grid:)."""
        return self.alternatives_from if self.alternatives_table is None else None

    def effective_keys(self) -> list[str]:
        return sorted(self.effective)

    @functools.cached_property
    def param_reads(self) -> tuple[ParamRead, ...]:
        """Every different p.name and p.name[...] the spec reads: in its coefficients, inside the data they multiply
        (a Box-Cox lambda), in the availability, the filter and the supply of a shadow price."""
        exprs = [*self.effective.values(), *(t.expr for a in self.alternatives for t in a.terms)]
        exprs += [a.available for a in self.alternatives if a.available is not None]
        exprs += [] if self.filter is None else [self.filter]
        exprs += [] if self.shadow_pricing is None else [self.shadow_pricing.supply]
        exprs += [] if self.benefits is None else self.benefits.exprs
        return tuple(dict.fromkeys(read for expr in exprs for read in expr.param_reads))

    def parameter_names(self) -> set[str]:
        """Names the coefficients file must provide."""
        return {read.name for read in self.param_reads}

    def requires(self) -> set[Ref]:
        """Every data reference the model needs."""
        return set(self._refs)

    @functools.cached_property
    def _refs(self) -> set[Ref]:
        """What `requires` gives, derived from the expressions."""
        refs: set[Ref] = set()
        for a in self.alternatives:
            for t in a.terms:
                refs |= t.expr.refs
            if a.available:
                refs |= a.available.refs
        for e in self.effective.values():
            refs |= e.refs
        if self.filter:
            refs |= self.filter.refs
        for key in LEG_KEYS:
            value = self.od.get(key)
            if isinstance(value, Ref):
                refs.add(value)
        if self.shadow_pricing:
            refs |= self.shadow_pricing.supply.refs
            if self.shadow_pricing.segment:
                refs.add(self.shadow_pricing.segment)
        for e in [] if self.benefits is None else self.benefits.exprs:
            refs |= e.refs
        return refs


def parse_spec(raw: dict, find: Callable[[str], Path] = Path, own: Reader | None = None) -> ChoiceModel:
    """The spec in raw; find gives the file of a probabilities: table by its name in the spec. own: the numbers that each
    chooser has of its own."""
    lookup = None
    if "not_imported" in raw:
        raise SpecError(
            f"{raw.get('model', 'spec')}: {not_imported(raw['not_imported'])}; write them as terms and delete not_imported:"
        )
    if "probabilities" in raw:
        raw, lookup = _parse_probabilities(raw, find)
    if "utilities" not in raw:
        raise SpecError(f"{raw.get('model', 'spec')}: needs a utilities: list of terms, or a probabilities: table")
    model = _parse_spec(raw, own)
    if lookup is not None:
        prep = model.prepare or Prepare()
        if set(prep.columns) & set(lookup.columns):
            raise SpecError(f"{model.name}.prepare: {sorted(set(prep.columns) & set(lookup.columns))} are the table's")
        object.__setattr__(model, "prepare", Prepare(prep.derived, prep.python, prep.adds, lookup))
    _check_structure(model)
    return model


_NOT_WITH_PROBABILITIES = (
    "utilities",
    "availability",
    "coefficients",
    "nests",
    "attributes",
    "sets",
    "sample",
    "sequence",
    "logsums",
    "logsum_inputs",
    "logsum_via",
    "shadow_pricing",
    "alternatives_from",
    "od",
    "benefits",
)


def _parse_flag(raw: object, where: str) -> bool:
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise SpecError(f"{where}: must be true or false; got {raw!r}")
    return raw


def _parse_probabilities(raw: dict, find: Callable[[str], Path]) -> tuple[dict, Lookup]:
    """raw with the utilities and availability that draw from the table, and the lookup."""
    import polars as pl

    where = f"{raw.get('model', 'spec')}.probabilities"
    clash = [k for k in _NOT_WITH_PROBABILITIES if k in raw]
    if clash:
        raise SpecError(f"{where}: the model draws from its table, so it takes no {clash}")
    body = raw["probabilities"]
    if not isinstance(body, dict) or not {"table", "match"} <= set(body) or set(body) - set(PROBABILITY_KEYS):
        raise SpecError(
            f"{where}: expected table:, match: and optionally between:, e.g. "
            f"{{table: probs.csv, match: [purpose], between: {{start: [start_from, start_to]}}}}"
        )
    named = str(body["table"])
    file = find(named).resolve()
    if not file.is_file():
        raise SpecError(f"{where}.table: {file} not found")
    df = pl.read_csv(file, comment_prefix="#", infer_schema_length=None)
    match = [body["match"]] if isinstance(body["match"], str) else [str(m) for m in body["match"]]
    between = []
    for col, ends in (body.get("between") or {}).items():
        if not isinstance(ends, list) or len(ends) != 2:
            raise SpecError(
                f"{where}.between.{col}: name the table's low and high columns, e.g. [start_from, start_to]"
            )
        between.append((str(col), str(ends[0]), str(ends[1])))
    given = match + [e for _, lo, hi in between for e in (lo, hi)]
    missing = [c for c in given if c not in df.columns]
    if missing:
        raise SpecError(f"{where}: {missing} are not columns of {file.name}")
    alts = [str(a) for a in raw["alternatives"]] if "alternatives" in raw else [c for c in df.columns if c not in given]
    missing = [a for a in alts if a not in df.columns]
    if missing:
        raise SpecError(f"{where}: alternatives {missing} are not columns of {file.name}")
    if not alts:
        raise SpecError(f"{where}: {file.name} has no probability columns besides match: and between:")
    for a in alts:
        if not f"probability_{a}".isidentifier():
            raise SpecError(f"{where}: alternative {a!r} must be a name, as it becomes the column probability_{a}")
        if not df.schema[a].is_numeric() or df[a].null_count() or (df[a] < 0).any():
            raise SpecError(f"{where}: column {a} of {file.name} must hold numbers of 0 or more in every row")
    # one column after another: pl.sum_horizontal adds in an order that depends on its
    # threads, so a total's last digit, and the probabilities, could change between runs
    total = functools.reduce(operator.add, [df[c].cast(pl.Float64) for c in alts])
    if (total <= 0).any():
        raise SpecError(f"{where}: row {int((total <= 0).arg_true()[0]) + 2} of {file.name} has no probability above 0")
    rows = df.select(*given, *[(pl.col(a) / total).alias(f"probability_{a}") for a in alts])
    lookup = Lookup(str(file), named, tuple(match), tuple(between), tuple(alts), rows)
    out = {k: v for k, v in raw.items() if k != "probabilities"}
    out["alternatives"] = alts
    # log(0) never runs: those alternatives are unavailable
    out["attributes"] = {a: {"probability": f"chooser.probability_{a}"} for a in alts}
    out["utilities"] = [LOG_SHARE]
    out["availability"] = {a: f"chooser.probability_{a} > 0" for a in alts}
    return out, lookup


# ================================================================ parsing
def _parse_skim_sets(raw, alts: list[str], sets: dict, where: str) -> dict[str, dict[str, str]]:
    """skim_sets: {alternative: prefix or {leg: prefix}}, also under `for x in set`, as
    {alternative: {leg: prefix}}. od[alt].X reads <prefix>_X; the legs are ALT_LEGS."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(
            f"{where}.skim_sets: give a mapping, such as {{DRIVE_LOC: {{od: DRV_LOC_WLK, do: WLK_LOC_DRV}}}}"
        )
    at = f"{where}.skim_sets"
    out: dict[str, dict[str, str]] = {}
    for alt, (body, _var) in _expand_block({str(k): v for k, v in raw.items()}, alts, sets, at).items():
        legs = dict(body) if isinstance(body, dict) else dict.fromkeys(ALT_LEGS, body)
        if not legs or set(legs) - set(ALT_LEGS):
            raise SpecError(f"{at}.{alt}: give a skim prefix, or od: and do: prefixes (also od_back: and do_out:)")
        for leg, prefix in legs.items():
            if not (isinstance(prefix, str) and prefix.isidentifier()):
                raise SpecError(f"{at}.{alt}: {prefix!r} is not a skim prefix")
            legs[leg] = prefix
        out[alt] = legs
    return out


def _parse_nests(raw, alts: list[str], sets: dict, where: str, effective: dict) -> list["Nest"]:
    """nests: {name: [members] or a set name, root: the top of the tree (optional)}.
    A nest's scale is p.mu[<name>]; its row is added to effective."""
    if raw is None:
        return []
    if not isinstance(raw, dict):
        raise SpecError(f"{where}.nests: give a mapping of each nest to its members")
    members: dict[str, list[str]] = {}
    for name, body in raw.items():
        at = f"{where}.nests.{name}"
        if isinstance(body, str) and body in sets:
            body = sets[body]
        if not isinstance(body, list) or not body:
            raise SpecError(f"{at}: give the nest's members, as a list or the name of a set")
        members[str(name)] = [str(m) for m in body]
    top = members.pop(ROOT, None)
    if top is not None:
        inside = {m for ms in members.values() for m in ms}
        want = [n for n in [*members, *alts] if n not in inside]
        if sorted(top) != sorted(want):
            raise SpecError(f"{where}.nests.{ROOT}: lists the alternatives and nests that are in no nest: {want}")
    nests = []
    for name, ms in members.items():
        scale = ast.Subscript(ast.Attribute(ast.Name(PARAM, ast.Load()), SCALE, ast.Load()), ast.Constant(name))
        key = f"{SCALE}[{name}]"
        effective.setdefault(key, Expr(key, scale))
        nests.append(Nest(name, key, tuple(ms)))
    return nests


def _no_name(name: str) -> str:
    """Why an attribute cannot have this name; "" when it can."""
    taken = {
        PARAM: "p.name reads a coefficient",
        CONSTANT: "c.name reads a constant of constants.yaml",
        ALT: "it stands for the alternative",
    }
    if name in taken:
        return taken[name]
    if name in NAMESPACES:
        return f"{name}.X reads data"
    if name in FUNCTIONS:
        return f"{name}() is a function"
    return "" if name.isidentifier() else "write letters, digits and _, not starting with a digit"


def _parse_keys(raw, attributes: set[str], where: str) -> dict[str, Key]:
    """keys: {name: ns.column} or {name: {from: ns.column, values: [...]}}."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}.keys: give a mapping, such as {{purpose: chooser.tour_purpose}}")
    out: dict[str, Key] = {}
    for name, body in raw.items():
        at = f"{where}.keys.{name}"
        name = str(name)
        if name not in FUNCTIONS and (why := _no_name(name)):
            raise SpecError(f"{at}: not a valid key name: {why}")
        if name in attributes:
            raise SpecError(f"{at}: {name!r} is an attribute too; give the key or the attribute another name")
        values = None
        if isinstance(body, dict):
            if set(body) != {"from", "values"}:
                raise SpecError(f"{at}: write a data reference, or from: and values:")
            body, listed = body["from"], body["values"]
            if not (isinstance(listed, list) and listed and all(isinstance(v, str | int | float) for v in listed)):
                raise SpecError(f"{at}.values: give a list of the values the data takes")
            values = tuple(map(key_text, listed))
            if len(set(values)) != len(values):
                raise SpecError(f"{at}.values: a value is listed twice")
        ref = _parse_ref(body, at)
        if ref.ns in ("dest", "orig", "via", "od", "do", "logsum", "alt"):
            raise SpecError(f"{at}: a key indexes a coefficient per chooser, so it reads the chooser, not {ref}")
        twice = [n for n, k in out.items() if k.ref == ref and values and k.values]
        if twice:
            raise SpecError(f"{at}: keys.{twice[0]} declares values for {ref} already")
        out[name] = Key(ref, values)
    return out


def _parse_shadow_price(raw, where: str, names: _View, keys: dict[str, Key]) -> ShadowPrice | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or "supply" not in raw:
        raise SpecError(
            f"{where}.shadow_pricing: needs a mapping with 'supply' (and optionally 'segment' and 'balance')"
        )
    unknown = set(raw) - set(SHADOW_KEYS)
    if unknown:
        raise SpecError(f"{where}.shadow_pricing: unknown keys {sorted(unknown)}")
    from .core.choices.entity_shadow_prices import check_balance

    balance = check_balance(raw.get("balance", "match"), f"{where}.shadow_pricing")
    supply = Expr.of(parse_expr(raw["supply"], f"{where}.shadow_pricing.supply", names, keys=keys))
    if not any(r.ns == "dest" for r in supply.refs):
        raise SpecError(f"{where}.shadow_pricing.supply must read the zone's columns (dest.<name>), e.g. dest.jobs")
    if any(r.ns in SKIM_NS or r.ns in ("orig", "logsum", "alt") for r in supply.refs):
        raise SpecError(
            f"{where}.shadow_pricing.supply may read only the zone (dest.) and the chooser's segment, not skims or logsums"
        )
    segment = None
    if raw.get("segment"):
        segment = _parse_ref(raw["segment"], f"{where}.shadow_pricing.segment")
        if segment.ns in ("dest", "orig", "od", "do", "logsum"):
            raise SpecError(f"{where}.shadow_pricing.segment must be a chooser attribute, got {segment}")
    return ShadowPrice(supply, segment, balance)


def _parse_ref(text: str, where: str, strict: bool = True) -> Ref:
    ns, _, name = str(text).partition(".")
    if ns == CONSTANT and name.isidentifier():
        raise SpecError(f"{where}: {text!r} is a constant, which a formula reads; keys, od: and the like name data")
    if not ns.isidentifier() or not name.isidentifier() or ns == PARAM or (strict and ns not in NAMESPACES):
        raise SpecError(f"{where}: {text!r} is not a valid data reference")
    return Ref(ns, name)


def model_name(raw: dict) -> str:
    """A spec's model: name. It is the name of a folder of the choice log too, so it holds no slash."""
    name = raw["model"]
    if not _MODEL_NAME.fullmatch(str(name)):
        raise SpecError(
            f"model: {name!r}: a model's name is letters, digits, '-', '_' and '.', and does not start with a dot"
        )
    return name


def _parse_names(raw: dict, where: str) -> list[str]:
    """alternatives: their names. [0, 1, 2] are named "0", "1", "2". With alternatives_from: zones one name stands for
    every row of the table; left out, it is the table's."""
    table = raw.get("alternatives_from")
    listed = raw.get("alternatives", [table] if isinstance(table, str) else None)
    if not isinstance(listed, list) or not listed:
        raise SpecError(f"{where}: alternatives must be a list of names")
    alts = [str(a) for a in listed]
    if len(set(alts)) != len(alts):
        raise SpecError(f"{where}: alternatives are listed more than once")
    odd = next((a for a in alts if not a.isprintable()), None)
    if odd is not None:
        raise SpecError(f"{where}: alternative {odd!r}: a name is on one line, with no control characters")
    reserved = sorted(set(alts) & set(_RESERVED_ALTERNATIVES))
    if reserved and not raw.get("alternatives_from"):
        raise SpecError(f"{where}: no alternative may be named {reserved[0]!r}; the coefficients CSV uses that column")
    return alts


def _parse_spec(raw: dict, own: Reader | None = None) -> ChoiceModel:
    name = model_name(raw)
    where = name
    if not raw.get("unit"):
        raise SpecError(f"{where}: needs unit: (the table of choosers, e.g. tours)")
    alts = _parse_names(raw, where)
    written = raw.get("utilities")
    if isinstance(written, dict):
        raise SpecError(
            f"{where}.utilities: write one list of terms for every alternative, with p.name[alt] for a "
            f"coefficient per alternative (a column of the coefficients CSV) and attributes: for data that "
            f"differs; {_EXAMPLE}"
        )
    utility_terms(written, f"{where}.utilities")
    assert isinstance(written, list)
    if "base" in raw:
        raise SpecError(f"{where}.base: not used; leave the base alternative's cells blank in the coefficients CSV")
    rules = raw.get("availability")
    if isinstance(rules, dict):
        raw = {**raw, "availability": {str(a): v for a, v in rules.items()}}
    elif rules is not None:  # one for every alternative
        raw = {**raw, "availability": dict.fromkeys(alts, rules)}

    sets = {k: [str(m) for m in v] for k, v in (raw.get("sets") or {}).items()}
    for s, members in sets.items():
        unknown = [m for m in members if m not in alts]
        if unknown:
            raise SpecError(f"{where}.sets.{s}: lists unknown alternatives {unknown}")

    alternatives, effective, keys, attributes, used = _alternatives_once(raw, alts, written, sets, where, own)
    effective = dict(effective)  # the nests' scales join these
    attributes = attributes.named(name)
    shared_names = attributes.view(None)  # filter and benefits: the same for every alternative
    of_zone = attributes.view(None)  # shadow_pricing: how much a zone can take is the same for every chooser
    of_zone.own = None

    nests = _parse_nests(raw.get("nests"), alts, sets, where, effective)

    declared = raw.get("type")
    if declared == "nested_logit" and not nests:
        raise SpecError(f"{where}: type is nested_logit but no nests are given (each needs a scale parameter)")
    if declared == "mnl" and nests:
        raise SpecError(f"{where}: type is mnl but nests are given")

    filt = None
    if raw.get("filter"):
        filt = Expr.of(parse_expr(raw["filter"], f"{where}.filter", shared_names))

    od = {}
    for key, value in (raw.get("od") or {}).items():
        od[key] = _parse_ref(value, f"{where}.od.{key}", strict=False) if "." in str(value) else value

    logsum_inputs = _parse_logsum_inputs(raw.get("logsum_inputs"), f"{where}.logsum_inputs")
    alt_from, alt_table = raw.get("alternatives_from"), None
    if isinstance(alt_from, dict):  # the spec builds its own alternatives table
        alt_from = alts[0]
        alt_table = build_grid(raw["alternatives_from"], alt_from, f"{where}.alternatives_from")
    shadow_price = _parse_shadow_price(raw.get("shadow_pricing"), name, of_zone, keys)
    benefits = parse_benefits(raw.get("benefits"), name, shared_names, keys)
    prepare = _parse_prepare(raw.get("prepare"), f"{where}.prepare", own)
    if prepare:
        clash = sorted(attributes.names & (set(prepare.derived) | set(prepare.adds)))
        if clash:
            raise SpecError(f"{where}.attributes: {clash} are prepare: columns too; give the attributes other names")
    model = ChoiceModel(
        name=name,
        choosers=raw["unit"],
        alternatives=alternatives,
        nests=tuple(nests),
        filter=filt,
        od=od,
        coefficients=raw.get("coefficients"),
        effective=effective,
        notes=attributes.notes(used | shared_names.read | of_zone.read),
        attribute_trees=attributes.by_name(),
        alternatives_from=alt_from,  # destination and other table-based models
        shadow_pricing=shadow_price,
        logsum_inputs=logsum_inputs,
        alternatives_table=alt_table,
        sequence=_parse_sequence(raw.get("sequence"), alt_from, alt_table, f"{where}.sequence"),
        logsums=_parse_logsums(raw.get("logsums"), f"{where}.logsums"),
        prepare=prepare,
        written=tuple(str(t) for t in written),
        keys=keys,
        sample=_parse_sample(raw.get("sample"), f"{where}.sample"),
        allow_zero_probs=_parse_flag(raw.get("allow_zero_probs"), f"{where}.allow_zero_probs"),
        labels=parse_labels(raw.get("labels"), f"{where}.labels"),
        reasons=_parse_model_reasons(raw.get("reasons"), where),
        files=_parse_files(raw.get("files"), f"{where}.files"),
        logsum_via=_parse_logsum_via(raw.get("logsum_via"), od, f"{where}.logsum_via"),
        benefits=benefits,
    )
    _check_via(model, where)
    return model


_ALTERNATIVES: dict[str, tuple] = {}  # a spec's content -> what _parse_alternatives made of it
_ALTERNATIVES_KEPT = 8


def _alternatives_once(raw: dict, alts: list[str], written: list, sets: dict, where: str, own: Reader | None) -> tuple:
    """What _parse_alternatives makes of a spec, read once: one spec file can serve several steps, each with a model name
    and an extra filter of its own (a mode choice spec does). What it says of the alternatives is the same for them, and
    most of the parse."""
    same = repr([(k, raw[k]) for k in sorted(raw, key=str) if k not in ("model", "filter")]) + repr(own)
    made = _ALTERNATIVES.pop(same, None) or _parse_alternatives(raw, alts, written, sets, where, own)
    _ALTERNATIVES[same] = made  # at the end: the one read last
    for old in list(_ALTERNATIVES)[:-_ALTERNATIVES_KEPT]:
        _ALTERNATIVES.pop(old, None)  # None: another thread took it out
    return made


def _parse_alternatives(
    raw: dict, alts: list[str], written: list, sets: dict, where: str, own: Reader | None
) -> tuple[tuple[Alternative, ...], dict[str, Expr], dict[str, Key], _Attributes, set[str]]:
    """Each alternative's utility and availability: (the alternatives, their effective coefficients, the keys: that
    index them, the attributes, and the names of those they read)."""
    attributes = _Attributes(raw, alts, sets, where, own)
    attributes.check_all()
    keys = _parse_keys(raw.get("keys"), attributes.names, where)
    availability = _expand_block(raw.get("availability") or {}, alts, sets, f"{where}.availability")
    by_name = not raw.get("alternatives_from")  # listed alternatives can have columns of their own
    effective: dict[str, Expr] = {}
    used: set[str] = set()
    items = [_Item(t, f"{where}.utilities[{i}]", attributes, keys, by_name) for i, t in enumerate(written)]
    alternatives = []
    for alt in alts:
        utility = [item.at(alt, effective) for item in items]
        avail = None
        if alt in availability:
            names, at = attributes.view(alt), f"{where}.{alt}.available"
            a_src, a_var = availability[alt]
            a_tree = parse_expr(a_src, at, names, (a_var, alt) if a_var else None)
            if reads_coefficients(a_tree):
                raise SpecError(f"{at}: availability conditions are data only (constants, c.name, are data)")
            avail = Expr.of(a_tree)
            used |= names.read
        alternatives.append(_alternative(alt, utility, avail))
    used.update(*(item.reads for item in items))
    return tuple(alternatives), effective, keys, attributes, used


class _Item:
    """One item of utilities:, for each alternative. It is parsed once for all the alternatives that have the same
    values of the attributes in it: most of them, in a spec with many alternatives."""

    def __init__(self, source: object, where: str, attributes: _Attributes, keys: dict[str, Key], by_name: bool):
        self.source, self.where, self.attributes, self.keys = source, where, attributes, keys
        self.by_name = by_name  # whether the alternatives are listed, so that a coefficient can have one value for each
        self.reads: tuple[str, ...] = ()  # the attributes in it, known once it is parsed
        # the values of those -> the tree and its terms, for the first alternative that has them
        self.parsed: dict[tuple[int, ...], tuple[ast.AST | None, tuple[Term, ...]]] = {}

    def at(self, alt: str, effective: dict[str, Expr]) -> tuple[ast.AST | None, tuple[Term, ...]]:
        """The item as alternative alt has it (None: 0, an attribute it lacks) and its terms, whose coefficients are
        added to effective."""
        same = self.parsed.get(self._values(alt))
        if same is not None:
            return terms_at(*same, alt, effective)
        names = self.attributes.view(alt)
        where = f"{self.where} @ {alt}" if self.by_name else self.where
        loop = (ALT, alt) if self.by_name else None
        item = parse_expr(self.source, where, names, loop, terms=True, keys=self.keys)
        tree = None if is_zero(item) else item
        terms = terms_of(tree, effective)
        self.reads = tuple(names.read)
        self.parsed[self._values(alt)] = tree, terms
        return tree, terms

    def _values(self, alt: str) -> tuple[int, ...]:
        """Which tree each attribute in the item has at alt."""
        return tuple(id(self.attributes.value(alt, name)) for name in self.reads)


@dataclass(frozen=True)
class _Definition:
    source: object  # the expression as written
    var: str | None  # the loop variable of a `for alt in set:` entry
    at: str  # its place under attributes:
    entry: str | None  # the attributes: key it sits under; None: given for every alternative


class _Attributes:
    """`attributes:` - named data values each alternative has its own version of:

        attributes:
          penalty: 0                                  # every alternative
          for alt in transit: {time: od[alt].ivt}     # each of a set
          car: {time: od.car_time}                    # one alternative

    An alternative's own entry wins over a set's, and a set's over a value given for
    every alternative. An attribute an alternative does not have is 0 there. Entries
    may read other attributes, in any order. A model with alternatives_from has one
    utility, so it takes names and expressions only."""

    def __init__(self, raw: dict, alts: list[str], sets: dict, model: str, numbers: Reader | None = None):
        self.model, self.alts, self.numbers = model, alts, numbers
        self.skims = _parse_skim_sets(raw.get("skim_sets"), alts, sets, model)
        self.skims_read: set[str] = set()
        body = raw.get("attributes") or {}
        if not isinstance(body, dict):
            raise SpecError(f"{self.where}: write a mapping of names to expressions")
        common: dict[str, _Definition] = {}
        by_set: dict[str, dict[str, _Definition]] = {a: {} for a in alts}
        own: dict[str, dict[str, _Definition]] = {a: {} for a in alts}
        for key, value in body.items():
            key = str(key)
            if not isinstance(value, dict):
                if key in alts:
                    raise SpecError(f"{self.where}.{key}: {key!r} is an alternative; give it a mapping of names")
                self._check_name(key, sets)
                common[key] = _Definition(value, None, key, None)
                continue
            if raw.get("alternatives_from"):
                raise SpecError(
                    f"{self.where}.{key}: a model with alternatives_from has one utility for every alternative; "
                    f"write names and expressions under attributes: itself"
                )
            m = _TEMPLATE.fullmatch(key.strip())
            if m:
                var, set_name = m.groups()
                if set_name not in sets:
                    raise SpecError(f"{self.where}.{key}: uses unknown set {set_name!r}")
                targets, level = sets[set_name], by_set
            elif key in alts:
                var, targets, level = None, [key], own
            else:
                raise SpecError(f"{self.where}.{key}: {key!r} is not one of the alternatives {alts}")
            for name, source in value.items():
                self._check_name(str(name), sets)
                d = _Definition(source, var, f"{key}.{name}", key)
                for alt in targets:
                    if str(name) in level[alt]:
                        raise SpecError(
                            f"{self.where}.{d.at}: {alt!r} gets {name!r} from {level[alt][str(name)].entry!r} too; "
                            f"give it once, or in {alt}'s own entry"
                        )
                    level[alt][str(name)] = d
        self.defs = {a: {**common, **by_set[a], **own[a]} for a in alts}
        self.common = common
        self.overrides = [
            (name, alt, by_set[alt][name].entry) for alt in alts for name in own[alt] if name in by_set[alt]
        ]
        self.names = set(common).union(*(set(d) for d in self.defs.values()))
        self.memo: dict[tuple, ast.AST | None] = {}
        self.parsed: dict[int, tuple[set[str], dict]] = {}  # definition -> what it reads, trees by those values
        self.reads: dict[str, set[str]] = {}  # attribute -> the attributes its values read
        self.active: list[tuple] = []

    @property
    def where(self) -> str:
        return f"{self.model}.attributes"

    def named(self, model: str) -> _Attributes:
        """These attributes in a spec under another model name, which only the messages say. What the rest of that
        spec reads of them is noted in the copy alone, as the next spec made from these may not read it."""
        out = copy.copy(self)
        out.model, out.skims_read, out.active = model, set(self.skims_read), []
        out.memo = dict(self.memo)
        out.parsed = {d: (reads, dict(trees)) for d, (reads, trees) in self.parsed.items()}
        out.reads = {name: set(reads) for name, reads in self.reads.items()}
        return out

    def _check_name(self, name: str, sets: dict) -> None:
        if why := _no_name(name):
            raise SpecError(f"{self.where}: {name!r} is not a valid attribute name: {why}")

    def view(self, alt: str | None) -> "_View":
        """The names as alternative alt reads them; None: only those given for every one."""
        return _View(self, alt)

    def value(self, alt: str | None, name: str) -> ast.AST | None:
        """The tree of attribute name at alt, or None where the alternative has none."""
        if (alt, name) in self.memo:
            return self.memo[alt, name]
        d = self.common.get(name) if alt is None else self.defs[alt].get(name)
        if d is None:
            if alt is None:
                raise SpecError(f"{self.model}: {name!r} differs by alternative; only utilities and availability")
            self.memo[alt, name] = None
            return None
        if (alt, name) in self.active:
            chain = " -> ".join(n for _, n in self.active[self.active.index((alt, name)) :])
            raise SpecError(f"{self.where}.{d.at}: attributes read each other in a loop: {chain} -> {name}")
        per_alt = d.var and re.search(rf"\b{d.var}\b", str(d.source))
        self.active.append((alt, name))
        if not per_alt and id(d) in self.parsed:  # parsed already: the same if what it reads is
            reads, seen = self.parsed[id(d)]
            key = tuple(id(self.value(alt, n)) for n in sorted(reads))
            if key in seen:
                self.active.pop()
                self.memo[alt, name] = seen[key]
                return seen[key]
        names = self.view(alt)
        loop = (d.var, cast(str, alt)) if d.var else None
        tree: ast.AST | None = parse_expr(d.source, f"{self.where}.{d.at}", names, loop)
        self.active.pop()
        assert tree is not None
        if reads_coefficients(tree):
            raise SpecError(f"{self.where}.{d.at}: attributes are data only; put parameters in the utility")
        reads = names.read
        self.reads.setdefault(name, set()).update(reads)
        if is_zero(tree) and any(self.memo[alt, n] is None for n in reads):  # 0 as the alternative lacks one of them
            tree = None
        else:
            tree = attribute_tree(name, tree)
        if not per_alt:
            seen = self.parsed.setdefault(id(d), (reads, {}))[1]
            seen[tuple(id(self.memo[alt, n]) for n in sorted(reads))] = tree
        self.memo[alt, name] = tree
        return tree

    def check_all(self) -> None:
        """Parse every definition for every alternative it serves, used or not."""
        for alt in self.alts:
            for name in self.defs[alt]:
                self.value(alt, name)

    def notes(self, used: set[str]) -> tuple[str, ...]:
        """What check reports without failing: unused names, overrides and lone attributes."""
        reached, todo = set(), list(used & self.names)
        while todo:
            n = todo.pop()
            if n not in reached:
                reached.add(n)
                todo += self.reads.get(n, set()) & self.names
        out = [f"{self.model}: attribute {n!r} is never used" for n in sorted(self.names - reached)]
        out += [f"{self.model}: skim_sets: {a} is never read" for a in sorted(set(self.skims) - self.skims_read)]
        out += [
            f"{self.model}: attribute {name!r}: {alt}'s own value overrides the one from {entry!r}"
            for name, alt, entry in self.overrides
        ]
        for name in sorted(self.names - set(self.common)):
            have = [a for a in self.alts if name in self.defs[a]]
            if len(have) == 1 and len(self.alts) > 1:
                out.append(f"{self.model}: attribute {name!r} is defined for {have[0]} only; it is 0 elsewhere")
        return tuple(out)

    def by_name(self) -> dict[str, dict[str, ast.AST | None]]:
        """The tree of every attribute at every alternative that has it; None where it is 0."""
        out: dict[str, dict[str, ast.AST | None]] = {}
        for alt in self.alts:
            for name in self.defs[alt]:
                out.setdefault(name, {})[alt] = self.memo[alt, name]
        return out


class _View:
    """The attributes as one alternative's expressions read them (`Names`)."""

    def __init__(self, attributes: _Attributes, alt: str | None):
        self.attributes, self.alt = attributes, alt
        self.own = attributes.numbers
        self.read: set[str] = set()

    def __contains__(self, name: str) -> bool:
        return name in self.attributes.names

    def __getitem__(self, name: str) -> ast.AST | None:
        self.read.add(name)
        return self.attributes.value(self.alt, name)

    def skim_prefix(self, leg: str, name: str) -> str:
        legs = self.attributes.skims.get(name)
        if legs is None:
            return name
        self.attributes.skims_read.add(name)
        return legs.get(leg, name)


def _alternative(
    name: str, items: list[tuple[ast.AST | None, tuple[Term, ...]]], available: Expr | None
) -> Alternative:
    """The alternative whose utility is these items, each a tree and its terms."""
    trees, terms = zip(*items)
    return Alternative(name, tuple(t for ts in terms for t in ts), available, trees, terms)


def template_alternative(
    name: str, utility: str, available: str | None, where: str, available_where: str, own: Reader | None = None
) -> tuple[Alternative, dict[str, Expr]]:
    """The one alternative of a model that chooses among the rows of a table, from its utility and availability as
    text, and its effective coefficients."""
    effective: dict[str, Expr] = {}
    names = _Attributes({}, [], {}, where, own).view(None)  # such a model has no attributes
    tree = parse_expr(utility, where, names)
    avail = None
    if available is not None:
        a_tree = parse_expr(available, available_where, names)
        avail = Expr.of(a_tree)
    return _alternative(name, [(tree, terms_of(tree, effective))], avail), effective


def prune(model: "ChoiceModel", blank: set[tuple[str, str]]) -> "ChoiceModel":
    """model without the p.name[..., alt] of every (name, alternative) in blank: the
    coefficients CSV has no cell there, so the terms they multiply don't enter."""
    if not blank:
        return model
    effective = {n.scale: model.effective[n.scale] for n in model.nests}
    alternatives = []
    for alt in model.alternatives:
        items: list[tuple[ast.AST | None, tuple[Term, ...]]] = []
        for item, terms in zip(alt.items, alt.item_terms):
            pruned = None if item is None else without(item, blank)
            if pruned is item:
                for t in terms:
                    if t.coef is not None:
                        effective.setdefault(t.coef, model.effective[t.coef])
            else:
                terms = terms_of(pruned, effective)
            items.append((pruned, terms))
        alternatives.append(_alternative(alt.name, items, alt.available))
    return replace(model, alternatives=tuple(alternatives), effective=effective)


def _parse_files(raw, where: str) -> dict[str, str]:
    """files: {table: file}, each file relative to the spec's folder."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not raw or not all(isinstance(v, str) and v for v in raw.values()):
        raise SpecError(
            f"{where}: name each table and its file, e.g. {{tdd_alts: tour_departure_and_duration_alternatives.csv}}"
        )
    return {str(k): v for k, v in raw.items()}


def _parse_model_reasons(value, where: str):
    """A model's own reasons: (all, none, 1%, {households: [...]}), or None for the project's."""
    if value is None:
        return None
    from .core.choices.reasons import parse_reasons  # here to avoid an import cycle

    return parse_reasons(value, where)


def _check_via(model: "ChoiceModel", where: str) -> None:
    """od.via is a chooser column (a tour's park and ride lot), or alt: each alternative
    zone is the via zone (choosing the lot). ov. vd. dv. vo. need it."""
    via = model.od.get("via")
    used = {r.ns for r in model.requires()}
    legs = sorted(used & set(VIA_NS))
    if legs and via is None:
        raise SpecError(
            f"{where}: {legs[0]}. reads a skim through the via zone; give od.via "
            f"(a chooser column, or alt for each alternative zone)"
        )
    if "via" in used and not isinstance(via, Ref):
        raise SpecError(
            f"{where}: via. reads the zone of a chooser's od.via (a chooser column)"
            + ("; with od.via: alt read the zone's columns as alt." if via == ALT else "")
        )
    if via is None or isinstance(via, Ref):
        return
    if via != ALT:
        raise SpecError(f"{where}.od.via: give a chooser column (chooser.<name>) or alt, got {via!r}")
    if not model.alternatives_from:
        raise SpecError(f"{where}.od.via: alt needs alternatives_from (the zones to choose among)")
    clash = sorted(used & {"od", "do", "od_back", "do_out", "dp", "dest"})
    if clash and not own_destination(model.od):
        raise SpecError(
            f"{where}: with od.via: alt each alternative is the via zone, so {clash[0]}. has no destination "
            f"to read; give od.dest (a chooser column), or use ov. vo. for the legs and alt. for the zone's columns"
        )


def _parse_logsum_via(raw, od: dict, where: str) -> str | None:
    """logsum_via: the spec that draws od.via for each row the model's logsum is worked out for."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.endswith(".yaml"):
        raise SpecError(f"{where}: name the spec file that chooses od.via, e.g. lot_choice.yaml; got {raw!r}")
    via = od.get("via")
    if not (isinstance(via, Ref) and via.ns == "chooser"):
        raise SpecError(f"{where}: fills the column od.via names, so give od.via (chooser.<name>)")
    return raw


def _parse_sample(raw, where: str) -> Sample | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not {"size"} <= set(raw) <= set(SAMPLE_KEYS):
        raise SpecError(f"{where}: expected size:, e.g. sample: {{size: 30}}, and any of {', '.join(SAMPLE_KEYS[1:])}")
    size, spec, left = raw["size"], raw.get("spec"), raw.get("leave_out")
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise SpecError(f"{where}.size: expected a whole number of draws, at least 1; got {size!r}")
    if spec is not None and not str(spec).endswith(".yaml"):
        raise SpecError(f"{where}.spec: expected a spec file (.yaml); got {spec!r}")
    names = [left] if isinstance(left, str) else [] if left is None else left
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise SpecError(f"{where}.leave_out: expected names of coefficients, e.g. [calib_*]; got {left!r}")
    if spec is not None and names:
        raise SpecError(
            f"{where}: leave_out: is for a sample by the model's own utility; {spec} has a utility of its own"
        )
    flags = {"cap_at_available": raw.get("cap_at_available", False), "correction": raw.get("correction", True)}
    for name, flag in flags.items():
        if not isinstance(flag, bool):
            raise SpecError(f"{where}.{name}: expected true or false; got {flag!r}")
    method = raw.get("method")
    if method is not None and method not in SAMPLE_METHODS:
        raise SpecError(f"{where}.method: expected {' or '.join(SAMPLE_METHODS)}; got {method!r}")
    return Sample(size, None if spec is None else str(spec), tuple(names), method=method, **flags)


def own_sample(model: ChoiceModel) -> ChoiceModel:
    """The model that draws the sample of one whose `sample:` names no spec: its own utility, less each term that reads
    a logsum or a coefficient under `leave_out:`."""
    assert model.sample is not None
    (alt,), where = model.alternatives, f"{model.name}.sample"
    way_out = f"give it a model of its own, e.g. sample: {{size: {model.sample.size}, spec: {model.name}_sample.yaml}}"
    if alt.available is not None and (read := sorted(r.name for r in alt.available.refs if r.ns == "logsum")):
        raise SpecError(f"{where}: availability: reads logsum.{read[0]}, and a sample is drawn without it; {way_out}")
    items: list[tuple[ast.AST | None, tuple[Term, ...]]] = []
    written, met = list[str](), set[str]()  # met: the names of leave_out: that a term reads
    for text, tree, terms in zip(model.written, alt.items, alt.item_terms):
        parts = [t.expr for t in terms] + [model.effective[t.coef] for t in terms if t.coef is not None]
        names = {read.name for part in parts for read in part.param_reads if not is_constant_name(read.name)}
        out = {left for left in model.sample.leave_out if any(fnmatchcase(name, left) for name in names)}
        met |= out
        if not out and not any(r.ns == "logsum" for part in parts for r in part.refs):
            items.append((tree, terms))
            written.append(text)
    if unread := [left for left in model.sample.leave_out if left not in met]:
        have = near(unread[0], model.parameter_names())
        raise SpecError(f"{where}.leave_out: no term reads a coefficient {unread[0]!r}{have}")
    if not items:
        raise SpecError(f"{where}: no term is left to draw it with; {way_out}")
    return replace(
        model,
        name=f"{model.name}_sample",
        alternatives=(_alternative(alt.name, items, alt.available),),
        effective={t.coef: model.effective[t.coef] for _, terms in items for t in terms if t.coef is not None},
        written=tuple(written),
        filter=None,  # it draws for the choosers that the model has filtered already
        prepare=None,
        sample=None,
        shadow_pricing=None,  # the prices reach the draws from the model itself
        sequence=None,
        logsums={},
        logsum_inputs={},
        logsum_via=None,
        labels={},
        reasons=None,
        notes=(),
    )


def _parse_logsums(raw, where: str) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: expected model name: spec file, e.g. tour_mode: tour_mode.yaml")
    out = {}
    for name, file in raw.items():
        if not str(name).isidentifier() or not str(file).endswith(".yaml"):
            raise SpecError(
                f"{where}: expected model name: spec file, e.g. tour_mode: tour_mode.yaml; got {name}: {file}"
            )
        out[str(name)] = str(file)
    return out


def _parse_logsum_inputs(raw, where: str) -> dict[str, dict[str, Ref | bool | int | float | str]]:
    """logsum_inputs: for each sub-model, the columns it is given: an alternatives column (alt.<name>), or one value for
    every chooser."""
    inputs: dict[str, dict[str, Ref | bool | int | float | str]] = {}
    for sub, cols in (raw or {}).items():
        given = inputs[str(sub)] = {}
        for col, value in (cols or {}).items():
            at = f"{where}.{sub}.{col}"
            if isinstance(value, str) and re.match(r"[A-Za-z_]\w*\.[A-Za-z_]", value):
                ref = _parse_ref(value, at)
                if ref.ns != "alt":
                    raise SpecError(f"{at}: must be an alternatives column (alt.<name>)")
                given[str(col)] = ref
            elif isinstance(value, (bool, int, float, str)):
                given[str(col)] = value
            else:
                raise SpecError(
                    f"{at}: give an alternatives column (alt.<name>) or one value (a number, true/false or text)"
                )
    return inputs


def _parse_prepare(raw, where: str, own: Reader | None = None) -> Prepare | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: expected derived:, python: and adds:")
    unknown = set(raw) - set(PREPARE_KEYS)
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use derived:, python: and adds:")
    from .core.tables import table_formulas as cexpr  # here to avoid an import cycle

    derived = {}
    for name, src in (raw.get("derived") or {}).items():
        if not str(name).isidentifier():
            raise SpecError(f"{where}.derived: {name!r} is not a valid column name")
        cexpr.parse(str(src), f"{where}.derived.{name}")
        derived[str(name)] = str(src) if own is None else own.formula(str(src))
    python, adds = raw.get("python"), tuple(str(a) for a in (raw.get("adds") or []))
    if bool(python) != bool(adds):
        raise SpecError(f"{where}: python: and adds: go together; adds: lists the only columns the function may return")
    clash = sorted(set(derived) & set(adds))
    if clash:
        raise SpecError(f"{where}: {clash} are both derived and added by python")
    return Prepare(derived, python, adds)


def _parse_sequence(raw, alt_from, alt_table, where: str) -> Sequence | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: write a mapping, e.g. {{rounds: tour_num, timetable: person, carry: [start, end]}}")
    unknown = set(raw) - set(SEQUENCE_KEYS)
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use {', '.join(SEQUENCE_KEYS)}")
    for key in ("rounds", "timetable"):
        if (key == "rounds" or key in raw) and (not isinstance(raw.get(key), str) or not raw[key].isidentifier()):
            raise SpecError(f"{where}.{key}: name one chooser column")
    timetable = raw.get("timetable")
    if timetable is None:
        given = sorted({"previous_by", "carry", "inside"} & set(raw))
        if given:
            raise SpecError(
                f"{where}: {given} read time windows, which need timetable:; without it each "
                f"round sees the earlier rounds through the kept columns"
            )
    if not alt_from and (timetable is not None or raw.get("keep")):
        raise SpecError(
            f"{where}: needs an alternatives table (alternatives_from), as "
            + ("time windows are read per alternative" if timetable else "keep: copies its columns")
        )
    lists = {}
    for key in ("carry", "keep", "inside"):
        v = raw.get(key) or []
        lists[key] = [v] if isinstance(v, str) else [str(x) for x in v]
        if key != "inside" and alt_table is not None:
            missing = [c for c in lists[key] if c not in alt_table.columns]
            if missing:
                raise SpecError(f"{where}.{key}: {missing} are not columns of the alternatives table")
    if lists["inside"] and len(lists["inside"]) != 2:
        raise SpecError(f"{where}.inside: name the owner's start and end columns, e.g. [start, end]")
    return Sequence(
        raw["rounds"],
        timetable,
        raw.get("previous_by") or timetable,
        tuple(lists["carry"]),
        tuple(lists["keep"]),
        tuple(lists["inside"]),
    )


_RANGE = re.compile(r"^\s*([A-Za-z_]\w*|-?\d+)\s*\.\.\s*([A-Za-z_]\w*|-?\d+)\s*$")


def build_grid(raw: dict, id_name: str, where: str):
    """The alternatives table of `alternatives_from: {grid: ..., columns: ...}`.

    grid     one entry per column, in order; each is a list of values or a range
             `a..b` (both ends included) whose ends are numbers or earlier columns:
             {start: 5..23, end: start..23} gives every (start, end) with end >= start.
    columns  extra columns as expressions over the grid columns: {duration: end - start}.

    Rows come in grid order (first column slowest) and are numbered from 0 in the id
    column, which is named after the template alternative (for example tdd).
    """
    import polars as pl

    from .core.tables import table_formulas as cexpr

    unknown = set(raw) - set(GRID_KEYS)
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use grid: and columns:")
    grid = raw.get("grid")
    if not isinstance(grid, dict) or not grid:
        raise SpecError(f"{where}: needs grid: with one entry per column, e.g. {{start: 5..23, end: start..23}}")
    rows: list[dict] = [{}]
    for col, spec in grid.items():
        col = str(col)
        if col == id_name:
            raise SpecError(f"{where}.grid: {col!r} is the id column's name; pick another")
        if isinstance(spec, list):
            if not spec:
                raise SpecError(f"{where}.grid.{col}: the list is empty")
            rows = [{**r, col: v} for r in rows for v in spec]
            continue
        m = _RANGE.match(str(spec))
        if not m:
            raise SpecError(f"{where}.grid.{col}: write a list or a range like 5..23 or start..23, not {spec!r}")

        def end(text, row, _col=col):
            if text.lstrip("-").isdigit():
                return int(text)
            if text not in row:
                raise SpecError(f"{where}.grid.{_col}: {text!r} is not an earlier grid column")
            return int(row[text])

        rows = [{**r, col: v} for r in rows for v in range(end(m.group(1), r), end(m.group(2), r) + 1)]
    if not rows:
        raise SpecError(f"{where}: the grid has no rows")
    # every row decides a column's type: from the first 100 alone, a column of whole numbers cuts a later 1.5 to 1
    table = (
        pl.DataFrame(rows, infer_schema_length=None)
        .with_row_index(id_name)
        .with_columns(pl.col(id_name).cast(pl.Int64))
    )
    for col, src in (raw.get("columns") or {}).items():
        tree = cexpr.parse(src, f"{where}.columns.{col}")
        missing = cexpr.names(tree) - set(table.columns)
        if missing:
            raise SpecError(f"{where}.columns.{col}: {sorted(missing)} are not grid columns")
        if cexpr.constants_read(tree):
            raise SpecError(f"{where}.columns.{col}: a grid column cannot read constants (c.name); write the number")
        table = table.with_columns(cexpr.to_polars(tree, schema=table.schema).alias(str(col)))
    return table


_EXAMPLE = "e.g. [p.asc, p.b_time * od.time]"


def utility_terms(value, where: str) -> list:
    """A utility as written: a list with one term per item, each an expression or a
    number. A term may hold sums inside brackets or a function, p.b_cost * (od.fare +
    od.parking), but not at its top: p.asc + p.b_time * od.time is two items."""
    if not isinstance(value, list) or not value:
        raise SpecError(f"{where}: write the utility as a list with one term per item, {_EXAMPLE}")
    for i, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise SpecError(f"{where}[{i}]: each item is one term, an expression or a number, {_EXAMPLE}")
        parts = split_terms(item) if isinstance(item, str) else [str(item)]
        if len(parts) > 1:
            listed = "; ".join(parts)
            raise SpecError(f"{where}[{i}]: write one term per item; this item holds {len(parts)}: {listed}")
    return value


def split_terms(text: str) -> list[str]:
    """text split at its top-level + and -, each part as its own term (a part after a
    - gets the minus). Text that does not parse comes back whole."""
    if "+" not in text and "-" not in text:
        return [text]
    flat = one_line(text)
    try:
        node = ast.parse(flat, mode="eval").body
    except SyntaxError:
        return [text]

    def walk(n, sign: int) -> list[tuple[int, ast.expr]]:
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)):
            return walk(n.left, sign) + walk(n.right, sign if isinstance(n.op, ast.Add) else -sign)
        return [(sign, n)]

    parts = walk(node, 1)
    if len(parts) == 1:
        return [text]
    out = []
    for sign, n in parts:
        seg = ast.get_source_segment(flat, n) or ast.unparse(n)
        if sign < 0:  # a product binds the minus as written; anything looser needs brackets
            tight = isinstance(n, (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.Constant)) or (
                isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Div, ast.Pow))
            )
            seg = f"-{seg}" if tight else f"-({seg})"
        out.append(seg)
    return out


def _expand_block(block: dict, alts: list, sets: dict, where: str) -> dict:
    """Map each alternative to (source, loop variable or None), expanding templates."""
    out: dict[str, tuple] = {}
    for key, src in block.items():
        m = _TEMPLATE.fullmatch(str(key).strip())
        if m:
            var, set_name = m.groups()
            if set_name not in sets:
                raise SpecError(f"{where}.{key}: uses unknown set {set_name!r}")
            targets = [(a, var) for a in sets[set_name]]
        else:
            if key not in alts:
                raise SpecError(f"{where}.{key}: {key!r} is not one of the alternatives {alts}")
            targets = [(key, None)]
        for alt, var in targets:
            if alt in out:
                raise SpecError(f"{where}: {alt!r} is defined more than once")
            out[alt] = (src, var)
    return out


def _check_structure(model: ChoiceModel) -> None:
    names = set(model.alternative_names)
    alt_cols = sorted({r.name for r in model.requires() if r.ns == "alt"})
    if alt_cols and not model.alternatives_from:
        raise SpecError(
            f"{model.name}: reads {', '.join(f'alt.{c}' for c in alt_cols)}, but its alternatives are a list of "
            f"names with no columns; alt. reads the table a model with alternatives_from chooses from"
        )
    table = model.alternatives_table
    if table is not None and set(alt_cols) - set(table.columns):
        raise SpecError(
            f"{model.name}: reads {', '.join(f'alt.{c}' for c in sorted(set(alt_cols) - set(table.columns)))}, "
            f"which the alternatives grid does not make; it has {table.columns}"
        )
    if model.alternatives_from and len(model.alternatives) != 1:
        raise SpecError(f"{model.name}: alternatives_from needs exactly one template alternative")
    if model.shadow_pricing and not model.alternatives_from:
        raise SpecError(f"{model.name}: shadow_pricing: needs a destination model (alternatives_from)")
    if model.sample and not model.alternatives_from:
        raise SpecError(f"{model.name}: sample needs a destination model (alternatives_from)")
    for read in model.param_reads if model.alternatives_from else ():
        for key in read.index:
            if isinstance(key, Ref) and by_alternative(key, model.od):
                one = f"{'' if is_constant_name(read.name) else 'p.'}{read.name}_x"
                raise SpecError(
                    f"{model.name}: {read.text}: {key} differs by alternative, and a key of a coefficient or a constant "
                    f"is one value per chooser; give each value a term, e.g. {one} * ({key} == 'x')"
                )
    seen: set[str] = set()
    nest_names = {n.name for n in model.nests}
    for nest in model.nests:
        for m in nest.members:
            if m not in names | nest_names:
                raise SpecError(f"{model.name}: nest {nest.name!r} lists unknown member {m!r}")
            if m in seen:
                raise SpecError(f"{model.name}: {m!r} appears in more than one nest")
            seen.add(m)
    if both := sorted(names & nest_names):
        raise SpecError(f"{model.name}: nest {both[0]!r} has the name of an alternative; give it one of its own")
    above = {m: nest.name for nest in model.nests for m in nest.members if m in nest_names}
    for name in above:
        path = [name]  # up through the nests that hold it: each is in one at most, so it ends or comes round
        while path[-1] in above:
            path.append(above[path[-1]])
            if path[-1] == name:
                held = " holds ".join(repr(n) for n in reversed(path))
                raise SpecError(f"{model.name}: nests go round in a circle: {held}")
            if path[-1] in path[:-1]:
                break  # reported for a nest of that circle
