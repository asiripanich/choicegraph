"""What a filter can be on: the columns of a table that mean something to the person who picks one, and the values they hold."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.decl import Declarations

if TYPE_CHECKING:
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


def held(decl: Declarations, df: pl.DataFrame, table: str, column: str, mask: np.ndarray | None) -> dict:
    """What the column holds in the rows the mask keeps: {values: [{value, label, rows}]} for one of up to MOST values, the most
    common first, else {low, high}, the least and the largest number."""
    if column not in df.columns:
        raise SpecError(f"{table} has no column {column!r}")
    s = (df if mask is None else df.filter(mask))[column].drop_nulls()
    if s.dtype.is_float():
        s = s.drop_nans()
    entity, name = table, column
    if "." in column:
        hops, name = decl.resolve_path(table, column) or ([], column)
        entity = hops[-1].target if hops else table
    declared = decl.entities[entity].attrs.get(name)
    codes = {} if declared is None else declared.codes
    if s.dtype.is_numeric() and s.n_unique() > MOST:
        return {"low": s.min(), "high": s.max()}
    counts = s.value_counts(sort=True)
    rows = [{"value": v, "label": str(codes.get(v) or v), "rows": n} for v, n in counts.head(MANY).iter_rows()]
    return {"values": rows, "more": max(counts.height - MANY, 0)}
