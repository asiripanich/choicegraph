"""The shapes of the zones of ActivitySim's examples, which its data lack: from the agency that drew them, for the maps of the app.

`add` cuts a file of the whole region to the zones that a project has, writes them to its inputs/zones.geojson, and names that file
under `map:` of project.yaml. Each file is checked against its checksum, and `area` against the zones' own sizes, where their table
has those: zones that were numbered anew would have the numbers and other places.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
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
ACRES = 247.105  # in a square kilometre


@dataclass(frozen=True)
class Source:
    address: str  # the folder of the files
    sha256: Mapping[str, str]  # the first file is the one with the shapes
    id: str  # its property with the zone's number
    credit: str
    acres: str = ""  # the column of the zones table with their size


MTC = Source(
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies",
    {
        "bayarea_rtaz1454_rev1_WGS84.shp": "855c0110f03da0065784c26d4de2d28137d572eb8e4696f2c276a6138c643593",
        "bayarea_rtaz1454_rev1_WGS84.dbf": "7c36a2bcda3e803f56ec6c74b33c726a5248613f3d3c9e5daeba90f7b60dfc60",
        "bayarea_rtaz1454_rev1_WGS84.prj": "a02a27b1d1982c8516d83398e85a3c8b1aef1713c13ef4d84d7bde17430c07c4",
    },
    "TAZ1454",
    "Zones: Metropolitan Transportation Commission",
    "TOTACRE",
)
SOURCES = {
    "mtc": MTC,
    "mtc-extended": MTC,
    "arc": Source(
        "https://raw.githubusercontent.com/RSGInc/ActivityViz_Data/6ac2d89b3f671081c214a26e9029b819a55d99af/data/atlanta",
        {"ZoneShape.GeoJSON": "76d8b0c293d1d4ec91b5f263010d0816bb381ab96c2768e128176ac7c598d373"},
        "id",
        "Zones: Atlanta Regional Commission",
        "acres",
    ),
}


def fetched(name: str, cache: Path) -> Path:
    """The file with the shapes of model `name`'s region, downloaded into `cache` when it is not there."""
    sys.path.insert(0, str(BENCH))
    from network import fetch

    source = SOURCES[name]
    files = fetch(cache / "zones" / name, source.address, dict(source.sha256))
    return files[next(iter(source.sha256))]


def add(name: str, project: Path, cache: Path) -> None:
    """Give the project the shapes of its zones. Nothing, for a model without a source."""
    if name not in SOURCES:
        return
    source, settings = SOURCES[name], project / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    table = yaml.safe_load(text)["inputs"]["zones"]
    key = next((was for was, now in table.get("rename", {}).items() if now == "zone_id"), "zone_id")
    zones = pl.read_csv(project / "inputs" / f"{table['file']}.csv", infer_schema_length=None)
    shapes = cut(fetched(name, cache), source.id, zones[key].to_list())
    if source.acres:
        check(shapes, dict(zip(zones[key].to_list(), zones[source.acres].to_list(), strict=True)))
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
    for i, number in enumerate(given.columns[key]):
        if (zone := int(float(number))) not in wanted:
            continue
        for line, sign in given.rings(i):
            points = np.round(np.array(line, dtype=float)[:, :2], DECIMALS)  # ActivityViz writes its numbers as text
            keep = np.append(True, (np.diff(points, axis=0) != 0).any(axis=1))
            polygons = shapes.setdefault(zone, [])
            if sign > 0:
                polygons.append([points[keep].tolist()])
            else:
                polygons[-1].append(points[keep].tolist())
    if gone := sorted(wanted - shapes.keys()):
        raise SystemExit(f"{file} has no shape for the zones {gone[:10]}: it is not of this model's zones")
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


def check(shapes: dict[int, list], acres: dict[int, float]) -> None:
    """Stop when the shapes are not as large as the zones table says."""
    said = np.array([acres[zone] / ACRES for zone in shapes])
    off = np.median(np.abs(np.array([area(shape) for shape in shapes.values()]) / np.maximum(said, 1e-3) - 1))
    if off > 0.05:
        raise SystemExit(f"half the shapes are {off:.0%} or more off the sizes that the zones table says: other zones")
