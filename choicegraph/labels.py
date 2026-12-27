"""What the parts of a utility are called when a choice is explained: a spec's `labels:`.

    labels:
      parking: [daily_parking_cost]       # an attribute
      fare: [FAR]                         # a skim, or the end of its name: WLK_LRF_WLK_FAR
      cars owned: [ASC_no_auto, ASC_auto_deficient, ASC_auto_sufficient]   # coefficients
      travel time: [coef_ivt]             # what is left of coef_ivt

A label takes the terms that read one of its names, and the first label that fits wins. An attribute is often a sum, as
a generalised time adds minutes, a fare and parking, so a term is first taken apart where its data adds up, and each
part finds its own label. A term with no label goes by its coefficient. The utilities do not change: labels are only
read when a choice is explained.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, cast

import numpy as np

from ._near import near
from .errors import SpecError
from .spec_tree import AT, LOG_SHARE, attribute_key, is_param_leaf, names_read

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .engine import BoundModel
    from .spec import ChoiceModel
    from .spec_tree import Term

_KEYS = re.compile(rf"\[[^\]]*\]|{re.escape(AT)}.*")  # asc[chooser.purpose,alt] @ walk
LONG = 40  # characters of a term without a coefficient or a label, such as the size of a zone
SAMPLE_CORRECTION = "sample correction"
SHADOW_PRICE = "shadow price"


def parse_labels(raw: object, where: str) -> dict[str, tuple[str, ...]]:
    """labels: as label -> the names it takes."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: write a mapping of labels to names, e.g. parking: [daily_parking_cost]")
    out = {}
    for label, names in raw.items():
        listed = [names] if isinstance(names, str) else names
        if not isinstance(listed, list) or not listed or not all(isinstance(n, str) for n in listed):
            raise SpecError(f"{where}.{label}: list the coefficients, attributes, skims or columns it stands for")
        out[str(label)] = tuple(listed)
    return out


def check_labels(model: ChoiceModel, attributes: Iterable[str]) -> None:
    """Every name a label takes is one the utilities read, or an attribute of the spec."""
    if not model.labels:
        return
    have = set(attributes).union(*(_read(model, t, t.expr.tree) for a in model.alternatives for t in a.terms))
    for label, names in model.labels.items():
        for name in names:
            if name not in have:
                raise SpecError(f"{model.name}.labels.{label}: the utilities read no {name!r}{near(name, have)}")


class Part(NamedTuple):
    """A labelled part of a term."""

    label: str
    sign: int  # -1 where the sum takes it away
    data: ast.AST


def parts_of(model: ChoiceModel, term: Term) -> list[Part]:
    """The term in parts, one for each thing its data adds up; whole in a spec without labels."""
    own = _own_name(model, term)
    if not model.labels:
        return [Part(own, 1, term.expr.tree)]
    return [
        Part(_label(model, _read(model, term, data)) or own, sign, data)
        for sign, data in _summands(cast("ast.expr", term.expr.tree))
    ]


def _read(model: ChoiceModel, term: Term, data: ast.AST) -> set[str]:
    """The names a part of a term reads: its data's, and those of the term's coefficients."""
    coefficients = () if term.coef is None else model.effective[term.coef].param_reads
    return names_read(data) | {read.name for read in coefficients}


def _own_name(model: ChoiceModel, term: Term) -> str:
    """What a term without a label goes by: its coefficient, without the keys that index it, else its data."""
    if term.source == LOG_SHARE and model.prepare is not None and model.prepare.lookup is not None:
        return f"shares in {Path(model.prepare.lookup.table).name}"
    if term.coef is not None:
        return _KEYS.sub("", term.coef)
    attribute = attribute_key(term.expr.tree)
    text = attribute[0] if attribute else term.source
    return text if len(text) <= LONG else f"{text[: LONG - 3]}..."


def _label(model: ChoiceModel, read: set[str]) -> str | None:
    """The first label with a name among those read."""
    return next((k for k, names in model.labels.items() if not read.isdisjoint(names)), None)


def _summands(node: ast.expr) -> list[tuple[int, ast.expr]]:
    """The parts a sum adds up, each with its sign, also those of the attributes that are sums in it, and of a sum that is
    multiplied or divided: `(fare + parking) / income` is `fare / income` and `parking / income`."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return [(-sign, n) for sign, n in _summands(node.operand)]
    if not isinstance(node, ast.BinOp):
        return [(1, node)]
    if isinstance(node.op, ast.Add | ast.Sub):
        by = -1 if isinstance(node.op, ast.Sub) else 1
        return _summands(node.left) + [(by * sign, n) for sign, n in _summands(node.right)]
    if isinstance(node.op, ast.Mult | ast.Div):
        left = _summands(node.left)
        right = _summands(node.right) if isinstance(node.op, ast.Mult) else [(1, node.right)]
        if len(left) * len(right) > 1:
            return [(a * b, ast.BinOp(x, node.op, y)) for a, x in left for b, y in right]
    return [(1, node)]


def labelled(bound: BoundModel, cols: np.ndarray) -> dict[str, np.ndarray]:
    """What each label adds to the utility of some alternatives: `cols` holds their columns in `bound`, (choosers, k),
    or -1 for none. The labels are in the order of the spec's `labels:` and then of its terms, without those that add
    nothing, and add up to the utilities."""
    model, rows, some = bound.spec, np.arange(bound.n)[:, None], cols >= 0
    out = {label: np.zeros(cols.shape) for label in model.labels}

    def add(label: str, values: np.ndarray, at: np.ndarray) -> None:
        out[label] = out.get(label, 0.0) + np.where(at, values, 0.0)

    template = bool(model.alternatives_from)
    with np.errstate(all="ignore"):  # a part may divide by zero where the alternative is not one to take
        for j, alternative in enumerate(model.alternatives):
            at = some if template else cols == j
            for term in alternative.terms if at.any() else ():
                beta = np.ones(bound.n) if term.coef is None else bound.coef(term.coef)
                for part in parts_of(model, term):
                    x = np.asarray(bound.eval(part.data, template), dtype=float)
                    x = np.broadcast_to(x, (bound.n, bound.J))[rows, cols] if template else x.reshape(-1, 1)
                    add(part.label, part.sign * beta[:, None] * x, at)
        if bound.corrected:
            add(SAMPLE_CORRECTION, bound.sample_correction()[rows, cols], some)
        if bound._sp_term is not None:
            add(bound.beside or SHADOW_PRICE, bound._sp_term[rows, cols], some)
    return {label: v for label, v in out.items() if np.any(v)}


def _yes_or_no(node: ast.AST) -> bool:
    """Whether data only switches a term on and off, or is the same for everyone: comparisons, numbers and coefficients,
    also multiplied, added up or picked by `where`."""
    if isinstance(node, ast.Constant | ast.Compare | ast.BoolOp) or is_param_leaf(node):
        return True
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, ast.Not) or _yes_or_no(node.operand)
    if isinstance(node, ast.BinOp):
        return _yes_or_no(node.left) and _yes_or_no(node.right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "where":
        return all(_yes_or_no(arg) for arg in node.args[1:])
    return False


def amounts(bound: BoundModel) -> Iterator[tuple[str, np.ndarray]]:
    """What the amounts under each label add to the utilities, (choosers, alternatives), one label at a time. An amount is
    a time, a cost or a count: there can be more or less of it. A yes or no (`chooser.cars == 0`) and a constant are not
    amounts, and nor are the shares of a `probabilities:` table, shadow prices and the correction for a sample."""
    model, template = bound.spec, bool(bound.spec.alternatives_from)
    parts: dict[str, list[tuple[int, Term, Part]]] = {label: [] for label in model.labels}
    for j, alternative in enumerate(model.alternatives):
        for term in alternative.terms:
            for part in parts_of(model, term):
                if term.source != LOG_SHARE and not _yes_or_no(part.data):
                    parts.setdefault(part.label, []).append((j, term, part))
    for label, found in parts.items():
        out = None
        with np.errstate(all="ignore"):  # as in labelled
            for j, term, part in found:
                x = np.asarray(bound.eval(part.data, template))
                if x.dtype == bool:  # a column of yes and no
                    continue
                x = x.astype(float, copy=False)
                out = np.zeros((bound.n, bound.J)) if out is None else out
                by = part.sign * (np.ones(bound.n) if term.coef is None else bound.coef(term.coef))
                if template:
                    out += by[:, None] * x
                else:
                    out[:, j] += by * x
        if out is not None:
            yield label, out
