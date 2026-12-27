"""Where the zones of a run are, and what they are called.

A zone is drawn at a point. The run's zones table has it when entities.yaml declares the columns; else it is read from the
file that `inputs:` of project.yaml fills the table from, which often has columns that no model asked for:

    x, y         on a flat map, in any unit (`unit:` in entities.yaml says which)
    lon, lat     in degrees
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property

import polars as pl

from ...errors import ChoicegraphError
from ..world.inputs import read_input, table_file
from .opened import OpenRun

FLAT = (("x", "y"), ("x_coord", "y_coord"), ("centroid_x", "centroid_y"), ("easting", "northing"))
ROUND = (("lon", "lat"), ("longitude", "latitude"), ("lng", "lat"))
METRES = "metres"
UNITS = {"m": METRES, "metres": METRES, "meters": METRES, "ft": "feet", "feet": "feet"}
A_DEGREE = 111_320.0  # metres


@dataclass(frozen=True)
class Places:
    ids: list[int] = field(default_factory=list)
    names: list[str] = field(default_factory=list)  # "" for a zone that has none
    x: list[float] | None = None  # to the east of the middle; None: nothing says where the zones are
    y: list[float] | None = None  # to the north
    unit: str = ""  # metres or feet; "": not known
    why: str = ""  # why there are no points

    def name(self, zone: int | None) -> str:
        return "" if zone is None else self._names.get(zone) or f"zone {zone}"

    def called(self, text: str) -> list[int]:
        """The zones with this in their name."""
        part = text.strip().casefold()
        return [zone for zone, name in zip(self.ids, self.names) if part in (name or f"zone {zone}").casefold()]

    @cached_property
    def _names(self) -> dict[int, str]:
        return dict(zip(self.ids, self.names))


def of(run: OpenRun) -> Places:
    table = run.tables.zones
    if table is None:
        return Places(why="this project has no table of zones")
    entity = run.decl.entities[table]
    ids = run.columns.stored(table, entity.key)
    if ids is None or not len(ids):
        return Places(why=f"the run's table of {table} is empty")
    keys = ids.to_list()
    names = _names(run, table, len(keys))
    declared = {name.lower(): name for name in entity.attrs}
    found = _points(set(declared), lambda name: run.columns.stored(table, declared[name]))
    unit = "" if found is None else _unit(found[0], lambda name: entity.attrs[declared[name]].unit)
    if found is None:
        found = _of_input(run, table, entity.key, keys)
    if found is None:
        why = (
            f"nothing says where the zones are: give {table} the columns x and y, or lon and lat, in the file that inputs: "
            "of project.yaml names for it"
        )
        return Places(keys, names, why=why)
    pair, xs, ys = found
    if pair in ROUND:
        middle = math.cos(math.radians(_mean(ys)))
        xs, ys, unit = [x * A_DEGREE * middle for x in xs], [y * A_DEGREE for y in ys], METRES
    x0, y0 = _mean(xs), _mean(ys)
    return Places(keys, names, [x - x0 for x in xs], [y - y0 for y in ys], unit)


Points = tuple[tuple[str, str], list[float], list[float]]


def _points(has: set[str], column: Callable[[str], pl.Series | None]) -> Points | None:
    """The first pair of columns that says where the zones are. has: the names of the columns, in small letters."""
    for pair in (*FLAT, *ROUND):
        if set(pair) <= has:
            values = [column(name) for name in pair]
            if all(v is not None and v.dtype.is_numeric() and v.null_count() < len(v) for v in values):
                x, y = (v.cast(pl.Float64).fill_nan(None).to_list() for v in values if v is not None)
                return pair, x, y
    return None


def _of_input(run: OpenRun, table: str, key: str, ids: list[int]) -> Points | None:
    """The points of these zones in the file that fills their table, as it is now; None where it has none, or is not there."""
    project = run.project
    entry = project.decl.inputs.get(table)
    if entry is None or entry.file is None:
        return None
    try:
        rows = read_input(table_file(entry, project.decl.root, project.options), entry.comment)
    except (ChoicegraphError, OSError, pl.exceptions.PolarsError):
        return None
    rows = rows.rename({old: new for old, new in entry.rename.items() if old in rows.columns})
    if entry.number_rows and key not in rows.columns:
        rows = rows.with_row_index(key)
    if key not in rows.columns or not rows[key].dtype.is_integer():
        return None
    rows = pl.DataFrame({key: pl.Series(ids, dtype=pl.Int64)}).join(
        rows.with_columns(pl.col(key).cast(pl.Int64)).unique(key), on=key, how="left", maintain_order="left"
    )
    there = {name.lower(): name for name in rows.columns}
    return _points(set(there), lambda name: rows[there[name]])


def _unit(pair: tuple[str, str], unit: Callable[[str], str]) -> str:
    return "" if pair in ROUND else UNITS.get(unit(pair[0]).lower(), "")


def _names(run: OpenRun, table: str, n: int) -> list[str]:
    """What the first column of text says of each zone: a suburb, a district."""
    for name in run.decl.entities[table].attrs:
        column = run.columns.stored(table, name)
        if column is not None and column.dtype in (pl.String, pl.Categorical, pl.Enum) and column.null_count() < n:
            return ["" if v is None else str(v) for v in column]
    return [""] * n


def _mean(values: list[float]) -> float:
    known = [v for v in values if v is not None]
    return sum(known) / len(known)
