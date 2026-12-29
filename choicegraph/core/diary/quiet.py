"""The quiet map that the app can lay under the zones: the water, the woods and parks, the roads and the names of places of one
region, few enough and pale enough that the colours of a result stay what its key says.

`get` cuts it once out of the open files of Overture Maps (docs.overturemaps.org), which are made from OpenStreetMap, and keeps it in
one file beside the project. After that nobody is asked for anything: the page draws the map itself (ui/static/quiet.js).

The files of a release hold the whole world, 150 GB, in Amazon's store. Each says at its end which part of the world it has, and has a
box for each of its rows, so a city is a hundred megabytes of reading. A release is deleted after two months or so: the newest is read.

The file is two lines of JSON, zipped: what it is (`About`), and what is drawn, all in whole numbers of 1 / FINE of a degree from the
south-west corner of its box, each point as its step from the one before:

    green, water   areas, each its rings (its outline and its holes)
    streams        lines
    roads          of each class in ROADS, its lines
    names          [name, 0 for a city to 2 for a suburb or a village, x, y], the most prominent first
"""

from __future__ import annotations

import functools
import gzip
import json
import math
import os
import re
import struct
import threading
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.error import URLError

import numpy as np
import polars as pl

from ...errors import DataError

FILE = Path(".choicegraph") / "quiet_map.json.gz"  # in the project's folder
CREDIT = "© OpenStreetMap contributors, Overture Maps Foundation"
STORE, REGION = "overturemaps-us-west-2", "us-west-2"
FINE = 100_000  # parts of a degree: a metre
BEYOND = 0.2  # of the region's longer side, how much more than the zones the map has on every side
LEAST = 0.05  # degrees: at least that much
STREETS = 100_000  # square kilometres: a larger region has no small streets on its map
STREAMS = 40_000  # nor small streams
MOST = 6_000_000  # and a still larger one can have no map

ROADS = (
    ("motorway", "trunk"),
    ("primary",),
    ("secondary", "tertiary"),
    ("residential", "unclassified", "living_street"),
)
LARGE, MIDDLE = 60, 30  # the prominence, of 100, from which a place is a city, and a town
_OPEN = ("park", "golf", "protected", "recreation")
_SMALL = ("pitch", "track", "playground")  # inside a park
_SMOOTH = 2.5  # how far a line may move, in parts of a degree as FINE has them
_SMOOTH_AREA = 6.0  # and the edge of an area
_SPECK = 15_000.0  # an area smaller than this, in square parts, is not drawn: 0.015 square kilometres
_NEAR = 20_000  # square kilometres: a larger region is seen from further away, so that its lines may move further
_SAME = 10_000  # two places of one name within a tenth of a degree are one
_APART = 50_000  # rows of a file between two that are read apart
_TAIL = 16_384  # bytes at the end of a file, which say where on the earth its rows are

Box = tuple[float, float, float, float]  # west, south, east, north, in degrees


@dataclass(frozen=True)
class About:
    """What a kept map is."""

    release: str  # of Overture Maps, such as 2026-12-16.0
    box: Box
    streets: bool  # whether it has the small ones
    credit: str = CREDIT


# ---------------------------------------------------------------------- the file that is kept
def kept(folders: Iterable[Path], box: Box) -> Path | None:
    """The map of this region in the first of the folders that has one: the project's own, then those of the projects it extends."""
    return next((file for folder in folders if (file := folder / FILE).is_file() and _covers(file, box)), None)


def about(file: Path) -> About:
    at = file.stat()
    return _about(file, at.st_mtime_ns, at.st_size)


@functools.lru_cache(maxsize=8)
def _about(file: Path, *stamp: int) -> About:
    try:
        with gzip.open(file, "rt", encoding="utf-8") as f:
            said = json.loads(f.readline())
        return About(said["release"], tuple(said["box"]), said["streets"], said["credit"])
    except (OSError, EOFError, ValueError, KeyError, TypeError) as exc:
        raise DataError(f"{file} is no map that choicegraph made; delete it, and get it again") from exc


def drawn(file: Path) -> str:
    """What there is to draw, as JSON."""
    try:
        with gzip.open(file, "rt", encoding="utf-8") as f:
            f.readline()
            return f.read()
    except (OSError, EOFError, ValueError) as exc:
        raise DataError(f"{file} can't be read ({exc}); delete it, and get it again") from exc


def _covers(file: Path, box: Box) -> bool:
    try:
        has = about(file).box
    except DataError:
        return False
    slack = 0.002  # degrees: the edge of the zones is not the same to the metre on every screen
    return (
        has[0] <= box[0] + slack and has[1] <= box[1] + slack and has[2] >= box[2] - slack and has[3] >= box[3] - slack
    )


# ---------------------------------------------------------------------- cutting it out
def around(box: Box) -> Box:
    """The box of the map for zones that lie in this one. Raises DataError where none can be made."""
    west, south, east, north = box
    if not (-180 <= west <= east <= 180 and -85 <= south <= north <= 85):
        raise DataError("the zones are not where a map of the earth has room for them")
    more = max(LEAST, BEYOND * max(east - west, north - south))
    out = max(-180.0, west - more), max(-85.0, south - more), min(180.0, east + more), min(85.0, north + more)
    if (size := _area(out)) > MOST:
        raise DataError(f"the region is too large for a map of its own: {size / 1e6:.0f} million square kilometres")
    return tuple(round(side, 5) for side in out)  # type: ignore[return-value]


def _area(box: Box) -> float:
    """In square kilometres."""
    west, south, east, north = box
    return (east - west) * (north - south) * 111.32**2 * math.cos(math.radians((south + north) / 2))


@dataclass(frozen=True)
class _Part:
    """One kind of thing that a map has."""

    says: str
    folder: str  # of the release
    rows: Callable[[float], pl.Expr]  # which of its rows, for a map of so many square kilometres
    columns: tuple[pl.Expr, ...]


def _of(column: str, *values: str) -> pl.Expr:
    return pl.col(column).is_in(values)


_SHAPE = pl.col("geometry")
_PARTS = {
    "names": _Part(
        "names of places",
        "theme=divisions/type=division",
        lambda _: _of("subtype", "locality", "macrohood") & _of("class", "hamlet").fill_null(False).not_(),
        (
            pl.col("names").struct.field("primary").alias("name"),
            pl.col("cartography").struct.field("prominence").fill_null(0),
            _SHAPE,
        ),
    ),
    "parks": _Part(
        "parks",
        "theme=base/type=land_use",
        lambda _: _of("subtype", *_OPEN) & ~_of("class", *_SMALL).fill_null(False),
        (_SHAPE,),
    ),
    "woods": _Part("woods", "theme=base/type=land", lambda _: _of("subtype", "forest"), (_SHAPE,)),
    "water": _Part(
        "water",
        "theme=base/type=water",
        lambda size: (
            ~_of("subtype", "human_made", "wastewater")
            & (pl.lit(size <= STREAMS) | _of("class", "stream").fill_null(False).not_())
        ),
        (_SHAPE,),
    ),
    "roads": _Part(
        "roads",
        "theme=transportation/type=segment",
        lambda size: _of("class", *(name for kind in ROADS[: 4 if size <= STREETS else 3] for name in kind)),
        (pl.col("class"), _SHAPE),
    ),
}


class Stopped(Exception):
    """Somebody no longer wants it."""


def get(box: Box, file: Path, told: Callable[[int, int], None], stop: threading.Event) -> None:
    """Cut the map for zones in this box out of the newest release, and keep it in `file`, whole or not at all. told: called with
    how many parts are here, and of how many. Raises DataError when Overture's files can't be read, and Stopped."""
    box = around(box)
    failed = threading.Event()
    told(0, len(_PARTS))
    try:
        release = _newest()
        rows: dict[str, pl.DataFrame] = {}
        with ThreadPoolExecutor(len(_PARTS)) as pool:
            asked = {
                name: pool.submit(_read, release, part, box, lambda: stop.is_set() or failed.is_set())
                for name, part in _PARTS.items()
            }
            try:
                for name, answer in sorted(asked.items(), key=lambda one: one[0] == "roads"):  # they take the longest
                    rows[name] = answer.result()
                    told(len(rows), len(_PARTS))
            except BaseException:
                failed.set()  # the others need not go on
                raise
    except (OSError, URLError, TimeoutError, pl.exceptions.PolarsError) as exc:
        said = str(exc).strip().splitlines()
        raise DataError(f"the files of Overture Maps can't be read: {said[0] if said else type(exc).__name__}") from exc
    text = json.dumps(_layers(rows, box), ensure_ascii=False, separators=(",", ":"))
    if stop.is_set():
        raise Stopped
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_name(f"{file.name}.{os.getpid()}.part")
    try:
        with gzip.open(part, "wt", encoding="utf-8", compresslevel=6) as f:
            f.write(json.dumps(asdict(About(release, box, _area(box) <= STREETS)), ensure_ascii=False) + "\n")
            f.write(text)
        part.replace(file)
    finally:
        part.unlink(missing_ok=True)


# ---------------------------------------------------------------------- Overture's files
def _ask(query: str, **headers: str) -> bytes:
    ask = urllib.request.Request(
        f"https://{STORE}.s3.{REGION}.amazonaws.com/{query}", headers={"User-Agent": "choicegraph", **headers}
    )
    with urllib.request.urlopen(ask, timeout=60) as answer:
        return answer.read()


def _newest() -> str:
    found = re.findall(r"<Prefix>release/([^/<]+)/</Prefix>", _ask("?list-type=2&prefix=release/&delimiter=/").decode())
    if not found:
        raise DataError("Overture Maps has no release where choicegraph looks for one")
    return max(found)


def _files(release: str, folder: str) -> list[str]:
    return re.findall(r"<Key>([^<]+\.parquet)</Key>", _ask(f"?list-type=2&prefix=release/{release}/{folder}/").decode())


def _tail(key: str) -> bytes:
    return _ask(key, Range=f"bytes=-{_TAIL}")


def _scan(key: str) -> pl.LazyFrame:
    anonymous = {"aws_region": REGION, "aws_skip_signature": "true"}
    return pl.scan_parquet(
        f"s3://{STORE}/{key}", storage_options=anonymous, hive_partitioning=False, row_index_name="row"
    )


def _touches(key: str, box: Box) -> bool:
    """Whether a file has rows of this part of the world, by what stands at its end; so it seems when that does not say."""
    said = re.search(rb'"bbox"\s*:\s*\[([-0-9.eE+, ]+)\]', _tail(key))
    west, south, east, north = (
        map(float, said[1].split(b",")) if said and said[1].count(b",") == 3 else (-180, -90, 180, 90)
    )
    return west < box[2] and east > box[0] and south < box[3] and north > box[1]


def _read(release: str, part: _Part, box: Box, over: Callable[[], bool]) -> pl.DataFrame:
    """The rows of one part that lie in the box. The boxes of the rows are read first, as they are small, and then only the stretches
    of a file that have such rows."""
    files = _files(release, part.folder)
    if not files:
        raise DataError(f"release {release} of Overture Maps has no {part.says} where choicegraph looks for them")
    with ThreadPoolExecutor(16) as pool:
        files = [key for key, has in zip(files, pool.map(lambda key: _touches(key, box), files)) if has]
    side = pl.col("bbox").struct
    inside = (side.field("xmin") < box[2]) & (side.field("xmax") > box[0])
    inside &= (side.field("ymin") < box[3]) & (side.field("ymax") > box[1])
    out = []
    for key in files:
        if over():
            raise Stopped
        at = _scan(key).filter(inside).select("row").collect(engine="streaming")["row"].cast(pl.Int64).sort().to_numpy()
        breaks = np.flatnonzero(np.diff(at) > _APART) + 1
        for some in np.split(at, breaks) if len(at) else ():
            if over():
                raise Stopped
            stretch = _scan(key).slice(int(some[0]), int(some[-1] - some[0]) + 1)
            out.append(stretch.filter(inside, part.rows(_area(box))).select(part.columns).collect(engine="streaming"))
    return pl.concat(out) if out else pl.DataFrame(schema=["class", "name", "geometry"])


# ---------------------------------------------------------------------- what is drawn
def _layers(rows: dict[str, pl.DataFrame], box: Box) -> dict:
    coarse = max(1.0, math.sqrt(_area(box) / _NEAR))
    green = [area for name in ("woods", "parks") for area in _areas(_shapes(rows[name]), box, coarse)]
    wet, roads = _shapes(rows["water"]), rows["roads"]
    return {
        "green": green,
        "water": _areas(wet, box, coarse),
        "streams": _lines([line for kind, line in _flat(wet) if kind == 2], box, coarse),
        "roads": [
            _lines([line for _, line in _flat(_shapes(roads.filter(_of("class", *kind))))], box, coarse)
            if roads.height
            else []
            for kind in ROADS
        ],
        "names": _names(rows["names"], box),
    }


def _names(rows: pl.DataFrame, box: Box) -> list[list]:
    """The places, but for one of the same name near a more prominent one: a suburb is often there twice, as two kinds of thing."""
    out, there = [], dict[str, list[tuple[int, int]]]()
    for name, prominence, shape in (
        rows.sort("prominence", "name", descending=[True, False]).iter_rows() if rows.height else ()
    ):
        if not name:
            continue
        x, y = _told(_on_grid(_of_wkb(shape)[0][1][0][:1], box))
        its = there.setdefault(name, [])
        if all(math.hypot(x - u, y - w) > _SAME for u, w in its):
            its.append((x, y))
            out.append([name, 0 if prominence >= LARGE else 1 if prominence >= MIDDLE else 2, x, y])
    return out


Shape = list[
    tuple[int, list[np.ndarray]]
]  # its parts: 1 for a point, 2 for a line and 3 for an area, and the lines of each


def _shapes(rows: pl.DataFrame) -> list[Shape]:
    return [_of_wkb(shape) for shape in rows["geometry"] if shape is not None] if rows.height else []


def _flat(shapes: list[Shape]) -> list[tuple[int, np.ndarray]]:
    return [(kind, line) for shape in shapes for kind, lines in shape for line in lines]


def _of_wkb(data: bytes, at: int = 0) -> Shape:
    return _part_of(data, at)[0]


def _part_of(data: bytes, at: int) -> tuple[Shape, int]:
    order = "<" if data[at] else ">"
    kind, at = struct.unpack_from(f"{order}I", data, at + 1)[0], at + 5
    flat = kind & 0xFF if kind > 0xFFFF else kind % 1000
    wide = 2 + (kind >> 31 & 1) + (kind >> 30 & 1) if kind > 0xFFFF else (2, 3, 3, 4)[kind // 1000]

    def points(count: int, at: int) -> tuple[np.ndarray, int]:
        line = np.frombuffer(data, f"{order}f8", count * wide, at).reshape(count, wide)[:, :2]
        return line, at + 8 * count * wide

    if flat == 1:
        line, at = points(1, at)
        return [(1, [line])], at
    count, at = struct.unpack_from(f"{order}I", data, at)[0], at + 4
    if flat == 2:
        line, at = points(count, at)
        return [(2, [line])], at
    if flat == 3:
        rings = []
        for _ in range(count):
            line, at = points(struct.unpack_from(f"{order}I", data, at)[0], at + 4)
            rings.append(line)
        return [(3, rings)], at
    out: Shape = []
    for _ in range(count):
        more, at = _part_of(data, at)
        out += more
    return out, at


def _areas(shapes: list[Shape], box: Box, coarse: float) -> list[list[list[int]]]:
    """The areas that one can see, each its rings, cut at the box."""
    speck = _SPECK * coarse**2
    areas = [_cut(rings, box) for shape in shapes for kind, rings in shape if kind == 3]
    areas = [rings for rings in areas if rings and _size(rings[0]) >= speck]
    whole = _smooth([ring for rings in areas for ring in rings], _SMOOTH_AREA * coarse)
    out, at = [], 0
    for rings in areas:
        its, at = whole[at : at + len(rings)], at + len(rings)
        seen = [ring for ring in its if len(ring) > 3 and _size(ring) >= speck / 4]
        if seen:
            out.append([_told(ring) for ring in seen])
    return out


def _lines(lines: list[np.ndarray], box: Box, coarse: float) -> list[list[int]]:
    return [_told(line) for line in _smooth([_on_grid(line, box) for line in lines], _SMOOTH * coarse) if len(line) > 1]


def _on_grid(line: np.ndarray, box: Box) -> np.ndarray:
    return (line - box[:2]) * FINE


def _told(line: np.ndarray) -> list[int]:
    """The first point, and each other one as its step from the one before."""
    return np.diff(np.rint(line).astype(np.int64), axis=0, prepend=0).ravel().tolist()


def _size(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return abs(float(x[:-1] @ y[1:] - x[1:] @ y[:-1])) / 2


def _cut(rings: list[np.ndarray], box: Box) -> list[np.ndarray]:
    """The rings on the grid, and no further than the box: a sea may go round half the earth."""
    far = (box[2] - box[0]) * FINE, (box[3] - box[1]) * FINE
    out = []
    for ring in rings:
        line = _on_grid(ring, box)
        for axis in (0, 1):
            for edge, sign in ((0.0, 1), (far[axis], -1)):
                line = _cut_at(line, axis, edge, sign)
        if len(line) > 3:
            out.append(line)
        elif not out:
            return []  # its outline is outside
    return out


def _cut_at(ring: np.ndarray, axis: int, edge: float, sign: int) -> np.ndarray:
    """What of a closed ring lies on one side of a line, closed along it (Sutherland and Hodgman)."""
    past = (ring[:, axis] - edge) * sign
    if not len(ring) or past.min() >= 0:
        return ring
    if past.max() < 0:
        return ring[:0]
    here, then, a, b = ring[:-1], ring[1:], past[:-1], past[1:]
    crosses = (a < 0) != (b < 0)
    share = np.divide(a, a - b, out=np.zeros_like(a), where=crosses)[:, None]
    both = np.stack([here + (then - here) * share, then], axis=1).reshape(
        -1, 2
    )  # where a side crosses the line, and its end
    line = both[np.stack([crosses, b >= 0], axis=1).ravel()]
    return np.concatenate([line, line[:1]])


def _smooth(lines: Sequence[np.ndarray], off: float) -> list[np.ndarray]:
    """The lines without the points that lie less than `off` from the line without them (Douglas and Peucker), all at once. The
    ends of a line stay; those of a ring are one point."""
    if not lines:
        return []
    points, size = np.concatenate(lines), np.array([len(line) for line in lines])
    first = np.cumsum(size) - size
    stays = np.zeros(len(points), bool)
    stays[first], stays[first + size - 1] = True, True
    left, right = first, first + size - 1
    while True:
        between = right - left - 1
        left, right, between = left[between > 0], right[between > 0], between[between > 0]
        if not len(left):
            return np.split(points[stays], np.cumsum(np.add.reduceat(stays, first, dtype=np.int64))[:-1])
        start = np.cumsum(between) - between
        line = np.repeat(np.arange(len(left)), between)
        here = left[line] + 1 + np.arange(len(line)) - start[line]
        way, to = (points[right] - points[left])[line], points[here] - points[left][line]
        long = np.maximum((way**2).sum(axis=1), 1e-9)
        along = np.clip((to * way).sum(axis=1) / long, 0, 1)
        away = ((to - way * along[:, None]) ** 2).sum(axis=1)
        furthest = np.maximum.reduceat(away, start)
        at = np.flatnonzero(away == furthest[line])
        middle = here[at[np.diff(line[at], prepend=-1) > 0]]
        bends = furthest > off**2
        left, middle, right = left[bends], middle[bends], right[bends]
        stays[middle] = True
        left, right = np.append(left, middle), np.append(middle, right)
