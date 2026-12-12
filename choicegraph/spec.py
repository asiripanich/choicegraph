"""Model specification layer.

Pure description: no data, no numpy, no I/O beyond reading the spec file.
A spec is parsed into an immutable intermediate representation (IR) that the
engine compiles. Two file formats produce the same IR.

Format 2 (recommended), recognised by a `utilities:` block:

* p.name, p.name[i, j]   -> parameters, optionally indexed by an alternative
                            or by data (p.asc[alt, person.income_group])
* dotted names           -> data (od.car_time, person.age, hh.cars)
* od.X / do.X            -> skim X from origin to destination at the outbound
                            period / from destination to origin at the return
                            period
* od[alt].fare           -> the skim named "<alt>_fare" (also do[alt].fare)
* bare names             -> loop variables of a template (for alt in pt) or
                            local names declared under `derived:`
* functions              -> log, exp, min, max, where, clip, clamp, abs,
                            sqrt, boxcox

Format 1 (original): bare names are coefficients, one per additive term.

Both are reduced to the same form: every utility is a sum of terms
    effective coefficient x data expression
where an effective coefficient is an expression of parameters (b_cost, or
b_cost * wtp_ivt[train] in willingness-to-pay space) and a data expression
may use parameters that are fixed when the model is bound (Box-Cox lambda).
Utilities stay linear in the effective coefficients, which is what keeps
term-by-term tracing, estimation export and the compiled kernel working.
"""
from __future__ import annotations

import ast
import functools
import copy
import re
from dataclasses import dataclass, field
from pathlib import Path

NAMESPACES = {
    "chooser",  # the chooser table itself (e.g. tours)
    "person",   # related tables, declared in the data layer
    "hh",
    "orig",     # zone attributes at the origin
    "dest",     # zone attributes at the destination / candidate zone
    "od",       # level of service, origin to destination at the outbound period
    "do",       # level of service, destination to origin at the return period (back_period)
    "od_back",  # origin to destination at the return period (e.g. a toll charged one way)
    "do_out",   # destination to origin at the outbound period
    "logsum",   # logsum of another compiled model
    "alt",      # columns of the alternatives table (alternatives_from)
    "dp",       # second leg of a detour: dest (or each alternative) to od.primary at the period
}
# namespaces read from the skims: (from, to, period) = od (orig, dest, period), do (dest, orig,
# back_period), od_back (orig, dest, back_period), do_out (dest, orig, period), dp (dest, primary, period)
SKIM_NS = ("od", "do", "od_back", "do_out", "dp")
PARAM = "p"
# Earlier names for od and do: rejected with an error that names the new one
OLD_NAMESPACES = {
    "skim": ("od", "origin to destination, outbound period"),
    "skim_back": ("do", "destination to origin, return period"),
}
FUNCTIONS = {"log", "exp", "min", "max", "where", "clip", "clamp", "abs", "sqrt", "boxcox"}

_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Call,
    ast.Name, ast.Attribute, ast.Constant, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd, ast.Not,
    ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)
_ALLOWED_NODES_V2 = _ALLOWED_NODES + (ast.Subscript, ast.Tuple)
_TEMPLATE = re.compile(r"for\s+([A-Za-z_]\w*)\s+in\s+([A-Za-z_]\w*)")


class SpecError(ValueError):
    """Raised when a spec breaks the grammar or is internally inconsistent."""


def _old_name_error(where: str, old: str) -> SpecError:
    new, meaning = OLD_NAMESPACES[old]
    return SpecError(f"{where}: '{old}.' was renamed; write '{new}.' ({meaning})")


def _reject_old_names(tree: ast.AST, where: str) -> None:
    """skim./skim_back. (and skim[alt]) are gone: say what replaced them."""
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.value, ast.Name)
                and node.value.id in OLD_NAMESPACES):
            raise _old_name_error(where, node.value.id)


@dataclass(frozen=True)
class Ref:
    """A data reference such as od.car_time or person.age."""
    ns: str
    name: str

    def __str__(self) -> str:
        return f"{self.ns}.{self.name}"


@dataclass(frozen=True)
class Expr:
    """A validated expression. Data expressions may contain fixed parameters."""
    source: str
    tree: ast.AST

    @functools.cached_property  # was recomputed per call (slow on big specs)
    def refs(self) -> frozenset[Ref]:
        return frozenset(_refs(self.tree))

    @functools.cached_property
    def params(self) -> frozenset[str]:
        return frozenset(_param_names(self.tree))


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
    utility: Expr | None = None   # the expanded utility as written (format 2)


@dataclass(frozen=True)
class Nest:
    name: str
    scale: str             # key into ChoiceModel.effective (0 < mu <= 1)
    members: tuple[str, ...]


@dataclass(frozen=True)
class ShadowPrice:
    """A destination model constrained to match zone targets.

    The spec names what to match, not the values: the target column on the
    zones table and, optionally, a chooser attribute that gets its own prices.
    The engine adds shadow_price[zone, segment] to each destination's utility
    as a separate named term.
    """
    target: Ref                    # dest.<column>
    segment: Ref | None = None     # chooser.<column>, hh.<column>, ...

    def __str__(self) -> str:
        return f"target={self.target}" + (f", segment={self.segment}" if self.segment else "")


@dataclass(frozen=True)
class Sequence:
    """`sequence:` - choose round by round, each round seeing the choices before it.

    rounds       chooser column; one round per value, smallest first (e.g. tour_num)
    timetable    chooser column linking to the owner of the time windows each choice
                 reads (tt.fits, tt.adjacent_before, ...) and fills (e.g. person)
    previous_by  chooser column whose last choice fills `<carry>_previous`;
                 defaults to `timetable`
    carry        alternatives columns that the next round sees as `<col>_previous`
    """
    rounds: str
    timetable: str
    previous_by: str
    carry: tuple[str, ...] = ()

    @property
    def previous_columns(self) -> tuple[str, ...]:
        return tuple(f"{c}_previous" for c in self.carry)


@dataclass(frozen=True)
class ChoiceModel:
    name: str
    choosers: str
    alternatives: tuple[Alternative, ...]
    nests: tuple[Nest, ...] = ()
    filter: Expr | None = None
    od: dict = field(default_factory=dict)        # {"orig": Ref, "dest": Ref, "period": Ref | str}
    alternatives_from: str | None = None          # e.g. "zones" for destination choice
    segment_by: Ref | None = None                 # format 1 only
    coefficients: str | None = None               # path, resolved relative to the spec file
    effective: dict = field(default_factory=dict)  # key -> Expr over parameters
    notes: tuple[str, ...] = ()                   # parse-time warnings
    format: int = 1
    shadow_price: ShadowPrice | None = None       # destination models only
    # sub-model logsums evaluated per alternative (alternatives_from models):
    # sub-model name -> {sub-model chooser column: Ref to an alternatives-table column (alt.x)}
    logsum_inputs: dict = field(default_factory=dict)
    # the alternatives table when the spec builds it itself (alternatives_from: {grid: ...});
    # registered under the name in alternatives_from, with one id column of that name
    alternatives_table: object = field(default=None, compare=False, repr=False)
    sequence: Sequence | None = None              # round-by-round choice (scheduling)

    # ---- introspection used by the engine and by tooling -----------------
    @property
    def kind(self) -> str:
        return "nested_logit" if self.nests else "mnl"

    @property
    def alternative_names(self) -> tuple[str, ...]:
        return tuple(a.name for a in self.alternatives)

    def effective_keys(self) -> list[str]:
        return sorted(self.effective)

    def parameter_names(self) -> set[str]:
        """Names the coefficients file must provide."""
        names: set[str] = set()
        for e in self.effective.values():
            names |= e.params
        for a in self.alternatives:
            for t in a.terms:
                names |= t.expr.params
        return names

    coefficient_names = parameter_names     # format 1 name, kept for callers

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
        for key in ("orig", "dest", "period", "back_period", "primary"):  # primary: detour models (dp.)
            value = self.od.get(key)
            if isinstance(value, Ref):
                refs.add(value)
        if self.segment_by:
            refs.add(self.segment_by)
        if self.shadow_price:
            refs.add(self.shadow_price.target)
            if self.shadow_price.segment:
                refs.add(self.shadow_price.segment)
        return refs


# ---------------------------------------------------------------- entry points
def load_spec(path: str | Path) -> ChoiceModel:
    import yaml

    path = Path(path)
    raw = yaml.safe_load(path.read_text())
    model = parse_spec(raw)
    if model.coefficients:
        object.__setattr__(model, "coefficients", str((path.parent / model.coefficients).resolve()))
    return model


def parse_spec(raw: dict) -> ChoiceModel:
    model = _parse_v2(raw) if "utilities" in raw else _parse_v1(raw)
    _check_structure(model)
    return model


# ================================================================ format 1
def _parse_v1(raw: dict) -> ChoiceModel:
    name = raw["model"]
    alts = []
    for alt_name, body in raw["alternatives"].items():
        body = body if isinstance(body, dict) else {"utility": body}
        terms = parse_utility(body["utility"], where=f"{name}.{alt_name}")
        avail = parse_expr(body["available"], where=f"{name}.{alt_name}.available") if "available" in body else None
        alts.append(Alternative(alt_name, terms, avail))

    nests = tuple(Nest(n, b["scale"], tuple(b["members"])) for n, b in (raw.get("nests") or {}).items())
    od = {}
    for key, value in (raw.get("od") or {}).items():
        od[key] = _parse_ref(value, where=f"{name}.od.{key}") if "." in str(value) else value

    coefs = {t.coef for a in alts for t in a.terms if t.coef} | {n.scale for n in nests}
    effective = {c: Expr(c, _param_leaf(c)) for c in coefs}
    return ChoiceModel(
        name=name,
        choosers=raw["choosers"],
        alternatives=tuple(alts),
        nests=nests,
        filter=parse_expr(raw["filter"], where=f"{name}.filter") if raw.get("filter") else None,
        od=od,
        alternatives_from=raw.get("alternatives_from"),
        segment_by=_parse_ref(raw["segment_by"], where=f"{name}.segment_by") if raw.get("segment_by") else None,
        coefficients=raw.get("coefficients"),
        effective=effective,
        format=1,
        shadow_price=_parse_shadow_price(raw.get("shadow_price"), name),
    )


def _parse_shadow_price(raw, where: str) -> ShadowPrice | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or "target" not in raw:
        raise SpecError(f"{where}.shadow_price: needs a mapping with 'target' (and optionally 'segment')")
    unknown = set(raw) - {"target", "segment"}
    if unknown:
        raise SpecError(f"{where}.shadow_price: unknown keys {sorted(unknown)}")
    target = _parse_ref(raw["target"], f"{where}.shadow_price.target")
    if target.ns != "dest":
        raise SpecError(f"{where}.shadow_price.target must be a zone column (dest.<name>), got {target}")
    segment = None
    if raw.get("segment"):
        segment = _parse_ref(raw["segment"], f"{where}.shadow_price.segment")
        if segment.ns in ("dest", "orig", "od", "do", "logsum"):
            raise SpecError(f"{where}.shadow_price.segment must be a chooser attribute, got {segment}")
    return ShadowPrice(target, segment)


def parse_expr(source: str, where: str = "") -> Expr:
    """Parse a format-1 data-only expression (no coefficients allowed)."""
    tree = _parse(source, where)
    coefs = _coef_names(tree.body)
    if coefs:
        raise SpecError(f"{where}: coefficients {sorted(coefs)} not allowed here: {source!r}")
    return Expr(source, tree.body)


def parse_utility(source: str, where: str = "") -> tuple[Term, ...]:
    """Format 1: split a utility into additive terms, each linear in one coefficient."""
    tree = _parse(" ".join(str(source).split()), where)
    terms = []
    for sign, node in _additive_terms(tree.body):
        coef, data = _split_coefficient(node, where, source)
        if sign < 0:
            data = ast.UnaryOp(op=ast.USub(), operand=data)
        data = ast.fix_missing_locations(data)
        text = ("-" if sign < 0 else "") + ast.unparse(node)
        terms.append(Term(coef, Expr(ast.unparse(data), data), text))
    return tuple(terms)


def _parse(source: str, where: str) -> ast.Expression:
    try:
        tree = ast.parse(str(source), mode="eval")
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse {source!r}: {exc.msg}") from None
    _reject_old_names(tree, where)
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed in specs: {source!r}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise SpecError(f"{where}: unknown function in {source!r}; allowed: {sorted(FUNCTIONS)}")
            if node.keywords:
                raise SpecError(f"{where}: keyword arguments are not allowed: {source!r}")
        if isinstance(node, ast.Attribute):
            if not isinstance(node.value, ast.Name) or node.value.id not in NAMESPACES:
                raise SpecError(f"{where}: unknown namespace in {ast.unparse(node)!r}; allowed: {sorted(NAMESPACES)}")
    return tree


def _parse_ref(text: str, where: str, strict: bool = True) -> Ref:
    ns, _, name = str(text).partition(".")
    if ns in OLD_NAMESPACES:
        raise _old_name_error(where, ns)
    if not ns.isidentifier() or not name.isidentifier() or ns == PARAM or (strict and ns not in NAMESPACES):
        raise SpecError(f"{where}: {text!r} is not a valid data reference")
    return Ref(ns, name)


def _coef_names(node: ast.AST) -> set[str]:
    """Format 1: bare names that are not function names and not namespace prefixes."""
    namespace_ids = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Attribute)}
    func_ids = {id(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    return {
        n.id for n in ast.walk(node)
        if isinstance(n, ast.Name) and id(n) not in namespace_ids and id(n) not in func_ids
    }


def _additive_terms(node: ast.AST, sign: int = 1):
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        yield from _additive_terms(node.left, sign)
        yield from _additive_terms(node.right, sign if isinstance(node.op, ast.Add) else -sign)
    else:
        yield sign, node


def _split_coefficient(node: ast.AST, where: str, source: str):
    """Format 1: return (coefficient, data_expr) for a term linear in one coefficient."""
    coefs = _coef_names(node)
    if not coefs:
        return None, node
    if len(coefs) > 1 or _count_coef_uses(node) > 1:
        raise SpecError(f"{where}: term {ast.unparse(node)!r} must contain exactly one coefficient")

    def split(n):
        if isinstance(n, ast.Name) and n.id in coefs:
            return n.id, ast.Constant(1.0)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult):
            if _coef_names(n.left):
                c, d = split(n.left)
                return c, ast.BinOp(d, ast.Mult(), n.right)
            c, d = split(n.right)
            return c, ast.BinOp(n.left, ast.Mult(), d)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and not _coef_names(n.right):
            c, d = split(n.left)
            return c, ast.BinOp(d, ast.Div(), n.right)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            c, d = split(n.operand)
            return c, ast.UnaryOp(ast.USub(), d)
        raise SpecError(
            f"{where}: term {ast.unparse(node)!r} is not linear in its coefficient "
            f"(coefficients may only be multiplied, or divided by data)"
        )

    return split(node)


def _count_coef_uses(node: ast.AST) -> int:
    names = _coef_names(node)
    return sum(1 for n in ast.walk(node) if isinstance(n, ast.Name) and n.id in names)


# ================================================================ format 2
def _parse_v2(raw: dict) -> ChoiceModel:
    name = raw["model"]
    where = name
    if raw.get("shadow_price"):
        raise SpecError(f"{where}: shadow_price is only available in format 1 destination models for now")
    alts = raw.get("alternatives")
    if not isinstance(alts, list) or not alts:
        raise SpecError(f"{where}: alternatives must be a list of names")
    if len(set(alts)) != len(alts):
        raise SpecError(f"{where}: alternatives are listed more than once")

    sets = {k: list(v) for k, v in (raw.get("sets") or {}).items()}
    for s, members in sets.items():
        unknown = [m for m in members if m not in alts]
        if unknown:
            raise SpecError(f"{where}: set {s!r} lists unknown alternatives {unknown}")

    # local names: data-only, may build on earlier ones
    local_trees: dict[str, ast.AST] = {}
    used: set[str] = set()
    for lname, src in (raw.get("derived") or {}).items():
        if (not str(lname).isidentifier() or lname in FUNCTIONS or lname == PARAM
                or lname in NAMESPACES or lname in OLD_NAMESPACES):
            raise SpecError(f"{where}.derived: {lname!r} is not a valid local name")
        tree = _parse_v2_expr(src, f"{where}.derived.{lname}", local_trees, None, used)
        if _param_names(tree):
            raise SpecError(f"{where}.derived.{lname}: derived variables are data only; "
                            f"put parameters in the utility")
        local_trees[lname] = tree
    used.clear()        # only count uses from utilities, availability and filter

    utilities = _expand_block(raw["utilities"], alts, sets, f"{where}.utilities", require_all=True)
    availability = _expand_block(raw.get("availability") or {}, alts, sets, f"{where}.availability",
                                 require_all=False)

    effective: dict[str, Expr] = {}
    alternatives = []
    for alt in alts:
        src, var = utilities[alt]
        w = f"{where}.{alt}"
        tree = _parse_v2_expr(src, w, local_trees, (var, alt) if var else None, used)
        grouped: dict[str | None, list[ast.AST]] = {}
        for p_node, d_node in _linearise(tree):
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
            data = _fix_locations(data)
            text = _unparse(data) if key is None else (
                key if _is_one(data) else f"{key} * {_unparse(data)}")
            terms.append(Term(key, Expr(_unparse(data), data), text))
        avail = None
        if alt in availability:
            a_src, a_var = availability[alt]
            a_tree = _parse_v2_expr(a_src, f"{w}.available", local_trees, (a_var, alt) if a_var else None, used)
            if _param_names(a_tree):
                raise SpecError(f"{w}.available: availability conditions are data only")
            avail = Expr(_unparse(a_tree), a_tree)
        alternatives.append(Alternative(alt, tuple(terms), avail, Expr(_unparse(tree), tree)))

    nests = []
    for nest_name, body in (raw.get("nests") or {}).items():
        if not isinstance(body, dict):
            body = {"scale": body, "members": nest_name}
        members = body["members"]
        members = sets[members] if isinstance(members, str) else list(members)
        s_tree = _parse_v2_expr(body["scale"], f"{where}.nests.{nest_name}", {}, None, set())
        if _has_data_outside_params(s_tree) or not _param_names(s_tree):
            raise SpecError(f"{where}.nests.{nest_name}: the scale must be a parameter, e.g. p.mu_{nest_name}")
        key = _param_key(s_tree)
        effective.setdefault(key, Expr(key, s_tree))
        nests.append(Nest(nest_name, key, tuple(members)))

    declared = raw.get("type")
    if declared == "nested_logit" and not nests:
        raise SpecError(f"{where}: type is nested_logit but no nests are given (each needs a scale parameter)")
    if declared == "mnl" and nests:
        raise SpecError(f"{where}: type is mnl but nests are given")

    filt = None
    if raw.get("filter"):
        f_tree = _parse_v2_expr(raw["filter"], f"{where}.filter", local_trees, None, used)
        filt = Expr(_unparse(f_tree), f_tree)

    od = {}
    for key, value in (raw.get("od") or {}).items():
        od[key] = _parse_ref(value, f"{where}.od.{key}", strict=False) if "." in str(value) else value

    notes = tuple(f"{where}: derived {n!r} is never used" for n in local_trees if n not in used)
    logsum_inputs = {}                               
    for sub, cols in (raw.get("logsum_inputs") or {}).items():
        refs = {}
        for col, value in (cols or {}).items():
            ref = _parse_ref(value, f"{where}.logsum_inputs.{sub}.{col}")
            if ref.ns != "alt":
                raise SpecError(f"{where}.logsum_inputs.{sub}.{col}: must be an alternatives column (alt.<name>)")
            refs[str(col)] = ref
        logsum_inputs[str(sub)] = refs
    alt_from, alt_table = raw.get("alternatives_from"), None
    if isinstance(alt_from, dict):                   # the spec builds its own alternatives table
        alt_from = alts[0]
        alt_table = build_grid(raw["alternatives_from"], alt_from, f"{where}.alternatives_from")
    return ChoiceModel(
        name=name,
        choosers=raw.get("unit") or raw.get("choosers"),
        alternatives=tuple(alternatives),
        nests=tuple(nests),
        filter=filt,
        od=od,
        coefficients=raw.get("coefficients"),
        effective=effective,
        notes=notes,
        format=2,
        alternatives_from=alt_from,   # format 2 destination and other table-based models
        logsum_inputs=logsum_inputs,
        alternatives_table=alt_table,
        sequence=_parse_sequence(raw.get("sequence"), alt_from, alt_table, f"{where}.sequence"),
    )


def _parse_sequence(raw, alt_from, alt_table, where: str) -> Sequence | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: write a mapping, e.g. {{rounds: tour_num, timetable: person, carry: [start, end]}}")
    unknown = set(raw) - {"rounds", "timetable", "previous_by", "carry"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; use rounds, timetable, previous_by, carry")
    for key in ("rounds", "timetable"):
        if not isinstance(raw.get(key), str) or not raw[key].isidentifier():
            raise SpecError(f"{where}.{key}: name one chooser column")
    if not alt_from:
        raise SpecError(f"{where}: needs an alternatives table (alternatives_from), as time windows "
                        f"are read per alternative")
    carry = raw.get("carry") or []
    if isinstance(carry, str):
        carry = [carry]
    if alt_table is not None:
        missing = [c for c in carry if c not in alt_table.columns]
        if missing:
            raise SpecError(f"{where}.carry: {missing} are not columns of the alternatives table")
    return Sequence(raw["rounds"], raw["timetable"], raw.get("previous_by") or raw["timetable"], tuple(carry))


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

    unknown = set(raw) - {"grid", "columns"}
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
        table = table.with_columns(cexpr.to_polars(tree).alias(str(col)))
    return table


def _expand_block(block: dict, alts: list, sets: dict, where: str, require_all: bool) -> dict:
    """Map each alternative to (source, loop variable or None), expanding templates."""
    out: dict[str, tuple[str, str | None]] = {}
    for key, src in block.items():
        m = _TEMPLATE.fullmatch(str(key).strip())
        if m:
            var, set_name = m.groups()
            if set_name not in sets:
                raise SpecError(f"{where}: template {key!r} uses unknown set {set_name!r}")
            targets = [(a, var) for a in sets[set_name]]
        else:
            if key not in alts:
                raise SpecError(f"{where}: {key!r} is not one of the alternatives {alts}")
            targets = [(key, None)]
        for alt, var in targets:
            if alt in out:
                raise SpecError(f"{where}: {alt!r} is defined more than once")
            out[alt] = (src, var)
    if require_all:
        missing = [a for a in alts if a not in out]
        if missing:
            raise SpecError(f"{where}: no utility for {missing}")
    return out


class _Expand(ast.NodeTransformer):
    """Substitute loop variables and local names; rewrite od[alt].field and do[alt].field."""

    def __init__(self, locals_, loop, used):
        self.locals, self.loop, self.used = locals_, loop, used

    def visit_Name(self, node):
        if self.loop and node.id == self.loop[0]:
            return ast.Constant(self.loop[1])
        if node.id in self.locals:
            self.used.add(node.id)
            # share the local's tree (no deep copy) and tag it, so parsing stays linear
            # in spec size and the engine evaluates each local once per bind. Locals are data-only and
            # never mutated after parsing.
            out = self.locals[node.id]
            out._local_key = (node.id, id(out))
            return out
        return node

    def visit_Attribute(self, node):
        v = node.value
        if isinstance(v, ast.Name):            # namespace.name: never substitute the namespace
            return node
        if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in ("od", "do"):
            v.slice = self.visit(v.slice)
            if not (isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str)):
                raise SpecError(f"{v.value.id}[...] needs a loop variable or a quoted name: {ast.unparse(node)!r}")
            return ast.Attribute(ast.Name(v.value.id, ast.Load()), f"{v.slice.value}_{node.attr}", ast.Load())
        return self.generic_visit(node)

    def visit_Call(self, node):
        node.args = [self.visit(a) for a in node.args]   # keep function names as they are
        return node


def _parse_v2_expr(source, where, locals_, loop, used) -> ast.AST:
    text = " ".join(str(source).split())
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse {text!r}: {exc.msg}") from None
    _reject_old_names(tree, where)
    try:
        body = _Expand(locals_, loop, used).visit(tree.body)
    except SpecError as exc:
        raise SpecError(f"{where}: {exc}") from None
    _fix_locations(body)
    _check_v2(body, where, text)
    return body


def _fix_locations(body: ast.AST) -> ast.AST:
    """ast.fix_missing_locations without descending into shared locals (they already have them)."""
    for node in _walk_own(body):
        for attr in ("lineno", "col_offset", "end_lineno", "end_col_offset"):
            if not hasattr(node, attr) and attr in node._attributes:
                setattr(node, attr, 1 if "lineno" in attr else 0)
    return body


def _unparse(body: ast.AST) -> str:
    """ast.unparse that prints a shared local by its name instead of expanding it."""
    def collapse(n):
        if n is not body and getattr(n, "_local_key", None) is not None:
            return ast.Name(n._local_key[0], ast.Load())
        if not isinstance(n, ast.AST):
            return n
        fields = {f: ([collapse(x) for x in v] if isinstance(v, list) else collapse(v))
                  for f, v in ast.iter_fields(n)}
        return type(n)(**fields, **{a: getattr(n, a) for a in n._attributes if hasattr(n, a)})
    return ast.unparse(collapse(body))


def _walk_own(body: ast.AST):
    """ast.walk that does not descend into shared local trees (checked when defined)."""
    stack = [body]
    while stack:
        n = stack.pop()
        yield n
        if n is not body and getattr(n, "_local_key", None) is not None:
            continue
        stack.extend(ast.iter_child_nodes(n))


def _check_v2(body: ast.AST, where: str, text: str) -> None:
    allowed_names = set()
    for node in _walk_own(body):
        if not isinstance(node, _ALLOWED_NODES_V2):
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed in specs: {text!r}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise SpecError(f"{where}: unknown function in {text!r}; allowed: {sorted(FUNCTIONS)}")
            if node.keywords:
                raise SpecError(f"{where}: keyword arguments are not allowed: {text!r}")
            allowed_names.add(id(node.func))
        elif isinstance(node, ast.Attribute):
            if not isinstance(node.value, ast.Name):
                raise SpecError(f"{where}: {ast.unparse(node)!r} is not a data reference or parameter")
            allowed_names.add(id(node.value))
        elif isinstance(node, ast.Subscript):
            if not _is_param_leaf(node):
                raise SpecError(f"{where}: only parameters can be indexed (p.name[...]): {ast.unparse(node)!r}")
            for idx in _index_nodes(node):
                if not (isinstance(idx, ast.Constant) or
                        (isinstance(idx, ast.Attribute) and isinstance(idx.value, ast.Name)
                         and idx.value.id != PARAM)):
                    raise SpecError(f"{where}: a parameter index must be an alternative, a quoted "
                                    f"value or a data reference: {ast.unparse(node)!r}")
    for node in _walk_own(body):
        if isinstance(node, ast.Name) and id(node) not in allowed_names:
            raise SpecError(f"{where}: unknown name {node.id!r}; parameters need the p. prefix "
                            f"and local names go under derived:")


# ---------------------------------------------------------------- parameters
def _param_leaf(name: str) -> ast.AST:
    return ast.Attribute(ast.Name(PARAM, ast.Load()), name, ast.Load())


def _is_param_leaf(node) -> bool:
    if isinstance(node, ast.Subscript):
        node = node.value
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == PARAM)


def _param_name(node) -> str:
    return (node.value if isinstance(node, ast.Subscript) else node).attr


def _index_nodes(node) -> list:
    if not isinstance(node, ast.Subscript):
        return []
    s = node.slice
    return list(s.elts) if isinstance(s, ast.Tuple) else [s]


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
        stack.extend(ast.iter_child_nodes(n))
    return out


def _param_leaf_name(n):
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == PARAM:
        return _param_name(n)
    return None


def _ref_leaf(n):
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id != PARAM:
        return Ref(n.value.id, n.attr)
    return None


def _param_names(node) -> set[str]:
    return set(_walk_cached(node, "_param_cache", _param_leaf_name))


def _refs(node: ast.AST):
    return iter(_walk_cached(node, "_ref_cache", _ref_leaf))


def _has_data_outside_params(node) -> bool:
    if _is_param_leaf(node):
        return False
    if isinstance(node, ast.Attribute):
        return True
    return any(_has_data_outside_params(c) for c in ast.iter_child_nodes(node))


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


def _linearise(node) -> list[tuple]:
    """Split into (parameter expression | None, data expression) pairs that sum to node.

    Products of parameters become one effective coefficient; parameters inside
    a non-linear data transform (boxcox, **, comparisons) stay in the data
    expression and are fixed when the model is bound.
    """
    if not _param_names(node):
        return [(None, node)]
    if not _has_data_outside_params(node):
        return [(node, ast.Constant(1.0))]
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        right = _linearise(node.right)
        if isinstance(node.op, ast.Sub):
            right = [(p, _neg(d)) for p, d in right]
        return _linearise(node.left) + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return [(_mul(pa, pb), _mul(da, db) or ast.Constant(1.0))
                for pa, da in _linearise(node.left) for pb, db in _linearise(node.right)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if not _param_names(node.right):
            return [(p, ast.BinOp(d, ast.Div(), node.right)) for p, d in _linearise(node.left)]
        if not _has_data_outside_params(node.right):
            return [(ast.BinOp(p if p is not None else ast.Constant(1.0), ast.Div(), node.right), d)
                    for p, d in _linearise(node.left)]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return [(p, _neg(d)) for p, d in _linearise(node.operand)]
    return [(None, node)]


def _param_key(node) -> str:
    """Readable key for an effective coefficient: b_cost*wtp_ivt[train]."""
    if _is_param_leaf(node):
        idx = _index_nodes(node)
        if not idx:
            return _param_name(node)
        parts = [str(i.value) if isinstance(i, ast.Constant) else f"{i.value.id}.{i.attr}" for i in idx]
        return f"{_param_name(node)}[{','.join(parts)}]"
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.BinOp):
        sym = {ast.Mult: "*", ast.Div: "/", ast.Add: "+", ast.Sub: "-", ast.Pow: "**"}[type(node.op)]

        def wrap(n):
            k = _param_key(n)
            return f"({k})" if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)) else k
        return f"{wrap(node.left)}{sym}{wrap(node.right)}"
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return f"-{_param_key(node.operand)}"
    if isinstance(node, ast.Call):
        return f"{node.func.id}({','.join(_param_key(a) for a in node.args)})"
    return ast.unparse(node)


def _check_structure(model: ChoiceModel) -> None:
    names = set(model.alternative_names)
    if model.alternatives_from and len(model.alternatives) != 1:
        raise SpecError(f"{model.name}: alternatives_from needs exactly one template alternative")
    if model.shadow_price and not model.alternatives_from:
        raise SpecError(f"{model.name}: shadow_price needs a destination model (alternatives_from)")
    seen: set[str] = set()
    nest_names = {n.name for n in model.nests}
    for nest in model.nests:
        for m in nest.members:
            if m not in names | nest_names:
                raise SpecError(f"{model.name}: nest {nest.name!r} lists unknown member {m!r}")
            if m in seen:
                raise SpecError(f"{model.name}: {m!r} appears in more than one nest")
            seen.add(m)
