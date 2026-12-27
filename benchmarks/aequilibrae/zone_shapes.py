"""The shapes of the Bay Area's 1,454 zones (Travel Model One), as the GeoJSON file that `map:` of a project.yaml names.

    python benchmarks/aequilibrae/zone_shapes.py CACHE_DIR zones.geojson

Downloads MTC's shapefile from a fixed commit of github.com/BayAreaMetro/travel-model-one into CACHE_DIR, unless it is
there, and stops if a file isn't the one recorded here. The files are read only as data. That repository states no
licence, so they are never copied into this one.

A project with some of the zones takes the same file: a map draws the zones that its project has.
"""

import json
import struct
import sys
from pathlib import Path

from network import fetch, read_dbf

COMMIT = "1b4bea5ae8dc967b99629ce6a2e0857aac575069"
SOURCE = f"https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/{COMMIT}/utilities/geographies"
SHP, DBF = "bayarea_rtaz1454_rev1_WGS84.shp", "bayarea_rtaz1454_rev1_WGS84.dbf"  # in degrees
SHA256 = {
    SHP: "855c0110f03da0065784c26d4de2d28137d572eb8e4696f2c276a6138c643593",
    DBF: "7c36a2bcda3e803f56ec6c74b33c726a5248613f3d3c9e5daeba90f7b60dfc60",
}
NUMBER = "TAZ1454"  # the column with the zone's number, 1 to 1454

Ring = list[tuple[float, float]]


def as_geojson(shp: Path, dbf: Path, column: str = NUMBER) -> dict:
    """The zones of a shapefile of polygons, each with its number as `zone_id`: the .shp has a shape for each row of the
    .dbf, where `column` is the number."""
    data, at, features = shp.read_bytes(), 100, []
    for zone in read_dbf(dbf)[column].to_list():
        (size,) = struct.unpack(">I", data[at + 4 : at + 8])  # in words of two bytes, without the 8 bytes that say it
        polygons = [[[list(xy) for xy in ring] for ring in polygon] for polygon in _polygons(_rings(data, at + 8))]
        shape = {"type": "MultiPolygon", "coordinates": polygons}
        features.append({"type": "Feature", "properties": {"zone_id": int(zone)}, "geometry": shape})
        at += 8 + 2 * size
    return {"type": "FeatureCollection", "features": features}


def _rings(data: bytes, at: int) -> list[Ring]:
    """The outlines and holes of the shape that begins here, to a tenth of a metre."""
    parts, points = struct.unpack("<II", data[at + 36 : at + 44])
    first = at + 44 + 4 * parts
    begins = [*struct.unpack(f"<{parts}I", data[at + 44 : first]), points]
    xy = struct.unpack(f"<{2 * points}d", data[first : first + 16 * points])
    line = [(round(x, 6), round(y, 6)) for x, y in zip(xy[::2], xy[1::2])]
    return [line[start:end] for start, end in zip(begins, begins[1:])]


def _polygons(rings: list[Ring]) -> list[list[Ring]]:
    """Each outline, which goes with the clock in a shapefile, and then the holes in it, which go against it."""
    polygons = [[ring] for ring in rings if _turns(ring) <= 0]
    for hole in (ring for ring in rings if _turns(ring) > 0):
        next(polygon for polygon in polygons if _inside(hole, polygon[0])).append(hole)
    return polygons


def _turns(ring: Ring) -> float:
    """Below zero for a ring that goes with the clock. Counted from its first point, as degrees are large beside a zone."""
    (x, y), near = ring[0], zip(ring, ring[1:])
    return sum((x0 - x) * (y1 - y) - (x1 - x) * (y0 - y) for (x0, y0), (x1, y1) in near)


def _inside(hole: Ring, outline: Ring) -> bool:
    """Whether the hole is in the outline: most of its points, as it may touch the outline in some."""

    def within(x: float, y: float) -> bool:
        # the line from the point to the east crosses the outline an odd number of times
        lines = (line for line in zip(outline, outline[1:]) if (line[0][1] > y) != (line[1][1] > y))
        return sum(x0 + (y - y0) * (x1 - x0) / (y1 - y0) > x for (x0, y0), (x1, y1) in lines) % 2 == 1

    return 2 * sum(within(*point) for point in hole) > len(hole)


def build(cache: Path, out: Path) -> Path:
    """The shapes in `out`, from the files in `cache`."""
    files = fetch(cache, SOURCE, SHA256)
    shapes = as_geojson(files[SHP], files[DBF])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(shapes, separators=(",", ":")), encoding="utf-8")
    print(f"the shapes of {len(shapes['features']):,} zones")
    return out


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
