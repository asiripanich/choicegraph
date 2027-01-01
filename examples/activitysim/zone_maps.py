"""The shapes of the zones of ActivitySim's examples, which its data lack: from the agency that drew them, for the maps of the app.

`add` cuts a file of the whole region to the zones that a project has, writes them to its inputs/zones.geojson, and names that file
under `map:` of project.yaml. The shapes are checked against the sizes that the zones table has: zones that were numbered anew
would have the same numbers, and be other places.

PSRC's small zones are the blocks of the 2010 census, and a zone's number is the row of its block in the Census Bureau's file of King
County, counted from 1. PSRC says so nowhere. It was found by trying: with it all 487 zones of the small data lie in the large
zone (TAZ) that their table names, by the shapes that PSRC publishes of those.

The shapes of SEMCOG's small zones are not published, so its map is of the large ones (TAZ), and `of:` under `map:` says so. They are in the
Census Bureau's file of the traffic analysis zones of 2010, where they have other numbers. Those of the small data are in Washtenaw County,
and a zone's number is its place there by the Bureau's number, counted from 2042: so each has the very outline that SEMCOG gives it in a
file of its own, which names no licence. In some other parts of the region the two orders differ, so the larger data get no map.

MWCOG itself gives the shapes of its zones out on request, and names no licence. The District of Columbia publishes those inside it, where all
the zones of the small data are, under CC BY 4.0. They come from its map server, so when that is away or its data have changed there is no map.
"""

from __future__ import annotations

import json
import sys
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl
import yaml

from choicegraph.core.settings import zone_files
from choicegraph.errors import DataError

BENCH = Path(__file__).resolve().parents[2] / "benchmarks" / "aequilibrae"
FILE = "zones.geojson"
DECIMALS = 5  # of a degree: a metre
KM_A_DEGREE = 111.32
ACRE, SQUARE_MILE = 1 / 247.105, 2.58999  # in square kilometres


@dataclass(frozen=True)
class Source:
    address: str  # the folder of the files
    credit: str
    id: str = ""  # the property with the zone's number; "": it is the row of the shape, from 1
    sha256: Mapping[str, str] = field(default_factory=dict)  # of the files, that with the shapes first
    size: str = ""  # the column of the zones table with their size
    unit: float = ACRE  # of that column, in square kilometres
    of: str = (
        ""  # the column of the zones table with the larger zones that the shapes are of; "": they are of the zones
    )
    county: str = ""  # only its shapes, which are numbered in the order of `id`, not by it: enough for the small data
    first: int = 1  # the number of the first of those
    live: bool = False  # the file is the answer of a server: without it, or with another one, the project gets no map
    share: float = 1.0  # of a zone's area that the column counts, for half the zones


MTC = Source(
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies",
    "Zones: Metropolitan Transportation Commission",
    "TAZ1454",
    {
        "bayarea_rtaz1454_rev1_WGS84.shp": "855c0110f03da0065784c26d4de2d28137d572eb8e4696f2c276a6138c643593",
        "bayarea_rtaz1454_rev1_WGS84.dbf": "7c36a2bcda3e803f56ec6c74b33c726a5248613f3d3c9e5daeba90f7b60dfc60",
        "bayarea_rtaz1454_rev1_WGS84.prj": "a02a27b1d1982c8516d83398e85a3c8b1aef1713c13ef4d84d7bde17430c07c4",
    },
    "TOTACRE",
)
SOURCES = {
    "mtc": MTC,
    "mtc-extended": MTC,
    "arc": Source(  # of ABMVIZ, which the agency's open data gives under CC BY 4.0: arcgis.com/home/item.html?id=19ff581cec8340bebc12f6ebb23c98d1
        "https://raw.githubusercontent.com/atlregional/ABMVIZ_MTP24TIP5/cee005ee8e8283e503cc81b7e499f7fc05c8a918/data",
        "Zones: Atlanta Regional Commission, CC BY 4.0",
        "MTAZ10",
        {"ZoneShape.GeoJSON": "114396f14296b2e212c7f7997cbf52579fd8806a4c05f2c7be02b0a815675207"},
        "acres",
    ),
    "mwcog": Source(  # arcgis.com/home/item.html?id=c07b6b2053ed4ba8b939b581e3288a4d states the licence
        "https://maps2.dcgis.dc.gov/dcgis/rest/services/DCGIS_DATA/Demographic_WebMercator/MapServer/23/query?where=1%3D1&outFields=TAZ"
        "&orderByFields=TAZ&outSR=4326&geometryPrecision=6&f=geojson&as=",  # the server passes over `as`, which takes the file's name
        "Zones: Metropolitan Washington Council of Governments, District of Columbia, CC BY 4.0",
        "TAZ",
        {"zones.geojson": "63dd535902cbbfc07de304a0bde63ac8b6faa90e864f4447267ff6666c7cd6cd"},
        "LANDAREA",
        unit=SQUARE_MILE,
        live=True,
    ),
    "psrc": Source(
        "https://www2.census.gov/geo/tiger/TIGER2010/TABBLOCK/2010",
        "Zones: U.S. Census Bureau, blocks of 2010",
        sha256={"tl_2010_53033_tabblock10.zip": "7d43d4b08dcc8a8d13c14caad3e28574b8fa28f67796792323eaa620280e2282"},
        size="TOTACRE",
        share=0.66,  # it counts the parcels, not the streets
    ),
    "semcog": Source(
        "https://www2.census.gov/geo/tiger/TIGER2010/TAZ/2010",
        "Zones: U.S. Census Bureau, traffic analysis zones of 2010",
        "TAZCE10",
        {"tl_2011_26_taz10.zip": "be7b745e6b78eb3cd7e1b1f6f29a01e48fb5e6a474c7f2b58607652540b7a2ba"},
        "tot_acres",
        of="TAZ",
        county="161",
        first=2042,
    ),
}


def fetched(name: str, cache: Path) -> Path:
    """The file with the shapes of the zones of model `name`, and of others, downloaded into `cache` when it is not there."""
    source, folder = SOURCES[name], cache / "zones" / name
    sys.path.insert(0, str(BENCH))
    from network import fetch

    file = fetch(folder, source.address, dict(source.sha256))[next(iter(source.sha256))]
    if file.suffix != ".zip":
        return file
    with zipfile.ZipFile(file) as packed:
        for part in (".shp", ".dbf", ".prj"):
            packed.extract(file.with_suffix(part).name, folder)
    return file.with_suffix(".shp")


def add(name: str, project: Path, cache: Path, larger: bool = False) -> None:
    """Give the project the shapes of its zones. Nothing, for a model without a source. larger: it has the data of more of the region."""
    if name not in SOURCES or (larger and (SOURCES[name].county or SOURCES[name].live)):
        return
    source, settings = SOURCES[name], project / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    table = yaml.safe_load(text)["inputs"]["zones"]
    key = next((was for was, now in table.get("rename", {}).items() if now == "zone_id"), "zone_id")
    zones = pl.read_csv(project / "inputs" / f"{table['file']}.csv", infer_schema_length=None)
    if source.of:
        key, zones = source.of, zones.group_by(source.of).agg(pl.col(source.size).sum()).sort(source.of)
    numbers = zones[key].to_list()
    try:
        file = fetched(name, cache)
    except (OSError, SystemExit) as exc:
        if not source.live:
            raise
        print(f"{name} gets no shapes of its zones: {exc}", file=sys.stderr)
        return
    try:
        shapes = cut(file, source, numbers)
    except DataError as exc:  # pyproj is not here
        print(f"{name} gets no map: {exc}")
        return
    check(shapes, dict(zip(numbers, (zones[source.size] * source.unit / source.share).to_list(), strict=True)))
    name_of_id = source.of or "zone_id"
    features = [
        {
            "type": "Feature",
            "properties": {name_of_id: zone},
            "geometry": {"type": "MultiPolygon", "coordinates": shape},
        }
        for zone, shape in shapes.items()
    ]
    body = json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
    (project / "inputs" / FILE).write_text(body, encoding="utf-8")
    text += f'\nmap:\n  zones: inputs/{FILE}\n  id: {name_of_id}\n  credit: "{source.credit}"\n'
    if source.of:
        text += f"  of: {source.of}  # these are larger than the zones, whose own shapes are not published\n"
        entities = project / "packages" / "activitysim" / "entities.yaml"
        was, attrs = entities.read_text(encoding="utf-8"), "  zones:\n    key: zone_id\n    attrs:\n"
        if was.count(attrs) != 1:
            raise SystemExit(f"{entities} does not list the columns of the zones as this script knows them")
        now = was.replace(attrs, f"{attrs}    - {source.of}\n")  # no model reads it, so the import leaves it out
        entities.write_text(now, encoding="utf-8")
    settings.write_text(text, encoding="utf-8")


def cut(file: Path, source: Source, zones: list[int]) -> dict[int, list]:
    """The polygons of these zones, each an outline with its holes, in degrees."""
    given = zone_files.read(file)
    wanted, shapes, lines = set(zones), {}, []
    for i, zone in _numbers(given, source):
        if zone not in wanted:
            continue
        lines += [(zone, np.array(line, dtype=float)[:, :2], sign) for line, sign in given.rings(i)]
    for (zone, _, sign), points in zip(lines, _degrees(given, [line for _, line, _ in lines]), strict=True):
        keep = np.append(True, (np.diff(points, axis=0) != 0).any(axis=1))
        polygons = shapes.setdefault(zone, [])
        if sign > 0:
            polygons.append([points[keep].tolist()])
        else:
            polygons[-1].append(points[keep].tolist())
    gone = sorted(wanted - shapes.keys())
    if 10 * len(gone) > len(wanted):  # a few can be places outside the region, where roads enter it
        raise SystemExit(
            f"{file} has no shape for {len(gone)} zones, such as {gone[:5]}: it is not of this model's zones"
        )
    return shapes


def _numbers(given: zone_files.ZoneFile, source: Source) -> list[tuple[int, int]]:
    """The rows of the file with the number of each zone."""
    if not source.id:
        return [(i, i + 1) for i in range(len(next(iter(given.columns.values()))))]
    named = given.columns[source.id]
    if not source.county:
        return [(i, int(float(number))) for i, number in enumerate(named)]
    inside = [i for i, county in enumerate(given.columns["COUNTYFP10"]) if county == source.county]
    return [(i, source.first + place) for place, i in enumerate(sorted(inside, key=lambda i: named[i]))]


def _degrees(given: zone_files.ZoneFile, lines: list[np.ndarray]) -> list[np.ndarray]:
    """The lines in degrees, rounded."""
    if not lines:
        return []
    points = np.concatenate(lines)
    if given.system is not None and not given.system.degrees:
        found = zone_files.to_degrees(given.system, *points.T)
        if isinstance(found, str):
            raise DataError(found)
        points = np.column_stack(found)
    return np.split(np.round(points, DECIMALS), np.cumsum([len(line) for line in lines])[:-1])


def area(polygons: list) -> float:
    """In square kilometres."""
    total = 0.0
    for polygon in polygons:
        for k, ring in enumerate(polygon):
            points = np.array(ring) - ring[0]
            x, y = (points * [np.cos(np.radians(ring[0][1])) * KM_A_DEGREE, KM_A_DEGREE]).T
            total += (-1 if k else 1) * abs(x[:-1] @ y[1:] - x[1:] @ y[:-1]) / 2
    return total


def check(shapes: dict[int, list], sizes: dict[int, float]) -> None:
    """Stop when the shapes are not as large as the zones table says."""
    said = np.array([sizes[zone] for zone in shapes])
    off = np.median(np.abs(np.array([area(shape) for shape in shapes.values()]) / np.maximum(said, 1e-3) - 1))
    if off > 0.2:  # the right numbers give 7% or less, and those of the next zone 45% and more
        raise SystemExit(f"half the shapes are {off:.0%} or more off the sizes that the zones table says: other zones")
