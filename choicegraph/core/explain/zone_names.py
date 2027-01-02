"""Where the zones of a run are, and what they are called.

A zone is drawn at a point. The run's zones table has it when entities.yaml declares the columns; else it is read from the
file that `inputs:` of project.yaml fills the table from, which often has columns that no model asked for:

    x, y         on a flat map, in any unit (`unit:` in entities.yaml says which)
    lon, lat     in degrees

Where `map:` of project.yaml names a file with the zones' shapes, zone_shapes.py puts these in, and each zone's point in its shape.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
import polars as pl

from ...errors import ChoicegraphError, DataError
from ..settings.project_settings import ProjectDecl
from ..settings.zone_files import System, to_degrees
from ..world.inputs import read_input, table_file
from .run_to_read import OpenRun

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

    def put(self, lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Points of the earth, as the map has them."""
        return (lon - self.lon) * self.east, (lat - self.lat) * self.north


@dataclass(frozen=True)
class Way:
    """From the coordinates that the zones have in their file to those of the map, for what else is drawn on it."""

    east: float = 1.0  # how much of the map's unit is one of the file's to the east, and to the north
    north: float = 1.0
    x: float = 0.0  # the middle of the map, in the map's unit
    y: float = 0.0
    system: System | None = None  # the file's, where its points are drawn from their degrees

    def put(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if self.system is not None:
            found = to_degrees(self.system, x, y)
            if isinstance(found, str):
                raise DataError(found)
            x, y = found
        return x * self.east - self.x, y * self.north - self.y


@dataclass(frozen=True)
class Larger:
    """The larger zones that the shapes are of, when nobody has those of the zones."""

    column: str  # of the zones table: which of them each zone is in
    ids: list[int]
    of: list[int]  # for each zone the place of its larger one in `ids`; -1: in none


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
    larger: Larger | None = None  # each zone is then at the point of its larger one, whose shape the first of them has
    credit: str = ""  # whose shapes they are
    why: str = ""  # why there are no points or no shapes, though the project should have them
    globe: Globe | str = "nothing says in which coordinates the zones are"  # or why it is not known
    way: Way | None = None  # how the points came here; None: there are none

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
    found = points_in(set(declared), lambda name: run.columns.stored(table, declared[name]))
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
    way = Way(east, north, _mean(xs) * east, _mean(ys) * north)
    return Places(keys, names, _around(xs, east), _around(ys, north), unit, globe=globe, way=way)


Points = tuple[tuple[str, str], list[float | None], list[float | None]]


def points_in(has: set[str], column: Callable[[str], pl.Series | None]) -> Points | None:
    """The first pair of columns that says where something is. has: the names of the columns, in small letters."""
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
    rows = input_rows(run.project.decl, run.project.options, table, key)
    if rows is None:
        return None
    rows = pl.DataFrame({key: pl.Series(ids, dtype=pl.Int64)}).join(
        rows.with_columns(pl.col(key).cast(pl.Int64)).unique(key), on=key, how="left", maintain_order="left"
    )
    there = {name.lower(): name for name in rows.columns}
    return points_in(set(there), lambda name: rows[there[name]])


def input_rows(project: ProjectDecl, options: dict, table: str, key: str) -> pl.DataFrame | None:
    """The file that fills a table, as it is now, with columns that the table does not have; None where there is none, or it does
    not have the table's key."""
    entry = project.inputs.get(table)
    if entry is None or entry.file is None:
        return None
    try:
        rows = read_input(table_file(entry, project.root, options), entry.comment)
    except (ChoicegraphError, OSError, pl.exceptions.PolarsError):
        return None
    rows = rows.rename({old: new for old, new in entry.rename.items() if old in rows.columns})
    if entry.number_rows and key not in rows.columns:
        rows = rows.with_row_index(key)
    return rows if key in rows.columns and rows[key].dtype.is_integer() else None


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
