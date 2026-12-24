"""Model specification layer.

Pure description: no data, no numpy, no I/O beyond reading the spec file.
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
"""

from __future__ import annotations

import ast
import sys
import copy
import functools
import pickle
import hashlib
import operator
import re
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from ._near import near
from .errors import SpecError
from .expressions import function_names

if TYPE_CHECKING:
    import polars as pl

    from .core.constants import Constants
    from .core.reasons import Reasons

NAMESPACES = {
    "chooser",  # the chooser table itself (e.g. tours)
    "person",  # related tables, declared in the data layer
    "hh",
    "orig",  # zone attributes at the origin
    "dest",  # zone attributes at the destination / candidate zone
    "od",  # level of service, origin to destination at the outbound period
    "do",  # level of service, destination to origin at the return period (back_period)
    "od_back",  # origin to destination at the return period (e.g. a toll charged one way)
    "do_out",  # destination to origin at the outbound period
    "logsum",  # logsum of another compiled model
    "alt",  # columns of the alternatives table (alternatives_from)
    "dp",  # second leg of a detour: dest (or each alternative) to od.primary at the period
    "ov",  # origin to the via zone (od.via: a park and ride lot) at the period
    "vd",  # via zone to destination at the period
    "dv",  # destination to the via zone at back_period
    "vo",  # via zone to origin at back_period
}
# namespaces read from the skims: (from, to, period) = od (orig, dest, period), do (dest, orig,
# back_period), od_back (orig, dest, back_period), do_out (dest, orig, period), dp (dest, primary, period),
# and the via legs below
_MODEL_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
LEG_KEYS = ("orig", "dest", "period", "back_period", "primary", "via")  # of od:; primary: dp.; via: ov. vd. dv. vo.
SKIM_NS = ("od", "do", "od_back", "do_out", "dp", "ov", "vd", "dv", "vo")
ALT_LEGS = ("od", "do", "od_back", "do_out")  # legs a spec may read by alternative: od[alt].X
# the four legs through od.via: namespace -> (from, to, period key)
VIA_NS = {
    "ov": ("orig", "via", "period"),
    "vd": ("via", "dest", "period"),
    "dv": ("dest", "via", "back_period"),
    "vo": ("via", "orig", "back_period"),
}
PARAM = "p"
CONSTANT = (
    "c"  # c.name reads a named constant of the project (constants.yaml); a model keeps it as the parameter "c.name"
)
CONSTANT_PREFIX = CONSTANT + "."


def is_constant_name(parameter_name: str) -> bool:
    """Whether a model's parameter is a constant (c.name) rather than a coefficient."""
    return parameter_name.startswith(CONSTANT_PREFIX)


SCALE = "mu"  # p.mu[<nest>] is a nest's scale
ROOT = "root"  # under nests:, the alternatives and nests that are in no other
ALT = "alt"  # in utilities, p.asc[alt]: the coefficients CSV has a column per alternative
_RESERVED_ALTERNATIVES = ("name", "index", "value", "note", ALT)  # coefficients CSV columns
AT = " @ "  # explain lines, and an [alt] coefficient's key, end in " @ <alternative>"
FUNCTIONS = function_names()  # one table for every evaluator: expressions.py

_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.Call,
    ast.Name,
    ast.Attribute,
    ast.Constant,
    ast.Load,
    ast.Subscript,
    ast.Tuple,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.FloorDiv,
    ast.Mod,
    ast.USub,
    ast.UAdd,
    ast.Not,
    ast.And,
    ast.Or,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.List,  # only after in and not in
)
_TEMPLATE = re.compile(r"for\s+([A-Za-z_]\w*)\s+in\s+([A-Za-z_]\w*)")


@dataclass(frozen=True)
class Ref:
    """A data reference such as od.car_time or person.age."""

    ns: str
    name: str

    def __str__(self) -> str:
        return f"{self.ns}.{self.name}"

    @property
    def skim(self) -> str:
        """The skim a skim reference reads, without a fixed period: `od.CAR_TIME__MD` reads CAR_TIME."""
        return split_period(self.name)[0]

    @property
    def pinned(self) -> str | None:
        """The period a skim reference is fixed to (`od.CAR_TIME__MD`: MD), or None for the model's own periods."""
        return split_period(self.name)[1]


def split_period(name: str) -> tuple[str, str | None]:
    """A skim name and the period it names: `CAR_TIME__MD` is skim CAR_TIME at period MD, as in an OMX file.
    A skim in a store never has `__` in its name (`convert_omx` splits there), so the suffix is a period."""
    base, sep, period = name.rpartition("__")
    return (base, period) if sep and base and period else (name, None)


@dataclass(frozen=True)
class ParamRead:
    """One read of a parameter: p.name, or p.name[key, ...]."""

    text: str  # as the spec writes it, with an alternative in place of alt: equal texts read the same value
    name: str
    index: tuple[Any, ...]  # its keys: a Ref for data, else the value the spec writes (the alternative, for [alt])
    by_alt: bool  # whether the last key was [alt]: the coefficients CSV then has a column per alternative


@dataclass(frozen=True)
class Expr:
    """A validated expression. Data expressions may contain fixed parameters."""

    source: str
    tree: ast.AST

    @classmethod
    def of(cls, tree: ast.AST) -> Expr:
        """The expression of a tree, whose source is the tree written out."""
        return cls(unparse(tree), tree)

    @functools.cached_property  # was recomputed per call (slow on big specs)
    def refs(self) -> frozenset[Ref]:
        return frozenset(_refs(self.tree))

    @functools.cached_property
    def params(self) -> frozenset[str]:
        return frozenset(_param_names(self.tree))

    @functools.cached_property
    def value_key(self) -> tuple:
        """Equal for two expressions only if they have the same value: the text, and
        which attribute each name in it stands for (they differ by alternative)."""
        names = (id(n) for n in _walk_own(self.tree) if getattr(n, "_local_key", None) is not None)
        return (self.source, *names)


@dataclass(frozen=True)
class Term:
    """One additive utility term: effective coefficient x data expression."""

    coef: str | None  # key into ChoiceModel.effective; None = coefficient fixed at 1
    expr: Expr
    source: str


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
        """The utility's items for this alternative, summed. Made when first read: nothing in a run or a lint
        reads it, and printing hundreds of items for every alternative of a big spec took seconds."""
        trees = [t for t in self.items if t is not None]
        tree: ast.AST = trees[0] if trees else ast.Constant(0.0)
        for extra in trees[1:]:
            tree = ast.BinOp(cast(ast.expr, tree), ast.Add(), cast(ast.expr, extra))
        return Expr.of(tree)


@dataclass(frozen=True)
class Key:
    """A name under keys: for a data reference that indexes coefficients."""

    ref: Ref
    values: tuple[str, ...] | None = None  # every value the data takes, if declared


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
    """`sample: {size: 30, spec: x_sample.yaml}` on a destination model: each chooser
    draws `size` alternatives, with replacement, from the probabilities of the simpler
    sample model, and chooses among the ones drawn, as ActivitySim does. The utility
    gains min(log(pick_count / prob), 60) for each drawn alternative, the correction
    for sampling, and the model's logsums are worked out for drawn pairs only.
    cap_at_available: draw no more often than the alternatives the sample model
    makes available to the chooser. correction: false leaves the correction out.

    method: poisson decides each alternative on its own draw instead: it is in the
    chooser's sample with the probability it had of being drawn at least once in the
    chooser's draws, 1 - (1 - prob) ** draws, and the utility gains -log of that. The draw belongs
    to the chooser and the alternative, so a zone stays in or out of a chooser's sample
    when other zones change. Left out, the method is replacement (the draws above), or
    poisson in a project that runs with method: eet."""

    size: int
    spec: str  # path, resolved relative to the spec file
    cap_at_available: bool = False
    correction: bool = True
    method: str | None = None  # replacement, poisson, or None: the run's default


SAMPLE_METHODS = ("replacement", "poisson")
# the keys each block of a spec takes; schema.py gives editors and lint the same ones
GRID_KEYS = ("grid", "columns")
PREPARE_KEYS = ("derived", "python", "adds")
PROBABILITY_KEYS = ("table", "match", "between")
SAMPLE_KEYS = ("size", "spec", "cap_at_available", "correction", "method")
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
    reasons: Reasons | None = None  # whose reasons the log keeps for this model (None: the project's setting)
    # files: tables this model reads that come from files kept beside its spec, {table: path};
    # the run reads each file into its table before the first step (an alternatives file)
    files: dict = field(default_factory=dict)
    # the tree of each attribute, {name: {alternative: tree}}; None where it is 0
    attribute_trees: dict = field(default_factory=dict, compare=False, repr=False)
    # the project's constants (core.constants.Constants) c.name reads; set by the project, None for a spec on its own
    constants: Constants | None = field(default=None, compare=False, repr=False)

    # ---- introspection used by the engine and by tooling -----------------
    # the utilities: items as written
    written: tuple[str, ...] = field(default=(), compare=False, repr=False)
    keys: dict[str, Key] = field(default_factory=dict, compare=False)
    # the package's folders the files the spec names were looked up in, nearest first (`named_file`)
    folders: tuple[Path, ...] = field(default=(), compare=False, repr=False)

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

    def effective_keys(self) -> list[str]:
        return sorted(self.effective)

    @functools.cached_property
    def param_reads(self) -> tuple[ParamRead, ...]:
        """Every different p.name and p.name[...] the spec reads: in its coefficients, inside the data they multiply
        (a Box-Cox lambda), in the availability, the filter and the supply of a shadow price."""
        trees = [e.tree for e in self.effective.values()]
        trees += [t.expr.tree for a in self.alternatives for t in a.terms]
        trees += [a.available.tree for a in self.alternatives if a.available is not None]
        trees += [] if self.filter is None else [self.filter.tree]
        trees += [] if self.shadow_pricing is None else [self.shadow_pricing.supply.tree]
        found: dict[str, ParamRead] = {}
        for tree in trees:
            for read in param_reads_in(tree):
                found.setdefault(read.text, read)
        return tuple(found.values())

    def parameter_names(self) -> set[str]:
        """Names the coefficients file must provide."""
        return {read.name for read in self.param_reads}

    def requires(self) -> set[Ref]:
        """Every data reference the model needs, derived from the expressions."""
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
        return refs


# ---------------------------------------------------------------- entry points
_loaded: ContextVar[dict | None] = ContextVar("choicegraph_loaded_specs", default=None)
_digests: ContextVar[dict | None] = ContextVar("choicegraph_file_digests", default=None)


@contextmanager
def reuse_loaded_specs() -> Iterator[None]:
    """Inside the block, a spec file loaded again with the same filter and name gives
    the model it gave the first time, rather than reading and parsing it again. A
    project's lint reads the same spec for several steps, logsums and samples; this
    halves its time. Only for code that reads models and changes none of them.
    The same block hashes each file once: its digests are kept with the models."""
    if _loaded.get() is not None:
        yield
        return
    token = _loaded.set({})
    digest_token = _digests.set({})
    try:
        yield
    finally:
        _digests.reset(digest_token)
        _loaded.reset(token)


def reused(kind: str, path: Path, filter: str | None, name: str | None, load, folders: tuple[Path, ...] = ()):
    """load(), or what it gave before for the same file inside reuse_loaded_specs."""
    cache = _loaded.get()
    if cache is None:
        return load()
    key = (kind, path.resolve(), filter, name, folders)
    if key not in cache:
        cache[key] = load()
    return cache[key]


def _candidates(spec_path: Path, name: str, folders: tuple[Path, ...]) -> Iterator[Path]:
    """Where a file that a spec names can be, nearest folder first and beside the spec last."""
    beside = (spec_path.parent / name).resolve()
    roots = [r.resolve() for r in folders]
    inside = next((beside.relative_to(r) for r in roots if beside.is_relative_to(r)), None)
    if inside is not None:
        yield from (r / inside for r in roots)
    yield beside


def named_file(spec_path: Path, name: str, folders: tuple[Path, ...] = ()) -> Path:
    """The file a spec names (its coefficients, another spec, a table), whose path starts from the spec's own folder.
    folders: those of the spec's package, nearest first. The first one that has the file gives it, as for every file
    of a package, so a project can hold its own copy of the spec and not of the files it names, or the reverse."""
    *near, beside = _candidates(spec_path, name, folders)
    return next((p for p in near if p.exists()), beside)


def with_named_specs(path: str | Path, folders: tuple[Path, ...] = ()) -> list[Path]:
    """The spec at path and the specs it names, and those that they name: its logsums, its sample, the models of its
    members. Each is a value that ends in .yaml and a file with model: in it, so an extension's own keys count too."""
    from ._yaml import model_file

    out: list[Path] = []
    left = [Path(path)]
    while left:
        f = left.pop(0)
        try:
            raw = model_file(f)[1]
        except (SpecError, OSError):
            raw = {}  # reported where the spec is loaded
        if not out or "model" in raw:
            out.append(f)
            named = [named_file(f, name, folders) for name in file_names(raw) if name.endswith(".yaml")]
            left += [n for n in dict.fromkeys(named) if n not in out and n not in left and n.exists()]
    return out


def files_of_spec(path: str | Path, folders: tuple[Path, ...] = ()) -> list[Path]:
    """Every file the choices of a spec come from: the spec, the specs it names, and the other files that each of them
    names (coefficients, a table of probabilities or of alternatives)."""
    from ._yaml import model_file

    out: list[Path] = []
    for f in with_named_specs(path, folders):
        try:
            raw = model_file(f)[1]
        except (SpecError, OSError):
            raw = {}
        out += [f, *(p for name in file_names(raw) if (p := named_file(f, name, folders)).is_file())]
    return list(dict.fromkeys(out))


_FILE_NAME = re.compile(r"[\w./-]+\.(csv|yaml|yml|parquet|json)(?=#|$)")


def file_names(value: Any) -> Iterator[str]:
    """The values in YAML that are written as a file's name: probs.csv, classes.yaml#classes."""
    if isinstance(value, str) and (found := _FILE_NAME.match(value)):
        yield found[0]
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from file_names(v)


def load_spec(
    path: str | Path, filter: str | None = None, name: str | None = None, folders: tuple[Path, ...] = ()
) -> ChoiceModel:
    """The spec at path. filter: an extra chooser filter (an extension model's, which
    says which of its choosers choose), joined to the spec's own filter with and.
    name: the model's name in place of the spec's (the extension model's, so two
    models sharing one spec are logged apart).
    folders: where the files it names are looked up (`named_file`); beside the spec when left out."""
    from .yaml_lines import at_file

    path = Path(path)
    with at_file(path):
        return reused("spec", path, filter, name, lambda: _kept_spec(path, filter, name, folders), folders)


def _kept_spec(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]) -> ChoiceModel:
    """The spec, parsed once while the file and the probabilities table it reads keep their content. The files it
    names are looked up each time, since a project may have got its own copy of one since."""

    def files(model: ChoiceModel) -> list[Path]:
        lookup = model.prepare.lookup if model.prepare is not None else None
        if lookup is None:
            return [path]
        # with the nearer places that have no such table yet: one made there is then read
        return [path, *dict.fromkeys(_candidates(path, lookup.named, folders))]

    key = ("spec", str(path.resolve()), filter, name, tuple(str(f) for f in folders))
    model = kept(key, lambda: _load_spec(path, filter, name, folders), files)
    model = copy.copy(model)  # callers may point their copy at other coefficients
    object.__setattr__(model, "_parsed", (key, tuple(files(model))))
    object.__setattr__(model, "folders", folders)
    if model.coefficients:
        object.__setattr__(model, "coefficients", str(named_file(path, model.coefficients, folders)))
    if model.logsums:
        found = {n: str(named_file(path, f, folders)) for n, f in model.logsums.items()}
        object.__setattr__(model, "logsums", found)
    if model.sample:
        object.__setattr__(
            model, "sample", replace(model.sample, spec=str(named_file(path, model.sample.spec, folders)))
        )
    if model.files:
        object.__setattr__(model, "files", {t: str(named_file(path, f, folders)) for t, f in model.files.items()})
    return model


_KEPT: dict[tuple, tuple] = {}  # key -> (the files it was built from with their digests, the value)


def file_digest(path: str | Path) -> str | None:
    """A hash of the file's bytes, or None when it cannot be read. File times and sizes
    are not enough: a coefficient edited to a value of the same length within the
    filesystem's time granularity keeps both. Inside reuse_loaded_specs a file is
    hashed once."""
    memo = _digests.get()
    key = str(path)
    if memo is not None and key in memo:
        return memo[key]
    try:
        with open(path, "rb") as f:
            digest = hashlib.file_digest(f, "blake2b").hexdigest()
    except OSError:
        digest = None
    if memo is not None:
        memo[key] = digest
    return digest


def kept(key: tuple, make, files):
    """make() for key, built again only once a file it was built from differs in content.
    files(value) names those files, which are known only after reading the first one.
    One cache serves parsed specs and compiled models, so both follow the same rule."""
    found = _KEPT.get(key)
    if found is not None and all(file_digest(f) == d for f, d in found[0]):
        return found[1]
    value = make()
    _KEPT[key] = (tuple((f, file_digest(f)) for f in files(value)), value)
    return value


def save_kept(path: str | Path) -> bool:
    """Write everything `kept` holds in this process (parsed specs, compiled models) to one file, for the
    processes this one starts: each takes it over with `take_kept` rather than parse and compile every spec
    again. False, and no file, when nothing is kept or something kept cannot be pickled (the processes then
    parse for themselves, as before)."""
    if not _KEPT:
        return False
    try:
        data = pickle.dumps(_KEPT, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:  # noqa: BLE001 - whatever an extension's own spec may hold; nothing depends on the file
        return False
    Path(path).write_bytes(data)
    return True


def take_kept(path: str | Path) -> int:
    """Take over what `save_kept` wrote in the process that started this one; the number of entries taken.
    An entry is still checked against its files' content when it is asked for (`kept`), so a file edited since
    is read again. A file that is not there, or cannot be read, gives nothing: this process parses its specs."""
    try:
        with open(path, "rb") as f:
            found = pickle.load(f)
    except Exception:  # noqa: BLE001 - a missing or unreadable file only costs the parsing it would have saved
        return 0
    taken = 0
    for key, value in found.items():
        if key not in _KEPT:
            _KEPT[key] = value
            taken += 1
    return taken


def _load_spec(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]) -> ChoiceModel:
    """The spec parsed, with the files it names as it writes them."""
    from ._yaml import read_spec_yaml

    raw = read_spec_yaml(path)
    if filter is not None:
        own = raw.get("filter")
        raw = {**raw, "filter": f"({own}) and ({filter})" if own is not None else filter}
    if name is not None:
        raw = {**raw, "model": name}
    return parse_spec(raw, lambda file: named_file(path, file, folders))


def load_logsum_spec(model: ChoiceModel, name: str) -> ChoiceModel:
    """The model a spec names under logsums: as `name`. One spec may serve two logsums (to and from a stop)."""
    return load_spec(model.logsums[name], name=name, folders=model.folders)


def load_sample_spec(model: ChoiceModel) -> ChoiceModel:
    """The sample model a destination model names under sample:, checked to choose
    among the same alternatives for the same choosers."""
    if model.sample is None:
        raise SpecError(f"{model.name} has no sample: to load")
    sub = load_spec(model.sample.spec, folders=model.folders)
    where = f"{model.name}: sample: {Path(model.sample.spec).name}"
    if sub.choosers != model.choosers or sub.alternatives_from != model.alternatives_from:
        raise SpecError(
            f"{where} must choose among {model.alternatives_from} for {model.choosers}, "
            f"as {model.name} does; it chooses among {sub.alternatives_from} for {sub.choosers}"
        )
    if sub.sample:
        raise SpecError(f"{where} has a sample of its own; a sample model chooses among every alternative")
    if sub.prepare:
        raise SpecError(
            f"{where} has a prepare: block, which never runs; it reads the columns {model.name}'s prepare: makes"
        )
    return sub


def parse_spec(raw: dict, find: Callable[[str], Path] = Path) -> ChoiceModel:
    """The spec in raw; find gives the file of a probabilities: table by its name in the spec."""
    lookup = None
    if "not_imported" in raw:
        rows = raw["not_imported"]
        shown = "; ".join(rows[:3]) + ("; ..." if len(rows) > 3 else "") if isinstance(rows, list) else rows
        raise SpecError(
            f"{raw.get('model', 'spec')}: the ActivitySim import could not convert {shown} "
            f"(import_report.md lists every row); write them as terms and delete not_imported:"
        )
    if "probabilities" in raw:
        raw, lookup = _parse_probabilities(raw, find)
    if "utilities" not in raw:
        raise SpecError(f"{raw.get('model', 'spec')}: needs a utilities: list of terms, or a probabilities: table")
    model = _parse_spec(raw)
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
    "shadow_pricing",
    "alternatives_from",
    "od",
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
    out["utilities"] = ["log(max(probability, 1e-300))"]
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
        if not name.isidentifier() or name in (ALT, PARAM, CONSTANT, *NAMESPACES):
            raise SpecError(f"{at}: not a valid key name")
        if name in attributes:
            raise SpecError(f"{at}: {name!r} is an attribute too; give the key or the attribute another name")
        values = None
        if isinstance(body, dict):
            if set(body) != {"from", "values"}:
                raise SpecError(f"{at}: write a data reference, or from: and values:")
            body, listed = body["from"], body["values"]
            if not (isinstance(listed, list) and listed and all(isinstance(v, str | int | float) for v in listed)):
                raise SpecError(f"{at}.values: give a list of the values the data takes")
            values = tuple(str(v) for v in listed)
            if len(set(values)) != len(values):
                raise SpecError(f"{at}.values: a value is listed twice")
        ref = _parse_ref(body, at)
        if ref.ns in ("dest", "orig", "od", "do", "logsum", "alt"):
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
    from .core.capacity import check_balance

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


def _parse_spec(raw: dict) -> ChoiceModel:
    name = model_name(raw)
    where = name
    if not raw.get("unit"):
        raise SpecError(f"{where}: needs unit: (the table of choosers, e.g. tours)")
    alts = raw.get("alternatives")
    if not isinstance(alts, list) or not alts:
        raise SpecError(f"{where}: alternatives must be a list of names")
    alts = [str(a) for a in alts]  # alternatives: [0, 1, 2] are named "0", "1", "2"
    if len(set(alts)) != len(alts):
        raise SpecError(f"{where}: alternatives are listed more than once")
    odd = next((a for a in alts if not a.isprintable()), None)
    if odd is not None:
        raise SpecError(f"{where}: alternative {odd!r}: a name is on one line, with no control characters")
    reserved = sorted(set(alts) & set(_RESERVED_ALTERNATIVES))
    if reserved and not raw.get("alternatives_from"):
        raise SpecError(f"{where}: no alternative may be named {reserved[0]!r}; the coefficients CSV uses that column")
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
    if isinstance(raw.get("availability"), dict):
        raw = {**raw, "availability": {str(a): v for a, v in raw["availability"].items()}}

    sets = {k: [str(m) for m in v] for k, v in (raw.get("sets") or {}).items()}
    for s, members in sets.items():
        unknown = [m for m in members if m not in alts]
        if unknown:
            raise SpecError(f"{where}.sets.{s}: lists unknown alternatives {unknown}")

    attributes = _Attributes(raw, alts, sets, where)
    attributes.check_all()
    shared_names = attributes.view(None)  # filter and shadow_pricing: the same for every alternative
    keys = _parse_keys(raw.get("keys"), attributes.names, where)

    availability = _expand_block(raw.get("availability") or {}, alts, sets, f"{where}.availability")

    by_name = not raw.get("alternatives_from")  # listed alternatives can have columns of their own
    # The utilities of one spec file are the same whatever model name and extra filter a step gives it (a mode
    # choice spec serves several steps); they are most of the parse, so they are made once for each content.
    same = repr([(k, raw[k]) for k in sorted(raw, key=str) if k not in ("model", "filter")])
    made = _UTILITIES.get(same)
    if made is not None:
        _UTILITIES.move_to_end(same)
    else:
        made = _parse_utilities(where, alts, written, availability, attributes, keys, by_name)
        _UTILITIES[same] = made
        while len(_UTILITIES) > _UTILITIES_KEPT:
            _UTILITIES.popitem(last=False)
    alternatives, effective, used, skims_read = made
    effective = dict(effective)  # the nests' scales join these
    attributes.skims_read |= skims_read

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

    logsum_inputs = {}
    for sub, cols in (raw.get("logsum_inputs") or {}).items():
        refs: dict[str, Ref | bool | int | float | str] = {}
        for col, value in (cols or {}).items():
            if not (isinstance(value, str) and re.match(r"[A-Za-z_]\w*\.[A-Za-z_]", value)):
                if not isinstance(value, (bool, int, float, str)):
                    raise SpecError(
                        f"{where}.logsum_inputs.{sub}.{col}: give an alternatives column "
                        f"(alt.<name>) or one value (a number, true/false or text)"
                    )
                refs[str(col)] = value  # the same value for every chooser
                continue
            ref = _parse_ref(value, f"{where}.logsum_inputs.{sub}.{col}")
            if ref.ns != "alt":
                raise SpecError(f"{where}.logsum_inputs.{sub}.{col}: must be an alternatives column (alt.<name>)")
            refs[str(col)] = ref
        logsum_inputs[str(sub)] = refs
    alt_from, alt_table = raw.get("alternatives_from"), None
    if isinstance(alt_from, dict):  # the spec builds its own alternatives table
        alt_from = alts[0]
        alt_table = build_grid(raw["alternatives_from"], alt_from, f"{where}.alternatives_from")
    shadow_price = _parse_shadow_price(raw.get("shadow_pricing"), name, shared_names, keys)
    prepare = _parse_prepare(raw.get("prepare"), f"{where}.prepare")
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
        notes=attributes.notes(used | shared_names.read),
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
        reasons=_parse_model_reasons(raw.get("reasons"), where),
        files=_parse_files(raw.get("files"), f"{where}.files"),
    )
    _check_via(model, where)
    return model


_UTILITIES: OrderedDict[str, tuple] = OrderedDict()  # a spec's content -> what _parse_utilities made of it
_UTILITIES_KEPT = 8


def _parse_utilities(where, alts, written, availability, attributes, keys, by_name):
    """Each alternative's utility and availability: (the alternatives, their effective coefficients, the
    attributes and the skim_sets they read)."""
    skims_before = set(attributes.skims_read)
    effective: dict[str, Expr] = {}
    used: set[str] = set()
    alternatives = []
    for alt in alts:
        w = f"{where}.{alt}"
        names = attributes.view(alt)
        items = []
        for i, t in enumerate(written):
            item_where = f"{where}.utilities[{i}]" + (f" @ {alt}" if by_name else "")
            item = parse_expr(t, item_where, names, (ALT, alt) if by_name else None, terms=True, keys=keys)
            tree = None if is_zero(item) else item  # 0: an attribute the alternative lacks
            items.append((tree, terms_of(tree, effective, alt if by_name else None)))
        avail = None
        if alt in availability:
            a_src, a_var = availability[alt]
            a_tree = parse_expr(a_src, f"{w}.available", names, (a_var, alt) if a_var else None)
            if reads_coefficients(a_tree):
                raise SpecError(f"{w}.available: availability conditions are data only (constants, c.name, are data)")
            avail = Expr.of(a_tree)
        alternatives.append(_alternative(alt, items, avail))
        used |= names.read
    return tuple(alternatives), effective, used, attributes.skims_read - skims_before


@dataclass(frozen=True)
class _Definition:
    source: object  # the expression as written
    var: str | None  # the loop variable of a `for alt in set:` entry
    where: str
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

    def __init__(self, raw: dict, alts: list[str], sets: dict, model: str):
        self.where = f"{model}.attributes"
        self.model, self.alts = model, alts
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
                common[key] = _Definition(value, None, f"{self.where}.{key}", None)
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
                d = _Definition(source, var, f"{self.where}.{key}.{name}", key)
                for alt in targets:
                    if str(name) in level[alt]:
                        raise SpecError(
                            f"{d.where}: {alt!r} gets {name!r} from {level[alt][str(name)].entry!r} too; "
                            f"give it once, or in {alt}'s own entry"
                        )
                    level[alt][str(name)] = d
        self.defs = {a: {**common, **by_set[a], **own[a]} for a in alts}
        self.common = common
        self.overrides = [
            (name, alt, by_set[alt][name].entry) for alt in alts for name in own[alt] if name in by_set[alt]
        ]
        self.names = set(common).union(*(set(d) for d in self.defs.values()))
        self.trees: dict[tuple, ast.AST] = {}  # one tree per distinct value, shared by the alternatives
        self.memo: dict[tuple, ast.AST | None] = {}
        self.parsed: dict[int, tuple[set[str], dict]] = {}  # definition -> what it reads, trees by those values
        self.reads: dict[str, set[str]] = {}  # attribute -> the attributes its values read
        self.active: list[tuple] = []

    def _check_name(self, name: str, sets: dict) -> None:
        if not name.isidentifier() or name in FUNCTIONS or name in (PARAM, ALT, CONSTANT) or name in NAMESPACES:
            raise SpecError(f"{self.where}: {name!r} is not a valid attribute name")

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
            raise SpecError(f"{d.where}: attributes read each other in a loop: {chain} -> {name}")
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
        tree: ast.AST | None = parse_expr(d.source, d.where, names, loop)
        self.active.pop()
        assert tree is not None
        if reads_coefficients(tree):
            raise SpecError(f"{d.where}: attributes are data only; put parameters in the utility")
        reads = names.read
        self.reads.setdefault(name, set()).update(reads)
        if is_zero(tree) and any(self.memo[alt, n] is None for n in reads):  # 0 as the alternative lacks one of them
            tree = None
        else:
            signature = (
                name,
                id(d),
                alt if per_alt else None,
                tuple((n, id(self.memo[alt, n])) for n in sorted(reads)),
            )
            tree = self.trees.setdefault(signature, tree)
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
        """What lint reports without failing: unused names, overrides and lone attributes."""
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
    name: str, utility: str, available: str | None, where: str, available_where: str
) -> tuple[Alternative, dict[str, Expr]]:
    """The one alternative of a model that chooses among the rows of a table, from its utility and availability as
    text, and its effective coefficients."""
    effective: dict[str, Expr] = {}
    names = _Attributes({}, [], {}, where).view(None)  # such a model has no attributes
    tree = parse_expr(utility, where, names)
    avail = None
    if available is not None:
        a_tree = parse_expr(available, available_where, names)
        avail = Expr.of(a_tree)
    return _alternative(name, [(tree, terms_of(tree, effective, None))], avail), effective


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
                terms = terms_of(pruned, effective, alt.name)
            items.append((pruned, terms))
        alternatives.append(_alternative(alt.name, items, alt.available))
    return replace(model, alternatives=tuple(alternatives), effective=effective)


def without(tree: ast.AST, blank: set[tuple[str, str]]) -> ast.AST | None:
    """tree without the coefficients p.name[..., alt] of every (name, alternative) in blank and what they multiply:
    itself when it reads none of them, None when nothing is left."""
    left = _blanked(tree, blank)
    if left is tree:
        return tree
    left = _drop_zeros(left)
    return None if is_zero(left) else left


def _blanked(node, blank: set[tuple[str, str]]):
    """node with 0 for the blank [alt] coefficients: itself when it reads none, else a
    copy (attribute trees are shared, and hold no parameters)."""
    if getattr(node, "_local_key", None) is not None:
        return node
    if is_param_leaf(node):
        if any((_param_name(node), getattr(i, "_alt", None)) in blank for i in index_nodes(node)):
            return ast.Constant(0.0)
        return node
    changes = {}
    for field_name, value in ast.iter_fields(node):
        if isinstance(value, ast.AST):
            new = _blanked(value, blank)
            if new is not value:
                changes[field_name] = new
        elif isinstance(value, list):
            new_list = [_blanked(v, blank) if isinstance(v, ast.AST) else v for v in value]
            if any(a is not b for a, b in zip(value, new_list)):
                changes[field_name] = new_list
    if not changes:
        return node
    out = copy.copy(node)
    for field_name, value in changes.items():
        setattr(out, field_name, value)
    return out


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
    from .core.reasons import parse_reasons  # here to avoid an import cycle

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
    if via is None or isinstance(via, Ref):
        return
    if via != ALT:
        raise SpecError(f"{where}.od.via: give a chooser column (chooser.<name>) or alt, got {via!r}")
    if not model.alternatives_from:
        raise SpecError(f"{where}.od.via: alt needs alternatives_from (the zones to choose among)")
    clash = sorted(used & {"od", "do", "od_back", "do_out", "dp", "dest"})
    if clash:
        raise SpecError(
            f"{where}: with od.via: alt each alternative is the via zone, so {clash[0]}. has no "
            f"alternative to read; use ov. vd. dv. vo. for the legs and alt. for the zone's columns"
        )


def terms_of(tree: ast.AST | None, effective: dict, alt: str | None) -> tuple[Term, ...]:
    """The utility item in tree (None: it is 0) as terms, one per effective coefficient, which are added to
    effective. alt: the alternative they are for; they read `p.b[alt] * x @ alt` in explain."""
    if tree is None:
        return ()
    grouped: dict[str | None, list[ast.expr]] = {}
    for p_node, d_node in _linearise(tree):
        key = None
        if p_node is not None:
            key = _coef_key(p_node)
            effective.setdefault(key, Expr(key, p_node))
        grouped.setdefault(key, []).append(d_node)
    terms = []
    for key, parts in grouped.items():
        data = parts[0]
        for extra in parts[1:]:
            data = ast.BinOp(data, ast.Add(), extra)
        shown = None if key is None else key.split(AT)[0]
        attribute = getattr(data, "_local_key", None)
        source = unparse(data)
        bare = d_text = attribute[0] if attribute else source
        if not attribute and isinstance(data, ast.BinOp) and isinstance(data.op, (ast.Add, ast.Sub)):
            d_text = f"({d_text})"  # b * (x + 1), not b * x + 1
        text = bare if shown is None else (shown if not attribute and _is_one(data) else f"{shown} * {d_text}")
        if alt is not None:
            text = f"{text}{AT}{alt}"
        terms.append(Term(key, Expr(source, data), text))
    return tuple(terms)


def _parse_sample(raw, where: str) -> Sample | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not {"size", "spec"} <= set(raw) <= set(SAMPLE_KEYS):
        raise SpecError(f"{where}: expected size: and spec:, e.g. sample: {{size: 30, spec: x_sample.yaml}}")
    size, spec = raw["size"], str(raw["spec"])
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise SpecError(f"{where}.size: expected a whole number of draws, at least 1; got {size!r}")
    if not spec.endswith(".yaml"):
        raise SpecError(f"{where}.spec: expected a spec file (.yaml); got {spec!r}")
    flags = {"cap_at_available": raw.get("cap_at_available", False), "correction": raw.get("correction", True)}
    for name, flag in flags.items():
        if not isinstance(flag, bool):
            raise SpecError(f"{where}.{name}: expected true or false; got {flag!r}")
    method = raw.get("method")
    if method is not None and method not in SAMPLE_METHODS:
        raise SpecError(f"{where}.method: expected {' or '.join(SAMPLE_METHODS)}; got {method!r}")
    return Sample(size, spec, method=method, **flags)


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


def _parse_prepare(raw, where: str) -> Prepare | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: expected derived:, python: and adds:")
    unknown = set(raw) - set(PREPARE_KEYS)
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use derived:, python: and adds:")
    from .core import expr as cexpr  # here to avoid an import cycle

    derived = {}
    for name, src in (raw.get("derived") or {}).items():
        if not str(name).isidentifier():
            raise SpecError(f"{where}.derived: {name!r} is not a valid column name")
        cexpr.parse(str(src), f"{where}.derived.{name}")
        derived[str(name)] = str(src)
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
    from .core import expr as cexpr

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
    table = pl.DataFrame(rows).with_row_index(id_name).with_columns(pl.col(id_name).cast(pl.Int64))
    for col, src in (raw.get("columns") or {}).items():
        tree = cexpr.parse(src, f"{where}.columns.{col}")
        missing = cexpr.names(tree) - set(table.columns)
        if missing:
            raise SpecError(f"{where}.columns.{col}: {sorted(missing)} are not grid columns")
        if cexpr.constants_read(tree):
            raise SpecError(f"{where}.columns.{col}: a grid column cannot read constants (c.name); write the number")
        table = table.with_columns(cexpr.to_polars(tree).alias(str(col)))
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
    flat = " ".join(text.split())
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


class Names(Protocol):
    """The attributes an expression may read, by name."""

    def __contains__(self, name: str) -> bool: ...

    def __getitem__(self, name: str) -> ast.AST | None:
        """The tree of an attribute; None: 0, as the alternative lacks it."""

    def skim_prefix(self, leg: str, name: str) -> str:
        """What od[name].X (leg: od) puts before _X."""


class _Expand(ast.NodeTransformer):
    """Substitute loop variables and local names; rewrite od[alt].field and the other ALT_LEGS."""

    def __init__(self, names: Names, loop: tuple[str, str] | None, terms: bool, keys: dict[str, Key] | None):
        self.names, self.loop, self.terms, self.keys = names, loop, terms, keys or {}
        self.dropped = False  # whether an attribute was read as 0 because the alternative lacks it

    def visit_Name(self, node):
        if self.terms and node.id == ALT:
            raise SpecError(
                "in utilities, alt only indexes a coefficient (p.name[alt]); give data that differs by "
                "alternative a name under attributes:"
            )
        if self.loop and node.id == self.loop[0]:
            return self._constant(self.loop[1])
        if node.id in self.names:
            out = self.names[node.id]
            if out is None:
                self.dropped = True
                return ast.Constant(0.0)
            # share the local's tree (no deep copy) and tag it (attribute_key), so parsing stays linear
            # in spec size and the engine evaluates each local once per bind. Locals are data-only and
            # never mutated after parsing.
            out._local_key = (node.id, id(out))
            return out
        return node

    def visit_Attribute(self, node):
        v = node.value
        if isinstance(v, ast.Name):  # namespace.name: never substitute the namespace
            return _constant_leaf(node) if v.id == CONSTANT else node
        if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in ALT_LEGS:
            v.slice = self.visit(v.slice)
            if not (isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str | int)):
                raise SpecError(f"{v.value.id}[...] needs a loop variable or a quoted name: {ast.unparse(node)!r}")
            prefix = self.names.skim_prefix(v.value.id, str(v.slice.value))
            return ast.Attribute(ast.Name(v.value.id, ast.Load()), f"{prefix}_{node.attr}", ast.Load())
        return self.generic_visit(node)

    def visit_Call(self, node):
        node.args = [self.visit(a) for a in node.args]  # keep function names as they are
        return node

    def visit_Subscript(self, node):
        if (
            isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == CONSTANT
        ):
            node.value = _constant_leaf(node.value)  # c.name[...] is indexed as p.name[...] is
        idx = index_nodes(node)
        if is_param_leaf(node) and any(isinstance(i, ast.Name) and i.id in self.keys for i in idx):
            idx = [_key_ref(self.keys[i.id]) if isinstance(i, ast.Name) and i.id in self.keys else i for i in idx]
            node.slice = ast.Tuple(idx, ast.Load()) if len(idx) > 1 else idx[0]
        marks = [isinstance(i, ast.Name) and i.id == ALT for i in idx]
        if not (self.terms and is_param_leaf(node) and any(marks)):
            return self.generic_visit(node)
        if self.loop is None:
            raise SpecError(
                f"{ast.unparse(node)}: a model with alternatives_from has one utility for every "
                f"alternative, so its coefficients have no column per alternative"
            )
        if marks.index(True) != len(idx) - 1:
            raise SpecError(f"{ast.unparse(node)}: alt comes last, after the other keys")
        column = self._constant(self.loop[1])
        column._alt = str(self.loop[1])  # tag read by _coef_key, _param_key and the coefficients
        keys = [self.visit(i) for i in idx[:-1]] + [column]
        node.slice = ast.Tuple(keys, ast.Load()) if len(keys) > 1 else keys[0]
        return node

    def generic_visit(self, node):
        """ast.NodeTransformer.generic_visit over the fields that can hold nodes (child_nodes'), skipping the
        Load/Store contexts and the text fields: it is run on every node of every term of every alternative."""
        if type(node) not in _CHILD_FIELDS:
            child_nodes(node)  # learns the node type's fields
        for name in _CHILD_FIELDS[type(node)]:
            old = getattr(node, name, None)
            if isinstance(old, list):
                new = []
                for v in old:
                    if isinstance(v, ast.AST):
                        v = self.visit(v)
                        if v is None:
                            continue
                        if not isinstance(v, ast.AST):
                            new.extend(v)
                            continue
                    new.append(v)
                old[:] = new
            elif isinstance(old, ast.AST) and not isinstance(old, ast.expr_context):
                new_node = self.visit(old)
                if new_node is None:
                    delattr(node, name)
                else:
                    setattr(node, name, new_node)
        return node

    def _constant(self, value):
        """The alternative's name as a constant; alternatives [5, 6, 7] are numbers."""
        number = isinstance(value, str) and value.lstrip("-").isdigit()
        return ast.Constant(int(value) if number else value)


def _constant_leaf(node: ast.Attribute) -> ast.Attribute:
    """c.name as the parameter leaf a model reads it by: p.<c.name>. A constant is looked up on the
    parameter path (the coefficients array of a compiled kernel), so a changed constant never
    recompiles one; `unparse` and the keys write it as c.name."""
    return ast.Attribute(ast.Name(PARAM, ast.Load()), CONSTANT_PREFIX + node.attr, ast.Load())


def _key_ref(key: Key) -> ast.AST:
    return ast.Attribute(ast.Name(key.ref.ns, ast.Load()), key.ref.name, ast.Load())


def parse_expr(
    source: object,
    where: str,
    names: Names,
    loop: tuple[str, str] | None = None,
    terms: bool = False,
    keys: dict[str, Key] | None = None,
) -> ast.AST:
    """source as a checked tree, with the attributes in names put in, and the value of the loop variable (loop: its
    name and value). terms: an item of utilities:, where alt only indexes a coefficient. keys: what may index one."""
    text = " ".join(str(source).split())
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse {text!r}: {exc.msg}") from None
    expand = _Expand(names, loop, terms, keys)
    try:
        body = expand.visit(tree.body)
    except SpecError as exc:
        raise SpecError(f"{where}: {exc}") from None
    if expand.dropped:
        body = _drop_zeros(body)
    _check_expr(body, where, text)
    return body


def is_zero(node) -> bool:
    return isinstance(node, ast.Constant) and not isinstance(node.value, bool) and node.value == 0


def _drop_zeros(node):
    """node with products by 0 and sums with 0 taken out (missing attributes and blank
    [alt] coefficients). Builds new nodes; never changes shared local trees."""
    if getattr(node, "_local_key", None) is not None:
        return node
    if isinstance(node, ast.BinOp):
        left, right = _drop_zeros(node.left), _drop_zeros(node.right)
        if isinstance(node.op, ast.Mult) and (is_zero(left) or is_zero(right)):
            return ast.Constant(0.0)
        if isinstance(node.op, ast.Div) and is_zero(left):
            return ast.Constant(0.0)
        if isinstance(node.op, (ast.Add, ast.Sub)) and is_zero(right):
            return left
        if isinstance(node.op, ast.Add) and is_zero(left):
            return right
        if isinstance(node.op, ast.Sub) and is_zero(left):
            return ast.UnaryOp(ast.USub(), right)
        return ast.BinOp(left, node.op, right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        operand = _drop_zeros(node.operand)
        return ast.Constant(0.0) if is_zero(operand) else ast.UnaryOp(node.op, operand)
    return node


_SHOWN = re.compile(r"\bp\.c\.(?=[A-Za-z_])")  # a constant is the parameter p.c.name inside; it is written c.name


def unparse(body: ast.AST) -> str:
    """ast.unparse that prints a shared local by its name instead of expanding it."""

    def collapse(n):
        if n is not body and getattr(n, "_local_key", None) is not None:
            return ast.Name(n._local_key[0], ast.Load())
        if not isinstance(n, ast.AST):
            return n
        fields = {f: ([collapse(x) for x in v] if isinstance(v, list) else collapse(v)) for f, v in ast.iter_fields(n)}
        return type(n)(**fields)

    shared = any(n is not body and getattr(n, "_local_key", None) is not None for n in _walk_own(body))
    # a utility of hundreds of terms is a left-nested sum as deep as it is long, and ast.unparse recurses
    depth, node = 0, body
    while isinstance(node, ast.BinOp):
        depth, node = depth + 1, node.left
    keep = sys.getrecursionlimit()
    sys.setrecursionlimit(max(keep, 8 * depth + 2000))
    try:
        return _SHOWN.sub("c.", ast.unparse(collapse(body) if shared else body))
    finally:
        sys.setrecursionlimit(keep)


def child_nodes(n: ast.AST) -> list[ast.AST]:
    """ast.iter_child_nodes(n) as a list, in the same order, without the Load/Store contexts (they hold nothing).
    Spec trees are walked millions of times on a big spec; the generators of ast were most of that time."""
    fields = _CHILD_FIELDS.get(type(n))
    if fields is None:  # a Constant's value is never a node
        fields = () if isinstance(n, ast.Constant) else tuple(f for f in n._fields if f not in _NOT_CHILDREN)
        _CHILD_FIELDS[type(n)] = fields
    out = []
    for name in fields:
        v = getattr(n, name, None)
        if isinstance(v, ast.AST):
            if not isinstance(v, ast.expr_context):
                out.append(v)
        elif isinstance(v, list):
            out += [x for x in v if isinstance(x, ast.AST)]
    return out


_CHILD_FIELDS: dict[type, tuple[str, ...]] = {}  # each node type's fields that can hold nodes
_NOT_CHILDREN = {"ctx", "id", "attr", "kind", "arg"}  # a context or text, never a node


def _walk_all(body: ast.AST) -> list[ast.AST]:
    """Every node of ast.walk (into shared locals too), without the Load/Store contexts, in a depth-first order."""
    out = []
    stack = [body]
    while stack:
        n = stack.pop()
        out.append(n)
        stack += child_nodes(n)
    return out


def _walk_own(body: ast.AST) -> list[ast.AST]:
    """The nodes of ast.walk, in a depth-first order, without descending into shared local trees (checked when
    defined) and without the Load/Store contexts, which hold nothing. Written out rather than with
    ast.iter_child_nodes: big specs walk millions of nodes, and the generators were most of a lint's time."""
    out = []
    stack = [body]
    while stack:
        n = stack.pop()
        out.append(n)
        if n is not body and getattr(n, "_local_key", None) is not None:
            continue
        stack += child_nodes(n)
    return out


def _check_expr(body: ast.AST, where: str, text: str) -> None:
    allowed_names = set()
    lists = set()  # [1, 2] after in or not in
    names = []
    for node in _walk_own(body):
        if isinstance(node, ast.Name):
            names.append(node)
        if not isinstance(node, _ALLOWED_NODES):
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed in specs: {text!r}")
        if isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators, strict=True):
                if not isinstance(op, ast.In | ast.NotIn):
                    continue
                if not (isinstance(right, ast.List) and right.elts and all(map(_is_literal, right.elts))):
                    raise SpecError(f"{where}: after 'in' write a list of values, such as [6, 7, 8]: {text!r}")
                lists.add(id(right))
        elif isinstance(node, ast.List) and id(node) not in lists:
            raise SpecError(f"{where}: a list of values is only allowed after 'in' and 'not in': {text!r}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                name = ast.unparse(node.func)
                hint = near(name, FUNCTIONS, f"; allowed: {sorted(FUNCTIONS)}")
                raise SpecError(f"{where}: unknown function {name} in {text!r}{hint}")
            if node.keywords:
                raise SpecError(f"{where}: keyword arguments are not allowed: {text!r}")
            allowed_names.add(id(node.func))
        elif isinstance(node, ast.Attribute):
            if not isinstance(node.value, ast.Name):
                raise SpecError(f"{where}: {ast.unparse(node)!r} is not a data reference or parameter")
            allowed_names.add(id(node.value))
        elif isinstance(node, ast.Subscript):
            if not is_param_leaf(node):
                raise SpecError(f"{where}: only parameters can be indexed (p.name[...]): {ast.unparse(node)!r}")
            for idx in index_nodes(node):
                if isinstance(idx, ast.Name) and idx.id == ALT:
                    raise SpecError(
                        f"{where}: alt names each alternative only inside utilities: "
                        f"(or a template for alt in <set>): {ast.unparse(node)!r}"
                    )
                if not (
                    isinstance(idx, ast.Constant)
                    or (isinstance(idx, ast.Attribute) and isinstance(idx.value, ast.Name) and idx.value.id != PARAM)
                ):
                    raise SpecError(
                        f"{where}: a parameter index must be an alternative, a quoted "
                        f"value or a data reference: {ast.unparse(node)!r}"
                    )
    for node in names:
        if id(node) not in allowed_names:
            raise SpecError(
                f"{where}: unknown name {node.id!r}; parameters need the p. prefix and data names go under attributes:"
            )


def _is_literal(node: ast.AST) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    return isinstance(node, ast.Constant)


# ---------------------------------------------------------------- parameters
def is_param_leaf(node) -> bool:
    if isinstance(node, ast.Subscript):
        node = node.value
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == PARAM


def _param_name(node) -> str:
    leaf = node.value if isinstance(node, ast.Subscript) else node
    assert isinstance(leaf, ast.Attribute)
    return leaf.attr


def index_nodes(node) -> list:
    if not isinstance(node, ast.Subscript):
        return []
    s = node.slice
    return list(s.elts) if isinstance(s, ast.Tuple) else [s]


def attribute_key(node: ast.AST) -> tuple[str, int] | None:
    """What tells the tree of an attribute from any other, and None for a node that is none: every expression that
    reads the attribute at an alternative holds the same tree, so its value can be computed once."""
    return getattr(node, "_local_key", None)


def param_read(node) -> ParamRead:
    """What a p.name or p.name[...] node reads, kept on the node: a run asks for it at every bind."""
    read = getattr(node, "_read", None)
    if read is None:
        idx = index_nodes(node)
        keys = tuple(i.value if isinstance(i, ast.Constant) else Ref(i.value.id, i.attr) for i in idx)
        by_alt = any(hasattr(i, "_alt") for i in idx)
        read = node._read = ParamRead(ast.unparse(node), _param_name(node), keys, by_alt)
    return read


def param_reads_in(tree: ast.AST) -> list[ParamRead]:
    """Every read of a parameter in tree, also inside the attributes it reads (a constant, c.name, can be
    there; each shared attribute tree is searched once and its answer kept on it)."""
    out: list[ParamRead] = []
    stack = [tree]
    while stack:
        node = stack.pop()
        if node is not tree and getattr(node, "_local_key", None) is not None:
            found = getattr(node, "_reads", None)
            if found is None:
                found = node._reads = param_reads_in(node)  # type: ignore[attr-defined]
            out += found
        elif is_param_leaf(node):
            out.append(param_read(node))
        else:
            stack += child_nodes(node)
    return out


def _walk_cached(node, attr, leaf_fn):
    """ast.walk that reuses results stored on shared local trees (_local_key)."""
    out = set()
    stack = [node]
    while stack:
        n = stack.pop()
        if getattr(n, "_local_key", None) is not None and n is not node:
            cached = getattr(n, attr, None)
            if cached is None:
                cached = frozenset(_walk_cached(n, attr, leaf_fn))
                setattr(n, attr, cached)
            out |= cached
            continue
        v = leaf_fn(n)
        if v is not None:
            out.add(v)
        stack += child_nodes(n)
    return out


def _param_leaf_name(n):
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == PARAM:
        return _param_name(n)
    return None


def _ref_leaf(n):
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id != PARAM:
        return Ref(n.value.id, n.attr)
    return None


def reads_coefficients(tree: ast.AST) -> bool:
    """Whether an expression reads a coefficient, so that it is not data only (a constant is data)."""
    return any(not is_constant_name(n) for n in _param_names(tree))


def _param_names(node) -> set[str]:
    return set(_walk_cached(node, "_param_cache", _param_leaf_name))


def _refs(node: ast.AST):
    return iter(_walk_cached(node, "_ref_cache", _ref_leaf))


def _has_data_outside_params(node) -> bool:
    if getattr(node, "_local_key", None) is not None:  # an attribute is data, a number or not
        return True
    if is_param_leaf(node):
        return False
    if isinstance(node, ast.Attribute):
        return True
    return any(_has_data_outside_params(c) for c in child_nodes(node))


def _is_one(node) -> bool:
    return isinstance(node, ast.Constant) and node.value == 1.0


def _mul(a, b):
    if a is None or _is_one(a):
        return b
    if b is None or _is_one(b):
        return a
    return ast.BinOp(a, ast.Mult(), b)


def _neg(d):
    return ast.UnaryOp(ast.USub(), d)


def _reads_params(node, memo: dict) -> bool:
    """bool(_param_names(node)), remembered for each node of the tree _linearise splits: it asks again at every
    level, and walking the whole subtree each time made long utilities quadratic."""
    found = memo.get(id(node))
    if found is not None and found[0] is node:
        return found[1]
    if getattr(node, "_local_key", None) is not None:
        reads = bool(_param_names(node))
    else:
        reads = _param_leaf_name(node) is not None or any(_reads_params(c, memo) for c in child_nodes(node))
    memo[id(node)] = (node, reads)
    return reads


def _linearise(node, memo: dict | None = None) -> list[tuple]:
    """Split into (parameter expression | None, data expression) pairs that sum to node.

    Products of parameters become one effective coefficient; parameters inside
    a non-linear data transform (boxcox, **, comparisons) stay in the data
    expression and are fixed when the model is bound.
    """
    if getattr(node, "_local_key", None) is not None:  # an attribute is data (a constant in it is a number), not split
        return [(None, node)]
    memo = {} if memo is None else memo
    if not _reads_params(node, memo):
        return [(None, node)]
    if not _has_data_outside_params(node):
        return [(node, ast.Constant(1.0))]
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        right = _linearise(node.right, memo)
        if isinstance(node.op, ast.Sub):
            right = [(p, _neg(d)) for p, d in right]
        return _linearise(node.left, memo) + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return [
            (_mul(pa, pb), _mul(da, db) or ast.Constant(1.0))
            for pa, da in _linearise(node.left, memo)
            for pb, db in _linearise(node.right, memo)
        ]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if not _reads_params(node.right, memo):
            return [(p, ast.BinOp(d, ast.Div(), node.right)) for p, d in _linearise(node.left, memo)]
        if not _has_data_outside_params(node.right):
            return [
                (ast.BinOp(p if p is not None else ast.Constant(1.0), ast.Div(), node.right), d)
                for p, d in _linearise(node.left, memo)
            ]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return [(p, _neg(d)) for p, d in _linearise(node.operand, memo)]
    return [(None, node)]


def _coef_key(node) -> str:
    """Key of an effective coefficient: b_cost*wtp_ivt[train], or for
    p.asc[chooser.purpose, alt] at walk, asc[chooser.purpose,alt] @ walk."""
    alts = {
        i._alt for n in _walk_all(node) if isinstance(n, ast.Subscript) for i in index_nodes(n) if hasattr(i, "_alt")
    }
    key = _param_key(node)
    return f"{key}{AT}{alts.pop()}" if alts else key


# how a key writes each operator, and how tightly it binds its operands
_SIGNS: dict[type, tuple[str, int]] = {
    ast.Add: ("+", 1),
    ast.Sub: ("-", 1),
    ast.Mult: ("*", 2),
    ast.Div: ("/", 2),
    ast.FloorDiv: ("//", 2),
    ast.Mod: ("%", 2),
    ast.UAdd: ("+", 3),
    ast.USub: ("-", 3),
    ast.Pow: ("**", 4),
}


def _operand(node, binds: int) -> str:
    """The key of an operand, in brackets when its own operator binds no tighter than `binds`: without them two
    different expressions would have the same key, and so the same value."""
    if isinstance(node, ast.BinOp | ast.UnaryOp):
        own = _SIGNS.get(type(node.op), ("", 0))[1]
    else:
        own = 9 if is_param_leaf(node) or isinstance(node, ast.Constant | ast.Call) else 0
    return f"({_param_key(node)})" if own <= binds else _param_key(node)


def _param_key(node) -> str:
    """Readable key for an effective coefficient: b_cost*wtp_ivt[train]. Different expressions have different keys."""
    if is_param_leaf(node):
        idx = index_nodes(node)
        if not idx:
            return _param_name(node)
        parts = [
            ALT if hasattr(i, "_alt") else str(i.value) if isinstance(i, ast.Constant) else f"{i.value.id}.{i.attr}"
            for i in idx
        ]
        return f"{_param_name(node)}[{','.join(parts)}]"
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.BinOp):
        sign, binds = _SIGNS[type(node.op)]
        left = binds - 1 if binds == 2 else binds  # a/b*c is (a/b)*c, so only the right side needs brackets
        return f"{_operand(node.left, left)}{sign}{_operand(node.right, binds)}"
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return f"-{_operand(node.operand, _SIGNS[ast.USub][1] - 1)}"
    if isinstance(node, ast.Call):
        assert isinstance(node.func, ast.Name)
        return f"{node.func.id}({','.join(_param_key(a) for a in node.args)})"
    return ast.unparse(node)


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
    seen: set[str] = set()
    nest_names = {n.name for n in model.nests}
    for nest in model.nests:
        for m in nest.members:
            if m not in names | nest_names:
                raise SpecError(f"{model.name}: nest {nest.name!r} lists unknown member {m!r}")
            if m in seen:
                raise SpecError(f"{model.name}: {m!r} appears in more than one nest")
            seen.add(m)
