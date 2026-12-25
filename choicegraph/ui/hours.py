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
import functools
import math
import operator
from collections.abc import Callable
from dataclasses import dataclass, field

from .effects import is_coefficient, reads_a_name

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
    amounts: list[str] = field(default_factory=list)  # of `who`, what it is multiplied by that need not be a yes or no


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
    held = _who(node)
    who = " and ".join(text for text, _ in held)
    amounts = [text for text, condition in held if not condition]
    on = [h for h, x in zip(hours[by], got) if x]
    if not on:
        return None
    if set(got) <= {0.0, 1.0} and len(on) == on[-1] - on[0] + 1:
        return Lane(by, who, on[0], on[-1], amounts=amounts)
    return Lane(by, who, factors=got, amounts=amounts)


def shape_of(hours: list[int], factors: list[float]) -> dict:
    """What a term's factors count, so that the page can say it: {is, at, times}. `later`: each hour; `before` and
    `after`: the hours before or after `at`; `sqrt_before`, `sqrt_after`: their square root; `from`: the hours from
    `at`, either way; `same`: one number in some hours. `most`: how many hours count at most. {} when it is none of
    these."""
    on = [(h, x) for h, x in zip(hours, factors) if x]
    steps = {round(b - a, 9) for a, b in zip(factors, factors[1:])}
    if len(steps) == 1 and 0 not in steps:
        return {"is": "later", "at": None, "times": steps.pop()}
    if len({x for _, x in on}) == 1:
        return {"is": "same", "at": None, "times": on[0][1]}
    for name, side in (("before", -1), ("after", 1)):
        edge = on[0][0] - 1 if side > 0 else on[-1][0] + 1  # the last hour it leaves at 0
        if edge not in hours or factors[hours.index(edge)]:
            continue
        far = [side * (h - edge) for h, _ in on]
        top = max((x for _, x in on), key=abs)
        most = min(d for d, (_, x) in zip(far, on) if x == top)  # where it stops growing
        for root in (False, True):
            counted = [min(d, most) ** (0.5 if root else 1) for d in far]
            each = {round(x / c, 6) for c, (_, x) in zip(counted, on)}
            if len(each) == 1:
                more = {"most": most} if most < max(far) else {}
                return {"is": f"sqrt_{name}" if root else name, "at": edge, "times": each.pop(), **more}
    low = [h for h, x in zip(hours, factors) if not x]
    if len(low) == 1:
        each = {round(x / abs(h - low[0]), 6) for h, x in on}
        if len(each) == 1:
            return {"is": "from", "at": low[0], "times": each.pop()}
    return {}


def by_hour_of(text: str, attributes: dict[str, str]) -> str:
    """The part of a term that reads the hour, as written: what to show when shape_of has no words for it."""

    def parts(node: ast.expr) -> list[ast.expr]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return [*parts(node.left), *parts(node.right)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return [*parts(node.left), ast.BinOp(ast.Constant(1), ast.Div(), node.right)]
        return [node]

    def read(node: ast.expr) -> bool:
        return not reads_a_name(node) or _by_hour(_inline(ast.parse(ast.unparse(node), mode="eval").body, attributes))

    said = [n for n in parts(ast.parse(text.strip(), mode="eval").body) if read(n)]
    return ast.unparse(functools.reduce(lambda a, b: ast.BinOp(a, ast.Mult(), b), said)) if said else ""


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


def _who(node: ast.expr) -> list[tuple[str, bool]]:
    """The parts of a product or an `and` that read no hour and are not the coefficient, and whether each is a
    condition."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _who(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return [*_who(node.left), *_who(node.right)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return [*_who(node.left), *((f"1 / ({text})", False) for text, _ in _who(node.right))]
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return [(text, True) for v in node.values for text, _ in _who(v)]
    if is_coefficient(node) or (_by_hour(node) and not _of_chooser(node)):
        return []
    if not reads_a_name(node):
        return []  # numbers alone
    return [(ast.unparse(node), isinstance(node, (ast.Compare, ast.BoolOp)))]


def _of_chooser(node: ast.expr) -> bool:
    """Whether a part that reads the hour also reads something of the chooser's (`alt.start / chooser.cars`)."""
    calls = {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return any(isinstance(n, ast.Name) and n.id != "alt" and n.id not in calls for n in ast.walk(node))
