"""Where the zones of a run are, and what they are called.

A zone is drawn at a point. The run's zones table has it when entities.yaml declares the columns; else it is read from the
file that `inputs:` of project.yaml fills the table from, which often has columns that no model asked for:

    x, y         on a flat map, in any unit (`unit:` in entities.yaml says which)
    lon, lat     in degrees

Where `map:` of project.yaml names a file with the zones' shapes, shapes.py puts these in, and each zone's point in its shape.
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
class Globe:
    """Where on the earth a flat map is, for the streets under it."""

    lon: float  # of its point 0, 0
    lat: float
    east: float  # how much of the map's unit is a degree to the east, and to the north
    north: float


@dataclass(frozen=True)
class Places:
    ids: list[int] = field(default_factory=list)
    names: list[str] = field(default_factory=list)  # "" for a zone that has none
    x: list[float | None] | None = None  # to the east of the middle, None for a zone that says nothing; None: none does
    y: list[float | None] | None = None  # to the north
    unit: str = ""  # metres or feet; "": not known
    shapes: list[list[list[int]] | None] | None = (
        None  # each zone's outlines and holes, [x0, y0, x1, y1, ...]; None: only points
    )
    credit: str = ""  # whose shapes they are
    why: str = ""  # why there are no points or no shapes, though the project should have them
    globe: Globe | str = "nothing says in which coordinates the zones are"  # or why it is not known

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
            "nothing says where the zones are: name a file with their shapes under map: in project.yaml, or give "
            f"{table} the columns x and y, or lon and lat"
        )
        return Places(keys, names, why=why)
    pair, xs, ys = found
    east = north = 1.0
    globe: Globe | str = Places.globe
    if pair in ROUND:
        east, north, unit = A_DEGREE * math.cos(math.radians(_mean(ys))), A_DEGREE, METRES
        globe = Globe(_mean(xs), _mean(ys), east, north)
    return Places(keys, names, _around(xs, east), _around(ys, north), unit, globe=globe)


Points = tuple[tuple[str, str], list[float | None], list[float | None]]


def _points(has: set[str], column: Callable[[str], pl.Series | None]) -> Points | None:
    """The first pair of columns that says where the zones are. has: the names of the columns, in small letters."""
    for pair in (*FLAT, *ROUND):
        if set(pair) <= has:
            values = [column(name) for name in pair]
            numbers = [v.cast(pl.Float64).to_list() for v in values if v is not None and v.dtype.is_numeric()]
            known = [[v if v is not None and math.isfinite(v) else None for v in column] for column in numbers]
            if len(known) == 2 and all(any(v is not None for v in column) for column in known):
                return pair, known[0], known[1]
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


def _around(values: list[float | None], unit: float) -> list[float | None]:
    """The values from their mean, times unit."""
    mean = _mean(values)
    return [None if v is None else (v - mean) * unit for v in values]


def _mean(values: list[float | None]) -> float:
    known = [v for v in values if v is not None]
    return sum(known) / len(known)
