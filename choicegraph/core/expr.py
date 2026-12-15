"""Small expression language for entity filters and derived attributes.

The same safe subset as model specs (no attribute calls, no imports), turned
into Polars expressions so filters and derived columns run inside Polars:

    vacant_floorspace > 0
    year - birth_year
    where(income_k < 60, 'low', where(income_k < 120, 'mid', 'high'))
    clip(income / 1000, 10, 250)
    skim('DIST', 'MD', household.home_zone, school_zone)

`skim(name, period, orig, dest)` reads one skim per row; the name and period
are written out, so lint, the graph and the skim store see every skim a table
reads. A row with no origin or destination (null or negative) gets null.

Bare names are columns of the table the expression runs on; `year` is the
simulation year. Link paths such as parcel.zone_id are resolved by the
store before the expression runs, so they never reach this module.
"""

from __future__ import annotations

import ast
import functools
from typing import cast

import numpy as np
import polars as pl

from ..spec import SpecError

_FUNCS = {"log", "exp", "abs", "sqrt", "sin", "cos", "min", "max", "clip", "where", "log1p", "skim"}
# aggregates over related rows: count(members, worker), sum(members, age >= 65), mean(participants, age)
AGGREGATES = {"count", "sum", "any", "mean"}
_BIN = {
    ast.Add: "__add__",
    ast.Sub: "__sub__",
    ast.Mult: "__mul__",
    ast.Div: "__truediv__",
    ast.Pow: "__pow__",
    ast.FloorDiv: "__floordiv__",
    ast.Mod: "__mod__",
}
_CMP = {ast.Eq: "__eq__", ast.NotEq: "__ne__", ast.Lt: "__lt__", ast.LtE: "__le__", ast.Gt: "__gt__", ast.GtE: "__ge__"}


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
                ast.operator,
                ast.unaryop,
                ast.boolop,
                ast.cmpop,
            ),
        ):
            raise SpecError(f"{where}: '{type(node).__name__}' is not allowed: {text!r}")
    return tree


def aggregates(tree: ast.AST) -> list[ast.Call]:
    """The aggregate calls in an expression; each becomes one column named by its text."""
    return [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in AGGREGATES
    ]


def _outside_aggregates(tree: ast.AST) -> set[int]:
    """ids of nodes inside an aggregate's arguments (they read another table)."""
    return {id(c) for a in aggregates(tree) for arg in a.args for c in ast.walk(arg)}


def names(tree: ast.AST) -> set[str]:
    """Bare column names an expression reads (`year` excluded, aggregates' insides excluded)."""
    skip = _outside_aggregates(tree)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)} | skip
    inner = {id(c) for a in ast.walk(tree) if isinstance(a, ast.Attribute) for c in ast.walk(a.value)}
    return {
        n.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Name) and id(n) not in called and id(n) not in inner and n.id != "year"
    }


def paths(tree: ast.AST) -> set[str]:
    """Dotted link paths an expression reads, e.g. {'parcel.zone_id'}."""
    out = set()
    inner = _outside_aggregates(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and id(n) not in inner:
            out.add(ast.unparse(n))
            inner |= {id(c) for c in ast.walk(n.value)}
    return out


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


def to_polars(tree: ast.AST, year: int | None = None, skims=None) -> pl.Expr:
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
            if n.id == "year":
                if year is None:
                    raise SpecError("`year` is used outside a dated snapshot")
                return pl.lit(year)
            return pl.col(n.id)
        if isinstance(n, ast.Attribute):
            return pl.col(ast.unparse(n))  # link path, materialised by the store
        if isinstance(n, ast.BinOp):
            return getattr(go(n.left), _BIN[type(n.op)])(go(n.right))
        if isinstance(n, ast.UnaryOp):
            v = go(n.operand)
            if isinstance(n.op, ast.Not):
                return ~v.cast(pl.Boolean)  # `not` on a 0/1 column, not a bitwise ~
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BoolOp):
            vals = [go(v).cast(pl.Boolean) for v in n.values]  # `and` over 0/1 columns too
            out = vals[0]
            for v in vals[1:]:
                out = (out & v) if isinstance(n.op, ast.And) else (out | v)
            return out
        if isinstance(n, ast.Compare):
            left, out = go(n.left), None
            for op, comp in zip(n.ops, n.comparators):
                right = go(comp)
                term = getattr(left, _CMP[type(op)])(right)
                out = term if out is None else (out & term)
                left = right
            return out
        if isinstance(n, ast.Call) and n.func.id in AGGREGATES:
            return pl.col(ast.unparse(n))  # aggregate, materialised by the store
        if isinstance(n, ast.Call):
            f, args = n.func.id, [go(a) for a in n.args]
            if f == "where":
                return pl.when(args[0]).then(args[1]).otherwise(args[2])
            if f == "clip":
                return args[0].clip(args[1], args[2])
            if f == "min":
                return pl.min_horizontal(*args)
            if f == "max":
                return pl.max_horizontal(*args)
            return getattr(args[0], f)()
        raise SpecError(f"unsupported expression {ast.unparse(n)!r}")

    return go(tree)
