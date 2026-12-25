"""What a filter can be on: the columns of a table that mean something to the person who picks one, and the values they hold."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.columns import ColumnDecl
from ..packages.decl import Declarations
from ..packages.depends import ALL, Touched
from ..tables import expr as cexpr
from ..world.links import partitioned_entities
from . import counting
from .columns import Column, Columns

if TYPE_CHECKING:
    from .arrays import Arrays
    from .panels import Panels
    from .source import Source

Name = tuple[str, str]  # a table and one of its columns

MOST = 40  # a number column with more values than this is filtered by from and to, not value by value
MANY = 200  # the values of a text column listed


def of_table(
    decl: Declarations, writers: Mapping[Name, list[str]], shown: Panels, source: Source, table: str, zones: str
) -> list[dict]:
    """The columns that a filter on this table can be on, those a person is likely to look for first. writers: see `writers_of`.

        name     what a filter calls it
        group    inputs: from the input files, or worked out from them; models: what a step of the run made, so that it may
                 differ between runs; areas: a column of the zone that a link leads to (home_zone_id.county_id)
        says, unit, codes    of entities.yaml; codes as [{value, label}]
        formula  how a column of entities.yaml's derived: is worked out; none for the others
        step, steps          the first step that makes it, and all of them
        zone     what the zone is to the row, for a column of an area: home, workplace, origin
        more     whether it means little to a person: a number that names a row, a random draw, a formula that no summary of
                 the project reads

    A column that holds nothing in this run is left out."""
    e, links = decl.entities[table], decl.one_links(table)
    read = {
        at
        for p in shown.shown.values()
        if p.step is None and p.entity is not None
        for c in p.summary.columns()
        for at in ((p.entity, c), _end(decl, p.entity, c))
    }
    extra = sorted(
        {c for t, c in writers if t == table} - {ALL, *e.columns, *e.derived} - set(_link_names(decl, table))
    )
    there = source.filled(table)
    out = []
    for name in [e.key, *e.attrs, *extra, *(link.name for link in links)]:
        if name in there:
            out.append(_offered(decl, writers, table, name, more=name not in e.attrs and name not in extra))
    for name in e.derived:
        out.append(_offered(decl, writers, table, name, more=(table, name) not in read))
    for link in links:
        if link.target != zones or link.name not in there:
            continue
        zone, holds = decl.entities[zones], source.filled(zones)
        # what kind of place it is before how much of something there is: a filter by area is by county, not by acres
        attrs = sorted(zone.attrs.items(), key=lambda c: 0 if c[1].codes else 2 if c[1].unit else 1)
        for name in (*(c for c, _ in attrs if c in holds), *zone.derived):
            one = _offered(decl, writers, table, f"{link.name}.{name}", more=name not in zone.attrs)
            out.append({**one, "group": "areas", "zone": _to_the_row(link.name)})
    groups = ("inputs", "models", "areas")
    return sorted(out, key=lambda c: (c["more"], groups.index(c["group"])))


def writers_of(decl: Declarations, touched: Sequence[Touched]) -> dict[Name, list[str]]:
    """(table, column) -> the steps that write it, in run order; the column ALL for those that add rows."""
    out: dict[Name, list[str]] = {}
    for t in touched:
        _, package, i = t.step.split(":")
        label = decl.packages[package].steps[int(i)].label
        for at in t.writes if t.in_plan else ():
            if at[0] in decl.entities:
                out.setdefault(at, []).append(label)
    return out


def _offered(decl: Declarations, writers: Mapping[Name, list[str]], table: str, name: str, more: bool) -> dict:
    of, last = _end(decl, table, name)
    about = decl.entities[of].attrs.get(last) or ColumnDecl()
    order = {step: k for k, step in enumerate(step for its in writers.values() for step in its)}
    steps = {step for at in _worked_out_from(decl, table, name) for step in _writers(writers, at)}
    made = sorted(steps, key=lambda step: order[step])
    formula = decl.entities[table].derived.get(name) if "." not in name else decl.entities[of].derived.get(last)
    return {
        "name": name,
        "group": "models" if made else "inputs",
        "says": about.description,
        "unit": about.unit,
        "codes": [{"value": value, "label": str(text)} for value, text in about.codes.items() if text],
        "formula": formula,
        "step": made[0] if made else None,
        "steps": made,
        "zone": None,
        "more": more or about.draw is not None or last in _link_names(decl, of),
    }


def _writers(writers: Mapping[Name, list[str]], at: Name) -> list[str]:
    """The steps that write a column by name or, where none does, those that add the rows."""
    return writers.get(at) or writers.get((at[0], ALL)) or []


def _link_names(decl: Declarations, table: str) -> list[str]:
    return [link.name for link in decl.links.values() if link.source == table]


def _to_the_row(link: str) -> str:
    """What a link says of the zone it leads to: home_zone_id is the home."""
    words = [w for w in link.split("_") if w not in ("zone", "id", "taz")]
    return " ".join(words) or "zone"


def _end(decl: Declarations, table: str, name: str) -> Name:
    """The table and column whose values a column holds: itself, or that at the end of a link path, or of the path that its formula
    is."""
    return _way(decl, table, name)[-1]


def _way(decl: Declarations, table: str, name: str) -> list[Name]:
    """The links that lead to the values of a column, and the column that holds them, last."""
    *links, name = name.split(".")
    way = []
    for each in links:
        link = decl.link(table, each)
        assert link is not None  # the column was found, or is one of entities.yaml
        way.append((table, each))
        table = link.target
    formula = decl.entities[table].derived.get(name)
    if formula is not None and isinstance(tree := cexpr.parse(formula), ast.Name | ast.Attribute):
        return [*way, *_way(decl, table, ast.unparse(tree))]
    return [*way, (table, name)]


def _worked_out_from(decl: Declarations, table: str, name: str) -> set[Name]:
    """The stored columns that a column's values come from, through formulas and link paths; ALL for the rows it counts. Of the links on
    the way those to places are among them, as a step may have chosen the place; whose trip it is tells nothing."""
    households = partitioned_entities(decl)
    out: set[Name] = set()
    todo, seen = [(table, name)], set()
    while todo:
        *links, at = _way(decl, *todo.pop())
        out |= {(t, each) for t, each in links if (link := decl.link(t, each)) and link.target not in households}
        if at in seen:
            continue
        seen.add(at)
        formula = decl.entities[at[0]].derived.get(at[1])
        if formula is None:
            out.add(at)
            continue
        tree = cexpr.parse(formula)
        todo += [(at[0], n) for n in (*cexpr.names(tree), *cexpr.paths(tree))]
        for count in cexpr.aggregates(tree):
            assert isinstance(count.args[0], ast.Name)
            of = decl.rows_of(at[0], count.args[0].id)[1]
            out.add((of, ALL))
            todo += [(of, n) for inner in count.args[1:] for n in (*cexpr.names(inner), *cexpr.paths(inner))]
    return out


def held(decl: Declarations, columns: Columns, arrays: Arrays, table: str, name: str, mask: np.ndarray | None) -> dict:
    """What the column holds in the rows the mask keeps: {values: [{value, label, rows}]} for one of up to MOST values, numbers in
    their order and text with the most common first, else {low, high}, the least and the largest number. No values: the mask
    keeps no row that has one."""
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
    if column.values.dtype.is_numeric() and column.values.n_unique() > MOST and counts.height:
        return {"low": counts["value"].min(), "high": counts["value"].max()}
    # numbers in their order, text with the most common first
    counts = (
        counts.sort("value")
        if counts["value"].dtype.is_numeric()
        else counts.sort("rows", "value", descending=[True, False])
    )
    of, last = _end(decl, table, name)
    codes = decl.entities[of].attrs.get(last, ColumnDecl()).codes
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
    return {"low": min(lows), "high": max(highs)} if lows else {"values": [], "more": 0}
