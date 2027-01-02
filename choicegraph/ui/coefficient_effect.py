"""What a coefficient does to the options, worked out from its term: whether a larger number makes an option more or
less likely, what amounts the number is multiplied by, and which options the term does not touch.

The page colours by it. A number that is taken away (`-(p.a * x)`), or multiplied by a coefficient below 0, works the
other way round from its sign. One that divides, sits in a comparison, or weighs something inside `max()` or `exp()`
says nothing about more or less likely, so it gets no colour. One that multiplies an amount (minutes, dollars) and
not a yes or no is a rate, whose size does not say how much it matters.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

Asks = Callable[[ast.AST], bool]  # a question about a part of a term
Signs = Callable[[ast.AST], int]

_THROUGH = frozenset({"log", "log1p", "sqrt"})  # they grow with what is inside, as the size terms' log() does


@dataclass
class Effect:
    sign: int = 1  # 1: a number above 0 makes the option more likely; -1: less; 0: it does not say
    amounts: list[str] = field(default_factory=list)  # what the number is multiplied by that is no yes or no


def is_coefficient(node: ast.AST) -> bool:
    """p.name, or p.name[keys]."""
    if isinstance(node, ast.Subscript):
        node = node.value
    return isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "p"


def reads_a_name(node: ast.AST) -> bool:
    """Whether it reads anything but numbers: `log(2)` does not."""
    calls = {n.func for n in ast.walk(node) if isinstance(n, ast.Call)}
    return any(isinstance(n, (ast.Name, ast.Attribute)) and n not in calls for n in ast.walk(node))


def effect_of(tree: ast.expr, is_ref: Asks, sign_of: Signs, yes_no: Asks) -> Effect:
    """What the coefficient that `is_ref` finds does in the term. sign_of: whether another coefficient's numbers are
    all above 0 (1), all below (-1) or neither (0). yes_no: whether an expression is 1 or 0 and nothing else."""
    found = list(_paths(tree, is_ref, sign_of, yes_no, Effect()))
    if not found:
        return Effect(0)
    amounts = list(dict.fromkeys(a for e in found for a in e.amounts))
    signs = {e.sign for e in found}
    return Effect(signs.pop() if len(signs) == 1 else 0, amounts)


def _paths(node: ast.AST, is_ref: Asks, sign_of: Signs, yes_no: Asks, so_far: Effect) -> Iterator[Effect]:
    """What effect_of gives, for each place the coefficient stands."""
    if is_ref(node):
        yield so_far
        return

    def into(child: ast.AST, sign: int = 1, amounts: tuple[str, ...] = ()) -> Iterator[Effect]:
        yield from _paths(child, is_ref, sign_of, yes_no, Effect(so_far.sign * sign, [*so_far.amounts, *amounts]))

    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
        divides = isinstance(node.op, ast.Div)
        yield from into(node.left, _sign(node.right, sign_of), _amounts(node.right, yes_no))
        yield from into(node.right, 0 if divides else _sign(node.left, sign_of), _amounts(node.left, yes_no))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        yield from into(node.left)
        yield from into(node.right, -1 if isinstance(node.op, ast.Sub) else 1)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        yield from into(node.operand, -1 if isinstance(node.op, ast.USub) else 1)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _THROUGH:
        for child in node.args:
            yield from into(child)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "where":
        for i, child in enumerate(node.args):
            yield from into(child, 1 if i else 0)
    else:
        for part in ast.iter_child_nodes(node):
            yield from into(part, 0)


def _sign(node: ast.AST, sign_of: Signs) -> int:
    """The sign of what a coefficient is multiplied by, as far as numbers and coefficients decide it."""
    if is_coefficient(node):
        return sign_of(node)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return (node.value > 0) - (node.value < 0)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_sign(node.operand, sign_of)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
        return _sign(node.left, sign_of) * _sign(node.right, sign_of)
    return 1  # an amount, or a yes or no: the number is for more of it


def _amounts(node: ast.AST, yes_no: Asks) -> tuple[str, ...]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
        return (*_amounts(node.left, yes_no), *_amounts(node.right, yes_no))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _amounts(node.operand, yes_no)
    if isinstance(node, ast.Constant) or is_coefficient(node) or yes_no(node):
        return ()
    if not reads_a_name(node):
        return ()  # numbers alone
    return (ast.unparse(node),)


def untouched(
    tree: ast.expr, is_ref: Asks, alternatives: list[str], define: Callable[[str, str], str | None]
) -> list[str]:
    """The alternatives where what the coefficient is multiplied by is 0. define gives an attribute's formula for an
    alternative ("0" where it has none), and None for a name that is no attribute."""
    factors = _factors(tree, is_ref)
    return [a for a in alternatives if any(_zero(f, lambda name: define(name, a)) for f in factors)]  # noqa: B023


def _factors(tree: ast.expr, is_ref: Asks) -> list[ast.expr]:
    """What the coefficient is multiplied by, wherever it stands in the term; nothing when it stands in several places."""
    places = [n for n in ast.walk(tree) if is_ref(n)]
    out: list[ast.expr] = []
    node: ast.AST = tree
    while len(places) == 1 and node is not places[0]:
        child = next(c for c in ast.iter_child_nodes(node) if any(n is places[0] for n in ast.walk(c)))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            out.append(node.right if child is node.left else node.left)
        elif isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _THROUGH):
            return []
        node = child
    return out


def _zero(node: ast.expr, define: Callable[[str], str | None], depth: int = 0) -> bool:
    """Whether the expression is 0 for the alternative that define is about, whoever chooses."""
    if isinstance(node, ast.Constant):
        return not node.value and not isinstance(node.value, str)
    if isinstance(node, ast.Name):
        text = define(node.id)
        if text is None or depth > 5:
            return False
        try:
            return _zero(ast.parse(text.strip(), mode="eval").body, define, depth + 1)
        except (SyntaxError, RecursionError):
            return False
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _zero(node.operand, define, depth)
    if isinstance(node, ast.BoolOp):
        held = [_zero(v, define, depth) for v in node.values]
        return any(held) if isinstance(node.op, ast.And) else all(held)
    if isinstance(node, ast.BinOp):
        left = _zero(node.left, define, depth)
        if isinstance(node.op, ast.Div):
            return left
        right = _zero(node.right, define, depth)
        if isinstance(node.op, ast.Mult):
            return left or right
        return isinstance(node.op, (ast.Add, ast.Sub)) and left and right
    return False
