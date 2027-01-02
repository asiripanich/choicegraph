"""Where the rows of a panel are: how much each household adds to each place, under any filter.

A place is a zone, or an area that several zones make up, such as a county. Which zone a row is in is said by a link of its own
table, or of one that it belongs to: a trip starts in one zone, its tour goes to another, and its household lives in a third.

    trips by bus, by the county of the household's home        household    place    n
                                                               1204         0        2.0
                                                               1311         4        1.0

The numbers stay apart by household, as that is what says whether a change between two runs is more than chance
(core.compare_results.where_it_changed).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import SpecError
from ..packages.declarations import HOUSEHOLDS, Declarations
from .counting import in_blocks
from .filter_reach import Level, above

if TYPE_CHECKING:
    from .index import Index
    from .tables_shown import Panel

NOWHERE = -1  # the place of a row whose zone is not known, or is in no area
FULL = 100  # zones: with more, a map starts with larger areas
FEWEST = 2  # areas that a column has to tell apart


@dataclass(frozen=True)
class Place:
    """A way to say which zone a row is in."""

    table: str  # the table whose link it is: the rows' own, or one that they belong to
    column: str  # the link, or links joined by dots where the zone is one step further (parcel.zone)

    @property
    def name(self) -> str:
        return f"{self.table}.{self.column}"


@dataclass(frozen=True)
class Areas:
    """A column of the zones that puts them together."""

    column: str
    values: list  # of each area
    of: list[int]  # the area of each zone, by its place in `values`; NOWHERE for a zone in none


def places(decl: Declarations, tree: Mapping[str, Level], zones: str, table: str) -> list[Place]:
    """What says which zone a row of the table is in: its own links first, then those of what it belongs to."""
    out = []
    for each in above(tree, table):
        for link in decl.one_links(each):
            if link.target == zones:
                out.append(Place(each, link.name))
            elif link.target not in tree:
                more = (k.name for k in decl.one_links(link.target) if k.target == zones)
                out += [Place(each, f"{link.name}.{name}") for name in more]
    return out


def areas(decl: Declarations, zones: str, stored: Callable[[str], pl.Series | None]) -> list[Areas]:
    """The columns of the zones that put them together, the one with the most areas first: a name, a code, or a whole number that measures
    and counts nothing, as entities.yaml gives it neither a unit nor limits, and is more than a yes or a no. Of two that make the same areas the first is taken."""
    out: list[Areas] = []
    for name, about in decl.entities[zones].attrs.items():
        if (
            about.type in ("float", "bool")
            or about.unit
            or (not about.codes and (about.min, about.max) != (None, None))
        ):
            continue
        column = stored(name)
        if column is None or not (column.dtype.is_integer() or column.dtype in (pl.String, pl.Categorical, pl.Enum)):
            continue
        plain = column if column.dtype.is_integer() else column.cast(pl.String)
        values = plain.drop_nulls().unique().sort().to_list()
        flag = not about.codes and column.dtype.is_integer() and {*values} <= {0, 1}
        if flag or not FEWEST <= len(values) <= len(column) / 2:
            continue
        number = {value: k for k, value in enumerate(values)}
        of = [NOWHERE if value is None else number[value] for value in plain.to_list()]
        if not any(len(values) == len(a.values) and len(set(zip(of, a.of))) == len({*of}) for a in out):
            out.append(Areas(name, values, of))
    return sorted(out, key=lambda a: -len(a.values))


def start(areas: Sequence[Areas], zones: int, larger: str | None) -> Areas | None:
    """What a map begins with: the larger zones that its shapes are of (`of:` under map:), else the most areas where there are many
    zones, else None, the zones as they are."""
    own = next((a for a in areas if a.column == larger), None)
    return own or (areas[0] if areas and zones > FULL else None)


def why_not(tree: Mapping[str, Level], panel: Panel) -> str:
    """Why a panel can't be told by zone; "" where it can."""
    s = panel.summary
    if s.kind == "python":
        return "it is worked out by Python code, which does not say which rows it counts"
    if s.table not in tree:
        return f"{s.table} belong to no household"
    if s.kind == "stat" and s.stat not in ("count", "sum"):
        return "it is not a number that can be added up zone by zone"
    return ""


def by_household(
    index: Index,
    panel: Panel,
    pick: Callable[[tuple], bool] | None,
    place: Place,
    zones: Mapping[object, int],
    masks: Mapping[str, np.ndarray | None],
) -> pl.DataFrame:
    """household, place and n: what the rows of each household that the masks keep add to each place.

    pick: which rows of the panel's table count, by the columns that name them; None: all. zones: a zone -> the place that it is in."""
    if why := why_not(index.tree, panel):
        raise SpecError(f"{panel.name} can't be shown on a map: {why}")
    table = str(panel.entity)
    n = index.heights[table]
    keep = np.ones(n, bool) if (mask := masks.get(table)) is None else mask.copy()
    amount = index.weights(table)
    codes, groups, values = index.coded_rows(panel.name)
    counts = np.array([pick is None or pick(at) for at in _named(panel, groups).iter_rows()], bool)
    if codes is not None:
        keep &= np.append(False, counts)[codes]
    elif not counts.all():  # every row is of the one group
        keep[:] = False
    if panel.summary.stat == "sum":
        each = values if values is not None else _of_group(groups, codes, n)
        amount = each if amount is None else amount * each
    rows = np.flatnonzero(keep)
    there = index.numbered(table, index.path(table, (place.table, place.column)), zones, NOWHERE)[rows]
    df = pl.DataFrame({"row": index.households_of(table)[rows], "place": there})
    df = df.with_columns(n=pl.lit(1.0) if amount is None else pl.Series(amount[rows], dtype=pl.Float64))
    found = df.group_by("row", "place").agg(pl.col("n").sum())
    keys = index.keys(HOUSEHOLDS)
    return found.select(household=keys.gather(found["row"]).cast(pl.Int64), place="place", n="n")


def _named(panel: Panel, groups: pl.DataFrame) -> pl.DataFrame:
    """The columns that name the rows of a panel, of each of its groups."""
    s = panel.summary
    names: Sequence[str] = [*s.by, *([s.share_of] if s.share_of is not None else [])]
    return groups.select(names) if names else pl.DataFrame({"__one": np.zeros(len(groups), bool)})


def _of_group(groups: pl.DataFrame, codes: np.ndarray | None, n: int) -> np.ndarray:
    """The value of each row, where few different ones are a part of the group."""
    if codes is None:
        return np.full(n, float(groups["__v"][0]) if len(groups) else 0.0)
    return np.append(0.0, groups["__v"].cast(pl.Float64).fill_null(0.0).to_numpy())[codes]


def led_up(parents: Sequence[np.ndarray]) -> np.ndarray:
    """The row at the top that each row hangs from, by the rows of the parents on the way up; -1 for none."""
    out = parents[0]
    for parent in parents[1:]:
        table, at = np.append(parent, NOWHERE), out  # the last place, which -1 is
        out = np.empty(len(at), parent.dtype)

        def some(first: int, last: int, table: np.ndarray = table, at: np.ndarray = at, out: np.ndarray = out) -> None:
            np.take(table, at[first:last], out=out[first:last], mode="wrap")

        in_blocks(some, len(at))
    return out
