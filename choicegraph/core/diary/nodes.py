"""Where the nodes of the road and transit network are on the map of the zones, from the file that `map:` of project.yaml names
under `nodes:` (core.settings.zone_map).

The file is a table, CSV or Parquet, with a row for each node: its number (`node`), and where it is, in one of two ways:

    lon, lat     in degrees; the zones must be found on the earth too
    x, y         in the coordinates that the zones have in their own file

Where the zones have no points of their own, the map is the network's alone.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ...errors import DataError
from ..settings.zone_map import KEY, NODES, ZoneMap
from ..world.inputs import input_file, read_input
from .places import A_DEGREE, METRES, ROUND, Globe, Places, Way, points_in

NUMBER = ("node", "node_id", "id", "n")  # what the column of the nodes' numbers may be called, in small letters


@dataclass(frozen=True)
class Nodes:
    places: Places  # the map that they are on
    ids: np.ndarray  # from the lowest number up
    x: np.ndarray  # to the east of the map's middle, in its unit
    y: np.ndarray

    def find(self, ids: np.ndarray) -> np.ndarray:
        """The place of each of these in `ids`, -1 for one that the file does not have."""
        at = np.minimum(np.searchsorted(self.ids, ids), len(self.ids) - 1)
        return np.where(self.ids[at] == ids, at, -1)


def onto(places: Places, given: ZoneMap | None) -> Nodes:
    """The nodes on this map. A file that is not there or does not fit is a DataError that says why."""
    if given is None or given.nodes is None:
        raise DataError(
            f"nothing says where the roads are: name a file with a point for each node under {KEY}: in project.yaml, as {NODES}:"
        )
    file = input_file(given.nodes)
    rows = read_input(file)
    there = {name.lower(): name for name in rows.columns}
    number = next((there[name] for name in NUMBER if name in there), None)
    if number is None or not rows[number].dtype.is_integer():
        raise DataError(f"{file} has no column {NUMBER[0]!r} with the number of each node")
    found = points_in(set(there), lambda name: rows[there[name]])
    if found is None:
        raise DataError(f"{file} does not say where the nodes are: it has no lon and lat, and no x and y")
    pair, *each = found
    x, y = (np.array([np.nan if v is None else v for v in values], dtype=np.float64) for values in each)
    known = np.isfinite(x) & np.isfinite(y)
    ids, first = np.unique(rows[number].cast(pl.Int64).to_numpy()[known], return_index=True)
    x, y = x[known][first], y[known][first]
    if places.x is None or places.y is None:
        places = _of_their_own(pair in ROUND, x, y)
    x, y = _on(places, pair in ROUND, x, y)
    _check_near(places, x, y, str(file))
    return Nodes(places, ids, x, y)


def _of_their_own(degrees: bool, x: np.ndarray, y: np.ndarray) -> Places:
    """A map without zones around these points."""
    middle = float((x.min() + x.max()) / 2), float((y.min() + y.max()) / 2)
    if not degrees:
        return Places(way=Way(x=middle[0], y=middle[1]))
    east = A_DEGREE * float(np.cos(np.radians(middle[1])))
    return Places(unit=METRES, globe=Globe(*middle, east, A_DEGREE))


def _on(places: Places, degrees: bool, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if degrees:
        if not isinstance(places.globe, Globe):
            raise DataError(f"the nodes are in degrees, and the zones are not found there: {places.globe}")
        return places.globe.put(x, y)
    if places.way is None:
        raise DataError("the nodes have x and y, and nothing says in which coordinates the zones are")
    return places.way.put(x, y)


def _check_near(places: Places, x: np.ndarray, y: np.ndarray, file: str) -> None:
    """Refuse nodes in other coordinates than the zones: most of them would be far outside."""
    if places.x is None or places.y is None:
        return
    inside = np.ones(len(x), bool)
    for values, zones in ((x, places.x), (y, places.y)):
        known = [v for v in zones if v is not None]
        low, high = min(known), max(known)
        room = high - low or np.inf
        inside &= (values > low - room) & (values < high + room)
    if inside.sum() < len(x) / 2:
        raise DataError(
            f"the nodes of {file} are not where the zones are: give them lon and lat, or x and y as the zones have them"
        )
