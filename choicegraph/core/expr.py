"""Small expression language for entity filters and derived attributes.

The same safe subset as model specs (no attribute calls, no imports), turned
into Polars expressions so filters and derived columns run inside Polars:

    vacant_floorspace > 0
    age - 3
    where(income_k < 60, 'low', where(income_k < 120, 'mid', 'high'))
    clip(income / 1000, 10, 250)
    skim('DIST', 'MD', household.home_zone, school_zone)

`skim(name, period, orig, dest)` reads one skim per row; the name and period
are written out, so lint, the graph and the skim store see every skim a table
reads. A row with no origin or destination (null or negative) gets null.

Bare names are columns of the table the expression runs on (a record that needs an
age carries it). Link paths such as parcel.zone_id are resolved by the
store before the expression runs, so they never reach this module.
"""

from __future__ import annotations

import ast
import functools
from collections.abc import Mapping
from typing import NamedTuple, cast

import numpy as np
import polars as pl

from ..expressions import apply_polars, function_names
from ..narrow import wide_type
from ..spec import SpecError

_FUNCS = function_names() | {"skim"}  # skim reads a table, so it is not in the registry
# aggregates over related rows: count(members, worker), sum(members, age >= 65), mean(participants, age)
AGGREGATES = {"count", "sum", "any", "mean"}


@functools.lru_cache(maxsize=None)
def parse(source: str, where: str = "") -> ast.AST:
    """The checked tree of an expression. Trees are shared between callers: read them, never change them."""
    text = " ".join(str(source).split())
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise SpecError(f"{where}: cannot parse {text!r}: {exc.msg}") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS | AGGREGATES or node.keywords:
                raise SpecError(f"{where}: unknown function in {text!r}; allowed: {sorted(_FUNCS | AGGREGATES)}")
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
                    for c in ast.walk(a)
                ):
                    raise SpecError(f"{where}: an aggregate cannot hold another aggregate: {text!r}")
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


# What an expression reads is asked of the same (shared, never changed) trees many times: for every chunk of every
# step, and by each aggregate for every formula of its table. The answers are kept per tree; callers get their own copy.
@functools.lru_cache(maxsize=None)
def _aggregates(tree: ast.AST) -> tuple[ast.Call, ...]:
    return tuple(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in AGGREGATES
    )


def aggregates(tree: ast.AST) -> list[ast.Call]:
    """The aggregate calls in an expression; each becomes one column named by its text."""
    return list(_aggregates(tree))


@functools.lru_cache(maxsize=None)
def _inside_aggregates(tree: ast.AST) -> frozenset[int]:
    return frozenset(id(c) for a in _aggregates(tree) for arg in a.args for c in ast.walk(arg))


class Reads(NamedTuple):
    """What a formula reads: its bare column names, its aggregate calls and its link paths."""

    names: frozenset[str]
    aggregates: tuple[ast.Call, ...]
    paths: frozenset[str]


@functools.lru_cache(maxsize=None)
def reads(source: str, where: str = "") -> Reads:
    """`names`, `aggregates` and `paths` of a formula, worked out once per text (the trees are shared)."""
    tree = parse(source, where)
    return Reads(frozenset(names(tree)), tuple(aggregates(tree)), frozenset(paths(tree)))


def _outside_aggregates(tree: ast.AST) -> set[int]:
    """ids of nodes inside an aggregate's arguments (they read another table)."""
    return set(_inside_aggregates(tree))


@functools.lru_cache(maxsize=None)
def _names(tree: ast.AST) -> frozenset[str]:
    skip = _inside_aggregates(tree)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)} | skip
    inner = {id(c) for a in ast.walk(tree) if isinstance(a, ast.Attribute) for c in ast.walk(a.value)}
    return frozenset(
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and id(n) not in called and id(n) not in inner
    )


def names(tree: ast.AST) -> set[str]:
    """Bare column names an expression reads (aggregates' insides excluded)."""
    return set(_names(tree))


@functools.lru_cache(maxsize=None)
def _paths(tree: ast.AST) -> frozenset[str]:
    out = set()
    inner = set(_inside_aggregates(tree))
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and id(n) not in inner:
            out.add(ast.unparse(n))
            inner |= {id(c) for c in ast.walk(n.value)}
    return frozenset(out)


def paths(tree: ast.AST) -> set[str]:
    """Dotted link paths an expression reads, e.g. {'parcel.zone_id'}."""
    return set(_paths(tree))


def compared(tree: ast.AST) -> list[tuple[ast.AST, object]]:
    """(column or link path, value) for every == or != in an expression that compares one
    with a written-out value, aggregates' insides excluded."""
    skip = _outside_aggregates(tree)
    out: list[tuple[ast.AST, object]] = []
    for n in ast.walk(tree):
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
        for n in ast.walk(tree)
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


def to_polars(tree: ast.AST, skims=None, schema: Mapping[str, pl.DataType] | None = None) -> pl.Expr:
    """The expression as a Polars expression. schema: the dtype of each column of the frame it will run on;
    a narrow integer column is read as Int64 and an Enum as String, so that nothing computes in a narrow type."""

    def column(name: str) -> pl.Expr:
        c = pl.col(name)
        wide = None if schema is None or name not in schema else wide_type(schema[name])
        return c if wide is None else c.cast(wide)

    def go(n):
        if isinstance(n, ast.Call) and n.func.id == "skim":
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
            return pl.lit(n.value)
        if isinstance(n, ast.Name):
            return column(n.id)
        if isinstance(n, ast.Attribute):
            return column(ast.unparse(n))  # link path, materialised by the store
        if isinstance(n, ast.BinOp | ast.UnaryOp | ast.BoolOp | ast.Compare):
            return apply_polars(n, go, ast.literal_eval)
        if isinstance(n, ast.Call) and n.func.id in AGGREGATES:
            return column(ast.unparse(n))  # aggregate, materialised by the store
        if isinstance(n, ast.Call):
            return apply_polars(n, go, ast.literal_eval)
        raise SpecError(f"unsupported expression {ast.unparse(n)!r}")

    return go(tree)
