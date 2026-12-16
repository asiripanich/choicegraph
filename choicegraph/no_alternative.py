"""Why a chooser has no available alternative: each clause of the availability on its own.

A model's availability: is a list of conditions joined by `and`. When every alternative of a
chooser fails at least one, the run stops (or skips the household, see skip_failed_households).
`diagnose` takes the stranded rows only, evaluates each top level `and` clause on its own, and
counts per row how many alternatives the clause leaves, and how many the other clauses leave
together, so the clause that does the damage shows: `tt.fits leaves 0 of 190; the other
clauses together leave 6`.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from .data import DataError

if TYPE_CHECKING:
    from .engine import BoundModel

SHOWN = 5  # clauses in an error message, ids in an error message
CLAUSE_CHARS = 110


class NoAlternative(DataError):
    """Choosers with no available alternative. rows has one line per stranded chooser and
    clause (columns: id, clause, alternative, leaves, others_leave, of), together the alternatives
    all clauses leave (0 for every stranded row, unless the sample or a shadow price took them)."""

    def __init__(self, model: str, unit: str, ids: np.ndarray, rows: pl.DataFrame):
        self.model, self.unit, self.ids, self.rows = model, unit, ids, rows
        self.explained = False  # the project has added the households and where the rows are
        super().__init__(self.describe())

    def describe(
        self, households: dict[int, int] | None = None, path: str | None = None, reason: str | None = None
    ) -> str:
        """The message: the model, a few choosers (and their households, when the caller knows
        them), and the clauses that matter most; path says where every row is written."""
        n = len(self.ids)
        shown = self.ids[:SHOWN].tolist()
        text = f"{self.model}: {n} choosers have no available alternative, e.g. ids {shown}"
        if households:
            text += " (households " + ", ".join(str(households.get(i, "?")) for i in shown) + ")"
        text += clause_lines(self.rows)
        if path:
            text += f"\n  every row and clause: {path}"
        if reason:
            text += f"\n  {reason}"
        return text

    def with_households(
        self, households: dict[int, int], path: str | None, reason: str | None = None
    ) -> "NoAlternative":
        """The same error with the households of the choosers, where the rows were written, and
        why the run stops here rather than skipping them (when skip_failed_households is on)."""
        out = NoAlternative(self.model, self.unit, self.ids, self.rows)
        out.args = (self.describe(households, path, reason),)
        out.explained = True
        return out


def clauses(tree: ast.AST) -> list[ast.AST]:
    """The conditions an availability joins with `and` (the whole expression when it has none)."""
    if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And):
        return [c for v in tree.values for c in clauses(v)]
    return [tree]


def clause_text(node: ast.AST) -> str:
    text = ast.unparse(node)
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
            pl.col("of").first(),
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


def diagnose(bound: "BoundModel", stranded: np.ndarray) -> NoAlternative:
    """The error for the rows of bound that have no available alternative (a boolean mask over
    its choosers). Only those rows are evaluated again, clause by clause."""
    from .engine import BoundModel  # the engine imports this module

    spec = bound.spec
    unit = bound.unit or spec.choosers
    rows = np.flatnonzero(stranded)
    sub = BoundModel(bound.compiled, bound.ctx, bound.choosers[rows], build=False, unit=bound.unit)
    template = bool(spec.alternatives_from)
    n, J = len(rows), bound.J
    # one (n, J) mask per clause: a named alternative's clause concerns its column only
    masks: list[np.ndarray] = []
    labels: list[tuple[str, str]] = []
    for j, alt in enumerate(spec.alternatives):
        if alt.available is None:
            continue
        for node in clauses(alt.available.tree):
            value = np.asarray(sub._eval(node, template), dtype=bool)
            mask = np.ones((n, J), dtype=bool)
            if template:
                mask &= value[:, None] if value.ndim == 1 else value
            else:
                mask[:, j] = np.broadcast_to(value, (n,))
            masks.append(mask)
            labels.append((clause_text(node), "" if template else str(alt.name)))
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
                    "leaves": mask.sum(axis=1).astype(np.int64),
                    # an alternative the other clauses leave is one with no failures, or only this clause's
                    "others_leave": ((failures == 0) | ((failures == 1) & ~mask)).sum(axis=1).astype(np.int64),
                    "of": J,
                },
                schema=parts_schema,
            )
        )
    table = pl.concat(parts) if parts else pl.DataFrame(schema=parts_schema)
    return NoAlternative(spec.name, unit, ids, table)
