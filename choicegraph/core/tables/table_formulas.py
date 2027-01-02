"""Small expression language for entity filters and derived attributes.

The same safe subset as model specs (no attribute calls, no imports), turned
into Polars expressions so filters and derived columns run inside Polars:

    vacant_floorspace > 0
    age - 3
    where(income_k < 60, 'low', where(income_k < 120, 'mid', 'high'))
    clip(income / 1000, 10, 250)
    skim('DIST', 'MD', household.home_zone, school_zone)

`skim(name, period, orig, dest)` reads one skim per row; the name and period
are written out, so check, the graph and the skim store see every skim a table
reads. A row with no origin or destination (null or negative) gets null.

Bare names are columns of the table the expression runs on (a record that needs an
age carries it). Link paths such as parcel.zone_id are resolved by the
store before the expression runs, so they never reach this module.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from typing import TYPE_CHECKING, NamedTuple, cast

import numpy as np
import polars as pl

from ..._closest_name import near
from ...compact_columns import wide_type
from ...errors import SpecError
from ...expressions import FUNCTIONS, apply_polars, function_names
from ...spec_expressions import CONSTANT, child_nodes, one_line
from ...spec_files import until_forgotten

if TYPE_CHECKING:
    from .constants import Constants

_FUNCS = function_names() | {"skim"}  # skim reads a table, so it is not in the registry
# aggregates over related rows: count(members, worker), sum(members, age >= 65), mean(participants, age)
AGGREGATES = {"count", "sum", "any", "mean"}


@until_forgotten
def parse(source: str, where: str = "") -> ast.AST:
    """The checked tree of an expression. Trees are shared between callers: read them, never change them."""
    text = one_line(source)
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse {text!r}: {exc.msg}") from None
    except (RecursionError, MemoryError):  # how Python says that it is nested too deep
        raise SpecError(f"{where}: cannot parse {text[:60]!r}...: it is nested too deep") from None
    for node in _walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS | AGGREGATES or node.keywords:
                name = ast.unparse(node.func)
                hint = near(name, _FUNCS | AGGREGATES, f"; allowed: {sorted(_FUNCS | AGGREGATES)}")
                raise SpecError(f"{where}: unknown function {name} in {text!r}{hint}")
            if node.func.id in AGGREGATES:
                n_args = (1, 2) if node.func.id == "count" else (2,)
                if len(node.args) not in n_args or not isinstance(node.args[0], ast.Name):
                    raise SpecError(
                        f"{where}: write {node.func.id}(rows, expression), where rows is a link to "
                        f"many rows or a link's back: name, e.g. count(members, worker): {text!r}"
                    )
                if any(
                    isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in AGGREGATES
                    for a in node.args[1:]
                    for c in _walk(a)
                ):
                    raise SpecError(f"{where}: an aggregate cannot hold another aggregate: {text!r}")
            op = FUNCTIONS.get(node.func.id)
            if op is not None and not op.takes(len(node.args)):
                raise SpecError(f"{where}: {op.mistake(len(node.args))}: {text!r}")
            if node.func.id == "skim" and (
                len(node.args) != 4
                or not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args[:2])
            ):
                raise SpecError(
                    f"{where}: write skim('NAME', 'PERIOD', origin, destination) with the skim's "
                    f"name and period in quotes: {text!r}"
                )
        elif isinstance(node, ast.Attribute):
            if not isinstance(node.value, (ast.Name, ast.Attribute)):
                raise SpecError(f"{where}: {ast.unparse(node)!r} is not a column or link path")
        elif isinstance(node, ast.Subscript):
            if not _is_constant(node.value) or isinstance(node.slice, ast.Tuple):
                raise SpecError(f"{where}: only a constant table can be indexed, c.name[column]: {text!r}")
        elif not isinstance(
            node,
            (
                ast.BinOp,
                ast.UnaryOp,
                ast.BoolOp,
                ast.Compare,
                ast.Name,
                ast.Constant,
                ast.Load,
                ast.List,  # after in and not in
                ast.operator,
                ast.unaryop,
                ast.boolop,
                ast.cmpop,
            ),
        ):
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed: {text!r}")
    return tree


def _is_constant(node: ast.AST) -> bool:
    """c.name: a named constant of the project (constants.yaml), not a column or a link path."""
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == CONSTANT


@until_forgotten
def _constants_read(tree: ast.AST) -> frozenset[str]:
    return frozenset(n.attr for n in _walk(tree) if isinstance(n, ast.Attribute) and _is_constant(n))


def constants_read(tree: ast.AST) -> set[str]:
    """The names of the constants (c.name) an expression reads."""
    return set(_constants_read(tree))


def _constant_expr(node: ast.AST, go, constants: "Constants | None") -> pl.Expr:
    """c.name as a literal, or c.name[column] as a lookup of the column's code in the table."""
    leaf = node.value if isinstance(node, ast.Subscript) else node
    name = cast(ast.Attribute, leaf).attr
    shown = ast.unparse(node)
    if constants is None or name not in constants.values:
        near = "" if constants is None else constants.near(name)
        raise SpecError(f"{shown}: constants.yaml has no {name!r}{near}")
    value = constants.values[name]
    if isinstance(node, ast.Subscript):
        if not isinstance(value, dict):
            raise SpecError(f"{shown}: c.{name} is one number; read it as c.{name}")
        return go(node.slice).map_batches(_lookup_table(f"c.{name}", value), return_dtype=_table_type(value))
    if isinstance(value, dict):
        raise SpecError(f"{shown}: c.{name} is a table by code; read one with c.{name}[column]")
    if isinstance(value, list):
        raise SpecError(f"{shown}: c.{name} is a list, so it is read only after 'in' and 'not in'")
    return _literal(value)


def _written_lists(node: ast.Compare, constants: "Constants | None") -> ast.Compare:
    """node with the members of the list constants after its `in` and `not in` written out."""
    comparators, changed = [], False
    for op, right in zip(node.ops, node.comparators, strict=True):
        if isinstance(op, ast.In | ast.NotIn) and _is_constant(right):
            name = cast(ast.Attribute, right).attr
            if constants is not None and name in constants.values:
                members = constants.members(name)
                if members is None:
                    raise SpecError(f"{ast.unparse(node)}: after 'in' c.{name} must be a list in constants.yaml")
                right, changed = ast.List([ast.Constant(m) for m in members], ast.Load()), True
        comparators.append(right)
    return ast.Compare(node.left, node.ops, comparators) if changed else node


def list_misused(tree: ast.AST, constants: "Constants") -> str:
    """What is wrong with how a formula reads the constants that are lists, or "" when nothing is: a list is read
    after `in` and `not in`, and nothing else is."""
    listed = set()
    for n in _walk(tree):
        if not isinstance(n, ast.Compare):
            continue
        for op, right in zip(n.ops, n.comparators, strict=True):
            if isinstance(op, ast.In | ast.NotIn) and _is_constant(right):
                listed.add(id(right))
                name = cast(ast.Attribute, right).attr
                if name in constants and constants.members(name) is None:
                    return f"after 'in' c.{name} must be a list in constants.yaml"
    for n in _walk(tree):
        if isinstance(n, ast.Attribute) and _is_constant(n) and id(n) not in listed and constants.members(n.attr):
            return f"c.{n.attr} is a list, so it is read only after 'in' and 'not in'"
    return ""


def _literal(value) -> pl.Expr:
    """A value written in a formula. A whole number is 64 bits, as the columns are: Polars would take 32, and a
    product of such numbers wraps past 2.1 billion."""
    return pl.lit(value, dtype=pl.Int64) if type(value) is int else pl.lit(value)


def _table_type(table: dict) -> pl.DataType:
    return pl.Int64() if all(isinstance(v, int) for v in table.values()) else pl.Float64()


def _lookup_table(shown: str, table: dict):
    """A batch function: each key's value in `table`; a null key gives null, a key with no value is an error."""

    def look(keys: pl.Series) -> pl.Series:
        text = keys.cast(pl.String)
        if keys.dtype.is_float():  # 1.0 is the key 1, also beside a 1.5
            text = keys.round().cast(pl.Int64, strict=False).cast(pl.String).zip_with(keys == keys.round(), text)
        out = text.replace_strict(table, default=None, return_dtype=_table_type(table))
        gone = text.filter(out.is_null() & text.is_not_null()).unique()
        if gone.len():
            raise SpecError(f"{shown}[{gone[0]}]: constants.yaml has no value for the key {gone[0]!r}; add it")
        return out

    return look


# What an expression reads is asked of the same (shared, never changed) trees many times: for every chunk of every
# step, and by each aggregate for every formula of its table. The answers are kept per tree; callers get their own copy.
@until_forgotten
def _aggregates(tree: ast.AST) -> tuple[ast.Call, ...]:
    return tuple(
        n for n in _walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in AGGREGATES
    )


def aggregates(tree: ast.AST) -> list[ast.Call]:
    """The aggregate calls in an expression; each becomes one column named by its text."""
    return list(_aggregates(tree))


@until_forgotten
def _inside_aggregates(tree: ast.AST) -> frozenset[int]:
    """ids of nodes inside an aggregate's arguments (they read another table)."""
    return frozenset(id(c) for a in _aggregates(tree) for arg in a.args for c in _walk(arg))


class Reads(NamedTuple):
    """What a formula reads: its bare column names, its aggregate calls and its link paths."""

    names: frozenset[str]
    aggregates: tuple[ast.Call, ...]
    paths: frozenset[str]


@until_forgotten
def reads(source: str, where: str = "") -> Reads:
    """`names`, `aggregates` and `paths` of a formula, worked out once per text (the trees are shared)."""
    tree = parse(source, where)
    return Reads(frozenset(names(tree)), tuple(aggregates(tree)), frozenset(paths(tree)))


@until_forgotten
def _names(tree: ast.AST) -> frozenset[str]:
    skip = _inside_aggregates(tree)
    called = {id(n.func) for n in _walk(tree) if isinstance(n, ast.Call)} | skip
    inner = {id(c) for a in _walk(tree) if isinstance(a, ast.Attribute) for c in _walk(a.value)}
    return frozenset(
        n.id for n in _walk(tree) if isinstance(n, ast.Name) and id(n) not in called and id(n) not in inner
    )


def names(tree: ast.AST) -> set[str]:
    """Bare column names an expression reads (aggregates' insides excluded)."""
    return set(_names(tree))


@until_forgotten
def _paths(tree: ast.AST) -> frozenset[str]:
    out = set()
    inner = set(_inside_aggregates(tree))
    for n in _walk(tree):
        if isinstance(n, ast.Attribute) and id(n) not in inner:
            if not _is_constant(n):  # c.name is a constant, not a link path
                out.add(ast.unparse(n))
            inner |= {id(c) for c in _walk(n.value)}
    return frozenset(out)


def paths(tree: ast.AST) -> set[str]:
    """Dotted link paths an expression reads, e.g. {'parcel.zone_id'}."""
    return set(_paths(tree))


def _walk(tree: ast.AST) -> list[ast.AST]:
    """The nodes of ast.walk in its order, without the Load/Store contexts: check asks this of every term of a big
    spec, and the generators of ast.walk were most of that time."""
    out = [tree]
    i = 0
    while i < len(out):
        out += child_nodes(out[i])
        i += 1
    return out


def compared(tree: ast.AST) -> list[tuple[ast.AST, object]]:
    """(column or link path, value) for every == or != in an expression that compares one
    with a written-out value, aggregates' insides excluded."""
    skip = _inside_aggregates(tree)
    out: list[tuple[ast.AST, object]] = []
    for n in _walk(tree):
        if not isinstance(n, ast.Compare) or id(n) in skip:
            continue
        sides = [n.left, *n.comparators]
        for op, a, b in zip(n.ops, sides, sides[1:]):
            if isinstance(op, (ast.Eq, ast.NotEq)):
                for name, value in ((a, b), (b, a)):
                    if isinstance(name, (ast.Name, ast.Attribute)) and isinstance(value, ast.Constant):
                        out.append((name, value.value))
    return out


def skims_used(tree: ast.AST) -> set[tuple[str, str]]:
    """(name, period) of every skim() an expression reads."""
    return {
        (str(cast(ast.Constant, n.args[0]).value), str(cast(ast.Constant, n.args[1]).value))
        for n in _walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "skim"
    }


def _skim_lookup(skims, name: str, period: str):
    def look(s: pl.Series) -> pl.Series:
        o = s.struct.field("o").cast(pl.Float64).fill_null(-1).to_numpy()
        d = s.struct.field("d").cast(pl.Float64).fill_null(-1).to_numpy()
        ok = (o >= 0) & (d >= 0)
        out = np.full(len(o), np.nan)
        if ok.any():
            out[ok] = skims.lookup(name, o[ok].astype(np.int64), d[ok].astype(np.int64), period)
        return pl.Series(out).fill_nan(None)

    return look


def to_polars(
    tree: ast.AST,
    skims=None,
    schema: Mapping[str, pl.DataType] | None = None,
    constants: "Constants | None" = None,
) -> pl.Expr:
    """The expression as a Polars expression. schema: the dtype of each column of the frame it will run on;
    a narrow integer column is read as Int64 and an Enum as String, so that nothing computes in a narrow type, and
    a true/false column counts as 1 and 0 in arithmetic.
    constants: the project's, which c.name reads (`Declarations.constants`). They are always handed in, never kept in
    this module: two projects open at once, a base and its scenario, each have their own."""

    def column(name: str) -> pl.Expr:
        c = pl.col(name)
        wide = None if schema is None or name not in schema else wide_type(schema[name])
        return c if wide is None else c.cast(wide)

    def flag(n: ast.AST) -> bool:
        """Whether a column, a link path or an aggregate holds true and false."""
        return schema is not None and schema.get(ast.unparse(n)) == pl.Boolean

    def go(n):
        called = n.func.id if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) else None
        if called == "skim":
            if skims is None:
                raise SpecError(f"{ast.unparse(n)}: no skims are loaded")
            name, period = n.args[0].value, n.args[1].value
            if name not in skims.names():
                raise SpecError(f"{ast.unparse(n)}: no skim named {name!r}")
            o, d = go(n.args[2]), go(n.args[3])
            return pl.struct(o.alias("o"), d.alias("d")).map_batches(
                _skim_lookup(skims, name, period), return_dtype=pl.Float64
            )
        if isinstance(n, ast.Constant):
            return _literal(n.value)
        if isinstance(n, ast.Name):
            return column(n.id)
        if _is_constant(n) or (isinstance(n, ast.Subscript) and _is_constant(n.value)):
            return _constant_expr(n, go, constants)
        if isinstance(n, ast.Attribute):
            return column(ast.unparse(n))  # link path, materialised by the store
        if isinstance(n, ast.Compare):
            n = _written_lists(n, constants)
        if isinstance(n, ast.BinOp | ast.UnaryOp | ast.BoolOp | ast.Compare):
            return apply_polars(n, go, ast.literal_eval, flag)
        if called in AGGREGATES:
            return column(ast.unparse(n))  # aggregate, materialised by the store
        if isinstance(n, ast.Call):
            return apply_polars(n, go, ast.literal_eval, flag)
        raise SpecError(f"unsupported expression {ast.unparse(n)!r}")

    return go(tree)


def condition(
    tree: ast.AST,
    skims=None,
    schema: Mapping[str, pl.DataType] | None = None,
    constants: "Constants | None" = None,
) -> pl.Expr:
    """`to_polars` of a formula that says which rows to keep: a column of 0 and 1 says it as one of true and false does."""
    return to_polars(tree, skims, schema, constants).cast(pl.Boolean)
