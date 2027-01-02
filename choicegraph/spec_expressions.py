"""The expressions of a spec: from text to a checked tree, and from a tree to the terms of a utility.

`parse_expr` reads an expression with the attributes it names put in, `terms_of` splits a utility into effective
coefficient x data expression, and `without` takes out what a blank cell of the coefficients CSV multiplies. What a tree
reads comes from `Expr.refs`, `Expr.params` and `Expr.param_reads`, and its text from `unparse`.

What stays in here: that expressions share the tree of an attribute, which is therefore marked, printed by its name,
walked once and never changed; how a coefficient by alternative is marked; and how the key of a coefficient is written.
"""

from __future__ import annotations

import ast
import copy
import functools
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from ._closest_name import near
from .errors import SpecError
from .expressions import FUNCTIONS as OPS, function_names
from .group_values import CHOOSER, Reader

# the namespaces read from the skims, the legs of a trip or tour: the ends and the period of the matrix, each a key
# of the spec's od: block
LEGS = {
    "od": ("orig", "dest", "period"),
    "do": ("dest", "orig", "back_period"),
    "od_back": ("orig", "dest", "back_period"),  # e.g. a toll charged one way
    "do_out": ("dest", "orig", "period"),
    "dp": ("dest", "primary", "period"),  # the second leg of a detour
    "ov": ("orig", "via", "period"),  # through od.via, a park and ride lot
    "vd": ("via", "dest", "period"),
    "dv": ("dest", "via", "back_period"),
    "vo": ("via", "orig", "back_period"),
}
NAMESPACES = {
    "chooser",  # the chooser table itself (e.g. tours)
    "person",  # related tables, declared in the data layer
    "hh",
    "orig",  # zone attributes at the origin
    "dest",  # zone attributes at the destination / candidate zone
    "via",  # zone attributes at the chooser's od.via, a park and ride lot; blank without one
    "logsum",  # logsum of another compiled model
    "alt",  # columns of the alternatives table (alternatives_from)
    *LEGS,
}
ZONE_NS = ("orig", "dest", "via")  # columns of a zone the spec's od: names
SKIM_NS = tuple(LEGS)
ALT_LEGS = ("od", "do", "od_back", "do_out")  # legs a spec may read by alternative: od[alt].X
VIA_NS = tuple(ns for ns, leg in LEGS.items() if "via" in leg)
PARAM = "p"
CONSTANT = (
    "c"  # c.name reads a named constant of the project (constants.yaml); a model keeps it as the parameter "c.name"
)
CONSTANT_PREFIX = CONSTANT + "."
SCALE = "mu"  # p.mu[<nest>] is a nest's scale
ALT = "alt"  # in utilities, p.asc[alt]: the coefficients CSV has a column per alternative
AT = " @ "  # an [alt] coefficient's key, and a term in explain, end in " @ <alternative>"
LOG_SHARE = "log(max(probability, 1e-300))"  # the utility of a spec with a `probabilities:` table
FUNCTIONS = function_names()  # one table for every evaluator: expressions.py


def leg_by_alternative(ns: str, od: dict) -> tuple[str, str, str]:
    """The leg `ns` in a model whose alternatives are the rows of a table: ALT stands for the end that is each
    alternative. It is the destination, except that a leg through od.via keeps the chooser's own od.dest where the spec
    gives one; with `via: alt` it is the via zone, and every leg keeps that od.dest."""
    each = {"via"} if od.get("via") == ALT else set()
    if not own_destination(od) and (ns not in VIA_NS or od.get("dest") is None):
        each.add("dest")
    frm, to, period = LEGS[ns]
    return ALT if frm in each else frm, ALT if to in each else to, period


def own_destination(od: dict) -> bool:
    """Whether a model over a table reads each chooser's own od.dest: its alternatives are the via zone (`via: alt`)."""
    return od.get("via") == ALT and od.get("dest") is not None


def of_alternative(ref: Ref, od: dict) -> bool:
    """Whether `ref` is a column of the alternative, in a model over a table: dest.X is the chooser's own there when it
    has an `own_destination`."""
    return ref.ns == ALT or (ref.ns == "dest" and not own_destination(od))


def by_alternative(ref: Ref, od: dict) -> bool:
    """Whether `ref` differs by alternative in a model over a table: a column of the alternative, or a skim to it."""
    return ref.ns in LEGS and ALT in leg_by_alternative(ref.ns, od)[:2] or of_alternative(ref, od)


def is_constant_name(parameter_name: str) -> bool:
    """Whether a model's parameter is a constant (c.name) rather than a coefficient."""
    return parameter_name.startswith(CONSTANT_PREFIX)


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
class Key:
    """A name under keys: for a data reference that indexes coefficients."""

    ref: Ref
    values: tuple[str, ...] | None = None  # every value the data takes, if declared


@dataclass(frozen=True)
class ParamRead:
    """One read of a parameter: p.name, or p.name[key, ...]."""

    text: str  # as the spec writes it, with an alternative in place of alt: equal texts read the same value
    name: str
    index: tuple[Any, ...]  # its keys: a Ref for data, else the value the spec writes (the alternative, for [alt])
    by_alt: bool  # whether the last key was [alt]: the coefficients CSV then has a column per alternative
    listed: bool = False  # a constant that is a list, after `in` or `not in`: it has no one value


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
    def values_read(self) -> frozenset[tuple[Ref, bool]]:
        return frozenset(values_read_in(self.tree))

    @functools.cached_property
    def params(self) -> frozenset[str]:
        return frozenset(_param_names(self.tree))

    @functools.cached_property
    def param_reads(self) -> tuple[ParamRead, ...]:
        return tuple(param_reads_in(self.tree))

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
    source: str  # as messages and explain show it: b_cost * od.fare


# ---------------------------------------------------------------- from text to a tree
_ALLOWED_NODES = {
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
}


class Names(Protocol):
    """The attributes an expression may read, by name."""

    def __contains__(self, name: str) -> bool: ...

    def __getitem__(self, name: str) -> ast.AST | None:
        """The tree of an attribute; None: 0, as the alternative lacks it."""

    def skim_prefix(self, leg: str, name: str) -> str:
        """What od[name].X (leg: od) puts before _X."""

    @property
    def own(self) -> Reader | None:
        """What each chooser reads a number of its own for (`groups:` of a scenario)."""


_SPACES = re.compile(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\s+""", re.DOTALL)


def one_line(text: object) -> str:
    """A formula with one space where it has several, or starts a new line; what stands in quotes keeps its own."""
    return _SPACES.sub(lambda m: re.sub(r"\s*\n\s*", " ", m[1]) if m[1] else " ", str(text)).strip()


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
    text = one_line(source)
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
            return _alternative_name(self.loop[1])
        if node.id in self.names:
            out: Any = self.names[node.id]
            if out is None:
                self.dropped = True
                return ast.Constant(0.0)
            return out
        return node

    def visit_Attribute(self, node):
        v = node.value
        if isinstance(v, ast.Name):  # namespace.name: never substitute the namespace
            if v.id == CONSTANT:
                own = self.names.own.constant(node.attr) if self.names.own else None
                return (
                    _constant_leaf(node)
                    if own is None
                    else ast.Attribute(ast.Name(CHOOSER, ast.Load()), own, ast.Load())
                )
            return self._skim(node, v.id)
        if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in ALT_LEGS:
            v.slice = self.visit(v.slice)
            if not (isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str | int)):
                raise SpecError(f"{v.value.id}[...] needs a loop variable or a quoted name: {ast.unparse(node)!r}")
            prefix = self.names.skim_prefix(v.value.id, str(v.slice.value))
            read = ast.Attribute(ast.Name(v.value.id, ast.Load()), f"{prefix}_{node.attr}", ast.Load())
            return self._skim(read, v.value.id)
        return self.generic_visit(node)

    def _skim(self, read: ast.Attribute, ns: str) -> ast.expr:
        """A read of data, a skim times the chooser's own number where it has one."""
        own = self.names.own.skim(split_period(read.attr)[0]) if self.names.own and ns in LEGS else None
        if own is None:
            return read
        return ast.BinOp(read, ast.Mult(), ast.Attribute(ast.Name(CHOOSER, ast.Load()), own, ast.Load()))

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
        keys = [self.visit(i) for i in idx[:-1]] + [_alternative_column(self.loop[1])]
        node.slice = ast.Tuple(keys, ast.Load()) if len(keys) > 1 else keys[0]
        return node

    def generic_visit(self, node):
        """ast.NodeTransformer.generic_visit over the fields that can hold nodes (`_child_fields`), skipping the
        Load/Store contexts and the text fields: it is run on every node of every term."""
        for name in _child_fields(node):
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


def attribute_tree(name: str, tree: ast.AST) -> ast.AST:
    """tree marked as that of attribute `name` (`attribute_key`). The expressions that read the attribute share it, so
    parsing stays linear in the size of the spec, and nothing changes it afterwards. A tree that is another attribute's
    already (cost: fare) is copied, so that each is printed by its own name."""
    if attribute_key(tree) is not None:
        tree = copy.copy(tree)
    tree._local_key = (name, id(tree))  # type: ignore[attr-defined]  # a mark of ours on ast's own class
    return tree


def _alternative_name(alt: str) -> ast.Constant:
    """An alternative's name as a constant; alternatives [5, 6, 7] are numbers."""
    return ast.Constant(int(alt) if alt.lstrip("-").isdigit() else alt)


def _alternative_column(alt: str) -> ast.Constant:
    """What stands for alt in p.name[..., alt]: the alternative's name, with a tag that says it is the column of the
    coefficients CSV (`_coef_key`, `_param_key` and `param_read` read it)."""
    column = _alternative_name(alt)
    column._alt = alt  # type: ignore[attr-defined]
    return column


def _constant_leaf(node: ast.Attribute) -> ast.Attribute:
    """c.name as the parameter leaf a model reads it by: p.<c.name>. A constant is looked up on the
    parameter path (the coefficients array of a compiled kernel), so a changed constant never
    recompiles one; `unparse` and the keys write it as c.name."""
    return ast.Attribute(ast.Name(PARAM, ast.Load()), CONSTANT_PREFIX + node.attr, ast.Load())


def _key_ref(key: Key) -> ast.AST:
    return ast.Attribute(ast.Name(key.ref.ns, ast.Load()), key.ref.name, ast.Load())


def _check_expr(body: ast.AST, where: str, text: str) -> None:
    allowed_names = set()
    lists = set()  # [1, 2] after in or not in
    names = []
    for node in _walk_own(body):
        if isinstance(node, ast.Name):
            names.append(node)
        if type(node) not in _ALLOWED_NODES:
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed in specs: {text!r}")
        if isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators, strict=True):
                if not isinstance(op, ast.In | ast.NotIn):
                    continue
                if is_constant_leaf(right):
                    right._listed = True  # type: ignore[attr-defined]  # read as a list, not as a number
                    continue
                if not (isinstance(right, ast.List) and right.elts and all(map(_is_literal, right.elts))):
                    raise SpecError(
                        f"{where}: after 'in' write a list of values, such as [6, 7, 8], or a constant that is one "
                        f"(c.name): {text!r}"
                    )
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
            called = OPS[node.func.id]
            if not called.takes(len(node.args)):
                raise SpecError(f"{where}: {called.mistake(len(node.args))}: {text!r}")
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


# ---------------------------------------------------------------- from a tree to terms
def terms_of(tree: ast.AST | None, effective: dict[str, Expr]) -> tuple[Term, ...]:
    """The utility item in tree (None: it is 0) as terms, one per effective coefficient, which are added to
    effective."""
    if tree is None:
        return ()
    grouped: dict[Expr | None, list[ast.expr]] = {}
    for p_node, d_node in _linearise(tree):
        coefficient = None if p_node is None else _add_coefficient(p_node, effective)
        grouped.setdefault(coefficient, []).append(d_node)
    terms = []
    for coefficient, parts in grouped.items():
        data = parts[0]
        for extra in parts[1:]:
            data = ast.BinOp(data, ast.Add(), extra)
        terms.append(_term(coefficient, Expr.of(data)))
    return tuple(terms)


def terms_at(
    tree: ast.AST | None, terms: tuple[Term, ...], alt: str, effective: dict[str, Expr]
) -> tuple[ast.AST | None, tuple[Term, ...]]:
    """(tree, terms) of a utility item, as `terms_of` made them for one alternative, for alternative alt, where the
    attributes in it have the same values: only the coefficients p.name[..., alt] differ, and are added to effective."""

    def own(leaf):
        *keys, last = index_nodes(leaf) or [None]
        if not hasattr(last, "_alt"):
            return leaf
        column = _alternative_column(alt)
        return ast.Subscript(leaf.value, ast.Tuple([*keys, column], ast.Load()) if keys else column, ast.Load())

    if tree is None:
        return None, ()
    out = []
    for t in terms:
        coefficient, data = None if t.coef is None else effective[t.coef], _with_params(t.expr.tree, own)
        if coefficient is not None and (new := _with_params(coefficient.tree, own)) is not coefficient.tree:
            coefficient = _add_coefficient(new, effective)
        if data is not t.expr.tree:  # it has one in a Box-Cox lambda
            t = _term(coefficient, Expr.of(data))
        elif coefficient is not None:  # its text says alt, whichever the alternative
            t = Term(coefficient.source, t.expr, t.source)
        out.append(t)
    return _with_params(tree, own), tuple(out)


def _add_coefficient(node: ast.AST, effective: dict[str, Expr]) -> Expr:
    """An effective coefficient, whose source is its key, added to effective unless one of that key is there."""
    key = _coef_key(node)
    return effective.setdefault(key, Expr(key, node))


def _term(coefficient: Expr | None, data: Expr) -> Term:
    """The term of an effective coefficient (None: 1) and its data, with the text that shows it."""
    attribute = attribute_key(data.tree)
    text = attribute[0] if attribute else data.source
    if coefficient is None:
        return Term(None, data, text)
    if attribute is None and _is_one(data.tree):
        return Term(coefficient.source, data, _param_key(coefficient.tree))
    first: Any = data.tree  # b * x / y needs no brackets, though it is (b * x) / y; b * x % y does
    while _binds(first) == 2 and isinstance(first.op, ast.Mult | ast.Div):
        first = first.left
    if _binds(first) == 2 or _binds(data.tree) < 2:
        text = f"({text})"  # b * (x + 1), b * (x > 1)
    return Term(coefficient.source, data, f"{_operand(coefficient.tree, 1)} * {text}")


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


def _has_data_outside_params(node) -> bool:
    if getattr(node, "_local_key", None) is not None:  # an attribute is data, a number or not
        return True
    if is_param_leaf(node):
        return False
    if isinstance(node, ast.Attribute):
        return True
    if isinstance(node, ast.Compare) and any(map(is_list_read, node.comparators)):
        return True  # asking whether a number is in a list is no coefficient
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


def _binds(node) -> int:
    """How tightly the operator of node binds its operands: 0 for a comparison, and, or, not, and 9 without one."""
    if attribute_key(node) is not None:
        return 9  # its name
    if isinstance(node, ast.BinOp | ast.UnaryOp):
        return _SIGNS.get(type(node.op), ("", 0))[1]
    return 0 if isinstance(node, ast.Compare | ast.BoolOp) else 9


def _operand(node, binds: int) -> str:
    """The key of an operand, in brackets when its own operator binds no tighter than `binds`: without them two
    different expressions would have the same key, and so the same value."""
    return f"({_param_key(node)})" if _binds(node) <= binds else _param_key(node)


def _param_key(node) -> str:
    """Readable key for an effective coefficient: b_cost*wtp_ivt[train]. Different expressions have different keys."""
    if is_param_leaf(node):
        idx = index_nodes(node)
        if not idx:
            return _param_name(node)
        return f"{_param_name(node)}[{','.join(map(_index_key, idx))}]"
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
    # a comparison, and, or, not: Python's own text, with each coefficient in it as a key writes it
    return ast.unparse(_changed(node, lambda n: ast.Name(_param_key(n), ast.Load()) if is_param_leaf(n) else None))


def _index_key(index) -> str:
    """One key of p.name[...] in the key of a coefficient. A quoted value goes without its quotes (asc[work]), unless it
    would then read as something else: alt, a data reference or several keys."""
    if hasattr(index, "_alt"):
        return ALT
    if isinstance(index, ast.Constant):
        text = str(index.value)
        return repr(text) if _NEEDS_QUOTES.fullmatch(text) else text
    return f"{index.value.id}.{index.attr}"


_NEEDS_QUOTES = re.compile(rf"{ALT}|[A-Za-z_]\w*\.\w+|.*[],'\"].*", re.DOTALL)


# ---------------------------------------------------------------- what is 0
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


def without(tree: ast.AST, blank: set[tuple[str, str]]) -> ast.AST | None:
    """tree without the coefficients p.name[..., alt] of every (name, alternative) in blank and what they multiply:
    itself when it reads none of them, None when nothing is left."""
    left = _blanked(tree, blank)
    if left is tree:
        return tree
    left = _drop_zeros(left)
    return None if is_zero(left) else left


def _blanked(node, blank: set[tuple[str, str]]):
    """node with 0 for the blank [alt] coefficients: itself when it reads none."""

    def cell(leaf):
        is_blank = any((_param_name(leaf), getattr(i, "_alt", None)) in blank for i in index_nodes(leaf))
        return ast.Constant(0.0) if is_blank else leaf

    return _with_params(node, cell)


def _with_params(node, change: Callable[[ast.AST], ast.AST]):
    """node with change(leaf) for each p.name and p.name[...] in it (attribute trees are shared, and hold no
    coefficients)."""

    def found(n):
        if getattr(n, "_local_key", None) is not None:
            return n
        return change(n) if is_param_leaf(n) else None

    return _changed(node, found)


# ---------------------------------------------------------------- what a tree reads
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


def is_constant_leaf(node) -> bool:
    """c.name as a model keeps it, p.<c.name> with no [...], in the expression that wrote it (not through an
    attribute, whose tree many expressions share)."""
    return (
        isinstance(node, ast.Attribute)
        and is_param_leaf(node)
        and is_constant_name(node.attr)
        and getattr(node, "_local_key", None) is None
    )


def is_list_read(node) -> bool:
    """Whether a node is the c.name after `in` or `not in`."""
    return getattr(node, "_listed", False)


def listed_name(node) -> str:
    """The constant that `is_list_read` names."""
    return node.attr.removeprefix(CONSTANT_PREFIX)


def param_read(node) -> ParamRead:
    """What a p.name or p.name[...] node reads, kept on the node: a run asks for it at every bind."""
    read = getattr(node, "_read", None)
    if read is None:
        idx = index_nodes(node)
        keys = tuple(i.value if isinstance(i, ast.Constant) else Ref(i.value.id, i.attr) for i in idx)
        by_alt = any(hasattr(i, "_alt") for i in idx)
        read = node._read = ParamRead(ast.unparse(node), _param_name(node), keys, by_alt, is_list_read(node))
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


def reads_coefficients(tree: ast.AST) -> bool:
    """Whether an expression reads a coefficient, so that it is not data only (a constant is data)."""
    return any(not is_constant_name(n) for n in _param_names(tree))


def _param_names(node) -> set[str]:
    return set(_walk_cached(node, "_param_cache", _param_leaf_name))


def _refs(node: ast.AST):
    return iter(_walk_cached(node, "_ref_cache", ref_of))


def values_read_in(tree: ast.AST) -> set[tuple[Ref, bool]]:
    """What an expression needs the value of, not only whether there is one, as isnull(x) does; and for each, whether
    a comparison reads it as it stands (x > 0, not x + 1 > 0)."""
    out: set[tuple[Ref, bool]] = set()
    seen: set[tuple[int, bool]] = set()  # an attribute read twice is one tree
    todo = [(tree, False)]
    while todo:
        n, compared = todo.pop()
        if (id(n), compared) in seen:
            continue
        seen.add((id(n), compared))
        if (ref := ref_of(n)) is not None:
            out.add((ref, compared))
        elif not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "isnull"):
            todo += [(c, isinstance(n, ast.Compare)) for c in child_nodes(n)]
    return out


def names_read(tree: ast.AST) -> set[str]:
    """The names an expression reads, also inside the attributes in it: attributes, columns, skims, coefficients and
    constants, each without its namespace. A skim is read by the ends of its name too: FAR for od.WLK_LRF_WLK_FAR."""
    out = {name.removeprefix(CONSTANT_PREFIX) for name in _param_names(tree)}
    for ref in _refs(tree):
        out.add(ref.name)
        if ref.ns in SKIM_NS:
            parts = ref.skim.split("_")
            out |= {"_".join(parts[i:]) for i in range(1, len(parts))}
    return out | _walk_cached(tree, "_name_cache", lambda n: (attribute_key(n) or (None,))[0])


def _walk_cached(node, attr, leaf_fn):
    """ast.walk that reuses results stored on shared local trees (_local_key)."""
    out: set = set()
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


def ref_of(n: ast.AST) -> Ref | None:
    """The data a node reads itself (chooser.age); None: it is another kind of node, or a coefficient."""
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id != PARAM:
        return Ref(n.value.id, n.attr)
    return None


# ---------------------------------------------------------------- walking and printing
def child_nodes(n: ast.AST) -> list[ast.AST]:
    """ast.iter_child_nodes(n) as a list, in the same order, without the Load/Store contexts (they hold nothing).
    Spec trees are walked millions of times on a big spec; the generators of ast were most of that time."""
    out: list[ast.AST] = []
    fields = _CHILD_FIELDS.get(type(n))
    for name in _child_fields(n) if fields is None else fields:
        v = getattr(n, name, None)
        if isinstance(v, ast.AST):
            if not isinstance(v, ast.expr_context):
                out.append(v)
        elif isinstance(v, list):
            out += [x for x in v if isinstance(x, ast.AST)]
    return out


def _changed(node, change: Callable[[ast.AST], ast.AST | None]):
    """node with change(n) in place of each node n below it, or node itself, for which that is not None: node itself
    when nothing changes, else a copy of what does. It goes no further into what change gives."""
    new: Any = change(node)
    if new is not None:
        return new
    out = node
    for name in _child_fields(node):
        value = getattr(node, name)
        if isinstance(value, list):
            new = [_changed(v, change) for v in value]
            same = all(a is b for a, b in zip(value, new))
        else:
            new = _changed(value, change)
            same = new is value
        if not same:
            out = copy.copy(node) if out is node else out
            setattr(out, name, new)
    return out


def _child_fields(n: ast.AST) -> tuple[str, ...]:
    """The fields of n that can hold nodes."""
    fields = _CHILD_FIELDS.get(type(n))
    if fields is None:  # a Constant's value is never a node
        fields = () if isinstance(n, ast.Constant) else tuple(f for f in n._fields if f not in _NOT_CHILDREN)
        _CHILD_FIELDS[type(n)] = fields
    return fields


_CHILD_FIELDS: dict[type, tuple[str, ...]] = {}  # node type -> `_child_fields` of its nodes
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
    ast.iter_child_nodes: big specs walk millions of nodes, and the generators were most of a check's time."""
    out = []
    stack = [body]
    while stack:
        n = stack.pop()
        out.append(n)
        if n is not body and getattr(n, "_local_key", None) is not None:
            continue
        stack += child_nodes(n)
    return out


def unparse(body: ast.AST) -> str:
    """ast.unparse that prints a shared local by its name instead of expanding it."""

    def name(n):
        if getattr(n, "_local_key", None) and n is not body:
            return ast.Name(n._local_key[0], ast.Load())
        if isinstance(n, ast.Attribute) and is_param_leaf(n) and is_constant_name(n.attr):
            return ast.Name(n.attr, ast.Load())  # inside, a constant is the parameter p.c.name; it is written c.name
        return None

    # a utility of hundreds of terms is a left-nested sum as deep as it is long, and ast.unparse recurses
    depth, node = 0, body
    while isinstance(node, ast.BinOp):
        depth, node = depth + 1, node.left
    keep = sys.getrecursionlimit()
    sys.setrecursionlimit(max(keep, 8 * depth + 2000))
    try:
        return ast.unparse(_changed(body, name))
    finally:
        sys.setrecursionlimit(keep)
