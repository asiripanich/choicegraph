"""MTC's 2015 road network (Travel Model One) as a links table for the AequilibraE extension.

    python benchmarks/aequilibrae/network.py CACHE_DIR links.parquet

Writes nodes.parquet beside it too: where each end of a link is, for the maps of `choicegraph ui`. The links have a
name there as well ("I-80 east, Berkeley"), which no model reads.

Downloads the links and nodes tables from a fixed commit of
github.com/BayAreaMetro/TM1_2015_Base_Network into CACHE_DIR, unless they are there, and
stops if a file isn't the one recorded here. The files are read only as data. That
repository states no licence, so they are never copied into this one.

The columns and rules come from MTC's own assignment scripts (BayAreaMetro/travel-model-one, HwyAssign.job), and the
costs a mile and values of time from the network itself (AUTOOPC, SMTROPC, LRTROPC, VOT, TRUCKVOT).
"""

import hashlib
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import polars as pl

COMMIT = "a5c0e107e02bac355d08b873439dcc6594f1a9f1"
SOURCE = f"https://raw.githubusercontent.com/BayAreaMetro/TM1_2015_Base_Network/{COMMIT}/shapefile"
SHA256 = {
    "freeflow_links.dbf": "c584ab1cd8b79e70f95acb07286b23e4cbde9444a2e8592763bf0bc6a8519533",
    "freeflow_nodes.dbf": "cd9ee6781c88d3ae1bc1cfac3cac5b3d39d30566292b35ed568d3df96d623d03",
}
CENTROIDS = (1, 1475)  # 1454 zones, then 21 places where roads leave the region

WAITS = (5, 15, 45, 90, 180)  # seconds before a busy server is asked again

PERIODS = ("EA", "AM", "MD", "PM", "EV")
HOV_PERIODS = ("AM", "PM")  # carpool lanes are open to everyone in the other periods
CONNECTOR = 6  # facility type
CARPOOL = {"DA": (2, 3), "S2": (3,), "S3": ()}  # USE codes each class may not drive on
COST_SHARE = {"DA": 1.0, "S2": 1.75, "S3": 2.5}  # people who share a toll
CENTS_PER_MILE, DOLLARS_PER_HOUR = 13.73, 15.0
TRUCKS = {"SML": (27.46, (2, 3)), "LRG": (41.19, (2, 3, 4))}  # cents a mile, and the USE codes closed to each
TRUCK_DOLLARS_PER_HOUR = 30.0
KINDS = {
    1: "Freeway ramp",
    2: "Freeway",
    3: "Expressway",
    4: "Local street",
    5: "Ramp",
    7: "Main road",
}  # facility types
INTERSTATES = (80, 280, 380, 505, 580, 680, 780, 880, 980)
DIRECTIONS = {"N": " north", "S": " south", "E": " east", "W": " west"}
EXPRESS_LANE = 31  # toll classes from here on are lanes a driver chooses to pay for


def fetch(cache: Path, source: str, sha256: dict[str, str]) -> dict[str, Path]:
    """The files of `source` in `cache`, downloaded if they aren't there, each one checked.

    A download that stopped halfway (`NAME.part`) goes on from where it stopped. A file that fails
    its check (a cut-short or resumed download that came out wrong) is deleted and downloaded
    once more from the start; only a second failure stops the script, naming both sizes.
    """
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, want in sha256.items():
        path = out[name] = cache / name
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in (1, 2):
            if not path.exists():
                _download(f"{source}/{name}", path)
            with path.open("rb") as f:
                got = hashlib.file_digest(f, "sha256").hexdigest()
            if got == want:
                break
            size = path.stat().st_size
            path.unlink()
            path.with_name(f"{name}.part").unlink(missing_ok=True)
            if attempt == 2:
                raise SystemExit(
                    f"{path} is not the file this script expects: sha256 {got} ({size} bytes), not {want}. "
                    "Nothing was used. Downloaded twice from the start with the same result: something between "
                    "this machine and the source changes the file (a proxy, or line-ending conversion)."
                )
    return out


def _download(url: str, path: Path) -> None:
    """`url` into `path`, whole or not at all; a download cut short (`NAME.part`) goes on from where it stopped."""
    part = path.with_name(f"{path.name}.part")
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with _answer(request) as r:
        if have and r.status != 206:  # the server sent the whole file again
            have = 0
        with part.open("ab" if have else "wb") as f:
            shutil.copyfileobj(r, f)
    part.rename(path)


def _answer(request: urllib.request.Request):
    """The server's answer. One that is too busy for the moment (503) is asked again, some minutes long."""
    for wait in WAITS:
        try:
            return urllib.request.urlopen(request, timeout=120)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504):
                raise
            print(f"{request.full_url}: {error}; asking again in {wait} s", flush=True)
            time.sleep(wait)
    return urllib.request.urlopen(request, timeout=120)


def read_dbf(path: Path) -> pl.DataFrame:
    """A dBase III table's numbers and text: fixed-width rows after a header that lists the fields."""
    data = path.read_bytes()
    rows, header, width = (int.from_bytes(data[a:b], "little") for a, b in ((4, 8), (8, 10), (10, 12)))
    fields, at = [("deleted", "S1")], 32
    numeric = []
    while data[at] != 0x0D:
        name = data[at : at + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, f"S{data[at + 16]}"))
        if chr(data[at + 11]) in "NF":
            numeric.append(name)
        at += 32
    dtype = np.dtype(fields)
    if dtype.itemsize != width or len(data) < header + rows * width:
        raise SystemExit(f"{path}: the header doesn't match the rows")
    table = np.frombuffer(data, dtype, rows, header)
    if (table["deleted"] != b" ").any():
        raise SystemExit(f"{path}: holds deleted rows")
    return pl.DataFrame(
        {
            n: np.where(np.char.strip(table[n]) == b"", b"nan", table[n]).astype(float)
            if n in numeric
            else table[n].astype(str)
            for n, _ in fields[1:]
        }
    )


def links_table(raw: pl.DataFrame) -> pl.DataFrame:
    """One row per direction: minutes, vehicles an hour, the delay curve's numbers, and for
    each class and period the cost in minutes and whether the link is closed to it."""
    connector, fixed = pl.col("FT") == CONNECTOR, pl.col("TSIN") == 1
    columns = {
        "from_node": pl.col("A").cast(pl.Int64),
        "to_node": pl.col("B").cast(pl.Int64),
        "distance": pl.col("DISTANCE"),
        # a few connectors take no time, which an assignment can't have: they get 0.6 seconds
        "free_flow_time": pl.when(fixed).then("OT").otherwise(pl.col("DISTANCE") / pl.col("FFS") * 60).clip(0.01),
        # connectors don't congest: alpha is 0 and the capacity is only a number above 0
        "capacity": pl.when(connector).then(1e6).otherwise(pl.col("CAP") * pl.col("LANES")),
        # MTC's freeway curve, 1 + 0.2 (v / 0.75 c)^6, on every road that congests. MTC uses
        # Akcelik's on other roads; AequilibraE takes one kind of curve at a time.
        "alpha": pl.when(connector | fixed).then(0.0).otherwise(0.2 / 0.75**6),
    }
    for period in PERIODS:
        for cls, barred in CARPOOL.items():
            toll = pl.col(f"TOLL{period}_{cls}")
            cents = pl.col("DISTANCE") * CENTS_PER_MILE + toll / COST_SHARE[cls]
            columns[f"cost_{cls}_{period}"] = cents / 100 / DOLLARS_PER_HOUR * 60
            carpool = pl.col("USE").cast(pl.Int64).is_in(barred) if period in HOV_PERIODS else pl.lit(False)
            columns[f"closed_{cls}_PAY_{period}"] = carpool
            columns[f"closed_{cls}_FREE_{period}"] = carpool | ((pl.col("TOLLCLASS") >= EXPRESS_LANE) & (toll > 0))
        for cls, (cents_per_mile, barred) in TRUCKS.items():  # small (2 and 3 axles) and large (4 or more)
            toll = pl.col(f"TOLL{period}_{cls}")
            cents = pl.col("DISTANCE") * cents_per_mile + toll
            columns[f"cost_{cls}_{period}"] = cents / 100 / TRUCK_DOLLARS_PER_HOUR * 60
            closed = [use for use in barred if period in HOV_PERIODS or use == 4]  # 4: no large trucks, at any time
            express = (pl.col("TOLLCLASS") >= EXPRESS_LANE) & (toll > 0)  # which trucks are taken not to pay for
            # the carpool lane of a toll plaza has no toll for large trucks because they may not use it: outside the hours of
            # carpool lanes too, or they would all cross the bridges there, for nothing
            no_toll = pl.col("TOLLCLASS").is_between(1, EXPRESS_LANE - 1) & (toll == 0)
            columns[f"closed_{cls}_{period}"] = express | no_toll | pl.col("USE").cast(pl.Int64).is_in(closed)
    return raw.select(pl.int_range(1, pl.len() + 1).alias("link_id"), **columns, name=link_names())


def link_names() -> pl.Expr:
    """What a link is called on a map: its route and direction, else its kind of road, and the city that it is in. Null for a connector."""
    route, number = pl.col("ROUTENUM").cast(pl.Int64), pl.col("ROUTENUM").cast(pl.Int64).cast(pl.String)
    system = pl.when(route.is_in(INTERSTATES)).then(pl.lit("I-")).when(route == 101).then(pl.lit("US-"))
    route_name = system.otherwise(pl.lit("CA-")) + number
    road = pl.when(route > 0).then(route_name + pl.col("ROUTEDIR").replace_strict(DIRECTIONS, default=""))
    kind = pl.col("FT").cast(pl.Int64).replace_strict(KINDS, default="Road", return_dtype=pl.String)
    city = (
        pl.col("CITYNAME")
        .str.strip_chars()
        .str.strip_suffix(" Remainder")
        .str.replace("S.C. County", "Santa Clara County", literal=True)
        .str.replace("C.C. County", "Contra Costa County", literal=True)
    )
    where = pl.when(city.is_in(["", "Unincorporated"])).then(pl.lit("")).otherwise(", " + city)
    return pl.when(pl.col("FT") != CONNECTOR).then(road.otherwise(kind) + where)


def nodes_table(raw: pl.DataFrame) -> pl.DataFrame:
    """The place of each node in degrees, from the X and Y of the file, which are metres in UTM zone 10 (NAD83)."""
    lon, lat = degrees(raw["X"].to_numpy(), raw["Y"].to_numpy())
    return pl.DataFrame({"node": raw["N"].cast(pl.Int64), "lon": lon, "lat": lat})


def degrees(x: np.ndarray, y: np.ndarray, zone: int = 10) -> tuple[np.ndarray, np.ndarray]:
    """Longitude and latitude of points of a UTM zone north of the equator, by Krüger's series on the GRS80 ellipsoid."""
    flat = 1 / 298.257222101
    n = flat / (2 - flat)
    circle = 6_378_137.0 / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
    up, across = y / (0.9996 * circle), (x - 500_000) / (0.9996 * circle)
    beta = (n / 2 - 2 * n**2 / 3 + 37 * n**3 / 96, n**2 / 48 + n**3 / 15, 17 * n**3 / 480)
    xi = up - sum(b * np.sin(2 * j * up) * np.cosh(2 * j * across) for j, b in enumerate(beta, 1))
    eta = across - sum(b * np.cos(2 * j * up) * np.sinh(2 * j * across) for j, b in enumerate(beta, 1))
    chi = np.arcsin(np.sin(xi) / np.cosh(eta))
    delta = (2 * n - 2 * n**2 / 3 - 2 * n**3, 7 * n**2 / 3 - 8 * n**3 / 5, 56 * n**3 / 15)
    lat = chi + sum(d * np.sin(2 * j * chi) for j, d in enumerate(delta, 1))
    return zone * 6 - 183 + np.degrees(np.arctan2(np.sinh(eta), np.cos(xi))), np.degrees(lat)


def write(files: dict[str, Path], out: Path) -> None:
    """The links in `out`, and the nodes in nodes.parquet beside it."""
    links = links_table(read_dbf(files["freeflow_links.dbf"]))
    nodes = nodes_table(read_dbf(files["freeflow_nodes.dbf"]))
    print(f"{links.height:,} links between {nodes.height:,} nodes")
    out.parent.mkdir(parents=True, exist_ok=True)
    links.write_parquet(out)
    nodes.write_parquet(out.with_name("nodes.parquet"))


if __name__ == "__main__":
    cache, out = Path(sys.argv[1]), Path(sys.argv[2])
    write(fetch(cache, SOURCE, SHA256), out)
