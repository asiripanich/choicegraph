"""benchmarks/aequilibrae/zone_shapes.py: MTC's shapefile of the zones as the GeoJSON of `map:`."""

import importlib.util
import sys
from pathlib import Path

from shapefile import shapefile

FOLDER = Path(__file__).resolve().parents[1] / "benchmarks" / "aequilibrae"
spec = importlib.util.spec_from_file_location("bench_zone_shapes", FOLDER / "zone_shapes.py")
zone_shapes = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(FOLDER))  # it reads network.py beside it
try:
    spec.loader.exec_module(zone_shapes)
finally:
    sys.path.remove(str(FOLDER))


def square(x: float, y: float, wide: float) -> list[tuple[float, float]]:
    """With the clock, as a shapefile has an outline."""
    return [(x, y), (x, y + wide), (x + wide, y + wide), (x + wide, y), (x, y)]


def test_each_zone_has_its_number_its_islands_and_its_holes(tmp_path):
    west, east = square(-122.5, 37.7, 0.05), square(-122.4, 37.7, 0.05)
    pond = square(-122.39, 37.71, 0.01)[::-1]
    # MTC's file has a hole before its outline in some zones
    for name, its in zip(("z.shp", "z.dbf"), shapefile({400: [pond, west, east], 12: [west]})):
        (tmp_path / name).write_bytes(its)
    many, one = zone_shapes.as_geojson(tmp_path / "z.shp", tmp_path / "z.dbf")["features"]
    assert (many["properties"], one["properties"]) == ({"zone_id": 400}, {"zone_id": 12})
    ring = lambda points: [[round(x, 6), round(y, 6)] for x, y in points]
    assert many["geometry"] == {"type": "MultiPolygon", "coordinates": [[ring(west)], [ring(east), ring(pond)]]}
    assert one["geometry"]["coordinates"] == [[ring(west)]]
