"""What each coefficient of a model is of: a minute of riding, a fare, the constant of a mode, the scale of a nest.

A spec does not say it, so it is read from the coefficient's own name, then from the names of what it multiplies. It is used to
tell a developer what a number is worth and to doubt a value (doubtful_values.py), never to change one, so a name that says nothing makes a
coefficient `other` and no more.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...engine import KEY_SEP
from ...errors import SpecError
from ..settings import fitted_values, parameters
from ..settings.parameters import Cell
from ..steps.steps import ModelStep

if TYPE_CHECKING:
    from ..project import Project

CONSTANT, GROUP, NEST, TIME, OTHER = "constant", "constant of a group", "nest", "time", "other"
MINUTES = (TIME, "walk", "wait")  # kinds that are a number of minutes
# the words of each kind, the first that fits
_WORDS = (
    ("logsum", r"logsum|accessibilit"),
    ("size", r"size_?term|\bsize\b"),
    ("transfer", r"transfer|xfer|boards?\b|boarding"),
    ("wait", r"wait|headway"),
    ("cost", r"cost|fare|toll|price|parking|\bvtoll|\bbtoll|\bfar\b"),
    ("walk", r"walk_?time|walk_?min|waux|access_?time|egress_?time|walking"),
    (TIME, r"ivt|\btime|minutes|\btt\b|duration"),
    ("distance", r"dist|miles|\bkm\b"),
)
_ASC = re.compile(r"(^|_)asc(_|$)|constant", re.IGNORECASE)
_WORD = re.compile(r"\b[A-Za-z_]\w*\b(?!\()")  # and no function: min( is no minute


@dataclass(frozen=True)
class Coefficient:
    """One coefficient of a model, with each of its values."""

    model: str
    name: str
    kind: str
    cells: tuple[Cell, ...]
    of: str  # what it multiplies, as the spec writes it
    inside: bool = False  # whether it stands inside what another one multiplies, as a willingness to pay does

    @property
    def lowest(self) -> float:
        return min(c.value for c in self.cells)

    @property
    def highest(self) -> float:
        return max(c.value for c in self.cells)


def of_model(project: Project, model: str) -> list[Coefficient]:
    """The coefficients of a model that are in its file, in the order of its utilities."""
    _, step = project._step(model)
    assert isinstance(step, ModelStep)  # the steps that _step looks among
    spec, compiled = project._compiled(step)
    found = fitted_values.table_of(project, compiled)
    if found is None:
        raise SpecError(f"{model} has no file of coefficients")
    label = step.label
    cells: dict[str, list[Cell]] = {}
    for cell in parameters.cells(label, found[0]):
        if abs(cell.value) < parameters.UNAVAILABLE:
            cells.setdefault(cell.name, []).append(cell)
    kinds = _kinds(spec)
    order = [*(n for n in kinds if n in cells), *(n for n in cells if n not in kinds)]
    unread = (OTHER, "", False)
    return [
        Coefficient(label, n, kind, tuple(cells[n]), of, inside)
        for n in order
        for kind, of, inside in [kinds.get(n, unread)]
    ]


def _kinds(spec: Any) -> dict[str, tuple[str, str, bool]]:
    """The kind of each coefficient that the utilities read, and what it multiplies."""
    out: dict[str, tuple[str, str, bool]] = {}
    beside: dict[str, set[str]] = {}  # the others that a coefficient is always multiplied by
    for alternative in getattr(spec, "alternatives", ()) or ():
        for term in alternative.terms:
            names = [] if term.coef is None else [r.name for r in spec.effective[term.coef].param_reads]
            data = _without(str(term.source), names)
            for name in names:
                beside[name] = beside.get(name, set(names)) & set(names) - {name}
                if name not in out:
                    out[name] = (_kind(name, term.expr.tree, data, term.expr.refs), data, False)
            for name in sorted(getattr(term.expr, "params", ())):  # inside the data, as the power of a Box-Cox
                out.setdefault(name, (_by_words([name]), data, True))
    for name, others in beside.items():
        if any(not beside[other] for other in others):  # p.b_cost * p.wtp_ivt * ivt, where b_cost also stands alone
            out[name] = (*out[name][:2], True)
    for nest in getattr(spec, "nests", ()) or ():
        for read in spec.effective[nest.scale].param_reads:
            out[read.name] = (NEST, f"the nest {nest.name}: {', '.join(nest.members)}", False)
    return out


def _without(source: str, names: Sequence[str]) -> str:
    """The term without the coefficient: `hh.cars == 0` of `p.b_no_car * (hh.cars == 0)`."""
    text = source
    for name in names:
        text = re.sub(rf"\b(p\.)?{re.escape(name)}\b(\[[^\]]*\])?\s*\*?\s*", "", text, count=1)
    text = text.strip().strip("*").strip()
    while text.startswith("(") and text.endswith(")") and _whole(text[1:-1]):
        text = text[1:-1].strip()
    return text


def _whole(text: str) -> bool:
    deep = 0
    for c in text:
        deep += (c == "(") - (c == ")")
        if deep < 0:
            return False
    return deep == 0


def _kind(name: str, tree: ast.AST, data: str, refs: Iterable[Any]) -> str:
    if isinstance(tree, ast.Constant) or not data or _ASC.search(name):
        return CONSTANT
    if _yes_or_no(tree):
        return GROUP
    kind = _by_words([name])
    if kind == OTHER:
        kind = _by_words(_WORD.findall(data))
    return kind if kind != OTHER else _by_words([str(r).partition(".")[2] for r in refs])


def _yes_or_no(tree: ast.AST) -> bool:
    if isinstance(tree, ast.UnaryOp):
        return isinstance(tree.op, ast.Not)
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult):
        return _yes_or_no(tree.left) and _yes_or_no(tree.right)
    return isinstance(tree, (ast.Compare, ast.BoolOp))


def _by_words(words: Iterable[str]) -> str:
    """The kind that the names say: a word is looked at whole, and by the parts that `_` or a capital letter divides."""
    parts = " ".join(f"{w} {re.sub(r'_+', ' ', re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', w))}" for w in words).lower()
    return next((kind for kind, pattern in _WORDS if re.search(pattern, parts)), OTHER)


# ---------------------------------------------------------------------------- what a number is worth
def keys(cell: Cell) -> list[set[str]]:
    """What each part of the row of a cell is for: {work}, {school, univ}, or {} for any."""
    return [set() if k == "*" else {v.strip() for v in k.split("|")} for k in cell.index.split(KEY_SEP) if k]


def goes_with(cell: Cell, other: Cell) -> bool:
    """Whether two cells are of the same people: no part of their rows names other purposes, as far as both have them."""
    mine, theirs = keys(cell), keys(other)
    return all(not a or not b or a & b for a, b in zip(mine, theirs))


def minute(cell: Cell, all_: Sequence[Coefficient]) -> float | None:
    """What a minute of riding is worth in the utility of the same people; None where the model has no such coefficient, or one
    that is not below 0."""
    for c in all_:
        if c.kind == TIME and not c.inside:
            its = [t.value for t in c.cells if goes_with(cell, t)]
            if its and all(v < 0 for v in its):
                return sum(its) / len(its)
    return None


def in_minutes(number: float, cell: Cell, all_: Sequence[Coefficient]) -> float | None:
    """How many minutes of riding a number added to a utility is worth: -0.5 is 37 minutes more where a minute is -0.0134."""
    one = minute(cell, all_)
    return None if one is None else number / one
