"""The formats that `map:` of project.yaml reads (core.settings.zone_files): the same zones come out of each, in the size that
the file's coordinate system gives them, and a file that does not fit says why."""

import json
import math
import re
import sqlite3
import struct
import sys
from contextlib import closing

import numpy as np
import polars as pl
import pytest

from choicegraph.core.check.graph import describe
from choicegraph.core.explain import zone_shapes
from choicegraph.core.settings import zone_files
from choicegraph.core.settings.zone_files import EARTH, System, of_wkt
from choicegraph.errors import DataError
from projects import write_project

DEGREES = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257]],UNIT["degree",0.0174532925199433]]'
FEET = f'PROJCS["California zone 3",{DEGREES},PROJECTION["Lambert_Conformal_Conic"],UNIT["US survey foot",0.3048006]]'
WEB = f'PROJCS["WGS 84 / Pseudo-Mercator",{DEGREES},PROJECTION["Mercator_1SP"],UNIT["metre",1]]'
GEO_JSON = {"type": "GeographicCRS", "name": "WGS 84"}


def in_units(size, name="some map"):
    axis = {"unit": {"type": "LinearUnit", "conversion_factor": size} if size != 1 else "metre"}
    return {"type": "ProjectedCRS", "name": name, "coordinate_system": {"axis": [axis, axis]}}


PROJ = {DEGREES: GEO_JSON, FEET: in_units(0.3048006), WEB: in_units(1, "WGS 84 / Pseudo-Mercator"), None: None}


def square(x, y, side):
    """Against the clock."""
    return [(x, y), (x + side, y), (x + side, y + side), (x, y + side), (x, y)]


def zones(x=10.0, y=50.0, side=0.1):
    """1 has an island and a lake, and 2 is beside it. zone -> its polygons, each an outline and then its holes."""
    lake = square(x + side / 4, y + side / 4, side / 2)[::-1]
    island = square(x, y + 2 * side, side / 2)
    return {1: [[square(x, y, side), lake], [island]], 2: [[square(x + side, y, side)]]}


# ---------------------------------------------------------------------- a file of each format
def geojson(file, given, wkt=None):
    features = [
        {"type": "Feature", "properties": {"TAZ": n}, "geometry": {"type": "MultiPolygon", "coordinates": its}}
        for n, its in given.items()
    ]
    file.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")


def shapefile(file, given, wkt=DEGREES, kind=5, clock=-1):
    """clock: -1 has outlines with the clock, as the format wants it."""
    data, rows = struct.pack(">I", 9994) + b"\0" * 96, b""
    for n, (zone, polygons) in enumerate(given.items(), start=1):
        rings = [ring[::clock] for polygon in polygons for ring in polygon]
        points = [xy for ring in rings for xy in ring]
        begins = [sum(map(len, rings[:k])) for k in range(len(rings))]
        shape = struct.pack(f"<I4dII{len(rings)}I", kind, 0, 0, 0, 0, len(rings), len(points), *begins)
        shape += b"".join(struct.pack("<2d", *xy) for xy in points)
        if kind == 15:  # the heights come last
            shape += b"\0" * (16 + 8 * len(points))
        if not rings:
            shape = struct.pack("<I", 0)
        data += struct.pack(">II", n, len(shape) // 2) + shape
        rows += f" abcd{zone:>6}".encode()
    column = lambda name, wide: name.ljust(16, b"\0") + bytes([wide]) + b"\0" * 15
    columns = column(b"COUNTY", 4) + column(b"TAZ", 6) + b"\r"
    file.write_bytes(data)
    head = struct.pack("<4xIHH20x", len(given), 32 + len(columns), 11)
    file.with_suffix(".dbf").write_bytes(head + columns + rows + b"\x1a")
    if wkt is not None:
        file.with_suffix(".prj").write_text(wkt, encoding="utf-8")


def wkb(polygons, order="<", height=False, srid=False):
    """A MultiPolygon. height: each point has one; srid: with the number of its system, as PostGIS writes it."""
    mark, more = bytes([order == "<"]), 0x80000000 * height
    rings = lambda its: b"".join(
        struct.pack(f"{order}I", len(ring))
        + b"".join(struct.pack(f"{order}{2 + height}d", *xy, *[7.0] * height) for xy in ring)
        for ring in its
    )
    each = b"".join(mark + struct.pack(f"{order}II", 3 + more, len(its)) + rings(its) for its in polygons)
    head = struct.pack(f"{order}I", 6 + more + 0x20000000 * srid) + (struct.pack(f"{order}I", 4326) if srid else b"")
    return mark + head + struct.pack(f"{order}I", len(polygons)) + each


def geopackage(file, given, wkt=DEGREES, layers=("zones",), kind="MULTIPOLYGON", frame=1):
    with closing(sqlite3.connect(file)) as db:
        db.execute("CREATE TABLE gpkg_spatial_ref_sys (srs_id INTEGER, definition TEXT)")
        db.execute("CREATE TABLE gpkg_geometry_columns (table_name, column_name, geometry_type_name, srs_id)")
        db.execute("INSERT INTO gpkg_spatial_ref_sys VALUES (7, ?)", [wkt or "undefined"])
        for layer in layers:
            db.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'the geom', ?, 7)", [layer, kind])
            db.execute(f'CREATE TABLE "{layer}" (fid INTEGER PRIMARY KEY, "the geom" BLOB, TAZ INTEGER)')
            head = b"GP\0" + bytes([1 | frame << 1]) + struct.pack("<i", 7) + b"\0" * (0, 32)[frame]
            rows = [(head + wkb(its) if its else None, zone) for zone, its in given.items()]
            db.executemany(f'INSERT INTO "{layer}" ("the geom", TAZ) VALUES (?, ?)', rows)
        db.commit()


def geoparquet(file, given, wkt=DEGREES, **about):
    said = {"encoding": "WKB", "geometry_types": [], "crs": PROJ[wkt], **about}
    geo = {"version": "1.1.0", "primary_column": "shape", "columns": {"shape": said}}
    shapes = [wkb(its) if its else None for its in given.values()]
    rows = pl.DataFrame({"TAZ": list(given), "shape": shapes, "box": [{"xmin": 0.0}] * len(given)})
    rows.write_parquet(file, metadata={"geo": json.dumps(geo)})


WRITERS = {".geojson": geojson, ".shp": shapefile, ".gpkg": geopackage, ".parquet": geoparquet}
SAYS_WHERE = [suffix for suffix in WRITERS if suffix != ".geojson"]


def read(file, ids=(1, 2), name="TAZ", **more):
    return zone_shapes.read(file, name, "zone_id", list(ids), **more)


def wide(got):
    """The width of each zone."""
    return [max(rings[0][::2]) - min(rings[0][::2]) for rings in got.rings]


# ---------------------------------------------------------------------- the same zones
def test_every_format_gives_the_same_shapes(tmp_path):
    for suffix, write in WRITERS.items():
        write(tmp_path / f"zones{suffix}", zones())
    first, *others = (read(tmp_path / f"zones{suffix}") for suffix in WRITERS)
    assert [len(rings) for rings in first.rings] == [3, 1] and first.unit == "metres"
    # the point of 1 is in it, and not in its lake
    for got in others:
        assert [sorted(map(sorted, rings)) for rings in got.rings] == [
            sorted(map(sorted, rings)) for rings in first.rings
        ]
        assert (got.x.tolist(), got.y.tolist(), got.unit) == (first.x.tolist(), first.y.tolist(), "metres")


@pytest.mark.parametrize("suffix", SAYS_WHERE)
def test_a_flat_map_is_drawn_in_metres_whatever_its_unit(tmp_path, suffix):
    feet, web = tmp_path / f"feet{suffix}", tmp_path / f"web{suffix}"
    WRITERS[suffix](feet, zones(6_000_000, 2_000_000, 5000), FEET)
    assert wide(read(feet)) == [1524, 1524] and read(feet).unit == "metres"
    # at 60 degrees to the north the map of web pages has everything at twice its size
    WRITERS[suffix](web, zones(1_000_000, 6_378_137 * math.asinh(math.tan(math.radians(60))), 2000), WEB)
    assert wide(read(web)) == pytest.approx([1000, 1000], abs=2)


def on_earth(got, zone):
    """The longitude and latitude of a zone's south-west corner, by what the map says of the earth."""
    ring = np.array(got.rings[zone][0]).reshape(-1, 2).min(axis=0)
    return got.globe.lon + ring[0] / got.globe.east, got.globe.lat + ring[1] / got.globe.north


def mercator(lon, lat):
    return EARTH * math.radians(lon), EARTH * math.asinh(math.tan(math.radians(lat)))


def moved(given, to):
    return {zone: [[[to(*xy) for xy in ring] for ring in polygon] for polygon in its] for zone, its in given.items()}


def test_a_map_knows_where_on_the_earth_it_is(tmp_path):
    pyproj = pytest.importorskip("pyproj")
    utm = pyproj.CRS.from_epsg(32632)  # 9 degrees to the east is its middle
    to_utm = pyproj.Transformer.from_crs(4326, utm, always_xy=True).transform
    shapefile(tmp_path / "degrees.shp", zones())
    shapefile(tmp_path / "web.shp", moved(zones(), mercator), WEB)
    shapefile(tmp_path / "utm.shp", moved(zones(), to_utm), utm.to_wkt("WKT1_ESRI"))
    geopackage(tmp_path / "utm.gpkg", moved(zones(), to_utm), utm.to_wkt())
    geoparquet(tmp_path / "utm.parquet", moved(zones(), to_utm), crs=utm.to_json_dict())
    for file in ("degrees.shp", "web.shp", "utm.shp", "utm.gpkg", "utm.parquet"):
        got = read(tmp_path / file)
        for zone, corner in enumerate([(10.0, 50.0), (10.1, 50.0)]):
            assert on_earth(got, zone) == pytest.approx(corner, abs=2e-5), file  # a metre or two
        assert got.unit == "metres" and wide(got) == pytest.approx(
            [7144, 7144], abs=9
        )  # at 50.125 degrees to the north


def test_a_map_that_cannot_be_found_on_the_earth_says_why(tmp_path, monkeypatch):
    geojson(tmp_path / "flat.geojson", zones(500_000, 6_000_000, 20_000))
    assert read(tmp_path / "flat.geojson").globe == "nothing says in which coordinates the zones are"
    shapefile(tmp_path / "feet.shp", zones(6_000_000, 2_000_000, 5000), FEET)
    monkeypatch.setitem(sys.modules, "pyproj", None)  # as where it is not installed
    assert "takes pyproj: pip install pyproj" in read(tmp_path / "feet.shp").globe
    shapefile(tmp_path / "web.shp", moved(zones(), mercator), WEB)  # this one needs no pyproj
    assert on_earth(read(tmp_path / "web.shp"), 0) == pytest.approx((10, 50), abs=2e-5)


@pytest.mark.parametrize("suffix", SAYS_WHERE)
def test_without_a_coordinate_system_degrees_are_seen_and_others_have_no_scale(tmp_path, suffix):
    degrees, flat = tmp_path / f"degrees{suffix}", tmp_path / f"flat{suffix}"
    WRITERS[suffix](degrees, zones(), None)
    WRITERS[suffix](flat, zones(500_000, 6_000_000, 20_000), None)
    assert (read(degrees).unit, read(flat).unit) == ("metres", "")
    assert zone_files.look(flat).without and wide(read(flat)) == [20_000, 20_000]


@pytest.mark.parametrize("suffix", SAYS_WHERE)
def test_a_zone_whose_shape_is_empty_is_not_drawn(tmp_path, suffix):
    WRITERS[suffix](tmp_path / f"zones{suffix}", {**zones(), 3: []})
    assert [rings is None for rings in read(tmp_path / f"zones{suffix}", (1, 2, 3)).rings] == [False, False, True]


def test_a_shapefile_may_have_heights_capitals_and_outlines_that_go_the_other_way(tmp_path):
    shapefile(tmp_path / "zones.shp", zones())
    shapefile(tmp_path / "heights.shp", zones(), kind=15)
    shapefile(tmp_path / "other.shp", zones(), clock=1)
    for suffix in ("shp", "dbf", "prj"):
        (tmp_path / f"BIG.{suffix.upper()}").write_bytes((tmp_path / f"zones.{suffix}").read_bytes())
    first = read(tmp_path / "zones.shp")
    for name in ("heights.shp", "other.shp", "BIG.SHP"):
        got = read(tmp_path / name)
        assert (got.x.tolist(), got.y.tolist(), got.unit) == (first.x.tolist(), first.y.tolist(), "metres"), name


@pytest.mark.parametrize("how", [{"order": ">"}, {"height": True}, {"srid": True}, {"height": True, "srid": True}])
def test_the_bytes_of_a_shape_come_in_several_ways(how):
    def rings(shape):
        return [(line.tolist(), sign) for line, sign in zone_files._polygons(shape, 0)[0]]

    its = zones()[1]
    assert rings(wkb(its, **how)) == rings(wkb(its))
    assert [sign for _, sign in rings(wkb(its))] == [1, -1, 1]


def test_a_shape_that_was_deleted_in_an_editor_is_not_drawn(tmp_path):
    shapefile(file := tmp_path / "zones.shp", {1: [[square(10.0, 50.0, 0.1)]], 9: [[square(30.0, 50.0, 0.1)]]})
    dbf = file.with_suffix(".dbf")
    rows = dbf.read_bytes().replace(b" abcd     9", b"*abcd     1")  # the row stays, with a mark: zone 1, as it was
    dbf.write_bytes(rows)
    assert len(read(file, [1]).rings[0]) == 1 and 7000 < wide(read(file, [1]))[0] < 7300


def test_the_columns_of_a_shapefile_may_be_named_in_the_letters_of_western_windows(tmp_path):
    shapefile(file := tmp_path / "zones.shp", zones())
    dbf = file.with_suffix(".dbf")
    for code in ("utf-8", "cp1252"):
        dbf.write_bytes(dbf.read_bytes().replace(b"TAZ".ljust(16, b"\0"), "NÚM".encode(code).ljust(16, b"\0")))
        assert len(read(file, name="NÚM").rings) == 2 and "NÚM" in zone_files.look(file).names
        dbf.write_bytes(dbf.read_bytes().replace("NÚM".encode(code).ljust(16, b"\0"), b"TAZ".ljust(16, b"\0")))


def test_a_changed_table_of_a_shapefile_is_read_again(tmp_path):
    file = tmp_path / "zones.shp"
    shapefile(file, zones())
    assert read(file).rings[0] is not None
    dbf = file.with_suffix(".dbf")
    dbf.write_bytes(dbf.read_bytes().replace(b"     1", b"    11"))
    assert [rings is None for rings in read(file, (11, 1)).rings] == [False, True]


def test_the_layer_of_a_geopackage(tmp_path):
    file = tmp_path / "zones.gpkg"
    geopackage(file, zones(), layers=("old zones", "zones"), frame=0)
    with pytest.raises(
        DataError, match=r"has 2 layers: old zones, zones. Say under map: which one has the zones, with"
    ):
        read(file)
    with pytest.raises(DataError, match=r"has no layer 'zone'; did you mean 'zones'\?"):
        read(file, layer="zone")
    assert len(read(file, layer="old zones").rings) == 2


# ---------------------------------------------------------------------- the coordinate system
@pytest.mark.parametrize(
    ("wkt", "system"),
    [
        (DEGREES, System(degrees=True)),
        (FEET, System(metres=0.3048006)),
        (WEB, System(web=True)),
        ('PROJCS["WGS_1984_Web_Mercator_Auxiliary_Sphere",GEOGCS["x"],UNIT["Meter",1.0]]', System(web=True)),
        # the height has a unit too
        (f'COMPD_CS["both",{FEET},VERT_CS["height",UNIT["metre",1]]]', System(metres=0.3048006)),
        (
            'PROJCRS["GDA2020 / MGA zone 56",BASEGEOGCRS["GDA2020",ANGLEUNIT["degree",0.0174532925199433]],CS[Cartesian,2],'
            'AXIS["(E)",east],AXIS["(N)",north],LENGTHUNIT["metre",1]]',
            System(),
        ),
        ('GEOGCRS["GDA2020",CS[ellipsoidal,2],ANGLEUNIT["degree",0.0174532925199433]]', System(degrees=True)),
        ('LOCAL_CS["a sheet of paper",UNIT["metre",1]]', None),
        ("undefined", None),
        ("", None),
    ],
)
def test_what_a_map_needs_of_a_coordinate_system(wkt, system):
    assert of_wkt(wkt) == system


@pytest.mark.parametrize(
    ("crs", "system"),
    [
        (GEO_JSON, System(degrees=True)),
        (in_units(0.3048), System(metres=0.3048)),
        ({"type": "CompoundCRS", "components": [in_units(1), {"type": "VerticalCRS"}]}, System()),
        ({"type": "BoundCRS", "source_crs": in_units(1)}, System()),
        (FEET, System(metres=0.3048006)),
        ({"type": "ProjectedCRS"}, None),
        (None, None),
    ],
)
def test_the_same_of_geoparquet(tmp_path, crs, system):
    file = tmp_path / "zones.parquet"
    geoparquet(file, zones(), crs=crs)
    assert zone_files.read(file).system == system


def test_geoparquet_that_names_no_system_is_in_degrees(tmp_path):
    file = tmp_path / "zones.parquet"
    geoparquet(file, zones())
    geo = json.loads(pl.read_parquet_metadata(file)["geo"])
    del geo["columns"]["shape"]["crs"]
    pl.read_parquet(file).write_parquet(tmp_path / "plain.parquet", metadata={"geo": json.dumps(geo)})
    assert zone_files.read(tmp_path / "plain.parquet").system == System(degrees=True)


# ---------------------------------------------------------------------- what does not fit
def _cut(file):
    shapefile(file, zones())
    file.write_bytes(file.read_bytes()[:300])


def _rows(file):
    shapefile(file, zones())
    file.write_bytes(file.read_bytes()[:-8] + b"\0" * 8 + struct.pack(">II", 3, 2) + b"\0" * 4)


def _no_dbf(file):
    shapefile(file, zones())
    file.with_suffix(".dbf").unlink()


def _bad_dbf(file):
    shapefile(file, zones())
    file.with_suffix(".dbf").write_bytes(b"PK")


def _cut_wkb(file):
    geopackage(file, zones())
    with closing(sqlite3.connect(file)) as db:
        db.execute('UPDATE zones SET "the geom" = substr("the geom", 1, 90)')
        db.commit()


@pytest.mark.parametrize(
    ("name", "make", "says"),
    [
        ("zones.kml", lambda f: f.write_text("<kml/>"), r"does not read: the shapes of zones are GeoJSON \(.geojson\), a shape"),
        ("zones.zip", lambda f: f.write_bytes(b"PK"), "is packed: unpack it, and name the file with the shapes"),
        ("zones.shp", lambda f: f.write_bytes(b"PK"), "is no shapefile"),
        ("zones.shp", _no_dbf, "zones.dbf is not there: a shapefile is several files"),
        ("zones.shp", _bad_dbf, "zones.dbf is no dBASE file"),
        ("zones.shp", _cut, "has a shape that ends before it should|has 1 shapes and zones.dbf 2 rows"),
        ("zones.shp", _rows, "has 3 shapes and zones.dbf 2 rows: they are not of one shapefile"),
        ("zones.gpkg", lambda f: f.write_bytes(b"PK" * 600), "cannot be read as a GeoPackage: file is not a database"),
        ("zones.gpkg", lambda f: geopackage(f, zones(), kind="POINT"), "has no layer of areas"),
        ("zones.gpkg", _cut_wkb, "has a shape that ends before it should"),
        ("zones.parquet", lambda f: f.write_bytes(b"PK" * 600), "is no Parquet file"),
        ("zones.parquet", lambda f: pl.DataFrame({"TAZ": [1]}).write_parquet(f), "is a Parquet file without shapes"),
        ("zones.parquet", lambda f: geoparquet(f, zones(), encoding="polygon"), "has its shapes as polygon, and"),
        ("zones.parquet", lambda f: geoparquet(f, {1: []}), "has no areas"),
    ],
)  # fmt: skip
def test_a_file_that_cannot_be_read_says_why(tmp_path, name, make, says):
    make(tmp_path / name)
    with pytest.raises(DataError, match=says) as error:
        read(tmp_path / name)
    assert str(tmp_path) in str(error.value)


ENTITIES = "entities:\n  zones: {key: zone_id, attrs: [area]}\n"
DATA = 'import polars as pl\n\ndef build(world, **_):\n    world.add("zones", pl.DataFrame({"zone_id": [1, 2], "area": [1.0, 1.0]}))\n'
STEP = "  - {python: steps.nothing, stage: first, reads: [zones.area], writes: [log]}\n"


def test_check_says_what_is_wrong_with_the_file(tmp_path):
    def notes(name, more=""):
        text = f"seed: 1\nmap: {{zones: inputs/{name}, id: TAZ{more}}}\n"
        root = tmp_path / re.sub(r"\W", "", name + more)
        code = "def nothing(step):\n    pass\n"
        write_project(root, DATA, ENTITIES, STEP, code=code, project=text)
        (root / "inputs").mkdir()
        for file in tmp_path.glob("*.*"):
            (root / "inputs" / file.name).write_bytes(file.read_bytes())
        found = describe(root)
        assert not found.problems and not found.to_get  # a run starts all the same
        return found.notes

    shapefile(tmp_path / "zones.shp", zones())
    shapefile(tmp_path / "flat.shp", zones(), None)
    geopackage(tmp_path / "zones.gpkg", zones(), layers=("a", "b"))
    geoparquet(tmp_path / "zones.parquet", zones())
    (tmp_path / "zones.kml").write_text("<kml/>")
    assert notes("zones.shp") == notes("zones.parquet") == notes("zones.gpkg", ", layer: b") == []
    [note] = notes("flat.shp")
    assert note.startswith("map: inputs/flat.shp may be drawn without a scale: flat.prj, which says in which coord")
    geojson(tmp_path / "metres.geojson", zones(500_000.0, 5_000_000.0, 1000.0))
    geojson(tmp_path / "degrees.geojson", zones())
    assert notes("metres.geojson") == [
        "map: inputs/metres.geojson may be drawn without a scale: it is not in degrees, as GeoJSON is meant to be. "
        "Shapes in degrees are drawn right"
    ]
    assert notes("degrees.geojson") == []
    [note] = notes("zones.gpkg")
    assert note.startswith("map: inputs/zones.gpkg has 2 layers: a, b. Say under map:")
    [note] = notes("zones.kml")
    assert note.startswith("map: inputs/zones.kml is of a kind that choicegraph does not read")
