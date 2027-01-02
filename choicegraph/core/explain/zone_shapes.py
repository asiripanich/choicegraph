"""The shapes of the zones, from the file that `map:` of project.yaml names (core.settings.zone_map), as a map draws them:
flat, in whole numbers around 0, 0, and with no more points than one can see.

In such a file two neighbours have the same points along their border. They must have the same ones on the map too, or gaps and
overlaps show between them, so a border is made simpler once for both, as TopoJSON does it. The points go on a grid first, where
a place has one number, its spot. A border ends at a corner: a spot that does not lie between the same two others in every ring
that has it. Which points of a border may go is then worked out from that border alone, and comes out the same from both ends.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from ...errors import ChoicegraphError, DataError
from ..settings import zone_files
from ..settings.zone_files import System, ZoneFile
from ..settings.zone_map import KEY, ZoneMap, lacks, unnamed
from .zone_names import A_DEGREE, METRES, Globe, Larger, Places, Way

# How far a line may move: the width of the region over WIDE, half a pixel when all of it is in a large window, and near a small
# zone its width over NARROW. When more than MOST points are left (1.4 MB of JSON), all lines may move further.
WIDE, NARROW, MOST = 2000, 100, 100_000
LOST = 0.1  # of its area that a zone may win or lose; one that would gets more of its points back
FINE = 10_000  # whole numbers across a flat map at least: one in kilometres is drawn in metres or less
ROWS = 15  # lines across a zone, to look for its widest stretch


@dataclass(frozen=True)
class Shapes:
    rings: list[list[list[int]] | None]  # of each zone asked for: its outlines and holes, [x0, y0, x1, y1, ...]
    x: np.ndarray  # a point inside each zone; nan for one that the file does not have
    y: np.ndarray
    unit: str  # metres; "": the file is flat, and does not say
    globe: Globe | str  # where on the earth 0, 0 is, or why that is not known
    way: Way


def onto(places: Places, given: ZoneMap | None, key: str, within: Sequence[int | None] | None = None) -> Places:
    """The zones with their shapes, each with its point inside its own shape. One that the file does not have keeps the point
    it has. When the file is not there or does not fit, the zones come back as they are, and `why` says it. key: of the
    zones table. within: where the shapes are of larger zones (`of:`), the one of each zone; None: the run has no such column."""
    if given is None or not given.places or not places.ids:
        return places
    if given.of:
        return _by_larger(places, given, given.of, within)
    try:
        if not given.file.is_file():
            raise DataError(f"{given.file} is not there, which {KEY}: in project.yaml names")
        found = read(given.file, given.id, key, places.ids, given.layer)
    except (ChoicegraphError, OSError) as exc:
        return replace(places, why=f"the zones have no shapes: {exc}")
    x, y = ([None if math.isnan(v) else v for v in values.tolist()] for values in _beside(found, places))
    gone = [id for id, at in zip(places.ids, x) if at is None]
    why = f"not every zone is on the map: {given.file} has no shape for {len(gone)} of them ({_some(gone)})"
    return replace(
        places,
        x=x,
        y=y,
        unit=found.unit,
        shapes=found.rings,
        credit=given.credit,
        why=why if gone else "",
        globe=found.globe,
        way=found.way,
    )


def _by_larger(places: Places, given: ZoneMap, column: str, within: Sequence[int | None] | None) -> Places:
    """The zones, each at the point of the larger zone that it is in."""
    if within is None:
        return replace(
            places,
            why=f"the zones have no shapes: the run's zones have no whole numbers in a column {column}, which {KEY}: names",
        )
    number = {large: k for k, large in enumerate(sorted({v for v in within if v is not None}))}
    larger = Larger(column, list(number), [-1 if v is None else number[v] for v in within])
    drawn = onto(Places(larger.ids), replace(given, of=None), column)
    if drawn.shapes is None or drawn.x is None or drawn.y is None:
        return replace(places, why=drawn.why)
    first = {k: i for i, k in reversed(list(enumerate(larger.of)))}
    return replace(
        drawn,
        ids=places.ids,
        names=places.names,
        x=[None if k < 0 else drawn.x[k] for k in larger.of],
        y=[None if k < 0 else drawn.y[k] for k in larger.of],
        shapes=[drawn.shapes[k] if k >= 0 and first[k] == i else None for i, k in enumerate(larger.of)],
        larger=larger,
        why=drawn.why.replace("not every zone", f"not every {column}"),
    )


def read(file: Path, name: str | None, key: str, ids: Sequence[int], layer: str | None = None) -> Shapes:
    """The shapes of these zones, read once for as long as the file stays the same. name: the property with the zone's number;
    None: the one named `key`, else the feature's own id. layer: of a GeoPackage."""
    stats = [part.stat() for part in zone_files.parts(file) if part.is_file()]
    return _read(file, tuple((at.st_size, at.st_mtime_ns) for at in stats), layer, name, key, tuple(ids))


def _beside(found: Shapes, places: Places) -> tuple[np.ndarray, np.ndarray]:
    """A point for each zone: the one in its shape, else its own in `places`. Those may be on another map, so they are moved,
    turned and scaled the way that brings the other zones' points closest to their shapes."""
    here = np.column_stack([found.x, found.y])
    if places.x is None or places.y is None or not np.isnan(here).any():
        return found.x, found.y
    own = np.column_stack([np.array(places.x, float), np.array(places.y, float), np.ones(len(here))])
    both = ~np.isnan(np.hstack([here, own])).any(axis=1)
    if both.sum() > 3:  # three always fit
        to = here[both]
        way = np.linalg.lstsq(own[both], to, rcond=None)[0]
        off, spread = ((own[both] @ way - to) ** 2).sum(), ((to - to.mean(axis=0)) ** 2).sum()
        if off < spread / 10:  # else they are the points of something else
            here = np.where(np.isnan(here), own @ way, here)
    return here[:, 0], here[:, 1]


# ---------------------------------------------------------------------- the file
@functools.lru_cache(maxsize=4)
def _read(
    file: Path, stamp: tuple[tuple[int, int], ...], layer: str | None, name: str | None, key: str, ids: tuple[int, ...]
) -> Shapes:
    given = zone_files.read(file, layer)
    try:
        lines, zone, sign = _lines(file, given, name, key, ids)
        points = np.concatenate([_points(line) for line in lines])
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ChoicegraphError):
            raise
        points = np.empty(0)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise DataError(f"{file} is no {given.kind} of zones: the coordinates of a shape are not pairs of numbers")
    x, y, unit, globe, way = _flat(points[:, 0], points[:, 1], given.system)
    ends = np.cumsum([0, *map(len, lines)])
    rings = _Rings(np.rint(x).astype(np.int64), np.rint(y).astype(np.int64), ends, np.array(zone), np.array(sign))
    # a zone too small for the grid has no shape, and is where its points are
    of = np.repeat(rings.zone, np.diff(ends))
    with np.errstate(invalid="ignore"):
        x, y = (np.bincount(of, v, len(ids)) / np.bincount(of, minlength=len(ids)) for v in (x, y))
    rings = _simpler(rings.tidy(), len(ids))
    has = np.bincount(rings.zone, minlength=len(ids)) > 0
    x[has], y[has] = (v[has] for v in _insides(rings, len(ids)))
    middle = round(np.nanmean(x)), round(np.nanmean(y))
    if isinstance(globe, Globe):
        globe = replace(globe, lon=middle[0] / globe.east, lat=middle[1] / globe.north)
    way = replace(way, x=middle[0], y=middle[1])
    return Shapes(_lists(rings, middle, len(ids)), np.rint(x) - middle[0], np.rint(y) - middle[1], unit, globe, way)


def _points(line: Any) -> np.ndarray:
    """The x and y of a line's points, which may have a height too."""
    return line if isinstance(line, np.ndarray) else np.array([point[:2] for point in line], dtype=float)


def _lines(
    file: Path, given: ZoneFile, name: str | None, key: str, ids: Sequence[int]
) -> tuple[list, list[int], list[int]]:
    """The outlines and holes of these zones as the file has them, the place of each one's zone in `ids`, and 1 for an outline
    and -1 for a hole."""
    has = given.columns
    place: dict[int | None, int] = {id: i for i, id in enumerate(ids)}
    if (name or key) in has:
        name = name or key
        numbers = list(has[name])
    elif given.ids is not None and (name == "id" or (name is None and (0 in place or not _counted(given.ids)))):
        name, numbers = "id", list(given.ids)
    elif name:
        raise DataError(lacks(str(file), name, has))
    else:  # half the zones may do, as a file can be of a part of the region, and numbers of something else hit a few by chance
        numbers_of = ((p, set(map(_number, values))) for p, values in has.items())
        holds = next((p for p, numbers in numbers_of if 2 * len(numbers & place.keys()) >= len(place)), None)
        raise DataError(unnamed(str(file), key, has, holds))
    lines, zone, sign = [], [], []
    for shape, number in enumerate(numbers):
        i = place.get(_number(number))
        if i is None:
            continue
        for line, its in given.rings(shape):
            if len(line) > 2:
                lines.append(line)
                zone.append(i)
                sign.append(its)
    if not lines:
        if any(_number(number) in place for number in numbers):
            raise DataError(f"{file} has no areas: a zone is a Polygon or a MultiPolygon")
        raise DataError(
            f"{file} has none of the zones: its {name} is {_some(numbers)}, and the zones are {_some(list(ids))}"
        )
    return lines, zone, sign


def _counted(ids: Sequence) -> bool:
    """Whether the shapes' own ids only count them from 0, as the to_json of GeoPandas writes. They are zones only where there
    is a zone 0."""
    return all(_number(id) == i for i, id in enumerate(ids))


def _number(value: Any) -> int | None:
    """A zone's number, which files write as 12, 12.0, "12" or "0012"."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None


def _some(values: list) -> str:
    return ", ".join(map(str, values[:3])) + (", ..." if len(values) > 3 else "")


def _flat(x: np.ndarray, y: np.ndarray, system: System | None) -> tuple[np.ndarray, np.ndarray, str, Globe | str, Way]:
    """The points in metres, when the file says how long its unit is, or when they are in degrees, as GeoJSON has them; else as
    they are, or times 10, 100, ...; with the unit, and the way from the file's coordinates to these. Where the points can be
    found on the earth they are drawn from their degrees, so that all maps lie on the streets in one way."""
    by = None
    if system is not None and not system.degrees:
        round_ = zone_files.to_degrees(system, x, y)
        if isinstance(round_, str):
            return x * system.metres, y * system.metres, METRES, round_, Way(system.metres, system.metres)
        (x, y), by = round_, system
    if np.abs(x).max() <= 180 and np.abs(y).max() <= 90:
        east = A_DEGREE * math.cos(math.radians((y.min() + y.max()) / 2))
        return x * east, y * A_DEGREE, METRES, Globe(0, 0, east, A_DEGREE), Way(east, A_DEGREE, system=by)
    wide = max(np.ptp(x), np.ptp(y))
    times = 10 ** max(0, math.ceil(math.log10(FINE / wide))) if wide else 1
    return x * times, y * times, "", Places.globe, Way(times, times)


# ---------------------------------------------------------------------- the rings
@dataclass(frozen=True)
class _Rings:
    """The outlines and holes of all the zones, one after another. None says its first point again at its end."""

    x: np.ndarray  # whole numbers
    y: np.ndarray
    first: np.ndarray  # where each ring begins in x and y, and at the end where the last one ends
    zone: np.ndarray  # the place of each ring's zone
    sign: np.ndarray  # of each ring: 1 for an outline, -1 for a hole

    @functools.cached_property
    def ring(self) -> np.ndarray:
        """The ring of each point."""
        return np.repeat(np.arange(len(self.zone)), np.diff(self.first))

    @functools.cached_property
    def then(self) -> np.ndarray:
        """The next point of the ring, for each point."""
        then = np.arange(1, len(self.x) + 1)
        then[self.first[1:] - 1] = self.first[:-1]
        return then

    @functools.cached_property
    def turns(self) -> np.ndarray:
        """For each point, twice the area between 0, 0 and the line to the next: they add up to the ring's, below zero for one
        that goes with the clock."""
        return self.x * self.y[self.then] - self.x[self.then] * self.y

    def areas(self, n: int) -> np.ndarray:
        """The area of each of n zones."""
        return np.bincount(self.zone, np.abs(np.add.reduceat(self.turns, self.first[:-1])) * self.sign / 2, n)

    def only(self, points: np.ndarray) -> _Rings:
        """With these points alone, and without the rings that have no area then."""
        count = np.add.reduceat(points, self.first[:-1], dtype=np.intp)
        big = count > 2
        points = points & big[self.ring]
        out = _Rings(self.x[points], self.y[points], np.cumsum([0, *count[big]]), self.zone[big], self.sign[big])
        flat = np.add.reduceat(out.turns, out.first[:-1]) == 0 if len(out.x) else np.zeros(0, bool)
        return out.only(~flat[out.ring]) if flat.any() else out

    def tidy(self) -> _Rings:
        """Without points that come twice in a row, as the first does in GeoJSON."""
        return self.only((self.x != self.x[self.then]) | (self.y != self.y[self.then]))


def _simpler(rings: _Rings, n: int) -> _Rings:
    """The rings of n zones without the points that one would not miss."""
    if not len(rings.x):
        return rings
    tall = int(np.ptp(rings.y)) + 1
    _, spot = np.unique((rings.x - rings.x.min()) * tall + rings.y - rings.y.min(), return_inverse=True)
    corner = _corners(rings, spot)
    counts, stays = _weights(rings, spot, corner), corner[spot]
    zone, area = rings.zone[rings.ring], rings.areas(n)
    may = np.full(len(corner), math.sqrt(area.sum()) / WIDE)  # how far a line may move, by spot
    np.minimum.at(may, spot, np.sqrt(area)[zone] / NARROW)
    more = np.sort((counts / np.maximum(may[spot], 1e-9))[~stays])[::-1]
    room = MOST - int(stays.sum())
    if len(more) > max(room, 0) and more[max(room, 0)] > 1:
        may *= more[max(room, 0)]
    out = rings.only(stays | (counts > may[spot]))
    for _ in range(12):
        lost = np.abs(out.areas(n) - area) > LOST * area
        if not lost.any():
            break
        may[np.unique(spot[lost[zone]])] /= 4  # for its neighbours too, as they share these spots
        out = rings.only(stays | (counts > may[spot]))
    return out.tidy()  # where a line came back to a corner that it went out from


def _corners(rings: _Rings, spot: np.ndarray) -> np.ndarray:
    """Whether each spot is a corner, where borders begin and end."""
    before = np.empty_like(rings.then)
    before[rings.then] = np.arange(len(before))
    low, high = np.minimum(spot[before], spot[rings.then]), np.maximum(spot[before], spot[rings.then])
    one = np.empty(spot.max() + 1, np.int64)  # any point of each spot, to hold the others against
    one[spot] = np.arange(len(spot))
    corner = np.zeros(len(one), bool)
    corner[spot[(low != low[one[spot]]) | (high != high[one[spot]])]] = True
    # an island, or a zone inside another, has none: any point will do, as it is then one of the hole around the zone too
    none = ~np.logical_or.reduceat(corner[spot], rings.first[:-1])
    corner[spot[rings.first[:-1][none]]] = True
    return corner


def _weights(rings: _Rings, spot: np.ndarray, corner: np.ndarray) -> np.ndarray:
    """What each point counts for: how far the line of its border would move without it, by the rule of Douglas and Peucker. From
    the straight line between two corners the point that is furthest away counts most, then the furthest from the two lines by way
    of that one, and so on. No point counts more than the one that it was found after."""
    # each ring from its first corner round to that corner again
    size = np.diff(rings.first)
    at = np.flatnonzero(corner[spot])
    lead = at[np.searchsorted(at, rings.first[:-1])] - rings.first[:-1]
    ring = np.repeat(np.arange(len(size)), size + 1)
    step = np.arange(len(ring)) - (rings.first[:-1] + np.arange(len(size)))[ring]
    path = rings.first[:-1][ring] + (lead[ring] + step) % size[ring]
    x, y, name = rings.x[path], rings.y[path], spot[path]

    counts = np.zeros(len(rings.x))
    ends = np.flatnonzero(corner[name])
    left, right, most = ends[:-1], ends[1:], np.full(len(ends) - 1, np.inf)
    while True:
        between = right - left - 1
        on = (between > 0) & (most > 0)
        left, right, most, between = left[on], right[on], most[on], between[on]
        if not len(left):
            return counts
        start = np.cumsum(between) - between
        line = np.repeat(np.arange(len(left)), between)
        here = left[line] + 1 + np.arange(len(line)) - start[line]
        dx, dy = (x[right] - x[left])[line], (y[right] - y[left])[line]
        away = _away(x[here] - x[left][line], y[here] - y[left][line], dx, dy)
        furthest = np.maximum.reduceat(away, start)
        tied = np.flatnonzero(away == furthest[line])
        tied = tied[np.lexsort((name[here[tied]], line[tied]))]  # of two as far away the lower spot, from either end
        middle = here[tied[np.diff(line[tied], prepend=-1) > 0]]
        most = np.minimum(most, furthest)
        counts[path[middle]] = most
        left, right, most = np.append(left, middle), np.append(middle, right), np.append(most, most)


def _away(px: np.ndarray, py: np.ndarray, dx: np.ndarray, dy: np.ndarray) -> np.ndarray:
    """How far points are from a line. px, py: from the line's one end to the point; dx, dy: to its other end. These are whole
    numbers, so that it comes out the same from both ends."""
    long, along, beside = dx * dx + dy * dy, px * dx + py * dy, (px * dy - py * dx).astype(float)
    off_line = beside**2 / np.maximum(long, 1)
    off_end = np.where(along <= 0, px**2 + py**2, (px - dx) ** 2 + (py - dy) ** 2)
    return np.sqrt(np.where((along <= 0) | (along >= long), off_end, off_line))


# ---------------------------------------------------------------------- the points
def _insides(rings: _Rings, n: int) -> tuple[np.ndarray, np.ndarray]:
    """A point inside each of n zones: the middle of its area where that is inside, else that of the widest stretch across it."""
    zone, then = rings.zone[rings.ring], rings.then
    whole = np.sign(np.add.reduceat(rings.turns, rings.first[:-1])) * rings.sign
    turns = rings.turns * whole[rings.ring]
    with np.errstate(invalid="ignore"):
        area = 3 * np.bincount(zone, turns, n)
        x, y = (np.rint(np.bincount(zone, (v + v[then]) * turns, n) / area) for v in (rings.x, rings.y))
    # inside: the line from the point to the east crosses the outline an odd number of times
    height, y0, y1 = y[zone], rings.y, rings.y[then]
    cross = np.flatnonzero((y0 > height) != (y1 > height))
    at = _crossings(rings, cross, height[cross])
    inside = np.bincount(zone[cross], at > x[zone[cross]], n) % 2 == 1
    for i in np.flatnonzero(~inside & (np.bincount(zone, minlength=n) > 0)):
        x[i], y[i] = _widest(rings, np.flatnonzero(zone == i))
    return x, y


def _crossings(rings: _Rings, lines: np.ndarray, height: Any) -> np.ndarray:
    """Where the lines from these points to the next ones are at a height."""
    x, y, then = rings.x, rings.y, rings.then[lines]
    return x[lines] + (height - y[lines]) * (x[then] - x[lines]) / (y[then] - y[lines])


def _widest(rings: _Rings, points: np.ndarray) -> tuple[float, float]:
    """The middle of the widest stretch across a zone, along ROWS lines from west to east. points: the zone's."""
    best = 0.0, float(rings.x[points[0]]), float(rings.y[points[0]])
    y0, y1 = rings.y[points], rings.y[rings.then[points]]
    for height in np.linspace(y0.min(), y0.max(), ROWS + 2)[1:-1].tolist():
        at = np.sort(_crossings(rings, points[(y0 > height) != (y1 > height)], height)).tolist()
        best = max(best, *((end - start, (start + end) / 2, height) for start, end in zip(at[::2], at[1::2])), best)
    return best[1], best[2]


def _lists(rings: _Rings, middle: tuple[int, int], n: int) -> list[list[list[int]] | None]:
    points = np.column_stack([rings.x - middle[0], rings.y - middle[1]]).ravel().tolist()
    out: list[list[list[int]] | None] = [None] * n
    ends = (2 * rings.first).tolist()
    for i, start, end in zip(rings.zone.tolist(), ends, ends[1:]):
        out[i] = [*(out[i] or []), points[start:end]]
    return out
