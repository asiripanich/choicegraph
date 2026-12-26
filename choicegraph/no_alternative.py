"""Why a chooser has no available alternative: each clause of the availability on its own.

A model's availability: is a list of conditions joined by `and`. When every alternative of a
chooser fails at least one, the run stops (or skips the household, see skip_failed_households).
`diagnose` takes the stranded rows only, evaluates each top level `and` clause on its own, and
counts per row how many alternatives the clause leaves, and how many the other clauses leave
together, so the clause that does the damage shows: `tt.fits leaves 0 of 190; the other
clauses together leave 6`. A term that is minus infinity (the log of a size of 0) rules an alternative
out as a clause does, and is counted as one.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .errors import DataError
from .spec_tree import unparse

if TYPE_CHECKING:
    from .engine import BoundModel
    from .evaluator import Evaluator
    from .spec_tree import Ref, Term

SHOWN = 5  # clauses in an error message, ids in an error message
CLAUSE_CHARS = 110
BLANK_STOPS = True  # a blank (NaN) utility stops the bind; tests that compare engines on NaN turn it off
STOP_ROWS = 1000  # choosers, or pairs, a kernel can't choose for that NumPy computes again, to name the term or clause


class NoAlternative(DataError):
    """Choosers with no available alternative. rows has one line per stranded chooser and
    clause (columns: id, clause, alternative, leaves, others_leave, of), together the alternatives
    all clauses leave (0 for every stranded row, unless the sample or a shadow price took them)."""

    folder = "no_alternative"  # where the run writes every row (<run dir>/<folder>/<model>.parquet)
    what = "have no available alternative"

    def __init__(self, model: str, unit: str, ids: np.ndarray, rows: pl.DataFrame):
        ids = ids[np.sort(np.unique(ids, return_index=True)[1])]  # a logsum has a chooser once for each zone
        self.model, self.unit, self.ids, self.rows = model, unit, ids, rows
        self.explained = False  # the project has added the households and where the rows are
        super().__init__(self.describe())

    def lines(self, chooser: int | None = None) -> str:
        """What the rows say about why, for all choosers or one: a line each."""
        rows = self.rows if chooser is None else self.rows.filter(pl.col("id") == chooser)
        return clause_lines(rows)

    def describe(
        self, households: dict[int, int] | None = None, path: str | None = None, reason: str | None = None
    ) -> str:
        """The message: the model, a few choosers (and their households, when the caller knows
        them), and the clauses that matter most; path says where every row is written."""
        n = len(self.ids)
        shown = self.ids[:SHOWN].tolist()
        text = f"{self.model}: {n} choosers {self.what}, e.g. ids {shown}"
        if households:
            text += " (households " + ", ".join(str(households.get(i, "?")) for i in shown) + ")"
        told = self.rows["id"].n_unique() if len(self.rows) else n
        if told < n:  # the reasons are looked for among the first of many only
            text += f"; of {told} of them:"
        text += self.lines()
        if path:
            text += f"\n  {'every row and clause' if told == n else 'their rows'}: {path}"
        if reason:
            text += f"\n  {reason}"
        return text

    def with_households(
        self, households: dict[int, int], path: str | None, reason: str | None = None
    ) -> "NoAlternative":
        """The same error with the households of the choosers, where the rows were written, and
        why the run stops here rather than skipping them (when skip_failed_households is on)."""
        out = type(self)(self.model, self.unit, self.ids, self.rows)
        out.args = (self.describe(households, path, reason),)
        out.explained = True
        return out


def clauses(tree: ast.AST) -> list[ast.AST]:
    """The conditions an availability joins with `and` (the whole expression when it has none)."""
    if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And):
        return [c for v in tree.values for c in clauses(v)]
    return [tree]


def clause_text(node: ast.AST | str) -> str:
    text = node if isinstance(node, str) else unparse(node)
    return text if len(text) <= CLAUSE_CHARS else text[: CLAUSE_CHARS - 3] + "..."


def clause_lines(rows: pl.DataFrame) -> str:
    """One line for each of the clauses that matter most over the stranded rows: those that alone
    leave none, then those whose removal would leave some, as the ids are counted."""
    if rows.is_empty():
        return ""
    by = (
        rows.group_by("clause", "alternative", maintain_order=True)
        .agg(
            pl.col("leaves").min().alias("least"),
            pl.col("leaves").max().alias("most"),
            pl.col("others_leave").max().alias("others"),
            pl.col("of").max(),
            pl.len().alias("rows"),
        )
        .with_columns((pl.col("least") == 0).alias("empty"))
        .sort(["empty", "others"], descending=[True, True], maintain_order=True)
    )
    lines = []
    for r in by.head(SHOWN).iter_rows(named=True):
        who = f" ({r['alternative']})" if r["alternative"] else ""
        leaves = f"{r['least']}" if r["least"] == r["most"] else f"{r['least']} to {r['most']}"
        lines.append(
            f"\n  {r['clause']}{who} leaves {leaves} of {r['of']}; the other clauses together leave {r['others']}"
        )
    return "".join(lines)


def diagnose(bound: "Evaluator", stranded: np.ndarray) -> NoAlternative:
    """The error for the rows of bound that have no available alternative with a utility above minus
    infinity (a boolean mask over its choosers). Only those rows are evaluated again, clause by clause."""
    spec = bound.spec
    rows = np.flatnonzero(stranded)
    sub = bound.take(rows)
    template = bool(spec.alternatives_from)
    n, J = len(rows), bound.J
    # one (n, J) mask per clause: a named alternative's clause concerns its column only
    masks: list[np.ndarray] = []
    labels: list[tuple[str, str]] = []
    for j, alt in enumerate(spec.alternatives):
        if alt.available is None:
            continue
        for node in clauses(alt.available.tree):
            value = np.asarray(sub.eval(node, template), dtype=bool)
            mask = np.ones((n, J), dtype=bool)
            if template:
                mask &= value[:, None] if value.ndim == 1 else value
            else:
                mask[:, j] = np.broadcast_to(value, (n,))
            masks.append(mask)
            labels.append((clause_text(node), "" if template else str(alt.name)))
    held = (
        None  # the alternatives each chooser has: of one with a sample those it drew, or the places when it drew none
    )
    if sub.picks is not None:
        drawn = sub.picks > 0
        some = np.any(drawn, axis=1, keepdims=True)
        held = drawn | ~some
        if not some.all():
            masks.append(drawn | some)
            labels.append(("the sample drawn", ""))
    for j, alt in enumerate(spec.alternatives):
        for term in alt.terms:
            closed = np.isneginf(_term_value(sub, term, template))
            if closed.any():
                mask = np.ones((n, J), dtype=bool)
                mask[:, slice(None) if template else j] = ~closed
                masks.append(mask)
                labels.append((f"{clause_text(term.source)} above minus infinity", "" if template else str(alt.name)))
    return _no_alternative(bound, rows, labels, masks, held)


def text_as_number(bound: "Evaluator") -> str:
    """Of a model that NumPy cannot compute because it reads text as a number: the first term or rule that does, and
    the columns; "" when there is none."""
    template = bool(bound.spec.alternatives_from)
    for alt in bound.spec.alternatives:
        parts = [("", alt.available)] if alt.available is not None else []
        for source, expr in [*parts, *((term.source, term.expr) for term in alt.terms)]:
            try:
                value = np.asarray(bound.eval(expr.tree, template))
                value.astype(float if source else bool)
            except (TypeError, ValueError):
                who = "" if template else f" of {alt.name}"
                what = f"the term {clause_text(source)}{who}" if source else f"the availability{who}"
                texts = {str(ref): _some_text(bound, ref, template) for ref in sorted(expr.refs, key=str)}
                held = " and ".join(f"{name} holds text, such as {text!r}" for name, text in texts.items() if text)
                return f"{bound.spec.name}: {what} takes text for a number{': ' + held if held else ''}"
    return ""


def _some_text(bound: "Evaluator", ref: "Ref", template: bool) -> str:
    """A text that a column holds; "" of a column of numbers."""
    try:
        column = np.asarray(bound.resolve(ref, template))
    except (TypeError, ValueError, KeyError, DataError):
        return ""
    if column.dtype.kind not in "OUS":
        return ""
    return next((v for v in column.ravel()[:STOP_ROWS].tolist() if isinstance(v, str)), "")


def closed_by_prices(bound: "BoundModel", stranded: np.ndarray, prices: np.ndarray) -> NoAlternative:
    """The error for the rows of bound whose every alternative with a utility has a shadow price of minus
    infinity, the price of one with no supply. `prices`: (choosers, alternatives), or one row for all choosers."""
    rows = np.flatnonzero(stranded)
    price = np.broadcast_to(prices, bound._U0.shape)[rows]
    masks = [~np.isneginf(price), ~np.isneginf(bound._U0[rows])]
    labels = [("the shadow price (minus infinity where there is no supply)", ""), ("the utility before it", "")]
    return _no_alternative(bound, rows, labels, masks)


def _no_alternative(
    bound: "Evaluator",
    rows: np.ndarray,
    labels: list[tuple[str, str]],
    masks: list[np.ndarray],
    held: np.ndarray | None = None,
) -> NoAlternative:
    """The error for these rows, from what each clause (its text and its alternative) leaves of the alternatives.
    held: the alternatives that each row has (None: every one)."""
    n, J = len(rows), bound.J
    held = np.ones((n, J), dtype=bool) if held is None else held
    failures = np.zeros((n, J), dtype=np.int16)
    for mask in masks:
        failures += ~mask
    ids = bound.ids[rows]
    parts_schema = {
        "id": pl.Int64,
        "clause": pl.String,
        "alternative": pl.String,
        "leaves": pl.Int64,
        "others_leave": pl.Int64,
        "of": pl.Int64,
    }
    parts = []
    for (text, who), mask in zip(labels, masks, strict=True):
        parts.append(
            pl.DataFrame(
                {
                    "id": ids,
                    "clause": text,
                    "alternative": who,
                    "leaves": (mask & held).sum(axis=1).astype(np.int64),
                    # an alternative the other clauses leave is one with no failures, or only this clause's
                    "others_leave": (((failures == 0) | ((failures == 1) & ~mask)) & held).sum(axis=1).astype(np.int64),
                    "of": held.sum(axis=1).astype(np.int64),
                },
                schema=parts_schema,
            )
        )
    table = pl.concat(parts) if parts else pl.DataFrame(schema=parts_schema)
    return NoAlternative(bound.spec.name, bound.unit or bound.spec.choosers, ids, table)


def _term_value(view: "Evaluator", term: "Term", template: bool) -> np.ndarray:
    """What a term adds to the utilities, its coefficient included: (choosers, alternatives) of a template,
    (choosers,) of a named alternative."""
    shape = (view.n, view.J) if template else (view.n,)
    with np.errstate(all="ignore"):
        value = np.broadcast_to(np.asarray(view.eval(term.expr.tree, template), dtype=float), shape)
        if term.coef is None:
            return value
        beta = view.coef(term.coef)
        return value * (beta[:, None] if template else beta)


class BlankUtilities(NoAlternative):
    """Choosers whose utilities are blank (NaN) for an available alternative: a term reads a value
    that is missing. It stops a run like choosers with no available alternative do (and
    skip_failed_households skips their households), because a blank utility would otherwise
    become probability 0 and the first alternative would be picked. rows has one line per blank
    chooser (columns: id, term, alternative, reads): the first term that is blank for them, and
    the columns that term reads that are empty for them."""

    folder = "blank_utilities"
    what = "have blank utilities (NaN)"
    says = "is NaN for {}, though no column it reads is empty"

    def lines(self, chooser: int | None = None) -> str:
        rows = self.rows if chooser is None else self.rows.filter(pl.col("id") == chooser)
        if rows.is_empty():
            return ""
        by = (
            rows.group_by("term", "alternative", "reads", maintain_order=True)
            .agg(pl.len().alias("rows"))
            .sort("rows", descending=True, maintain_order=True)
        )
        out = []
        for r in by.head(SHOWN).iter_rows(named=True):
            who = f" ({r['alternative']})" if r["alternative"] else ""
            if r["reads"]:
                out.append(f"\n  {r['term']}{who} reads {r['reads']}, empty for {r['rows']}")
            else:
                out.append(f"\n  {r['term']}{who} {self.says.format(r['rows'])}")
        return "".join(out)


class InfiniteUtilities(BlankUtilities):
    """Choosers with a utility of plus infinity (a division by 0, or minus the log of 0) for an available alternative:
    it has no probability, so it stops a run as a blank utility does."""

    folder = "infinite_utilities"
    what = "have infinite utilities"
    says = "is plus infinity for {}"


class BlankAvailability(BlankUtilities):
    """Choosers whose availability: reads a value that is missing, where that value decides. NumPy takes a missing
    number as true on its own and as false in a comparison, so the alternative would be open or closed by the way the
    rule is written. It stops a run as a blank utility does. rows: the first clause that is undecided for each."""

    folder = "blank_availability"
    what = "have an availability that a blank value decides"


DIAGNOSE_CELLS = 4_000_000  # chooser x alternative cells of one block of the diagnosis

_BLANK_SCHEMA = {"id": pl.Int64, "term": pl.String, "alternative": pl.String, "reads": pl.String}


def diagnose_blank(bound: "Evaluator", blank: np.ndarray, infinite: np.ndarray) -> BlankUtilities:
    """The error for the choosers of bound with a blank (NaN) utility, or when there are none, with one of
    plus infinity (boolean (choosers, alternatives) masks of the available alternatives whose utility
    is NaN, and +inf). Terms are evaluated again, a block of choosers at a time, to find the first term
    that is blank (or infinite) for each."""
    error, bad = (BlankUtilities, np.isnan) if blank.any() else (InfiniteUtilities, np.isposinf)
    blank = blank if error is BlankUtilities else infinite
    spec = bound.spec
    unit = bound.unit or spec.choosers
    n, J = blank.shape
    block = max(1, DIAGNOSE_CELLS // max(J, 1))
    parts = []
    for lo in range(0, n, block):
        part = blank[lo : lo + block]
        if part.any():
            hi = lo + len(part)
            view = bound.take(slice(lo, hi))
            parts.append(_blank_terms(view, part, bound.ids[lo:hi], bool(spec.alternatives_from), unit, bad))
    table = pl.concat(parts) if parts else pl.DataFrame(schema=_BLANK_SCHEMA)
    return error(spec.name, unit, bound.ids[blank.any(axis=1)], table)


def _blank_terms(
    view: "Evaluator", blank: np.ndarray, ids: np.ndarray, template: bool, unit: str, bad: Callable
) -> pl.DataFrame:
    """The first bad term (np.isnan: blank, np.isposinf: infinite) of each chooser in a block (view: the block's
    choosers; blank: their cells)."""
    m, J = blank.shape
    shape = (m, J) if template else (m,)
    todo = blank.any(axis=1)
    found: list[tuple[int, str, str, str]] = []
    for j, alt in enumerate(view.spec.alternatives):
        cells = blank if template else blank[:, j]
        for term in alt.terms:
            if not todo.any():
                break
            beta_bad = None if term.coef is None else np.isnan(view.coef(term.coef))
            hit = bad(_term_value(view, term, template)) & cells
            hit = (hit.any(axis=1) if template else hit) & todo
            if not hit.any():
                continue
            flags: list[tuple[str, np.ndarray]] = []
            for ref in sorted(term.expr.refs, key=str):
                try:
                    column = np.asarray(view.resolve(ref, template))
                except Exception:  # a reference that cannot be read again is left out of the reasons
                    continue
                column = np.broadcast_to(column, shape)
                if column.dtype.kind == "f":
                    gone = np.isnan(column)
                elif column.dtype.kind == "O":  # a column with nulls that is not a number, such as true, false or null
                    gone = np.fromiter((v is None or v != v for v in column.ravel()), bool, column.size).reshape(shape)
                else:
                    continue
                gone = gone & cells
                name = f"{unit}.{ref.name}" if ref.ns == "chooser" else str(ref)
                flags.append((name, gone.any(axis=1) if template else gone))
            if beta_bad is not None and term.coef is not None:
                flags.append((f"coefficient {term.coef}", beta_bad))
            who = "" if template else str(alt.name)
            for i in np.flatnonzero(hit):
                reads = ", ".join(name for name, flag in flags if flag[i])
                found.append((int(ids[i]), term.source, who, reads))
            todo &= ~hit
    for i in np.flatnonzero(todo):  # no term is blank on its own: the sum of the terms is (+inf with -inf)
        found.append((int(ids[i]), "the sum of the terms", "", ""))
    return pl.DataFrame(found, schema=_BLANK_SCHEMA, orient="row")


# ---------------------------------------------------------------- blank values in availability:
def _blank(values: np.ndarray) -> np.ndarray:
    """Which values are missing: NaN, or None in a column that is not a number."""
    if values.dtype.kind == "f":
        return np.isnan(values)
    if values.dtype.kind == "O":
        return np.fromiter((v is None or v != v for v in values.ravel()), bool, values.size).reshape(values.shape)
    return np.zeros(values.shape, dtype=bool)


def has_blank(column: pl.Series) -> bool:
    """Whether a column has a missing value: null, or NaN."""
    return column.null_count() > 0 or (column.dtype.is_float() and bool(column.is_nan().any()))


def _is_link(view: "Evaluator", node: ast.AST) -> bool:
    """Whether a node is a link's column (persons.workplace_zone_id, or a zone the spec's od: names)."""
    if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
        return False
    ends = {(r.ns, r.name) for r in view.spec.od.values() if not isinstance(r, str)}
    return node.attr in view.ctx.links or (node.value.id, node.attr) in ends


def _values_read(view: "Evaluator", node: ast.AST) -> set[tuple[str, str]]:
    """The (namespace, column) of each value the expression needs: not those isnull() asks about, nor a link it
    compares, whose empty value is known to mean none (`chooser.workplace_zone_id > 0` is false without one)."""
    if isinstance(node, ast.Attribute):
        return {(node.value.id, node.attr)} if isinstance(node.value, ast.Name) else set()
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "isnull":
        return set()
    parts = [n for n in ast.iter_child_nodes(node) if not (isinstance(node, ast.Compare) and _is_link(view, n))]
    return {found for n in parts for found in _values_read(view, n)}


def blank_refs(view: "Evaluator") -> set["Ref"]:
    """The columns the spec's availability: needs that have a missing value, for these choosers or in the table of
    zones or alternatives. (Not skims, whose matrices are not searched, nor logsums, which stop a run themselves.)"""
    if not BLANK_STOPS:
        return set()
    spec, ctx, out = view.spec, view.ctx, set()
    rules = [a.available for a in spec.alternatives if a.available is not None]
    read = {found for rule in rules for found in _values_read(view, rule.tree)}
    for ref in {ref for rule in rules for ref in rule.refs if (ref.ns, ref.name) in read}:
        if ref.ns == "chooser":
            blank = has_blank(view.choosers[ref.name])
        elif ref.ns in ("alt", "dest", "orig"):  # the whole table, not a value per chooser
            table = spec.alternatives_from if ref.ns == "alt" else ctx.zones
            blank = table is not None and has_blank(ctx.table(table)[ref.name])
        elif ref.ns in ctx.relations:
            blank = bool(_blank(np.asarray(view.resolve(ref, False))).any())
        else:
            continue
        if blank:
            out.add(ref)
    return out


def _undecided(view: "Evaluator", node: ast.AST, template: bool, refs: set["Ref"]) -> np.ndarray:
    """Where a missing value of one of `refs` decides an expression, by three-valued logic: `x and y` is decided when
    either is known to be false, `x or y` when either is known to be true, and where() by the branch it takes;
    isnull(x) and a comparison with an empty link are always known, and anything else that reads a missing value is
    not."""

    def go(n: ast.AST) -> np.ndarray:
        return _undecided(view, n, template, refs)

    def true(n: ast.AST) -> np.ndarray:
        return np.asarray(view.eval(n, template), dtype=bool)

    if isinstance(node, ast.Attribute):
        ref = next(
            (r for r in refs if isinstance(node.value, ast.Name) and (r.ns, r.name) == (node.value.id, node.attr)), None
        )
        return np.zeros((), dtype=bool) if ref is None else _blank(np.asarray(view.resolve(ref, template)))
    if isinstance(node, ast.BoolOp):
        stop = isinstance(node.op, ast.Or)  # the value that decides the whole: true for or, false for and
        blank, decided = np.zeros((), dtype=bool), np.zeros((), dtype=bool)
        for value in node.values:
            unknown = go(value)
            decided = decided | (~unknown & (true(value) == stop))
            blank = blank | unknown
        return blank & ~decided
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "isnull":
            return np.zeros((), dtype=bool)
        if node.func.id == "where":
            test, yes, no = node.args
            return go(test) | np.where(true(test), go(yes), go(no))
        parts: list[ast.AST] = list(node.args)
    else:
        parts = [n for n in ast.iter_child_nodes(node) if isinstance(n, ast.expr)]
        if isinstance(node, ast.Compare):
            parts = [n for n in parts if not _is_link(view, n)]
    out = np.zeros((), dtype=bool)
    for n in parts:
        out = out | go(n)
    return out


def blank_availability(bound: "Evaluator", refs: set["Ref"] | None = None) -> BlankAvailability | None:
    """The error for the choosers of bound with an alternative whose availability: a missing value decides, or None.
    `refs`: the columns with missing values, when the caller knows them (blank_refs)."""
    refs = blank_refs(bound) if refs is None else refs
    if not refs:
        return None
    spec, unit = bound.spec, bound.unit or bound.spec.choosers
    template = bool(spec.alternatives_from)
    found: list[tuple[int, str, str, str]] = []
    block = max(1, DIAGNOSE_CELLS // max(bound.J, 1))
    for lo in range(0, bound.n, block):
        view = bound.take(slice(lo, lo + block))
        shape = (view.n, view.J) if template else (view.n,)
        todo = np.ones(view.n, dtype=bool)
        for alt in spec.alternatives:
            if alt.available is None or refs.isdisjoint(alt.available.refs):
                continue
            cells = np.broadcast_to(_undecided(view, alt.available.tree, template, refs), shape)
            if template and view.picks is not None:
                cells = cells & (view.picks > 0)
            for node in clauses(alt.available.tree):
                hit = cells & _undecided(view, node, template, refs)
                rows = np.flatnonzero((hit.any(axis=1) if template else hit) & todo)
                if not len(rows):
                    continue
                gone = {
                    str(ref) if ref.ns != "chooser" else f"{unit}.{ref.name}": np.broadcast_to(
                        _blank(np.asarray(view.resolve(ref, template))), shape
                    )
                    & hit
                    for ref in sorted(refs, key=str)
                    if (ref.ns, ref.name) in _values_read(view, node)
                }
                for i in rows.tolist():
                    reads = ", ".join(name for name, at in gone.items() if at[i].any())
                    found.append((int(view.ids[i]), clause_text(node), "" if template else str(alt.name), reads))
                todo[rows] = False
    if not found:
        return None
    table = pl.DataFrame(found, schema=_BLANK_SCHEMA, orient="row").sort("id", maintain_order=True)
    return BlankAvailability(spec.name, unit, table["id"].to_numpy(), table)
