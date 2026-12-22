"""Which hours a term of a schedule holds for: a schedule's alternatives are pairs of an hour to leave (`alt.start`) and
an hour to be back (`alt.end`), and most of its terms read one of them, or the hours between (`alt.duration`), and
nothing else of the alternative.

`lane` works that out from the term: its expression is worked out for every hour, with everything that belongs to the
chooser taken as holding. A term that is 1 for some hours and 0 for the rest holds for those hours; one that grows
with the hour, or takes other values, gives a number for each. A term that reads two of them, the timetable or a
logsum is tied to no hour.
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from dataclasses import dataclass, field

BY = ("start", "end", "duration")
_COMPARE: dict[type, Callable] = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
}  # fmt: skip
_MATH: dict[type, Callable] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}  # fmt: skip
_CALLS: dict[str, Callable] = {
    "min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "exp": math.exp, "log": math.log,
    "clip": lambda x, lo, hi: min(max(x, lo), hi),
}  # fmt: skip


class _Any:
    """A value of the chooser's: any number, and true as a condition."""


ANY = _Any()


class _NotByHour(Exception):
    pass


@dataclass
class Lane:
    by: str  # start, end or duration
    who: str  # what must hold of the chooser; "" for everyone
    first: int | None = None  # the hours it holds for, when it is 1 there and 0 elsewhere
    last: int | None = None
    factors: list[float] = field(default_factory=list)  # else what the coefficient is multiplied by, hour by hour


def hours_of(rows: list[tuple[int, int]]) -> dict[str, list[int]]:
    """The hours each of start, end and duration runs over, from the alternatives' (start, end)."""
    lo, hi = min(s for s, _ in rows), max(e for _, e in rows)
    return {"start": list(range(lo, hi + 1)), "end": list(range(lo, hi + 1)), "duration": list(range(0, hi - lo + 1))}


def lane(text: str, hours: dict[str, list[int]], attributes: dict[str, str]) -> Lane | None:
    """The hours the term holds for, or None when it is tied to none. attributes: the definitions of the spec's
    attributes that hold for every alternative."""
    try:
        node = _inline(ast.parse(text.strip(), mode="eval").body, attributes)
    except (SyntaxError, RecursionError):
        return None
    reads = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute) and _is(n.value, "alt")}
    if len(reads) != 1 or not reads <= set(BY):
        return None
    if any(_is(n, "tt") or _is(n, "logsum") for n in ast.walk(node)):
        return None
    by = reads.pop()
    try:
        got = [_number(_value(node, by, h)) for h in hours[by]]
    except (_NotByHour, ArithmeticError, ValueError):
        return None
    who = " and ".join(_who(node))
    on = [h for h, x in zip(hours[by], got) if x]
    if not on:
        return None
    if set(got) <= {0.0, 1.0} and len(on) == on[-1] - on[0] + 1:
        return Lane(by, who, on[0], on[-1])
    return Lane(by, who, factors=got)


def _is(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _inline(node: ast.expr, attributes: dict[str, str], depth: int = 0) -> ast.expr:
    """The expression with the attributes it names written out."""

    class Names(ast.NodeTransformer):
        def visit_Name(self, n: ast.Name) -> ast.AST:  # noqa: N802 - the base class names it so
            if n.id not in attributes or depth > 5:
                return n
            try:
                return _inline(ast.parse(attributes[n.id].strip(), mode="eval").body, attributes, depth + 1)
            except SyntaxError:
                return n

    return Names().visit(node)


def _by_hour(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Attribute) and _is(n.value, "alt") for n in ast.walk(node))


def _number(value: object) -> float:
    return 1.0 if value is ANY else float(value)  # type: ignore[arg-type]


def _value(node: ast.expr, by: str, hour: int) -> object:
    """The expression at one hour: a number, a truth value, or ANY for what only the chooser decides."""
    if not _by_hour(node):
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) else _own(node)
    if isinstance(node, ast.Attribute):
        return hour
    if isinstance(node, ast.BoolOp):
        held = [_value(v, by, hour) for v in node.values]
        known = [bool(p) for p in held if p is not ANY]
        if isinstance(node.op, ast.And):
            return False if not all(known) else ANY if len(known) < len(held) else True
        return True if any(known) else ANY if len(known) < len(held) else False
    if isinstance(node, ast.UnaryOp):
        x = _value(node.operand, by, hour)
        if isinstance(node.op, ast.Not):
            return ANY if x is ANY else not x
        return x if x is ANY else -x if isinstance(node.op, ast.USub) else x  # type: ignore[operator]
    if isinstance(node, ast.Compare):
        values = [_value(s, by, hour) for s in (node.left, *node.comparators)]
        if any(x is ANY for x in values):
            raise _NotByHour  # an hour against one of the chooser's own
        return all(_COMPARE[type(op)](a, b) for op, a, b in zip(node.ops, values, values[1:]))
    if isinstance(node, ast.BinOp) and type(node.op) in _MATH:
        a, b = _value(node.left, by, hour), _value(node.right, by, hour)
        if a is ANY or b is ANY:
            if isinstance(node.op, ast.Mult):
                other = b if a is ANY else a
                return ANY if other is ANY or other is True else other
            if isinstance(node.op, ast.Div) and b is ANY:
                return a
            raise _NotByHour
        return _MATH[type(node.op)](a, b)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = [_value(a, by, hour) for a in node.args]
        if node.func.id == "where" and len(args) == 3 and args[0] is not ANY:
            return args[1] if args[0] else args[2]
        if node.func.id in _CALLS and not any(a is ANY for a in args):
            return _CALLS[node.func.id](*args)
    raise _NotByHour


def _own(node: ast.expr) -> object:
    """A part that reads no hour: numbers alone give a number, anything else is the chooser's."""
    if any(isinstance(n, (ast.Name, ast.Attribute)) for n in ast.walk(node)):
        return ANY
    try:
        return _constant(node)
    except (_NotByHour, KeyError):
        return ANY


def _constant(node: ast.expr) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_constant(node.operand)
    if isinstance(node, ast.BinOp):
        return _MATH[type(node.op)](_constant(node.left), _constant(node.right))
    raise _NotByHour


def _who(node: ast.expr) -> list[str]:
    """The parts of a product or an `and` that read no hour and are not the coefficient."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return [*_who(node.left), *_who(node.right)]
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return [w for v in node.values for w in _who(v)]
    if _by_hour(node) or isinstance(node, ast.Constant) or any(_is(n, "p") for n in ast.walk(node)):
        return []
    return [ast.unparse(node)]
