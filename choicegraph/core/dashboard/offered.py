"""What a filter can be on: the columns of a table that mean something to the person who picks one, and the values they hold."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.decl import ColumnDecl, Declarations
from . import counting
from .columns import Column, Columns

if TYPE_CHECKING:
    from .arrays import Arrays
    from .panels import Panels

MOST = 40  # a number column with more values than this is filtered by from and to, not value by value
MANY = 200  # the values of a text column listed


def of_table(decl: Declarations, packages: list[str], shown: Panels, table: str, zones: str) -> list[dict]:
    """The columns a filter on this table can be on, as {name, group, says, step}: `inputs`, from the input files or worked out
    from them; `areas`, a column of the zone that a link leads to (home_zone_id.county_id); `models`, what a step of the
    run made, by the `step` that made it last."""
    e, made = decl.entities[table], _made(decl, packages, shown, table)
    out = []
    for name in dict.fromkeys([*e.attrs, *e.derived, *made]):
        about = e.attrs[name].description if name in e.attrs else ""
        group = "models" if name in made else "inputs"
        out.append({"name": name, "group": group, "says": about, "step": made.get(name)})
    for link in decl.one_links(table):
        if link.target == zones:
            zone = decl.entities[link.target]
            out += [
                {"name": f"{link.name}.{c}", "group": "areas", "says": d.description, "step": made.get(link.name)}
                for c, d in zone.attrs.items()
            ]
    return out


def _made(decl: Declarations, packages: list[str], shown: Panels, table: str) -> dict[str, str]:
    """column -> the last step that writes it."""
    out: dict[str, str] = {}
    for package in packages:
        for step in decl.packages[package].steps:
            out.update(dict.fromkeys(step.contract(decl)[0].columns.get(table, ()), step.label))
    for panel in shown.shown.values():
        if panel.step is not None and panel.entity == table and panel.summary.share_of:
            out[panel.summary.share_of] = panel.step
    return out


def held(decl: Declarations, columns: Columns, arrays: Arrays, table: str, name: str, mask: np.ndarray | None) -> dict:
    """What the column holds in the rows the mask keeps: {values: [{value, label, rows}]} for one of up to MOST values, the most
    common first, else {low, high}, the least and the largest number."""
    column = columns.of(table, name)
    if column is None:
        raise SpecError(f"{table} has no column {name!r}")
    if column.values is None:
        return _ends(columns, column, mask, columns.height(table))
    asked = counting.Asked(arrays.get(column.array), len(column.values))
    rows = pl.DataFrame({"value": column.values, "rows": counting.counted([asked], mask)[0].rows})
    counts = rows.filter(pl.col("rows") > 0, pl.col("value").is_not_null())
    if counts["value"].dtype.is_float():
        counts = counts.filter(pl.col("value").is_not_nan())
    counts = counts.group_by("value").agg(pl.col("rows").sum())
    if counts["value"].dtype.is_numeric() and counts.height > MOST:
        return {"low": counts["value"].min(), "high": counts["value"].max()}
    counts = counts.sort(["rows", "value"], descending=[True, False])
    declared = _declared(decl, table, name)
    codes = {} if declared is None else declared.codes
    said = [{"value": v, "label": str(codes.get(v) or v), "rows": n} for v, n in counts.head(MANY).iter_rows()]
    return {"values": said, "more": max(counts.height - MANY, 0)}


def _ends(columns: Columns, column: Column, mask: np.ndarray | None, n: int) -> dict:
    """The least and the largest value of a column that has very many."""

    def block(first: int, last: int) -> tuple:
        some = columns.some(column, first, last)
        some = some if mask is None else some.filter(pl.Series(mask[first:last]))
        some = some.drop_nulls().drop_nans() if some.dtype.is_float() else some.drop_nulls()
        return some.min(), some.max()

    ends = counting.in_blocks(block, n)
    lows, highs = ([end[k] for end in ends if end[k] is not None] for k in (0, 1))
    return {"low": min(lows, default=None), "high": max(highs, default=None)}


def _declared(decl: Declarations, table: str, name: str) -> ColumnDecl | None:
    """What entities.yaml says of a column, or of the one that a link path ends at."""
    if "." in name:
        hops, name = decl.resolve_path(table, name) or ([], name)
        table = hops[-1].target if hops else table
    return decl.entities[table].attrs.get(name)
