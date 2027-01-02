"""`map:` of project.yaml: the file with the zones' shapes, read and drawn with fewer points and the same borders on both sides
(core.explain.zone_shapes), what the block says and who has the last word (core.settings.zone_map), and the map of the Explain screen."""

import json
import math
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.explain import zone_names, zone_shapes
from choicegraph.core.explain.zone_names import Places
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.zone_map import ZoneMap
from choicegraph.core.status import status
from choicegraph.errors import DataError, SpecError
from choicegraph.ui.compare_results import Dashboard
from choicegraph.ui.households import Households
from choicegraph.ui.project_view import Workspace
from projects import write_project

METRES = 111_320.0  # in a degree to the north


def winding(n=3, side=0.1, at=(10.0, 50.0), points=150):
    """n rows of n zones, 1 to n² from the south-west, in degrees: about squares, laid like bricks, whose borders wind like
    rivers. The two sides of a border have the same points in the file, one side the other way round. zone -> its outline."""
    r, t = np.random.default_rng(7), np.linspace(0, 1, points)

    def border(x0, y0, x1, y1):
        """From one corner to the next, in half sides."""
        waves = sum(size * np.sin(k * np.pi * t) for k, size in zip(range(1, 9), r.normal(0, 0.04, 8)))
        off = waves * np.sin(np.pi * t) + r.normal(0, 0.001, points) * (0 < t) * (t < 1)
        places = np.column_stack([x0 + (x1 - x0) * t + off * (x0 == x1), y0 + (y1 - y0) * t + off * (y0 == y1)])
        return np.round(np.array(at) + places * side / 2, 6)

    east = {(i, j): border(i, 2 * j, i + 1, 2 * j) for i in range(2 * n + 1) for j in range(n + 1)}
    north = {(i, j): border(i, 2 * j, i, 2 * j + 2) for i in range(2 * n + 2) for j in range(n)}
    out = {}
    for j in range(n):
        for i in range(j % 2, 2 * n + j % 2, 2):  # every second row begins half a side further east
            back = [east[i + 1, j + 1], east[i, j + 1], north[i, j]]
            sides = [east[i, j], east[i + 1, j], north[i + 2, j], *(side[::-1] for side in back)]
            out[len(out) + 1] = [*np.vstack([side[:-1] for side in sides]).tolist(), sides[0][0].tolist()]
    return out


def square(x, y, side):
    return [[x, y], [x + side, y], [x + side, y + side], [x, y + side], [x, y]]


def polygon(*rings):
    return {"type": "Polygon", "coordinates": list(rings)}


def write(file, zones, key="zone_id", **more):
    """A GeoJSON file. zones: number -> its outline, or its geometry. more: other properties of every shape."""
    features = [
        {
            "type": "Feature",
            "properties": {"name": f"number {zone}", key: zone, **more},
            "geometry": shape if isinstance(shape, dict | None) else polygon(shape),
        }
        for zone, shape in zones.items()
    ]
    file.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return file


def pairs(ring):
    return list(zip(ring[::2], ring[1::2]))


def area(points):
    """Of a ring of points: above zero for one that goes against the clock."""
    ends = zip(points, [*points[1:], points[0]])
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in ends) / 2


def edges(rings):
    """The lines of a zone, each in the direction that its ring goes."""
    return [line for ring in rings for line in zip(pairs(ring), pairs(ring)[1:] + pairs(ring)[:1])]


def inside(rings, x, y):
    """Whether a point is in the outline, and in no hole."""
    crossed = [x0 + (y - y0) * (x1 - x0) / (y1 - y0) > x for (x0, y0), (x1, y1) in edges(rings) if (y0 > y) != (y1 > y)]
    return sum(crossed) % 2 == 1


def read(file, ids, name=None):
    return zone_shapes.read(file, name, "zone_id", list(ids))


# ---------------------------------------------------------------------- the shapes
def test_two_neighbours_have_the_same_points_and_the_areas_add_up(tmp_path):
    zones = winding()
    got = read(write(tmp_path / "zones.geojson", zones), zones)
    lines = Counter(line for rings in got.rings for line in edges(rings))
    assert set(lines.values()) == {1}  # each side of a border is one zone's: no two lie over each other
    assert len(lines) < sum(map(len, zones.values())) / 5  # and most of the points are gone
    # the lines that no neighbour has the other way round go once around all of them, with no gap left inside
    coast = {a: b for a, b in lines if (b, a) not in lines}
    way = [next(iter(coast))]
    for _ in range(len(coast) - 1):
        way.append(coast[way[-1]])
    assert len(set(way)) == len(coast) == sum((b, a) not in lines for a, b in lines)
    metres = METRES**2 * math.cos(math.radians(50.15))
    for rings, outline in zip(got.rings, zones.values()):
        assert len(rings) == 1 and area(pairs(rings[0])) == pytest.approx(area(outline) * metres, rel=0.02)
    assert sum(area(pairs(rings[0])) for rings in got.rings) == area(way)
    assert got.unit == "metres" and all(isinstance(v, int) for v in got.rings[0][0])
    assert all(inside(rings, x, y) for rings, x, y in zip(got.rings, got.x, got.y))
    assert abs(got.x.mean()) < 1 and abs(got.y.mean()) < 1  # 0, 0 is the middle
    assert got.x[2] > got.x[0] and got.y[6] > got.y[0]  # x to the east, y to the north


def test_a_border_along_a_raster_comes_out_the_same_from_both_ends(tmp_path):
    # many of its points are as far from a straight line as each other, so that either could be the one that stays
    steps = np.random.default_rng(3).integers(0, 8, (5, 400))
    steps[:, [0, -1]] = 0
    zones, borders = {}, []
    for row, border in enumerate(steps.tolist()):
        low = 1000 * row
        borders.append([[20_000 + x, low + y + k] for y, x in enumerate(border) for k in (0, 1)])
        zones[2 * row + 1] = [[0, low], *borders[-1], [0, low + 400], [0, low]]
        zones[2 * row + 2] = [[40_000, low], [40_000, low + 400], *borders[-1][::-1], [40_000, low]]
    got = read(write(tmp_path / "zones.geojson", zones), zones).rings
    for (west,), (east,) in zip(got[::2], got[1::2]):
        shared = set(pairs(west)) & set(pairs(east))
        assert len(pairs(west)) == len(pairs(east)) == len(shared) + 2
    assert 0.1 < sum(len(pairs(rings[0])) for rings in got) / sum(map(len, zones.values())) < 0.9


def test_a_zone_in_the_hole_of_another_has_the_points_of_the_hole(tmp_path):
    turn = np.linspace(0, 2 * np.pi, 400)[:-1]
    far = 0.02 * (1 + 0.2 * np.sin(5 * turn))  # a star
    star = np.round(np.column_stack([10.05 + far * np.cos(turn), 50.05 + far * np.sin(turn)]), 6).tolist()
    hole = star[150:0:-1] + star[:149:-1]  # it may begin anywhere, and go the other way
    zones = {1: polygon(square(10.0, 50.0, 0.1), hole), 2: [*star, star[0]]}
    got = read(write(tmp_path / "zones.geojson", zones), zones)
    outer, inner = got.rings
    assert [len(outer), len(inner)] == [2, 1] and 20 < len(pairs(inner[0])) < 200
    assert set(pairs(outer[1])) == set(pairs(inner[0])) and len(pairs(outer[1])) == len(pairs(inner[0]))
    assert inside(outer, got.x[0], got.y[0])  # the middle of the first zone is in the second
    assert inside(inner, got.x[1], got.y[1])


def test_the_point_of_a_zone_is_the_middle_of_its_area_without_the_holes(tmp_path):
    land, lake = square(0, 0, 24_000), square(16_000, 2000, 6000)
    zones = {1: polygon(land, lake), 2: polygon(land[::-1], lake[::-1])}  # whichever way the lines go round
    got = read(write(tmp_path / "zones.geojson", zones), zones)
    x = (24**2 * 12_000 - 6**2 * 19_000) / (24**2 - 6**2)
    west = [min(outline[::2]) for outline, _ in got.rings]
    assert got.x - west == pytest.approx([x, x], abs=1)


def test_small_islands_go_but_never_the_last_of_a_zone(tmp_path):
    parts = [[square(10.0, 50.0, 0.1)], [square(10.2, 50.0, 0.05)], [square(10.3, 50.0, 0.00003)]]
    zones = {
        1: {"type": "MultiPolygon", "coordinates": parts},
        2: square(10.4, 50.0, 0.00003),  # two metres wide, as is the last part of the first
        3: square(10.5, 50.0, 0.000001),  # nothing of it is left in whole metres
    }
    got = read(write(tmp_path / "zones.geojson", zones), zones)
    assert [rings and len(rings) for rings in got.rings] == [2, 1, None]
    assert len(pairs(got.rings[1][0])) == 4
    assert np.isfinite(got.x).all() and got.x[2] > got.x[1] > got.x[0]  # the third has a point


def test_a_corner_keeps_one_point_when_what_hung_on_it_is_gone(tmp_path):
    corner = [10_000, 10_000]
    zone = [[0, 0], [10_000, 0], corner, [10_002, 10_001], [10_001, 10_002], corner, [0, 10_000], [0, 0]]
    ((ring,),) = read(write(tmp_path / "zones.geojson", {1: zone}), [1]).rings
    assert len(pairs(ring)) == len(set(pairs(ring))) == 4


def test_a_file_on_a_flat_map_is_drawn_as_it_is(tmp_path):
    feet = {1: square(6_000_000, 2_000_000, 5000), 2: square(6_005_000, 2_000_000, 5000)}
    got = read(write(tmp_path / "feet.geojson", feet), feet)
    assert got.unit == "" and got.x.tolist() == [-2500, 2500] and got.y.tolist() == [0, 0]
    assert set(pairs(got.rings[0][0])) == {(-5000, -2500), (0, -2500), (0, 2500), (-5000, 2500)}
    # one in kilometres is drawn in metres, as only whole numbers are handed on
    km = {1: square(500, 6950, 1.5), 2: square(501.5, 6950, 1.5)}
    got = read(write(tmp_path / "km.geojson", km), km)
    assert got.unit == "" and set(pairs(got.rings[1][0])) == {(0, -7500), (15000, -7500), (15000, 7500), (0, 7500)}


def test_a_region_with_very_many_points_keeps_to_the_limit_and_loses_no_zone(tmp_path, monkeypatch):
    small = [[10.15 + x / 1000, 50.15 + y / 1000] for x, y in [(0, 0), (4, 0), (5, 1), (4, 4), (2, 5), (0, 4), (0, 0)]]
    zones = {**winding(), 10: small}  # half a kilometre wide, the others ten
    zones[5] = polygon(zones[5], small[::-1])
    file = write(tmp_path / "zones.geojson", zones)

    def drawn(most):
        monkeypatch.setattr(zone_shapes, "MOST", most)
        zone_shapes._read.cache_clear()
        got = read(file, zones).rings
        return sum(len(pairs(ring)) for rings in got for ring in rings), [area(pairs(rings[0])) for rings in got]

    (every, whole), (some, _), (least, still) = drawn(10**6), drawn(400), drawn(1)
    assert every > 500 and 300 < some <= 400 and least < 200
    assert still == pytest.approx(whole, rel=0.15)


# ---------------------------------------------------------------------- which shape is whose
@pytest.mark.parametrize("number", [lambda n: n, float, str, lambda n: f"{n:04d}"])
def test_a_zone_is_found_by_its_number_however_it_is_written(tmp_path, number):
    zones = {number(n): shape for n, shape in reversed(winding().items())}
    file = write(tmp_path / "zones.geojson", {**zones, number(99): square(30.0, 50.0, 0.1), None: None}, "TAZ")
    got = read(file, [7, 1, 12], "TAZ")
    assert got.rings[2] is None and np.isnan(got.x[2])  # no zone 12 in the file; and 99 is no zone, wherever it lies
    assert got.y[0] > got.y[1] and np.ptp(got.rings[0][0][::2]) < 10_000


def test_without_id_it_is_the_property_named_as_the_key_or_the_id_of_the_shape(tmp_path):
    zones = {1: square(10.0, 50.0, 0.1), 2: square(10.1, 50.0, 0.1)}
    assert read(write(tmp_path / "key.geojson", zones), zones).x.tolist() == [-3574, 3574]
    file = write(tmp_path / "own.geojson", zones, "other")
    said = json.loads(file.read_text())
    for feature in said["features"]:
        feature["id"], feature["properties"] = str(feature["properties"]["other"]), None
    file.write_text(json.dumps(said))
    assert read(file, zones).x.tolist() == read(file, zones, "id").x.tolist() == [-3574, 3574]


def test_ids_that_only_count_the_shapes_from_0_are_not_taken_for_zones(tmp_path):
    zones = {n: square(10.0 + n / 10, 50.0, 0.1) for n in (1, 2, 3)}
    file = write(tmp_path / "zones.geojson", zones, "TAZ")
    said = json.loads(file.read_text())
    for i, feature in enumerate(said["features"]):
        feature["id"] = str(i)  # as to_json of GeoPandas writes them
    file.write_text(json.dumps(said))
    with pytest.raises(DataError, match="Say under map: which one holds the zone's number, as id: TAZ"):
        read(file, zones)
    assert read(file, zones, "TAZ").x.tolist() == read(file, [0, 1, 2]).x.tolist()  # there is a zone 0, or it is said
    assert read(file, zones, "id").rings[2] is None


NO_ZONES = "is no GeoJSON of zones"


@pytest.mark.parametrize(
    ("text", "id", "says"),
    [
        ("PK\x03\x04", None, "is no GeoJSON file"),
        ('{"type": "Topology"}', None, f"{NO_ZONES}: it is a Topology, and a FeatureCollection is needed"),
        ("[1]", None, f"{NO_ZONES}: it is a list"),
        ({1: square(10, 50, 1)}, "TAZ", "has no property 'TAZ'; its shapes have name, zone_no"),
        ({1: square(10, 50, 1)}, "zone_nr", "has no property 'zone_nr'; did you mean 'zone_no'?"),
        ({1: square(10, 50, 1)}, None, "Say under map: which one holds the zone's number, as id: zone_no"),
        (
            {8: square(10, 50, 1)},
            None,
            "have name, zone_no. Say under map: which one holds the zone's number, with id:",
        ),
        ({8: square(10, 50, 1), 9: None}, "zone_no", "none of the zones: its zone_no is 8, 9, and the zones are 1, 2"),
        ({1: {"type": "Point", "coordinates": [10, 50]}}, "zone_no", "has no areas: a zone is a Polygon or a Multi"),
        ({1: polygon([[10, 50], [11, None], [12, 51]])}, "zone_no", f"{NO_ZONES}: the coordinates of a shape are not"),
        ({1: polygon([10, 50, 11])}, "zone_no", f"{NO_ZONES}: the coordinates"),
        ({1: polygon(5)}, "zone_no", f"{NO_ZONES}: the coordinates"),
        ({1: polygon([[10], [11], [12]])}, "zone_no", f"{NO_ZONES}: the coordinates"),
    ],
)
def test_a_file_that_does_not_fit_says_why(tmp_path, text, id, says):
    file = tmp_path / "zones.geojson"
    if isinstance(text, str):
        file.write_text(text, encoding="utf-8")
    else:
        write(file, text, "zone_no")
    with pytest.raises(DataError) as error:
        read(file, [1, 2], id)
    assert says in str(error.value) and str(file) in str(error.value)


# ---------------------------------------------------------------------- with the points of the zones table
def test_a_zone_without_a_shape_keeps_its_point(tmp_path):
    zones = {n: shape for n, shape in winding().items() if n != 5}
    given = ZoneMap((write(tmp_path / "zones.geojson", zones),), credit="Zones: us")
    # the points of the table are on another map: in kilometres, turned a little, and around another middle
    x, y = np.tile([0.0, 7.15, 14.3], 3), np.repeat([0.0, 11.13, 22.26], 3)
    x[3:6] += 7.15 / 2
    turned = x * 0.98 + y * 0.2 + 40, -x * 0.2 + y * 0.98 - 90
    table = Places(list(range(1, 10)), [""] * 9, *(v.tolist() for v in turned), "")
    got = zone_shapes.onto(table, given, "zone_id")
    assert got.shapes[4] is None and got.credit == "Zones: us" and got.unit == "metres" and not got.why
    assert abs(got.x[4] - (got.x[3] + got.x[5]) / 2) < 500 and abs(got.y[4] - (got.y[1] + got.y[7]) / 2) < 500
    # with points that say nothing of where the shapes are, or none, it is not on the map, which says so
    lost = np.random.default_rng(1).normal(size=(2, 9)).tolist()
    for other in (Places(table.ids, table.names, *lost), Places(table.ids, table.names)):
        got = zone_shapes.onto(other, given, "zone_id")
        assert got.x[4] is None and got.y[4] is None and None not in got.x[:4]
        assert got.why.startswith("not every zone is on the map") and got.why.endswith("no shape for 1 of them (5)")


def test_zones_whose_shapes_are_of_larger_ones_stand_at_the_point_of_theirs(tmp_path):
    file = write(tmp_path / "zones.geojson", {n: square(n / 100, 0, 0.01) for n in (7, 8)}, key="TAZ")
    table, given = Places([1, 2, 3, 4], ["a", "b", "c", "d"]), ZoneMap((file,), of="TAZ")
    got = zone_shapes.onto(table, given, "zone_id", [8, 7, 8, None])
    assert (got.ids, got.names, got.larger.ids, got.larger.of) == (table.ids, table.names, [7, 8], [1, 0, 1, -1])
    assert got.x[0] == got.x[2] > got.x[1] and got.x[3] is None and not got.why
    assert [shape is not None for shape in got.shapes] == [True, True, False, False]  # each shape once
    lost = zone_shapes.onto(table, given, "zone_id", [8, 7, 8, 9])
    assert lost.why.startswith("not every TAZ is on the map") and lost.why.endswith("no shape for 1 of them (9)")
    none = zone_shapes.onto(table, given, "zone_id")
    assert none.shapes is None and "no whole numbers in a column TAZ" in none.why


def test_without_the_file_the_zones_stay_as_they_are(tmp_path):
    table = Places([1, 2], ["", ""], [-5.0, 5.0], [0.0, None], "feet")
    assert zone_shapes.onto(table, None, "zone_id") is table
    gone = tmp_path / "zones.geojson"
    got = zone_shapes.onto(table, ZoneMap((gone,), credit="Zones: us"), "zone_id")
    assert got.why == f"the zones have no shapes: {gone} is not there, which map: in project.yaml names"
    assert (got.x, got.y, got.unit, got.shapes, got.credit) == (table.x, table.y, "feet", None, "")


# ---------------------------------------------------------------------- the settings
ENTITIES = """
entities:
  zones: {key: zone_id, attrs: {area: {}, x: {unit: feet}, y: {unit: feet}}}
  households: {key: household_id, attrs: [income], links: {home_zone: {to: zones}}}
"""
DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({
        "zone_id": range(1, 10), "area": [1.0] * 9, "x": [None, *range(8)], "y": [0.0, float("nan"), *range(7)],
    }, strict=False))
    world.add("households", pl.DataFrame({"household_id": [1, 2], "income": [1.0, 2.0]}))
    world.link("households.home_zone", [1, 2], [1, 5])
"""
STEP = "  - {python: steps.nothing, stage: first, reads: [zones.area], writes: [log]}\n"
MAP = "map: {zones: inputs/zones.geojson, id: TAZ, credit: 'Zones: us'}\n"


def project(root, more=""):
    return write_project(root, DATA, ENTITIES, STEP, code="def nothing(step):\n    pass\n", project="seed: 1\n" + more)


def shapes_of(root, zones=None, key="TAZ"):
    (root / "inputs").mkdir(exist_ok=True)
    return write(root / "inputs" / "zones.geojson", zones or winding(), key)


def child(root, parent, text=""):
    root.mkdir()
    (root / "project.yaml").write_text(f"extends: ../{parent.name}\n{text}", encoding="utf-8")
    return root


def notes(root):
    g = describe(root)
    assert not g.problems and not g.to_get  # a run starts without the file
    return g.notes


def test_a_project_writes_only_what_it_changes_and_shows_the_shapes_of_the_one_it_extends(tmp_path, capsys):
    parent = project(tmp_path / "region", MAP)
    own = child(tmp_path / "ours", parent, "map: {credit: 'Zones: them'}\n")
    first = ProjectDecl.load(own).zone_map
    assert first.file == own / "inputs/zones.geojson" and (first.id, first.credit) == ("TAZ", "Zones: them")
    there = shapes_of(parent)
    assert first.file.resolve() == there  # it came while the project was open
    assert main(["config", str(own)]) == 0
    rows = [line.split() for line in capsys.readouterr().out.splitlines() if line.startswith("  map.")]
    assert [row[0] for row in rows] == ["map.zones", "map.id", "map.credit"]
    assert rows[0][1:] == ["../region/inputs/zones.geojson", "../region"] and rows[2][-1] == "project.yaml"
    here = shapes_of(own)  # one of its own comes first
    assert ProjectDecl.load(own).zone_map.file == here
    assert ProjectDecl.load(child(tmp_path / "none", parent, "map: null\n")).zone_map is None


def test_the_file_may_be_where_local_yaml_has_the_inputs(tmp_path):
    root = project(tmp_path / "region", MAP)
    (tmp_path / "data").mkdir()
    (root / "local.yaml").write_text("inputs_dir: ../data\n")
    assert "is not there" in notes(root)[0]
    file = write(tmp_path / "data" / "zones.geojson", winding(), "TAZ")
    assert ProjectDecl.load(root).zone_map.file.resolve() == file and not notes(root)


def test_check_says_what_is_wrong_with_the_file_and_passes(tmp_path):
    fetch = "fetch: {the shapes: {files: [zones.geojson], command: get-them}}\n"
    root = project(tmp_path / "region", MAP + fetch)
    (note,) = notes(root)
    assert "map: inputs/zones.geojson is not there, so `choicegraph ui` draws its maps without the shapes" in note
    assert "get-them" in note
    shapes_of(root, key="TAZ1454")
    assert notes(root) == ["map: inputs/zones.geojson has no property 'TAZ'; did you mean 'TAZ1454'?"]
    shapes_of(root)
    assert not notes(root)
    said = (root / "project.yaml").read_text(encoding="utf-8")
    (root / "project.yaml").write_text(said.replace(MAP, MAP.replace("}", ", of: district}")), encoding="utf-8")
    (note,) = notes(root)
    assert note.startswith("map: of: names district, which is not among the columns of zones in entities.yaml")


def test_check_says_when_no_property_is_called_as_the_key_and_the_block_names_none(tmp_path):
    root = project(tmp_path / "region", "map: {zones: inputs/zones.geojson}\n")
    file = shapes_of(root)
    (note,) = notes(root)
    assert note.startswith(
        "map: inputs/zones.geojson has no property 'zone_id'; its shapes have name, TAZ. Say under map:"
    )
    said = json.loads(file.read_text(encoding="utf-8"))
    said["features"][0]["id"] = 1  # then it is that one
    file.write_text(json.dumps(said), encoding="utf-8")
    assert not notes(root)
    shapes_of(root, key="zone_id")
    assert not notes(root)


def test_the_places_of_the_nodes_need_no_shapes(tmp_path):
    root = project(tmp_path / "region", "map: {nodes: inputs/nodes.csv}\n")
    given = ProjectDecl.load(root).zone_map
    assert not given.places and given.nodes == root / "inputs/nodes.csv"
    (note,) = notes(root)
    assert "map: inputs/nodes.csv is not there, so `choicegraph ui` can't draw the roads and the transit lines" in note
    (root / "inputs").mkdir()
    (root / "inputs" / "nodes.csv").write_text("node,lon,lat\n1,10.0,50.0\n")
    assert not notes(root)
    assert ProjectDecl.load(child(tmp_path / "ours", root)).zone_map.nodes.resolve() == root / "inputs/nodes.csv"


def test_a_file_in_the_home_of_nobody_is_not_there(tmp_path):
    (note,) = notes(project(tmp_path / "region", "map: {zones: ~nosuchuser/zones.geojson}\n"))
    # Windows has a folder for every name, and no word on whether somebody goes by it
    assert "nosuchuser" in note and "zones.geojson is not there" in note


def test_a_block_that_names_no_file_is_refused(tmp_path):
    with pytest.raises(SpecError, match="map: needs zones:, the file with the shapes of the zones"):
        ProjectDecl.load(project(tmp_path / "region", "map: {id: TAZ}\n"))
    with pytest.raises(SpecError, match="shapes"):
        ProjectDecl.load(project(tmp_path / "other", "map: {shapes: inputs/zones.geojson}\n"))


# ---------------------------------------------------------------------- the screen
def test_the_map_of_a_run_made_before_the_block(tmp_path):
    root = project(tmp_path / "region")
    model = choicegraph.open(root, run_dir=root / "runs" / "base")
    model.simulate()
    model.save()
    screen = Households(Dashboard(Workspace(root)))

    def seen():
        got = screen.map_of("base")
        json.dumps(got, allow_nan=False)
        return got

    got = seen()
    # a zone that has only half a point, in the table
    assert (got["points"]["x"][:2], got["points"]["y"][:2]) == ([None, -4], [-3, None])
    assert got["shapes"] is None and got["unit"] == "feet" and not got["why"]

    text = (root / "project.yaml").read_text()
    (root / "project.yaml").write_text(MAP + text)
    got = seen()
    missing = "inputs/zones.geojson is not there, which map: in project.yaml names"
    assert got["why"] == f"the zones have no shapes: {missing}"
    assert got["shapes"] is None and got["points"]["x"][1] == -4 and got["credit"] == ""
    file = shapes_of(root)
    got = seen()
    assert [len(rings) for rings in got["shapes"]] == [1] * 9 and not got["why"]
    assert (got["unit"], got["credit"]) == ("metres", "Zones: us") and None not in got["points"]["x"]
    assert status(root / "runs" / "base").stale == []  # nothing of the run hangs on it
    with ThreadPoolExecutor(1) as pool, screen.opened("base"):  # it is there while the list of the households is made
        assert pool.submit(seen).result(timeout=10) == got

    write(file, {1: square(10.0, 50.0, 0.1), 2: square(10.1, 50.0, 0.1)}, "TAZ")  # it is read again when it changes
    os.utime(file, (time.time() + 5,) * 2)
    assert [rings is None for rings in seen()["shapes"]] == [False] * 2 + [True] * 7


def test_a_run_shows_the_shapes_it_was_made_with_when_the_project_says_nothing_now(tmp_path):
    root = project(tmp_path / "region", MAP)
    model = choicegraph.open(root, run_dir=root / "runs" / "base")
    model.simulate()  # though the file is not there
    model.save()
    shapes_of(root)
    (root / "project.yaml").write_text((root / "project.yaml").read_text().replace(MAP, ""))
    got = Households(Dashboard(Workspace(root))).map_of("base")
    assert got["credit"] == "Zones: us" and None not in got["shapes"]


def test_zones_with_only_a_longitude_and_a_latitude_can_be_found_on_the_earth():
    columns = {"zone_id": pl.Series([1, 2]), "lon": pl.Series([10.0, 10.2]), "lat": pl.Series([50.0, 50.4])}
    attrs = {name: SimpleNamespace(unit="") for name in ("lon", "lat")}
    run = SimpleNamespace(
        tables=SimpleNamespace(zones="zones"),
        decl=SimpleNamespace(entities={"zones": SimpleNamespace(key="zone_id", attrs=attrs)}),
        columns=SimpleNamespace(stored=lambda table, name: columns[name]),
    )
    got = zone_names.of(run)
    assert [got.globe.lon + x / got.globe.east for x in got.x] == pytest.approx([10.0, 10.2])
    assert [got.globe.lat + y / got.globe.north for y in got.y] == pytest.approx([50.0, 50.4])
