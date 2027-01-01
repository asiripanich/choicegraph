"""The roads, the walks and the transit lines, as the tables choicegraph's AequilibraE steps read.

Roads are OpenStreetMap's, cut out of Overture Maps. A segment is split where another one joins it, with a row for each direction
cars may drive. Transit lines are Translink's timetable of one school-day Wednesday: every way a route runs is a line, and how often
it runs in a period of the day is counted. Distances are in kilometres and times in minutes."""

from __future__ import annotations

import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import polars as pl
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from zones import METRES

FIRST_NODE = 10_001  # the zones have the numbers below
PERIODS = {"EA": (0, 6), "AM": (6, 9), "MD": (9, 15), "PM": (15, 19), "EV": (19, 28)}  # hours of the day: from, to
# speed in km/h where the map says none
SPEED = {
    "motorway": 100,
    "trunk": 80,
    "primary": 60,
    "secondary": 60,
    "tertiary": 60,
    "unclassified": 60,
    "residential": 50,
}
SLOWER = {"residential": 0.8, "living_street": 0.7}  # nobody drives a street of houses at its limit
# seconds lost at a joint of streets, by the class of the road one is on: signals, giving way, turning
JOINT = {
    "motorway": 0,
    "trunk": 1.0,
    "primary": 3.0,
    "secondary": 3.0,
    "tertiary": 2.5,
    "unclassified": 2.0,
    "residential": 2.0,
}
FEET_ONLY = "footway", "path", "cycleway", "steps", "pedestrian", "bridleway"
NOT_WALKED = "motorway", "trunk"
TRANSIT_TYPES = {3: "bus", 2: "train", 4: "ferry", 0: "tram", 1: "train"}


def segments(path: Path) -> gpd.GeoDataFrame:
    """The streets and paths on the map, without driveways, car parks and tracks."""
    t = gpd.GeoDataFrame(pd.read_parquet(path))
    t["geometry"] = gpd.GeoSeries.from_wkb(t["geometry"], crs=4326)
    t = t.set_geometry("geometry")
    drop = t["class"].isin(["track", "unknown"]) | t["subclass"].isin(["driveway", "parking_aisle"])
    return t[(t["subtype"] == "road") & ~drop].to_crs(METRES).reset_index(drop=True)


def _denied(rules: object, heading: str) -> bool:
    """Whether cars may not drive this way. A bridge that is closed to tall or heavy vehicles is open to them."""
    for rule in rules if rules is not None else ():
        when = rule.get("when") or {}
        if rule["access_type"] != "denied" or any(when.get(k) is not None for k in ("during", "using", "vehicle")):
            continue
        modes = when.get("mode")
        if when.get("heading") in (None, heading) and (modes is None or "motor_vehicle" in modes or "car" in modes):
            return True
    return False


def _limit(limits: object) -> float:
    found = [x["max_speed"]["value"] for x in (limits if limits is not None else ()) if x.get("max_speed")]
    return float(np.mean(found)) if found else np.nan


def pieces(streets: gpd.GeoDataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The streets cut at their joints, both ends numbered, and where the joints are."""
    joints = streets[["class", "subclass"]].copy()
    joints["length"], joints["row"] = streets.length / 1000, np.arange(len(streets))
    joints["on"] = [
        list(zip([c["at"] for c in cs], [c["connector_id"] for c in cs], strict=True)) for cs in streets["connectors"]
    ]
    long = joints[["row", "on", "length", "class"]].explode("on", ignore_index=True)
    long["at"], long["joint"] = long["on"].str[0].astype(float), long["on"].str[1]
    long = long.sort_values(["row", "at"], kind="stable")
    after = long.shift(-1)
    long["to"], long["until"] = after["joint"], after["at"]
    cut = long[after["row"] == long["row"]].copy()
    cut["km"] = np.maximum((cut["until"] - cut["at"]) * cut["length"], 0.001)
    names = pd.Index(np.unique(long["joint"].to_numpy(str)))
    cut["a"], cut["b"] = names.get_indexer(cut["joint"]) + FIRST_NODE, names.get_indexer(cut["to"]) + FIRST_NODE
    where = long.drop_duplicates("joint")
    spot = streets.geometry.to_numpy()[where["row"].to_numpy(int)]
    xy = [g.interpolate(f, normalized=True) for g, f in zip(spot, where["at"], strict=True)]
    nodes = pd.DataFrame(
        {"node": names.get_indexer(where["joint"]) + FIRST_NODE, "x": [p.x for p in xy], "y": [p.y for p in xy]}
    )
    return cut[["row", "class", "a", "b", "km"]].reset_index(drop=True), nodes.sort_values("node").reset_index(
        drop=True
    )


def roads(streets: gpd.GeoDataFrame, cut: pd.DataFrame, nodes: pd.DataFrame, zones: pl.DataFrame) -> pd.DataFrame:
    """`links`: a row per direction, with the zones joined to the streets around their middle."""
    kind = streets["class"]
    drivable = ~kind.isin(FEET_ONLY)
    limit = streets["speed_limits"].map(_limit).fillna(kind.map(SPEED).fillna(30)).clip(10, 110)
    speed = limit * kind.map(SLOWER).fillna(1)
    ways = {}
    for heading in ("forward", "backward"):
        ways[heading] = drivable & ~streets["access_restrictions"].map(lambda r, h=heading: _denied(r, h))
    say = {
        "speed": speed,
        "name": streets["names"].map(lambda n: n["primary"] if n else None),
        "ramp": streets["subclass"] == "link",
        "one_way": ways["forward"] != ways["backward"],
    }
    c = cut.assign(**{what: column.to_numpy()[cut["row"]] for what, column in say.items()})
    c["lost"] = c["class"].map(JOINT).fillna(2.0) / 60
    go = c[ways["forward"].to_numpy()[c["row"]]].rename(columns={"a": "from_node", "b": "to_node"})
    back = c[ways["backward"].to_numpy()[c["row"]]].rename(columns={"b": "from_node", "a": "to_node"})
    links = pd.concat([go, back], ignore_index=True)
    # only the streets one can both reach and leave: a one-way stub would strand a zone
    n = int(nodes["node"].max()) + 1
    grid = csr_matrix((np.ones(len(links)), (links["from_node"], links["to_node"])), shape=(n, n))
    _, part = connected_components(grid, directed=True, connection="strong")
    main = np.bincount(part[links["from_node"]]).argmax()
    links = links[(part[links["from_node"]] == main) & (part[links["to_node"]] == main)]
    links["free_flow_time"] = links["km"] / links["speed"] * 60 + links["lost"]
    # a zone's traffic comes out on the four nearest streets that houses or shops stand on
    local = links[~links["class"].isin(NOT_WALKED)]
    doors = nodes[nodes["node"].isin(local["from_node"])]
    connect = _connect(zones, doors, 4, 20.0)
    connect = connect.assign(**{"class": "zone", "speed": 20.0, "name": None, "ramp": False, "one_way": False})
    connect["free_flow_time"] = connect["km"] / 20 * 60
    links = pd.concat([links, connect], ignore_index=True)
    links["link_id"] = np.arange(1, len(links) + 1)
    return links[
        ["link_id", "from_node", "to_node", "class", "name", "ramp", "one_way", "km", "speed", "free_flow_time"]
    ]


def _connect(zones: pl.DataFrame, doors: pd.DataFrame, how_many: int, speed: float) -> pd.DataFrame:
    """Links between each zone's middle and its nearest nodes, both ways."""
    far, near = cKDTree(doors[["x", "y"]].to_numpy()).query(zones.select("x", "y").to_numpy(), k=how_many)
    zone = np.repeat(zones["zone_id"].to_numpy(), how_many)
    node, km = doors["node"].to_numpy()[near.ravel()], np.maximum(far.ravel() / 1000, 0.05)
    out = pd.DataFrame({"from_node": zone, "to_node": node, "km": km})
    return pd.concat([out, out.rename(columns={"from_node": "to_node", "to_node": "from_node"})], ignore_index=True)


# when Queensland's schools are open in any year, without the Wednesday of the Brisbane show in August
TERMS = (("0201", "0325"), ("0426", "0620"), ("0715", "0807"), ("0819", "0914"), ("1010", "1207"))


def school_day(path: Path, day: str) -> str:
    """`day` when the timetable still has it, else the first Wednesday that it has on which the schools are open."""
    with zipfile.ZipFile(path) as z:
        calendar = pd.read_csv(z.open("calendar.txt"), dtype=str)
    first, last = calendar["start_date"].min(), calendar["end_date"].max()
    if first <= day <= last:
        return day
    for wednesday in pd.date_range(first, last, freq="W-WED").strftime("%Y%m%d"):
        if any(a <= wednesday[4:] <= b for a, b in TERMS):
            return wednesday
    raise SystemExit(f"{path.name}: no Wednesday from {first} to {last} on which the schools are open")


def timetable(path: Path, day: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`transit_segments` of the services of one day, and the stops they use. `day`: 20270203."""
    with zipfile.ZipFile(path) as z:
        read = lambda name, cols: pd.read_csv(z.open(f"{name}.txt"), usecols=cols, dtype=str)
        calendar = pd.read_csv(z.open("calendar.txt"), dtype=str)
        extra = pd.read_csv(z.open("calendar_dates.txt"), dtype=str)
        routes = read("routes", ["route_id", "route_type", "route_short_name"])
        trips = read("trips", ["route_id", "service_id", "trip_id", "direction_id"])
        stops = read("stops", ["stop_id", "stop_lat", "stop_lon"])
        weekday = pd.Timestamp(day).day_name().lower()
        runs = set(
            calendar[(calendar[weekday] == "1") & (calendar["start_date"] <= day) & (calendar["end_date"] >= day)][
                "service_id"
            ]
        )
        today = extra[extra["date"] == day]
        runs = (runs | set(today[today["exception_type"] == "1"]["service_id"])) - set(
            today[today["exception_type"] == "2"]["service_id"]
        )
        trips = trips[trips["service_id"].isin(runs)].merge(routes, on="route_id")
        times = pd.concat(
            part[part["trip_id"].isin(set(trips["trip_id"]))]
            for part in pd.read_csv(z.open("stop_times.txt"), dtype=str, chunksize=1_000_000,
                                    usecols=["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "pickup_type", "drop_off_type"])
        )  # fmt: skip
    clock = lambda c: c.str.split(":", expand=True).astype(float) @ [60, 1, 1 / 60]
    times["arrive"], times["leave"] = clock(times["arrival_time"]), clock(times["departure_time"])
    times["stop_sequence"] = times["stop_sequence"].astype(int)
    times = times.sort_values(["trip_id", "stop_sequence"], kind="stable")
    order = times.groupby("trip_id", sort=False).agg(way=("stop_id", "|".join), begins=("leave", "first"))
    trips = trips.merge(order, left_on="trip_id", right_index=True)
    trips["line"] = trips.groupby(["route_id", "way"], sort=True).ngroup() + 1
    later = times.shift(-1)
    times["to"], times["reach"], times["alight"] = (
        later["stop_id"],
        later["arrive"],
        later["drop_off_type"].fillna("0") != "1",
    )
    times["seq"] = times.groupby("trip_id").cumcount()
    ride = times[later["trip_id"] == times["trip_id"]].merge(trips[["trip_id", "line", "route_type"]], on="trip_id")
    ride["minutes"], ride["board"] = (
        (ride["reach"] - ride["leave"]).clip(lower=0.1),
        ride["pickup_type"].fillna("0") != "1",
    )
    seg = ride.groupby(["line", "seq"], as_index=False).agg(
        type=("route_type", "first"), from_stop=("stop_id", "first"), to_stop=("to", "first"), minutes=("minutes", "mean"),
        board=("board", "any"), alight=("alight", "any"),
    )  # fmt: skip
    seg["type"] = seg["type"].astype(int).map(TRANSIT_TYPES)
    for p, (a, b) in PERIODS.items():
        n = trips[(trips["begins"] / 60 >= a) & (trips["begins"] / 60 < b)].groupby("line").size()
        often = (min(b, 24) - max(a, 4)) * 60 / n  # a line seldom runs before four in the morning or after midnight
        seg[f"headway_{p}"] = seg["line"].map(often).fillna(0.0)
        # the timetable gives a bus more time in the peaks, and less at night
        then = ride[ride["trip_id"].isin(trips["trip_id"][(trips["begins"] / 60 >= a) & (trips["begins"] / 60 < b)])]
        took = then.groupby(["line", "seq"])["minutes"].mean().rename(f"minutes_{p}")
        seg = seg.join(took, on=["line", "seq"])
        seg[f"minutes_{p}"] = seg[f"minutes_{p}"].fillna(seg["minutes"])
    used = stops[stops["stop_id"].isin(set(seg["from_stop"]) | set(seg["to_stop"]))].astype(
        {"stop_lat": float, "stop_lon": float}
    )
    spot = gpd.GeoSeries(gpd.points_from_xy(used["stop_lon"], used["stop_lat"]), crs=4326).to_crs(METRES)
    return seg, pd.DataFrame({"stop_id": used["stop_id"].to_numpy(), "x": spot.x.to_numpy(), "y": spot.y.to_numpy()})


def transit(
    cut: pd.DataFrame, nodes: pd.DataFrame, zones: pl.DataFrame, seg: pd.DataFrame, stops: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`transit_segments` with node numbers, and `walk_links`: the streets and paths people walk, joined to zones and stops."""
    stops = stops.assign(node=np.arange(len(stops)) + int(nodes["node"].max()) + 1)
    number = stops.set_index("stop_id")["node"]
    seg = seg.assign(
        from_node=seg["from_stop"].map(number),
        to_node=seg["to_stop"].map(number),
        segment_id=np.arange(1, len(seg) + 1),
    )
    walk = cut[~cut["class"].isin(NOT_WALKED)]
    # the largest connected piece, so that no zone or stop is joined to a path in the middle of nowhere
    n = int(nodes["node"].max()) + 1
    _, part = connected_components(
        csr_matrix((np.ones(len(walk)), (walk["a"], walk["b"])), shape=(n, n)), directed=False
    )
    walk = walk[part[walk["a"]] == np.bincount(part[walk["a"]]).argmax()]
    doors = nodes[nodes["node"].isin(set(walk["a"]) | set(walk["b"]))]
    both = [
        walk.rename(columns={"a": "from_node", "b": "to_node"}),
        walk.rename(columns={"b": "from_node", "a": "to_node"}),
    ]
    ends = _connect(zones, doors, 4, 5.0)
    kerb = _connect(pl.from_pandas(stops.rename(columns={"node": "zone_id"})[["zone_id", "x", "y"]]), doors, 2, 5.0)
    links = pd.concat([*both, ends, kerb], ignore_index=True)[["from_node", "to_node", "km"]].rename(
        columns={"km": "distance"}
    )
    links.insert(0, "walk_id", np.arange(1, len(links) + 1))
    order = [
        "segment_id",
        "line",
        "type",
        "seq",
        "from_node",
        "to_node",
        "board",
        "alight",
        "minutes",
        *(f"{what}_{p}" for what in ("minutes", "headway") for p in PERIODS),
    ]
    return seg[order], links
