"""The bundle of a model whose members choose as one (core.choices.joint_choosers): a household's day, the party of a joint tour.

It is a bundle like any other (core.estimation.estimation_data): a chooser is a group, an alternative a combination, `MNH`. But
the members of one group read different values of a coefficient (each the constant of their person type), so each value
is a column of its own here, `p.asc['4', 'N']` and not `p.asc[ptype, 'N']`, and all groups read the same values:

    utility(MN) = the sum over the values of value x how much of it the members have who take M and N

Groups of two have 9 combinations and those of five 243, so the files of utilities/ hold groups of one size each, the
size first in their names, and `Bundle.split` gives a bundle for each. patterns.parquet lists the combinations of a size,
with how many members take each alternative.
"""

from __future__ import annotations

import ast
import copy
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ...engine import ALT_COLUMN, BoundModel, CompiledModel
from ...errors import SpecError
from ...spec_expressions import ParamRead, Ref, _coef_key, is_param_leaf, param_read
from ..choices.joint_choosers import LeftOut, Party
from ..packages.extensions import find_kind
from ..steps.step_context import StepContext
from ..world.links import households_of
from . import estimation_data
from .estimation_data import Written

ROWS = 1 << 17  # of utilities/ in one file


def write(
    folder: Path, step: StepContext, model: Any, compiled: Any, observed: pl.DataFrame | None, weight: pl.DataFrame,
    table: str, about: dict[str, Any],
) -> Written:  # fmt: skip
    """Write the bundle of one model into `folder`. observed: `key` and `observed` of every member, None when the kind
    reads who was seen where. weight: `key` and `weight` of every row of `table`, whose rows choose as one. about: what
    bundle.json also says."""
    (folder / "utilities").mkdir(parents=True)
    key = step.key(table)
    weights = dict(weight.select("key", "weight").iter_rows())
    values: dict[str, int] = {}  # a parameter's text -> its row of coefficients.csv
    formulas: dict[str, str] = {}  # a column of utilities/ -> what multiplies it
    patterns: dict[int, pl.DataFrame] = {}
    written: list[pl.DataFrame] = []
    left: list[pl.DataFrame] = []

    def leave_out(groups: np.ndarray, reason: list[str], chose: list[str | None]) -> None:
        data = {
            key: groups.astype(np.int64),
            "reason": pl.Series(reason, dtype=pl.String),
            "observed": pl.Series(chose, dtype=pl.String),
        }
        left.append(pl.DataFrame(data))

    member: CompiledModel | None = None
    parties = find_kind(step.step.options["kind"]).together
    assert parties is not None  # estimation_file._check asked
    k = 0
    for party in parties(step, model, compiled, observed):
        if isinstance(party, LeftOut):
            leave_out(party.groups, [party.reason] * len(party.groups), [None] * len(party.groups))
            continue
        member = party.bound.compiled
        if member.spec.nests:
            raise SpecError(
                f"{model.name}: {member.spec.name} has nests, and a joint choice of its members is not fitted"
            )
        size, J = party.rows.shape[1], len(party.takes)
        names = [str(a) for a in member.spec.alternative_names]
        counts = {a: (party.takes == i).sum(axis=1).astype(np.int64) for i, a in enumerate(names)}
        patterns[size] = pl.DataFrame({"members": [size] * J, "alternative": party.labels, **counts})
        cells = _cells(party.bound, values, formulas)
        for name in party.terms:
            values[f"p.{name}"] = member.value_row(name)
            formulas[name] = f"p.{name}"
        weight_of = np.array([weights.get(g) or np.nan for g in party.groups.tolist()], float)
        why = _why(party, weight_of)
        for groups in np.array_split(np.arange(len(party.groups)), max(len(party.groups) * J // ROWS, 1)):
            good = groups[why[groups] == ""]
            if not len(good):
                continue
            _rows(party, good, key, cells).write_parquet(folder / "utilities" / f"{size:02d}_{k:05d}.parquet")
            k += 1
        good = np.flatnonzero(why == "")
        written.append(
            pl.DataFrame(
                {
                    key: party.groups[good].astype(np.int64),
                    "observed": pl.Series([party.labels[j] for j in party.chosen[good]], dtype=pl.String),
                    "weight": weight_of[good],
                    "members": np.full(len(good), size, np.int64),
                }
            )
        )
        out = np.flatnonzero(why != "")
        chose = [party.labels[j] if j >= 0 else None for j in party.chosen[out]]
        leave_out(party.groups[out], why[out].tolist(), chose)
    if member is None:
        said = f", as {left[0]['reason'][0]}" if left else ""
        raise SpecError(f"{model.name}: the survey has no {table} to fit it to{said}")
    choosers = pl.concat(written).sort("members", maintain_order=True)  # as the files of utilities/ are
    households = households_of(step.world, table, choosers[key].to_numpy()) or {}
    choosers = choosers.with_columns(household=pl.Series([households.get(i) for i in choosers[key]], dtype=pl.Int64))
    choosers.select(key, "observed", "weight", "household", "members").write_parquet(folder / "choosers.parquet")
    choosers.select(key, *(pl.lit(row, dtype=pl.Int32).alias(text) for text, row in values.items())).write_parquet(
        folder / "parameters.parquet"
    )
    estimation_data.write_values(folder, member)
    listed = pl.concat([patterns[s] for s in sorted(patterns)])
    listed.write_parquet(folder / "patterns.parquet")
    gone = pl.concat(left)
    gone.write_parquet(folder / "left_out.parquet")
    shutil.copyfile(step.step.target, folder / "spec.yaml")
    names = listed.columns[2:]
    chosen = choosers.join(
        listed, left_on=["members", "observed"], right_on=["members", "alternative"], how="left"
    ).select(pl.col(names).sum())
    reasons = dict(gone["reason"].value_counts(sort=True).iter_rows())
    result = Written(
        model.name,
        choosers.height + gone.height,  # the other rows of the table are no groups
        choosers.height + gone.height,
        choosers.height,
        reasons,
        {r: estimation_data._most(gone.filter(pl.col("reason") == r)["observed"]) for r in reasons},
        [a for a in names if not chosen[a][0]] if choosers.height else [],
    )
    held = estimation_data.held_in(member.spec)
    says = {
        **about,
        "model": model.name,
        "choosers": table,
        "key": key,
        "alternatives": {"members": member.spec.choosers, "take": names, "combinations": listed.height},
        "chosen": chosen.row(0, named=True),
        "coefficients": formulas,
        "sizes": [],
        "sample": None,
        "nests": [],
        "held": sorted(held),
        "logsums_of": sorted(member.submodels),
        "rows": result.rows,
        "choosers_of_the_model": result.choosers,
        "written": result.written,
        "left_out": result.left_out,
    }
    (folder / estimation_data.FILE).write_text(json.dumps(says, indent=2) + "\n", encoding="utf-8")
    return result


def _why(party: Party, weight: np.ndarray) -> np.ndarray:
    """Why each group is left out, "" for one that is not."""
    U, at, G = party.utilities, party.chosen, len(party.groups)
    out = np.full(G, "", object)

    def leave_out(reason: str, which: np.ndarray) -> None:
        out[which & (out == "")] = reason

    leave_out(estimation_data.NO_WEIGHT, ~(weight > 0))
    leave_out(estimation_data.NOT_AN_ALTERNATIVE, at < 0)
    leave_out(estimation_data.BLANK, (np.isnan(U) | (U == np.inf)).any(axis=1))
    leave_out(estimation_data.NONE_AVAILABLE, ~np.isfinite(U).any(axis=1))
    mine = U[np.arange(G), np.maximum(at, 0)]
    leave_out(estimation_data.NOT_AVAILABLE, ~np.isfinite(mine))
    leave_out(estimation_data.SWITCHED_OFF, ~_open(U)[np.arange(G), np.maximum(at, 0)])
    return out


def _open(U: np.ndarray) -> np.ndarray:
    finite = np.isfinite(U)
    best = np.where(finite, U, -np.inf).max(axis=1, initial=-np.inf)
    return finite & (U > best[:, None] - estimation_data.OFF)


def _rows(party: Party, groups: np.ndarray, key: str, cells: dict[str, np.ndarray]) -> pl.DataFrame:
    """The rows of utilities/ of these groups."""
    r, c = np.nonzero(_open(party.utilities[groups]))
    r = groups[r]
    who, take = party.rows[r], party.takes[c]  # (rows, members)

    def total(of_member: np.ndarray) -> np.ndarray:
        return sum((of_member[who[:, i], take[:, i]] for i in range(who.shape[1])), np.zeros(len(r)))

    fixed = total(party.bound.fixed)
    if party.fixed is not None:
        fixed = fixed + party.fixed[r, c]
    columns = {name: total(x) for name, x in cells.items()}
    for name, x in party.terms.items():
        columns[name] = columns.get(name, 0.0) + x[r, c]
    return pl.DataFrame(
        {
            key: party.groups[r].astype(np.int64),
            "alternative": pl.Series(party.labels, dtype=pl.String).gather(c),
            "chosen": c == party.chosen[r],
            "fixed": fixed,
            **{name: x for name, x in columns.items() if x.any()},
        }
    )


def _cells(bound: BoundModel, values: dict[str, int], formulas: dict[str, str]) -> dict[str, np.ndarray]:
    """What each value of the members' coefficients multiplies: a column's name -> (members, alternatives). Its formula
    goes to `formulas`, and the rows of the values it reads to `values`."""
    compiled = bound.compiled
    out: dict[str, np.ndarray] = {}
    rows = bound.value_rows()
    for m, name in enumerate(compiled.coef_names):
        x = bound.X[:, :, m]
        if not x.any():
            continue
        tree = compiled.spec.effective[name].tree
        reads = list({r.text: r for r in compiled.spec.effective[name].param_reads}.values())
        by = np.column_stack([np.zeros(bound.n, np.int64), *(rows[r.text] for r in reads)])
        kinds, of = np.unique(by, axis=0, return_inverse=True)
        for i, (_, *at) in enumerate(kinds.tolist()):
            here = np.where((of.ravel() == i)[:, None], x, 0.0)
            if not here.any():
                continue
            texts = {r.text: _text(compiled, r, row) for r, row in zip(reads, at)}
            values |= {texts[r.text]: row for r, row in zip(reads, at)}
            mine = _Named(texts).visit(copy.deepcopy(tree))
            column = _coef_key(mine)
            formulas[column] = ast.unparse(mine)
            out[column] = out[column] + here if column in out else here
    return out


def _text(compiled: CompiledModel, read: ParamRead, row: int) -> str:
    """A parameter as one member reads it: `p.asc['4', 'N']`, by the row that gives it."""
    if not any(isinstance(k, Ref) for k in read.index):
        return read.text
    name, *keys = compiled.values.select("name", "index", ALT_COLUMN).row(row)
    return ast.unparse(ast.parse(f"p.{name}[{', '.join(repr(k) for k in keys if k)}]", mode="eval").body)


class _Named(ast.NodeTransformer):
    """Puts another text in place of each parameter."""

    def __init__(self, texts: dict[str, str]):
        self.texts = texts

    def visit(self, node: ast.AST) -> ast.AST:
        if is_param_leaf(node):
            return ast.parse(self.texts[param_read(node).text], mode="eval").body
        return self.generic_visit(node)
