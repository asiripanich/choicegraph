"""The shapes of the zones of ActivitySim's examples, which its data lack: from the agency that drew them, for the maps of the app.

`add` cuts a file of the whole region to the zones that a project has, writes them to its inputs/zones.geojson, and names that file
under `map:` of project.yaml. The shapes are checked against the sizes that the zones table has: zones that were numbered anew
would have the same numbers, and be other places.

PSRC's small zones are the blocks of the 2010 census, and a zone's number is the row of its block in the Census Bureau's file of King
County, counted from 1. PSRC says so nowhere. It was found by trying: with it all 487 zones of the small data lie in the large
zone (TAZ) that their table names, by the shapes that PSRC publishes of those.

SEMCOG has no map. It publishes the shapes of its large zones, and not of the small ones, which are the zones of its model.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl
import yaml

from choicegraph.core.settings import zone_files

BENCH = Path(__file__).resolve().parents[2] / "benchmarks" / "aequilibrae"
FILE = "zones.geojson"
DECIMALS = 5  # of a degree: a metre
KM_A_DEGREE = 111.32
ACRE, SQUARE_MILE = 1 / 247.105, 2.58999  # in square kilometres


@dataclass(frozen=True)
class Source:
    address: str  # the folder of the files, or the layer of a map server
    credit: str
    id: str = ""  # the property with the zone's number; "": it is the row of the shape, from 1
    sha256: Mapping[str, str] | None = (
        None  # of the files, that with the shapes first; None: a map server, which has no files
    )
    size: str = ""  # the column of the zones table with their size
    unit: float = ACRE  # of that column, in square kilometres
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
    "mwcog": Source(
        "https://gis.mwcog.org/wa/rest/services/RTDC/TAZ/MapServer/0",
        "Zones: Metropolitan Washington Council of Governments",
        "TAZ",
        size="LANDAREA",
        unit=SQUARE_MILE,
    ),
    "psrc": Source(
        "https://www2.census.gov/geo/tiger/TIGER2010/TABBLOCK/2010",
        "Zones: U.S. Census Bureau, blocks of 2010",
        sha256={"tl_2010_53033_tabblock10.zip": "7d43d4b08dcc8a8d13c14caad3e28574b8fa28f67796792323eaa620280e2282"},
        size="TOTACRE",
        share=0.66,  # it counts the parcels, not the streets
    ),
}


def fetched(name: str, cache: Path, zones: Sequence[int]) -> Path:
    """The file with the shapes of these zones of model `name`, and maybe of others, downloaded into `cache` when it is not there."""
    source, folder = SOURCES[name], cache / "zones" / name
    if source.sha256 is None:
        return _asked(source, folder / f"{len(zones)}-from-{min(zones)}-to-{max(zones)}.geojson", zones)
    sys.path.insert(0, str(BENCH))
    from network import fetch

    file = fetch(folder, source.address, dict(source.sha256))[next(iter(source.sha256))]
    if file.suffix != ".zip":
        return file
    with zipfile.ZipFile(file) as packed:
        for part in (".shp", ".dbf", ".prj"):
            packed.extract(file.with_suffix(part).name, folder)
    return file.with_suffix(".shp")


def _asked(source: Source, file: Path, zones: Sequence[int]) -> Path:
    """What a map server says of these zones, a few hundred at a time."""
    features = []
    for k in range(0, 0 if file.is_file() else len(zones), 200):
        some = ",".join(map(str, zones[k : k + 200]))
        asks = {"where": f"{source.id} IN ({some})", "outFields": source.id, "outSR": "4326", "f": "geojson"}
        body = urllib.parse.urlencode({**asks, "geometryPrecision": DECIMALS}).encode()
        with urllib.request.urlopen(f"{source.address}/query", body, timeout=60) as answer:
            said = json.load(answer)
        if "features" not in said:
            raise SystemExit(f"{source.address} did not give the zones: {said}")
        features += said["features"]
    if features:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return file


def add(name: str, project: Path, cache: Path) -> None:
    """Give the project the shapes of its zones. Nothing, for a model without a source."""
    if name not in SOURCES:
        return
    source, settings = SOURCES[name], project / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    table = yaml.safe_load(text)["inputs"]["zones"]
    key = next((was for was, now in table.get("rename", {}).items() if now == "zone_id"), "zone_id")
    zones = pl.read_csv(project / "inputs" / f"{table['file']}.csv", infer_schema_length=None)
    numbers = zones[key].to_list()
    shapes = cut(fetched(name, cache, numbers), source.id, numbers)
    check(shapes, dict(zip(numbers, (zones[source.size] * source.unit / source.share).to_list(), strict=True)))
    features = [
        {"type": "Feature", "properties": {"zone_id": zone}, "geometry": {"type": "MultiPolygon", "coordinates": shape}}
        for zone, shape in shapes.items()
    ]
    body = json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
    (project / "inputs" / FILE).write_text(body, encoding="utf-8")
    text += f'\nmap:\n  zones: inputs/{FILE}\n  id: zone_id\n  credit: "{source.credit}"\n'
    settings.write_text(text, encoding="utf-8")


def cut(file: Path, key: str, zones: list[int]) -> dict[int, list]:
    """The polygons of these zones, each an outline with its holes, in degrees."""
    given = zone_files.read(file)
    wanted, shapes = set(zones), {}
    rows = range(1, 1 + len(next(iter(given.columns.values()))))
    for i, number in enumerate(given.columns[key] if key else rows):
        if (zone := int(float(number))) not in wanted:
            continue
        for line, sign in given.rings(i):
            points = np.round(np.array(line, dtype=float)[:, :2], DECIMALS)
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
