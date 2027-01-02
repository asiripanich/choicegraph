"""The file that `map:` of project.yaml names, in any of the formats that zones come in:

    GeoJSON      .geojson, .json
    shapefile    .shp, with its .dbf beside it (the columns) and its .prj (the coordinate system)
    GeoPackage   .gpkg, one layer of it
    GeoParquet   .parquet, .geoparquet

`read` gives all that such a file says of its shapes, and `look` what check wants to know, from the first part of a file. No GIS
library is needed: a GeoPackage is an SQLite file, a GeoParquet file one that Polars reads, and both keep a shape in the same few bytes (WKB).

Shapes stay in the coordinates that the file has, as a map is flat: what counts of a coordinate system is whether it is in
degrees, and else how long its unit is. Only the streets under a map ask for more: `to_degrees` says where on the earth a flat
map is, with pyproj where that is installed.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import struct
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ..._closest_name import near
from ...errors import DataError
from ...machine.memory import no_garbage_collection

LAYER = "layer"  # the key of map: that names the layer of a GeoPackage
EARTH = 6_378_137.0  # metres from the middle of the earth to the equator, as the map of web pages has it
_LOOK = 1_000_000  # characters of a GeoJSON file that `look` reads
_AREAS = (
    "POLYGON",
    "MULTIPOLYGON",
    "GEOMETRY",
    "GEOMETRYCOLLECTION",
)  # what a layer of a GeoPackage says that it holds

Ring = tuple[Any, int]  # its points, [[x, y], ...], and 1 for an outline or -1 for a hole


@dataclass(frozen=True)
class System:
    """What a map needs to know of a coordinate system."""

    degrees: bool = False
    metres: float = 1.0  # in a unit of a flat map
    web: bool = False  # the flat map of web pages, on which everything is too large, more so away from the equator
    said: str = field(default="", compare=False, repr=False)  # all that the file says of it, for `to_degrees`


@dataclass(frozen=True)
class ZoneFile:
    kind: str  # what the format is called
    columns: Mapping[str, Sequence]  # each property, or column: its value for each shape
    rings: Callable[[int], list[Ring]]  # the outlines and holes of a shape; none for one that is no area
    ids: Sequence | None = None  # the shapes' own ids, which GeoJSON may have beside the properties
    system: System | None = None  # None: the file does not say


@dataclass(frozen=True)
class Look:
    names: list[str] | None  # of the properties; None: not seen in the part that was read
    numbered: bool | None = False  # whether the shapes have ids of their own; None: not seen
    without: str = ""  # why the coordinate system is not known, when the file should say it


def read(file: Path, layer: str | None = None) -> ZoneFile:
    return _format(file).read(file, layer)


def look(file: Path, layer: str | None = None) -> Look:
    return _format(file).look(file, layer)


def parts(file: Path) -> list[Path]:
    """The file, and those that belong to it: a shapefile is several."""
    return [file, *(_beside(file, suffix) for suffix in (".dbf", ".prj"))] if _suffix(file) == ".shp" else [file]


def _suffix(file: Path) -> str:
    return file.suffix.lower()


def _beside(file: Path, suffix: str) -> Path:
    """zones.dbf of zones.shp, or ZONES.DBF of ZONES.SHP."""
    capital = file.with_suffix(suffix.upper())
    return capital if capital.is_file() and not file.with_suffix(suffix).is_file() else file.with_suffix(suffix)


# ---------------------------------------------------------------------- GeoJSON
def _read_geojson(file: Path, layer: str | None) -> ZoneFile:
    with no_garbage_collection():
        features = _features(file)
    said = [p if isinstance(p := feature.get("properties"), dict) else {} for feature in features]
    names = dict.fromkeys(name for properties in said for name in properties)
    ids = [feature.get("id") for feature in features]
    return ZoneFile(
        "GeoJSON",
        {name: [properties.get(name) for properties in said] for name in names},
        lambda i: _of_geometry(features[i].get("geometry")),
        ids if any(id is not None for id in ids) else None,
    )


def _features(file: Path) -> list[dict]:
    try:
        raw = json.loads(file.read_bytes())
    except (ValueError, RecursionError):
        raise DataError(f"{file} is no GeoJSON file") from None
    features = raw.get("features") if isinstance(raw, dict) else None
    if not isinstance(features, list) or not all(isinstance(feature, dict) for feature in features):
        kind = raw.get("type") if isinstance(raw, dict) else type(raw).__name__
        raise DataError(f"{file} is no GeoJSON of zones: it is a {kind}, and a FeatureCollection is needed")
    return features


def _of_geometry(geometry: Any) -> list[Ring]:
    """Of a polygon first its outline and then its holes."""
    kind = geometry.get("type") if isinstance(geometry, dict) else None
    if kind not in ("Polygon", "MultiPolygon"):
        return []
    found = geometry.get("coordinates") or []
    polygons = [found] if kind == "Polygon" else found
    return [(line, -1 if k else 1) for polygon in polygons for k, line in enumerate(polygon)]


def _look_geojson(file: Path, layer: str | None) -> Look:
    with file.open(encoding="utf-8", errors="replace") as f:
        text = f.read(_LOOK)
    names, first = None, None
    decoder = json.JSONDecoder()
    said = re.compile(r'"properties"\s*:\s*(?=\{)').search(text, max(text.find('"features"'), 0))
    shape = re.compile(r'"features"\s*:\s*\[\s*(?=\{)').search(text)
    try:
        names = None if said is None else list(decoder.raw_decode(text, said.end())[0])
    except ValueError:  # it goes on after what was read
        pass
    try:
        first = None if shape is None else decoder.raw_decode(text, shape.end())[0]
    except ValueError:
        pass
    flat = first is not None and _beyond_degrees(first.get("geometry"))
    without = "it is not in degrees, as GeoJSON is meant to be" if flat else ""
    return Look(names, None if first is None else first.get("id") is not None, without)


def _beyond_degrees(geometry: Any) -> bool:
    """Whether a shape of a GeoJSON file is on a flat map."""
    try:
        points = [point for line, _ in _of_geometry(geometry) for point in line]
        return any(abs(point[0]) > 180 or abs(point[1]) > 90 for point in points)
    except (TypeError, IndexError):  # no shape that can be drawn, which is said where it is
        return False


# ---------------------------------------------------------------------- shapefile
def _read_shapefile(file: Path, layer: str | None) -> ZoneFile:
    data, at, shapes = file.read_bytes(), 100, []
    if data[:4] != struct.pack(">I", 9994):
        raise DataError(f"{file} is no shapefile")
    while at + 12 <= len(data):
        shapes.append(at + 8)
        at += 8 + 2 * struct.unpack_from(">I", data, at + 4)[0]  # a length in words of two bytes
    columns, there = _dbf(file)
    if len(there) != len(shapes):
        dbf = _beside(file, ".dbf")
        raise DataError(
            f"{file} has {len(shapes)} shapes and {dbf.name} {len(there)} rows: they are not of one shapefile"
        )
    shapes = [shape for shape, stays in zip(shapes, there) if stays]
    return ZoneFile("shapefile", columns, lambda i: _of_record(file, data, shapes[i]), system=_of_prj(file))


def _of_record(file: Path, data: bytes, at: int) -> list[Ring]:
    try:
        if struct.unpack_from("<I", data, at)[0] not in (5, 15, 25):  # a polygon, also with heights or measures
            return []
        count, points = struct.unpack_from("<II", data, at + 36)
        first = at + 44 + 4 * count
        begins = [*struct.unpack_from(f"<{count}I", data, at + 44), points]
        xy = np.frombuffer(data, "<f8", 2 * points, first).reshape(-1, 2)
    except (struct.error, ValueError):
        raise _broken(file) from None
    lines = [xy[start:end] for start, end in zip(begins, begins[1:]) if end > start]
    # an outline goes with the clock and a hole against it, or in some files the other way: the largest is an outline
    turns = [_turns(line) for line in lines]
    way = max(turns, key=abs, default=0.0)
    return [(line, 1 if turn * way >= 0 else -1) for line, turn in zip(lines, turns)]


def _turns(line: np.ndarray) -> float:
    """Twice the area of a ring, below zero for one that goes with the clock."""
    x, y = (line - line[0]).T
    return float(x[:-1] @ y[1:] - x[1:] @ y[:-1])


def _dbf(file: Path, rows: bool = True) -> tuple[dict[str, list[str]], list[bool]]:
    """The columns of a shapefile, and for each of its shapes whether it is still there: an editor marks the row of one that was
    deleted, and leaves it in both files. The columns are without those. rows: with what is in them."""
    dbf = _beside(file, ".dbf")
    if not dbf.is_file():
        raise DataError(f"{dbf} is not there: a shapefile is several files, and this one has the zones' numbers")
    with dbf.open("rb") as f:
        head = f.read(32)
        try:
            count, begin, wide = struct.unpack_from("<IHH", head, 4)
            fields = f.read(begin - 32)
            # a row begins with a mark, and has no gaps
            names: list[bytes] = []
            wides = ["S1"]
            for k in range(0, len(fields) - 31, 32):
                if fields[k] == 0x0D:
                    break
                names.append(fields[k : k + 11].partition(b"\0")[0])
                wides.append(f"S{fields[k + 16]}")
            columns = [("", wides[0]), *zip(_texts(names), wides[1:])]
            table = np.frombuffer(f.read(count * wide) if rows else b"", _row(columns, wide))
        except (struct.error, ValueError):
            raise DataError(f"{dbf} is no dBASE file, which is what a shapefile has its columns in") from None
    there = table[table.dtype.names[0]] != b"*" if table.dtype.names else np.empty(0, bool)
    table = table[there]
    return {name: [v.strip() for v in _texts(table[name].tolist())] for name, _ in columns[1:]}, there.tolist()


def _texts(values: list[bytes]) -> list[str]:
    """Text of a dBASE file, which is UTF-8 or, in older files, the letters of Western Windows."""
    try:
        return [value.decode("utf-8") for value in values]
    except UnicodeDecodeError:
        return [value.decode("cp1252", "replace") for value in values]


def _row(columns: list[tuple[str, str]], wide: int) -> np.dtype:
    row = np.dtype(columns)
    if row.itemsize > wide:
        raise ValueError("the columns are wider than a row")
    names = list(row.names or ())
    offsets = [row.fields[name][1] for name in names] if row.fields else []
    return np.dtype({"names": names, "formats": [f for _, f in columns], "offsets": offsets, "itemsize": wide})


def _of_prj(file: Path) -> System | None:
    prj = _beside(file, ".prj")
    return of_wkt(prj.read_text(encoding="utf-8", errors="replace")) if prj.is_file() else None


def _look_shapefile(file: Path, layer: str | None) -> Look:
    prj = _beside(file, ".prj").name
    without = "" if _of_prj(file) else f"{prj}, which says in which coordinates the shapes are, is not there"
    if not without or not _beside(file, ".prj").is_file():
        return Look(list(_dbf(file, rows=False)[0]), without=without)
    return Look(list(_dbf(file, rows=False)[0]), without=f"{prj} has no coordinate system that choicegraph knows")


# ---------------------------------------------------------------------- GeoPackage
def _read_geopackage(file: Path, layer: str | None) -> ZoneFile:
    with _opened(file) as db:
        table, shape, system = _layer(file, db, layer)
        names = _columns(db, table, shape)
        rows = db.execute(f"SELECT {', '.join(map(_quoted, [shape, *names]))} FROM {_quoted(table)}").fetchall()
    shapes, *values = zip(*rows) if rows else [()] * (1 + len(names))
    return ZoneFile(
        "GeoPackage", dict(zip(names, values)), lambda i: _of_wkb(file, shapes[i], _after_header), system=system
    )


def _look_geopackage(file: Path, layer: str | None) -> Look:
    with _opened(file) as db:
        table, shape, system = _layer(file, db, layer)
        return Look(_columns(db, table, shape), without="" if system else f"its layer {table} has no coordinate system")


@contextmanager
def _opened(file: Path) -> Iterator[sqlite3.Connection]:
    try:
        # closed at the end, as a file that stays open cannot be replaced on Windows
        with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as db:
            yield db
    except sqlite3.Error as exc:
        raise DataError(f"{file} cannot be read as a GeoPackage: {exc}") from None


def _layer(file: Path, db: sqlite3.Connection, name: str | None) -> tuple[str, str, System | None]:
    """The table of the layer, its column of shapes, and its coordinate system."""
    found = db.execute(
        "SELECT g.table_name, g.column_name, g.geometry_type_name, s.definition FROM gpkg_geometry_columns g "
        "LEFT JOIN gpkg_spatial_ref_sys s ON s.srs_id = g.srs_id ORDER BY g.table_name"
    ).fetchall()
    layers = {table: (shape, of_wkt(wkt or "")) for table, shape, kind, wkt in found if str(kind).upper() in _AREAS}
    names = ", ".join(layers)
    if not layers:
        raise DataError(f"{file} has no layer of areas: a zone is a polygon")
    if name is not None and name not in layers:
        raise DataError(f"{file} has no layer {name!r}" + near(name, list(layers), f"; it has {names}"))
    if name is None and len(layers) > 1:
        raise DataError(
            f"{file} has {len(layers)} layers: {names}. Say under map: which one has the zones, with {LAYER}:"
        )
    table = name or next(iter(layers))
    return table, *layers[table]


def _columns(db: sqlite3.Connection, table: str, shape: str) -> list[str]:
    return [row[1] for row in db.execute(f"PRAGMA table_info({_quoted(table)})") if row[1] != shape]


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _after_header(shape: bytes) -> int:
    """Where the WKB of a shape begins in a GeoPackage: after its frame, which may be left out."""
    if shape[:2] != b"GP":
        raise ValueError("no shape of a GeoPackage")
    return 8 + (0, 32, 48, 48, 64)[shape[3] >> 1 & 7]


# ---------------------------------------------------------------------- GeoParquet
def _read_geoparquet(file: Path, layer: str | None) -> ZoneFile:
    shape, system, names = _geo(file)
    rows = pl.read_parquet(file, columns=[shape, *names])
    shapes = rows[shape].to_list()
    return ZoneFile(
        "GeoParquet", {name: rows[name].to_list() for name in names}, lambda i: _of_wkb(file, shapes[i]), system=system
    )


def _look_geoparquet(file: Path, layer: str | None) -> Look:
    _, system, names = _geo(file)
    return Look(names, without="" if system else "it has no coordinate system")


def _geo(file: Path) -> tuple[str, System | None, list[str]]:
    """The column of shapes, their coordinate system, and the columns beside it that hold plain values."""
    try:
        said, schema = pl.read_parquet_metadata(file).get("geo"), pl.read_parquet_schema(file)
    except pl.exceptions.PolarsError:
        raise DataError(f"{file} is no Parquet file") from None
    if said is None:
        raise DataError(f"{file} is a Parquet file without shapes: GeoParquet says under `geo` which column has them")
    try:
        geo = json.loads(said)
        shape = geo["primary_column"]
        about = geo["columns"][shape]
        encoding = about["encoding"]
    except (ValueError, KeyError, TypeError):
        raise DataError(f"{file} is no GeoParquet file: what it says under `geo` does not name its shapes") from None
    if encoding != "WKB":
        raise DataError(f"{file} has its shapes as {encoding}, and choicegraph reads GeoParquet with shapes as WKB")
    system = System(degrees=True) if "crs" not in about else _of_projjson(about["crs"])  # left out: longitude, latitude
    plain = [name for name, kind in schema.items() if name != shape and not kind.is_nested() and kind != pl.Binary]
    return shape, system, plain


# ---------------------------------------------------------------------- the bytes of a shape
def _of_wkb(file: Path, shape: bytes | None, begin: Callable[[bytes], int] = lambda _: 0) -> list[Ring]:
    if shape is None:
        return []
    try:
        return _polygons(shape, begin(shape))[0]
    except (struct.error, ValueError, IndexError):
        raise _broken(file) from None


def _polygons(data: bytes, at: int) -> tuple[list[Ring], int]:
    """The rings of the polygon, or of the several, that begin here, and where they end."""
    order = "<" if data[at] else ">"
    code, count = struct.unpack_from(f"{order}II", data, at + 1)
    at += 9
    if code & 0x20000000:  # the number of a coordinate system comes before the count
        count, at = struct.unpack_from(f"{order}I", data, at)[0], at + 4
    more, kind = divmod(code & 0xFFFF, 1000)  # more: 1 with heights, 2 with measures, 3 with both
    wide = 2 + (more in (1, 3) or bool(code & 0x80000000)) + (more in (2, 3) or bool(code & 0x40000000))
    rings: list[Ring] = []
    if kind == 3:
        for k in range(count):
            [points] = struct.unpack_from(f"{order}I", data, at)
            line = np.frombuffer(data, f"{order}f8", wide * points, at + 4).reshape(-1, wide)[:, :2]
            rings.append((line, -1 if k else 1))
            at += 4 + 8 * wide * points
    elif kind == 6:
        for _ in range(count):
            its, at = _polygons(data, at)
            rings += its
    return rings, at


def _broken(file: Path) -> DataError:
    return DataError(f"{file} has a shape that ends before it should: the file is not whole")


# ---------------------------------------------------------------------- the coordinate system
def of_wkt(text: str) -> System | None:
    """Of the text that a .prj file and a GeoPackage have. None: it says nothing that a map needs."""
    said = text
    text = re.split(r"\bVERT_?(?:CS|CRS)\b", text)[0]  # heights may have a system of their own
    if re.search(r"\bPROJ(?:CS|CRS|ECTEDCRS)\s*[\[(]", text):
        units = re.findall(r'UNIT\s*[\[(]\s*"[^"]*"\s*,\s*([-+.\dEe]+)', text)  # the last is the map's own
        return _flat(float(units[-1]), text, said) if units else None
    return System(degrees=True) if re.search(r"\bGEO(?:G|D|GRAPHIC|DETIC)C(?:S|RS)\s*[\[(]", text) else None


def _of_projjson(crs: Any) -> System | None:
    """The same of what GeoParquet has."""
    if isinstance(crs, str):  # as its first versions had it
        return of_wkt(crs)
    if not isinstance(crs, dict):
        return None
    kind = crs.get("type")
    if kind == "BoundCRS":
        return _of_projjson(crs.get("source_crs"))
    if kind == "CompoundCRS":  # heights are the second
        return _of_projjson(next(iter(crs.get("components") or ()), None))
    if kind in ("GeographicCRS", "GeodeticCRS"):
        return System(degrees=True)
    try:
        unit = crs["coordinate_system"]["axis"][0]["unit"]
        metres = 1.0 if unit == "metre" else float(unit["conversion_factor"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return _flat(metres, str(crs.get("name")), json.dumps(crs)) if kind == "ProjectedCRS" else None


def _flat(metres: float, name: str, said: str) -> System | None:
    web = re.search(r"pseudo.mercator|web_mercator|mercator_auxiliary", name, re.IGNORECASE) is not None
    return System(metres=metres, web=web, said=said) if math.isfinite(metres) and metres > 0 else None


def to_degrees(system: System, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray] | str:
    """The longitude and latitude of points on a flat map, or why they are not known."""
    if system.web:
        x, y = x * system.metres / EARTH, y * system.metres / EARTH
        return np.degrees(x), np.degrees(np.arctan(np.sinh(y)))
    try:
        import pyproj
    except ImportError:
        return "the zones are on a flat map, and to find it on the earth takes pyproj: pip install pyproj, and open the app again"
    try:
        lon, lat = pyproj.Transformer.from_crs(system.said, "EPSG:4326", always_xy=True).transform(x, y)
    except pyproj.exceptions.ProjError:
        lon = lat = np.array([np.nan])
    if not (np.isfinite(lon).all() and np.isfinite(lat).all()):
        return "the coordinate system of the zones is not one that pyproj can find on the earth"
    return lon, lat


# ---------------------------------------------------------------------- which format
@dataclass(frozen=True)
class _Format:
    read: Callable[[Path, str | None], ZoneFile]
    look: Callable[[Path, str | None], Look]


_GEOJSON = _Format(_read_geojson, _look_geojson)
_GEOPARQUET = _Format(_read_geoparquet, _look_geoparquet)
_FORMATS = {
    ".geojson": _GEOJSON,
    ".json": _GEOJSON,
    ".shp": _Format(_read_shapefile, _look_shapefile),
    ".gpkg": _Format(_read_geopackage, _look_geopackage),
    ".parquet": _GEOPARQUET,
    ".geoparquet": _GEOPARQUET,
}
FORMATS = "GeoJSON (.geojson), a shapefile (.shp), GeoPackage (.gpkg) or GeoParquet (.parquet)"


def _format(file: Path) -> _Format:
    suffix = _suffix(file)
    if suffix in _FORMATS:
        return _FORMATS[suffix]
    if suffix == ".zip":
        raise DataError(f"{file} is packed: unpack it, and name the file with the shapes that is inside")
    raise DataError(f"{file} is of a kind that choicegraph does not read: the shapes of zones are {FORMATS}")
