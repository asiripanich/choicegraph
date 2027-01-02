"""The whole utility of each option of a model, term by term, for the page to show as one formula.

A term is left out of an option where it is 0 whoever chooses: what it is multiplied by is an attribute the option does
not have, or an `alt == ...` that is not true of it. An attribute that differs by option stands as the option has it
(`by_car` as `places`); one that is the same for all keeps its name. The coefficients stay in the text: the page puts
their numbers in, for the keys that are picked, and drops a term whose number is 0 (`drops`).
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..core.editing.spec_parts import ATTRIBUTES, sets_of
from ..core.editing.spec_reader import ModelView, tokens
from .coefficient_effect import is_coefficient
from .model_table import Ref, ref_at, refs_of

if TYPE_CHECKING:
    from ..core.editing.spec_parts import Names

_DEPTH = 5  # attributes that name attributes


def option_formulas(view: ModelView, names: "Names") -> dict | None:
    """{"texts": [{term, text, tokens, refs, drops}], "options": {code: [places in texts]}}; None for a model whose
    options are not listed. refs: for each coefficient in the text, in order, its place among the term's refs.
    drops: those of them whose 0 makes the term 0."""
    if not view.alternatives or not view.terms:
        return None
    attributes = [p for p in view.parts if p.section == ATTRIBUTES]
    by_option = {p.name for p in attributes if p.under}
    sets = sets_of(view.raw)
    texts: list[dict[str, Any]] = []
    found: dict[tuple[int, str], int] = {}
    options: dict[str, list[int]] = {}
    reads = [refs_of(t) for t in view.terms]
    for code in view.alternatives:
        define = _define(attributes, code)
        mine = options.setdefault(code, [])
        for term, refs in zip(view.terms, reads):
            tree = _parse(term.text)
            if tree is None:
                text = term.text
            elif _zero(tree, code, define, sets):
                continue
            else:
                text = _written_for(term.text, tree, code, define, sets, by_option)
            key = (term.index, text)
            if key not in found:
                found[key] = len(texts)
                texts.append(_one(term.index, text, refs, code, define, sets, names))
            mine.append(found[key])
    return {"texts": texts, "options": options}


def _define(attributes: list, code: str) -> Callable[[str], str | None]:
    """An attribute's formula for this option ("0" where it has none), and None for a name that is no attribute."""

    def define(name: str) -> str | None:
        mine = [p for p in attributes if p.name == name]
        if not mine:
            return None
        own = next((p for p in mine if code in p.alternatives), None)
        every = own or next((p for p in mine if not p.under), None)
        return every.text if every is not None else "0"

    return define


def _parse(text: str) -> ast.expr | None:
    try:
        return ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _zero(
    node: ast.expr,
    code: str,
    define: Callable[[str], str | None],
    sets: dict[str, list[str]],
    ref: ast.expr | None = None,
    depth: int = 0,
) -> bool:
    """Whether the expression is 0 for this option, whoever chooses; with `ref`, when that coefficient is 0."""

    def again(part: ast.expr) -> bool:
        return _zero(part, code, define, sets, ref, depth)

    if node is ref:
        return True
    if isinstance(node, ast.Constant):
        return not node.value and not isinstance(node.value, str)
    if isinstance(node, ast.Name):
        text = define(node.id)
        inner = None if text is None or depth >= _DEPTH else _parse(text.strip())
        return inner is not None and _zero(inner, code, define, sets, ref, depth + 1)
    if isinstance(node, ast.Compare):
        return _is_option(node, code, sets) is False
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return again(node.operand)
    if isinstance(node, ast.BoolOp):
        held = [again(v) for v in node.values]
        return any(held) if isinstance(node.op, ast.And) else all(held)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mult):
            return again(node.left) or again(node.right)
        if isinstance(node.op, ast.Div):
            return again(node.left)
        return isinstance(node.op, (ast.Add, ast.Sub)) and again(node.left) and again(node.right)
    return False


def _is_option(node: ast.Compare, code: str, sets: dict[str, list[str]]) -> bool | None:
    """What `alt == 'walk'` or `alt in transit` says of this option; None for any other comparison."""
    left, op, right = node.left, node.ops[0], node.comparators[0]
    if len(node.ops) > 1 or not (isinstance(left, ast.Name) and left.id == "alt"):
        return None
    if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant):
        return (str(right.value) == code) == isinstance(op, ast.Eq)
    if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, ast.Name) and right.id in sets:
        return (code in sets[right.id]) == isinstance(op, ast.In)
    return None


def _written_for(
    text: str,
    tree: ast.expr,
    code: str,
    define: Callable[[str], str | None],
    sets: dict[str, list[str]],
    by_option: set[str],
) -> str:
    """The text as this option has it: each attribute that differs by option written out, and no part of a sum that is 0
    for it. A term where neither changes anything keeps the text of the file."""
    writer = _Writer(code, define, sets, by_option)
    written = writer.visit(tree)
    return ast.unparse(written) if writer.changed else text


class _Writer(ast.NodeTransformer):
    def __init__(
        self, code: str, define: Callable[[str], str | None], sets: dict[str, list[str]], by_option: set[str]
    ) -> None:
        self.code, self.define, self.sets, self.by_option = code, define, sets, by_option
        self.changed, self.depth = False, 0

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if _zero(node.right, self.code, self.define, self.sets):
                self.changed = True
                return self.visit(node.left)
            if _zero(node.left, self.code, self.define, self.sets):
                self.changed = True
                right = self.visit(node.right)
                return right if isinstance(node.op, ast.Add) else ast.UnaryOp(ast.USub(), right)
        return self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> ast.AST:
        inner = _parse((self.define(node.id) or "0").strip()) if node.id in self.by_option else None
        if inner is None or self.depth >= _DEPTH:
            return node
        self.changed = True
        self.depth += 1
        written = self.visit(inner)
        self.depth -= 1
        return written


def _one(
    index: int,
    text: str,
    refs: list[Ref],
    code: str,
    define: Callable[[str], str | None],
    sets: dict[str, list[str]],
    names: "Names",
) -> dict:
    toks = tokens(text)
    for t in toks:
        t.ref = names.ask(t)
    tree = _parse(text)
    places: list[int] = []
    drops: list[int] = []
    for node in _coefficients(tree) if tree is not None else []:
        ref = ref_at(node)
        place = next((i for i, r in enumerate(refs) if r == ref), -1)
        places.append(place)
        if tree is not None and _zero(tree, code, define, sets, node):
            drops.append(place)
    return {"term": index, "text": text, "tokens": [vars(t) for t in toks], "refs": places, "drops": drops}


def _coefficients(tree: ast.AST) -> list[ast.expr]:
    """The p.name and p.name[keys] of an expression, in the order they are written."""
    if is_coefficient(tree):
        assert isinstance(tree, ast.expr)
        return [tree]
    found = [n for child in ast.iter_child_nodes(tree) for n in _coefficients(child)]
    return sorted(found, key=lambda n: (n.lineno, n.col_offset))
