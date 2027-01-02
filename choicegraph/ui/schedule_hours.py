"""Which hours a term of a schedule holds for: a schedule's alternatives are pairs of an hour to leave (`alt.start`) and
an hour to be back (`alt.end`), and most of its terms read one of them, or the hours between (`alt.duration`), and
nothing else of the alternative.

`lane` works that out from the term: its expression is worked out for every hour, with everything that belongs to the
chooser taken as holding. A term that is 1 for some hours and 0 for the rest holds for those hours; one that grows
with the hour, or takes other values, gives a number for each. A term that reads two of them, the timetable or a
logsum is tied to no hour, and neither is one with a part that cannot be worked out here. The operators and functions
are those a run uses (expressions.py).

The hours may differ by a key that is picked above the table: `alt.start >= late_start`, where late_start is 17 for a
shopping tour and 34 for a meal. `given` puts the picked value in for the column that the key reads.
"""

from __future__ import annotations

import ast
import functools
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..expressions import apply_numpy
from .coefficient_effect import is_coefficient, reads_a_name

Value = bool | int | str  # of a key that is picked
BY = ("start", "end", "duration")
_UNKNOWN = (TypeError, ValueError, KeyError)  # what apply_numpy raises for a node or a value it cannot work with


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

    @property
    def nothing(self) -> bool:
        """Whether the term is 0 whatever the hour, for the picked values."""
        return self.first is None and not any(self.factors)


def hours_of(rows: list[tuple[int, int]]) -> dict[str, list[int]]:
    """The hours each of start, end and duration runs over, from the alternatives' (start, end)."""
    lo, hi = min(s for s, _ in rows), max(e for _, e in rows)
    return {"start": list(range(lo, hi + 1)), "end": list(range(lo, hi + 1)), "duration": list(range(0, hi - lo + 1))}


def lane(
    text: str, hours: dict[str, list[int]], attributes: dict[str, str], given: dict[str, Value] | None = None
) -> Lane | None:
    """The hours the term holds for, or None when it is tied to none. attributes: the definitions of the spec's
    attributes that hold for every alternative. given: the value of a column of the chooser's (`chooser.tour_type`),
    where one is picked; a term that is 0 for it whatever the hour is a lane of `nothing`."""
    try:
        node = _inline(ast.parse(text.strip(), mode="eval").body, attributes)
    except (SyntaxError, RecursionError):
        return None
    put = _Given(given or {}).visit(node)
    assert isinstance(put, ast.expr)
    node = put
    if isinstance(node, ast.Constant) and not node.value:
        return Lane("", "") if given else None
    reads = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute) and _is(n.value, "alt")}
    if len(reads) != 1 or not reads <= set(BY):
        return None
    if any(_is(n, "tt") or _is(n, "logsum") for n in ast.walk(node)):
        return None
    by = reads.pop()
    try:
        with np.errstate(all="ignore"):
            x, _ = _value(node, _way_to_hours(node), np.array(hours[by], float))
    except (_NotByHour, *_UNKNOWN):
        return None
    if not np.isfinite(x).all():
        return None
    got = (x + 0.0).tolist()  # -0.0 as 0.0
    held = _who(node)
    who = " and ".join(text for text, _ in held)
    amounts = [text for text, condition in held if not condition]
    on = [h for h, x in zip(hours[by], got) if x]
    if not on:
        return Lane(by, who) if given else None
    if set(got) <= {0.0, 1.0} and len(on) == on[-1] - on[0] + 1:
        return Lane(by, who, on[0], on[-1], amounts=amounts)
    return Lane(by, who, factors=got, amounts=amounts)


def reads_of(text: str, attributes: dict[str, str]) -> set[str]:
    """The names a term reads (`chooser.tour_type`), also through its attributes; not the keys of its coefficient."""
    try:
        todo: list[ast.AST] = [_inline(ast.parse(text.strip(), mode="eval").body, attributes)]
    except (SyntaxError, RecursionError):
        return set()
    out: set[str] = set()
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.Name, ast.Attribute)):
            out.add(ast.unparse(node))
        elif not is_coefficient(node):
            todo += ast.iter_child_nodes(node)
    return out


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
        def visit_Name(self, n: ast.Name) -> ast.AST:
            if n.id not in attributes or depth > 5:
                return n
            try:
                return _inline(ast.parse(attributes[n.id].strip(), mode="eval").body, attributes, depth + 1)
            except SyntaxError:
                return n

    return Names().visit(node)


class _Given(ast.NodeTransformer):
    """The expression with the given values put in, and what they decide worked out: a part that holds nothing but
    numbers and text, an `and` or `or` that one of its parts settles, the branch of a where(), a product that is 0."""

    def __init__(self, given: dict[str, Value]) -> None:
        self.given = given

    def visit(self, node: ast.AST) -> ast.AST:
        if is_coefficient(node):  # its keys say which number it is, not when the term holds
            return node
        if isinstance(node, (ast.Name, ast.Attribute)) and (name := ast.unparse(node)) in self.given:
            return ast.Constant(self.given[name])
        node = self.generic_visit(node)
        if isinstance(node, ast.BoolOp):
            ends = isinstance(node.op, ast.Or)  # the value of one part that decides them all
            known = [bool(v.value) for v in node.values if isinstance(v, ast.Constant)]
            if ends in known or len(known) == len(node.values):
                return ast.Constant(ends if ends in known else not ends)
            node.values = [v for v in node.values if not isinstance(v, ast.Constant)]  # one left is still a condition
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
            factors = [node.left, node.right] if isinstance(node.op, ast.Mult) else [node.left]
            if any(isinstance(n, ast.Constant) and not n.value for n in factors):
                return ast.Constant(0)
        elif isinstance(node, ast.Call) and _is(node.func, "where") and len(node.args) == 3:
            if isinstance(node.args[0], ast.Constant):
                return node.args[1] if node.args[0].value else node.args[2]
        return _worked_out(node)


def _worked_out(node: ast.AST) -> ast.AST:
    """An operator or a function of numbers and text alone as its value; any other part as it is."""
    # a code is 1 in a spec and "1" in a CSV
    as_text = isinstance(node, ast.Compare) and any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) for n in ast.walk(node)
    )

    def known(n: ast.AST) -> Any:
        if isinstance(n, ast.List):
            return [known(e) for e in n.elts]
        if not isinstance(n, ast.Constant):
            raise TypeError
        return str(n.value) if as_text else float(n.value)  # type: ignore[arg-type]  # what is no number raises

    try:
        with np.errstate(all="ignore"):
            value = np.asarray(apply_numpy(node, known)).item()
    except _UNKNOWN:
        return node
    return ast.Constant(int(value) if isinstance(value, float) and value.is_integer() else value)


def _by_hour(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Attribute) and _is(n.value, "alt") for n in ast.walk(node))


def _way_to_hours(node: ast.AST) -> set[ast.AST]:
    """The parts of an expression, itself one, that _by_hour is true of."""
    found = set().union(*(_way_to_hours(n) for n in ast.iter_child_nodes(node)))
    here = isinstance(node, ast.Attribute) and _is(node.value, "alt")
    return found | {node} if found or here else found


def _value(node: ast.expr, way: set[ast.AST], hours: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The expression at each hour, as far as numbers and the hour decide it, and at which hours something that only
    the chooser (or the coefficient) decides multiplies that. way: the parts that read the hour (_way_to_hours)."""
    if isinstance(node, ast.Constant):
        return np.full(len(hours), float(node.value)), np.zeros(len(hours), bool)  # type: ignore[arg-type]  # as above
    if isinstance(node, ast.Attribute) and node in way:
        return hours, np.zeros(len(hours), bool)
    product = isinstance(getattr(node, "op", None), (ast.Mult, ast.Div, ast.USub))
    if node not in way and not product:
        if not reads_a_name(node):
            raise _NotByHour  # nothing of the chooser's, and _Given could not work it out
        return np.ones(len(hours)), np.ones(len(hours), bool)
    if isinstance(node, ast.Compare) and any(
        isinstance(op, ast.In | ast.NotIn) and not isinstance(right, ast.List)
        for op, right in zip(node.ops, node.comparators, strict=True)
    ):
        raise _NotByHour  # a list that is a constant: its members are not at hand here
    parts: list[tuple[np.ndarray, np.ndarray]] = []

    def part(n: ast.AST) -> Any:
        if isinstance(n, ast.List):  # after `in`
            return [float(ast.literal_eval(e)) for e in n.elts]
        assert isinstance(n, ast.expr)
        parts.append(_value(n, way, hours))
        return parts[-1][0]

    x = np.asarray(apply_numpy(node, part), float)
    owns = [own for _, own in parts]
    own = np.any(owns, axis=0)
    if product:
        return x, own & (x != 0)
    if isinstance(node, ast.BoolOp):
        settled = [~mine & ((value != 0) == isinstance(node.op, ast.Or)) for value, mine in parts]
        return x, own & ~np.any(settled, axis=0)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return np.where(own, 1.0, x), own
    if isinstance(node, ast.Call) and _is(node.func, "where") and not owns[0].any():
        return x, np.where(parts[0][0] != 0, owns[1], owns[2])
    if own.any():
        raise _NotByHour  # an hour against one of the chooser's own
    return x, own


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
