"""Observed weekday volumes of 2015 on the links of MTC's road network (network.py), to set beside a run's.

    uv run --with pyreadr python benchmarks/aequilibrae/counts.py CACHE_DIR counts.parquet

Writes one row a counted link and period: the vehicles that Caltrans's detectors (PeMS) counted on a typical weekday, as MTC
publishes them in github.com/BayAreaMetro/pems-typical-weekday. Beside it, trucks.parquet has the same from Caltrans's truck
census, by truck size. compare_counts.py reads both. The files are downloaded from fixed commits and checked. Those repositories
state no licence, so nothing of them is copied into this one.

The matching follows MTC's own (travel-model-one, utilities/prepare-validation-data: crosswalk_pems_to_TM.R and
RoadwayValidation.py). A mainline station goes to the nearest link with its route and direction, at most 1,400 m away. An HOV
lane, a link of its own in the network, is added to the general lanes beside it. A station whose lanes differ from the
network's is dropped, and so is one whose peaks are those of the other direction. A link without a 2015 station takes one of
2014 or 2016, scaled to 2015. What differs from MTC's way, and why, is said where it happens.
"""

import sys
from collections import defaultdict, deque
from pathlib import Path

import network
import numpy as np
import polars as pl
import shapely
from pyproj import Transformer

PEMS = (
    "https://raw.githubusercontent.com/BayAreaMetro/pems-typical-weekday/75dbcca89d6468fda9dfac80f89f7b95bae81157/data"
)
PEMS_SHA256 = {
    "pems_period_d04_2014.RDS": "4839d6a55e65864b11c8d7945189413be04f9a43e6506b5a4d91c9a317d02a1b",
    "pems_period_d04_2015.RDS": "66d1eeaa4e92fd8d26655bf1a04949c885d9fc303d740f0c6f5bd638edc5b61e",
    "pems_period_d04_2016.RDS": "45725abda98b997387320f7a341956d61c9e679a73762b7fa380068575f6e68b",
    "pems_truck_period_2015.RDS": "74a09e7a021914ddae99c3eaa53acc8f98424dae176789b6e0bdd19fcbcf6423",
}
MTC = "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069"
SCREENLINES = f"{MTC}/utilities/prepare-validation-data"
SCREENLINES_SHA256 = {
    "pems_screenline_stations.csv": "9a62b20656e09eacdce74137de98337c2fc5986df2ab751aa82a1d0944fededd"
}

PERIODS = list(network.PERIODS)
YEARS = (2015, 2014, 2016)  # 2015 first: the others only where it has no count
COUNTIES = [
    "San Francisco",
    "San Mateo",
    "Santa Clara",
    "Alameda",
    "Contra Costa",
    "Solano",
    "Napa",
    "Sonoma",
    "Marin",
    "Outside",
]  # GL, from 1
ROAD_TYPES = {
    2: "freeway",
    8: "freeway",
    3: "expressway",
    7: "arterial",
    10: "toll plaza",
}  # FT of a road's general lanes
TRUCKS = {5: "small", 6: "medium"} | dict.fromkeys(
    range(7, 14), "large"
)  # Vehicle.Class; 4 is buses, 1 to 3 are cars and pickups
BAD_CROSSWALK = [401819, 401820]  # RoadwayValidation.py, PEMS_BAD_STATION_CROSSWALK
BAD_TRUCKS = [4906003]  # route 12 east: 83 large trucks a day where 1,812 go west, and the same in 2016
# Stations to take for those MTC picked at a bridge. Golden Gate north: MTC's has no 2015 count, this one is across the road from
# MTC's southbound one. San Mateo: MTC's are past the first ramps on land, these on the bridge's own link (both ways within 3%).
BETTER_AT_BRIDGE = {403358: 402555, 406688: 400683, 406713: 400071}
# Carquinez Bridge: PeMS has lane 1 of these two, across the road from each other, swapped. Lane 1 of the eastbound one carries 3,500
# vehicles from 3 to 6 beside 900 on lane 2; swapped back, each side has the morning and evening shares of the stations around it.
SWAPPED_LANE_1 = (400337, 400829)
# Richmond Bridge west: 8,000 vehicles a day join in the half mile before this station; in the network they join after its nearest link.
ON_LINK = {400738: 4699}

MAX_METRES = (
    1400  # MTC's limit: the network's links are straight lines between nodes, so a curve can be far from its link
)
NEXT_LINK_METRES = 200  # how much farther than the nearest link one with the station's lanes may be
MAX_POSTMILE_ERROR = 0.5  # miles
NEIGHBOUR_MILES = 2
SAME_ROAD = {
    "day": 1.25,
    "AM": 1.45,
    "PM": 1.45,
}  # a count this many times above or below all its neighbours is a faulty detector
SAME_YEARS = 1.2  # the same for a station's other years
PEAK_SHARE = 0.06  # how far apart the morning's share of both peaks must be, in the two directions, to tell them apart


def read_rds(path: Path) -> pl.DataFrame:
    """An R data file's table."""
    import pyreadr  # only here, so that the matching can be tested without it

    return pl.from_pandas(pyreadr.read_r(path)[None])


def read_roads(files: dict[str, Path]) -> pl.DataFrame:
    """The numbered roads' links and their HOV and express lanes, with `beside`: the HOV links that run beside each general link."""
    nodes = network.read_dbf(files["freeflow_nodes.dbf"]).select(
        pl.col("N").cast(pl.Int64), xy=pl.concat_list("X", "Y")
    )
    whole = ["A", "B", "LANES", "AUX", "USE", "FT", "GL", "ROUTENUM", "TOLLCLASS"]
    links = network.read_dbf(files["freeflow_links.dbf"]).select(
        pl.int_range(1, pl.len() + 1).alias("link_id"),  # as network.py numbers them
        pl.col(whole).cast(pl.Int64),
        pl.col("ROUTEDIR").str.strip_chars(),
        pl.col("DISTANCE").alias("miles"),
    )
    for node in ("A", "B"):
        ends = nodes.rename({"N": node, "xy": f"xy_{node}"})
        links = links.join(ends, on=node, how="left", validate="m:1", maintain_order="left")
    links = links.rename({n: n.lower() for n in whole}).rename({"routenum": "route", "ROUTEDIR": "direction"})
    links = links.with_columns(
        # HOV lanes are USE 2 and 3, express lanes USE 4 with a TOLLCLASS from 31 (MTC's FIRSTVALUE)
        managed=pl.col("use").is_in([2, 3]) | ((pl.col("use") == 4) & (pl.col("tollclass") >= network.EXPRESS_LANE)),
        ends=pl.concat_list("xy_A", "xy_B").list.to_array(4),
    ).drop("xy_A", "xy_B")
    connected = defaultdict(set)  # an HOV lane's node joins the general lanes' node by a short connector (FT 6)
    for a, b in links.filter(pl.col("ft") == 6).select("a", "b").iter_rows():
        connected[a].add(b), connected[b].add(a)
    links = links.filter(pl.col("route") > 0)
    onward = defaultdict(list)
    for a, b, i, *road in (
        links.filter(~pl.col("managed")).select("a", "b", "link_id", "route", "direction").iter_rows()
    ):
        onward[a, *road].append((b, i))
    beside, unpaired = defaultdict(list), 0
    for a, b, i, *road in links.filter(pl.col("managed")).select("a", "b", "link_id", "route", "direction").iter_rows():
        # MTC takes the one general link between the two connectors; some HOV links run beside two or three, so walk from one to the other
        found = next((p for x in connected[a] for y in connected[b] if (p := walk(onward, x, y, road))), [])
        unpaired += not found
        for general in found:
            beside[general].append(i)
    print(
        f"HOV and express links: {links['managed'].sum()}, of which {unpaired} with no general lanes found beside them"
    )
    lanes = dict(links.select("link_id", "lanes").iter_rows())
    return links.with_columns(
        pl.Series("beside", [beside[i] for i in links["link_id"]], dtype=pl.List(pl.Int64)),
        pl.Series("hov_lanes", [sum(lanes[j] for j in beside[i]) for i in links["link_id"]], dtype=pl.Int64),
    )


def walk(onward: dict, start: int, end: int, road: list, most: int = 6) -> list[int]:
    """The link ids from one node to another along one road, at most `most` links; empty if there is no such way."""
    ways = deque([(start, [])])
    while ways:
        node, way = ways.popleft()
        if node == end and way:
            return way
        if len(way) < most:
            ways.extend((b, [*way, i]) for b, i in onward[node, *road])
    return []


def with_miles_along(links: pl.DataFrame) -> pl.DataFrame:
    """Each general link's place along its road: the `piece` of connected road it is on and the miles from there to its start."""
    links = links.filter(~pl.col("managed"))
    places = {}
    for _, road in links.group_by("route", "direction", maintain_order=True):
        touching = defaultdict(list)
        for i, a, b, miles in road.select("link_id", "a", "b", "miles").iter_rows():
            touching[a].append((b, miles)), touching[b].append((a, -miles))
        at = {}
        for i, a in road.select("link_id", "a").iter_rows():
            if a not in at:
                at[a], ways = (i, 0.0), deque([a])
                while ways:
                    node = ways.popleft()
                    for other, miles in touching[node]:
                        if other not in at:
                            at[other] = (i, at[node][1] + miles)
                            ways.append(other)
            places[i] = at[a]
    place = pl.DataFrame([(i, *p) for i, p in places.items()], schema=["link_id", "piece", "start"], orient="row")
    return links.join(place, on="link_id", validate="1:1")


def read_screenlines(files: dict[str, Path]) -> pl.DataFrame:
    """The stations MTC picked by hand at the bridges and county lines."""
    line = pl.read_csv(files["pems_screenline_stations.csv"]).filter(pl.col("Station_2015") > 0)
    pair = pl.concat_list("County From", "County To").list.sort().list.join(" - ")
    bridge = (
        pl.col("Bridge").str.strip_chars().str.replace("Carquines Bridge (north)", "Carquinez Bridge", literal=True)
    )
    return line.select(
        pl.col("Station_2015").replace(BETTER_AT_BRIDGE).cast(pl.Int32).alias("station"),
        pl.col("Route Dir").str.head(1).alias("listed_direction"),
        pl.when(bridge.str.contains("Bridge"))
        .then(bridge)
        .otherwise(pl.format("{}, {}", pair, "Route Num"))
        .alias("screenline"),
    )


def read_pems(files: dict[str, Path], year: int, screenlines: pl.DataFrame) -> pl.DataFrame:
    """Mainline stations of a year. A count is the mean of the days with every lane observed, at least 16 of them (PeMS's README)."""
    rows = read_rds(files[f"pems_period_d04_{year}.RDS"])
    swapped = rows.filter(pl.col("station").is_in(SWAPPED_LANE_1)).select(
        pl.col("station").replace(dict([SWAPPED_LANE_1, SWAPPED_LANE_1[::-1]])), "time_period", other_1="avg_flow_1"
    )
    return (
        rows.filter(pl.col("type") == "ML")
        .join(swapped, on=["station", "time_period"], how="left", validate="m:1")
        .with_columns(pl.col("avg_flow") + (pl.col("other_1") - pl.col("avg_flow_1")).fill_null(0))
        .group_by(
            "station",
            "route",
            "direction",
            "latitude",
            "longitude",
            pl.col("abs_pm").cast(pl.Float64),
            pl.col("lanes").cast(pl.Int64),
        )
        .agg(
            *(pl.col("avg_flow").filter(pl.col("time_period") == p).sum().alias(p) for p in PERIODS),
            *(pl.col("days_observed").filter(pl.col("time_period") == p).sum().alias(f"days_{p}") for p in PERIODS),
            periods=pl.len(),
        )
        .join(screenlines, on="station", how="left", validate="m:1")
        # PeMS has 400337, on the Carquinez Bridge, as west and 400829 as east; lanes 2 and 3 and MTC's list say the reverse
        .with_columns(
            pl.coalesce("listed_direction", "direction").alias("direction"),
            day=pl.sum_horizontal(PERIODS),
            year=pl.lit(year),
        )
        .sort("station")
    )


def match(stations: pl.DataFrame, roads: pl.DataFrame, by_lanes: bool = True) -> pl.DataFrame:
    """Each station's link and, for one that can't be compared, why in `dropped`."""
    general = roads.filter(pl.col("ft").is_in(list(ROAD_TYPES)))
    by_road = dict(general.partition_by("route", "direction", as_dict=True))
    x, y = Transformer.from_crs(4326, 26910, always_xy=True).transform(
        stations["longitude"].to_numpy(), stations["latitude"].to_numpy()
    )
    found = []
    for station, point in zip(stations.iter_rows(named=True), shapely.points(x, y), strict=True):
        road = by_road.get((station["route"], station["direction"]))
        if road is None:
            found.append({"dropped": "road not in the network"})
            continue
        lines = shapely.linestrings(road["ends"].to_numpy().reshape(-1, 2, 2))
        metres = shapely.distance(lines, point)
        order, lanes, hov = np.argsort(metres), road["lanes"].to_numpy(), road["hov_lanes"].to_numpy()
        near = [k for k in order if metres[k] <= metres[order[0]] + NEXT_LINK_METRES]
        fits = [k for k in near if station["lanes"] == lanes[k] + hov[k]]
        # A station that MTC picked by hand for a screenline may be one lane off, where there is no HOV lane it might leave out: there it
        # is the network that is wrong (Richmond Bridge)
        one_off = abs(station["lanes"] - lanes[order[0]]) == 1 and not hov[order[0]]
        if not by_lanes or not fits and station["screenline"] and one_off:
            fits = [order[0]]
        # MTC takes the nearest link and drops the station if the lanes differ, rightly: such a station counts 0.8 or 1.13 times what the
        # others on its link do. But nodes can be 200 m out of place, so try the next link too: those moved to it count the same (1.02)
        pick = [*fits, order[0]][0]
        if station["station"] in ON_LINK:
            pick = road["link_id"].to_list().index(ON_LINK[station["station"]])
        reason = None
        if metres[order[0]] > MAX_METRES:
            reason = "over 1,400 m from its road"
        elif not fits:
            reason = "lanes differ from the network's"
        link = road.row(int(pick), named=True)
        along = shapely.line_locate_point(lines[pick], point, normalized=True)
        found.append(
            {"link_id": link["link_id"], "metres": metres[pick], "piece": link["piece"], "mile": link["start"] + along * link["miles"],
             "dropped": reason}
        )  # fmt: skip
    schema = {
        "link_id": pl.Int64,
        "metres": pl.Float64,
        "piece": pl.Int64,
        "mile": pl.Float64,
        "dropped": pl.String,
    }
    return stations.hstack(pl.DataFrame(found, schema=schema))


def drop(stations: pl.DataFrame, reason: str, bad: np.ndarray | pl.Expr) -> pl.DataFrame:
    """Give the reason to the bad stations that have none yet."""
    bad = pl.Series(bad) if isinstance(bad, np.ndarray) else bad
    return stations.with_columns(
        dropped=pl.when(pl.col("dropped").is_null() & bad).then(pl.lit(reason)).otherwise("dropped")
    )


def check(stations: pl.DataFrame) -> pl.DataFrame:
    """Drop the stations of one year that look faulty or misplaced."""
    stations = drop(stations, "a period without a count", pl.col("periods") < len(PERIODS))
    stations = drop(stations, "lanes changed during the year", pl.col("station").is_duplicated())
    stations = drop(stations, "bad crosswalk, says MTC", pl.col("station").is_in(BAD_CROSSWALK))
    stations = drop(stations, "peaks of the other direction", other_way(stations))
    stations = drop(
        stations, "off its postmile", off_postmile(stations) & ~stations["station"].is_in(ON_LINK).to_numpy()
    )
    return drop(stations, "unlike its neighbours", unlike_neighbours(stations))


def other_way(stations: pl.DataFrame) -> pl.Expr:
    """Whether a station's morning and evening peaks are like those of the other direction and not of its own, within 2.5 miles."""
    share = pl.col("AM") / (pl.col("AM") + pl.col("PM"))
    all_of = stations.filter(pl.col("periods") == len(PERIODS)).select(
        "station", "route", "direction", "abs_pm", share=share
    )
    near = all_of.join(all_of, on="route", suffix="_near").filter(
        pl.col("station") != pl.col("station_near"), (pl.col("abs_pm") - pl.col("abs_pm_near")).abs() < 2.5
    )
    own = pl.col("direction") == pl.col("direction_near")
    near = near.group_by("station").agg(
        pl.col("share").first(),
        own=pl.col("share_near").filter(own).median(),
        other=pl.col("share_near").filter(~own).median(),
    )
    from_own, from_other = (pl.col("share") - pl.col("own")).abs(), (pl.col("share") - pl.col("other")).abs()
    told_apart = (pl.col("own") - pl.col("other")).abs() > PEAK_SHARE
    bad = near.filter(told_apart, from_own > PEAK_SHARE, from_other < from_own / 2)["station"]
    return pl.col("station").is_in(bad.implode())


def off_postmile(stations: pl.DataFrame) -> np.ndarray:
    """Whether the distance along the network to the stations within 5 miles differs from the postmiles between them."""
    bad = np.zeros(len(stations), bool)
    rows = stations.with_row_index().filter(pl.col("dropped").is_null())
    for _, road in rows.group_by("route", "direction", "piece"):
        mile, postmile = road["mile"].to_numpy(), road["abs_pm"].to_numpy()
        if len(road) < 3 or np.ptp(postmile) == 0:
            continue
        # postmiles rise to the north and east, against the traffic on the other side (and on I-580 the other way round)
        offset = mile - postmile * np.sign(np.polyfit(postmile, mile, 1)[0])
        for i, at in enumerate(postmile):
            others = np.abs(postmile - at) <= 5
            others[i] = False
            bad[road["index"][i]] = others.sum() > 1 and abs(offset[i] - np.median(offset[others])) > MAX_POSTMILE_ERROR
    return bad


def unlike_neighbours(stations: pl.DataFrame) -> np.ndarray:
    """Whether a station counts far more, or far fewer, than each of the two before it and the two after it on its road."""
    bad = np.zeros(len(stations), bool)
    rows = stations.with_row_index().filter(pl.col("dropped").is_null()).sort("abs_pm")
    for _, road in rows.group_by("route", "direction", maintain_order=True):
        at = road["abs_pm"].to_numpy()
        for i in np.flatnonzero(road["screenline"].is_null()).tolist():  # not those MTC picked by hand
            before = [j for j in range(max(i - 2, 0), i) if at[i] - at[j] <= NEIGHBOUR_MILES]
            after = [j for j in range(i + 1, min(i + 3, len(road))) if at[j] - at[i] <= NEIGHBOUR_MILES]
            for column, times in SAME_ROAD.items():
                count, others = road[column][i], road[column].gather(before + after)
                if before and after and (count * times < others.min() or count > times * others.max()):
                    bad[road["index"][i]] = True
    return bad


def unlike_other_years(stations: pl.DataFrame) -> pl.Expr:
    """Whether every other year on file for the same station, with the same lanes, differs from this one."""
    ratios = [pl.col("day") / pl.col("day").shift(n) for n in (-2, -1, 1, 2)]
    same = [r.is_between(1 / SAME_YEARS, SAME_YEARS).over("station", "lanes", order_by="year") for r in ratios]
    return pl.any_horizontal(s.is_not_null() for s in same) & ~pl.any_horizontal(s.fill_null(False) for s in same)


def growth(stations: pl.DataFrame, year: int) -> float:
    """2015 over another year: the median of the stations counted in both."""
    now, then = (stations.filter(pl.col("dropped").is_null() & (pl.col("year") == y)) for y in (2015, year))
    return now.join(then, on=["station", "lanes"]).select((pl.col("day") / pl.col("day_right")).median()).item()


def by_link(stations: pl.DataFrame, roads: pl.DataFrame) -> pl.DataFrame:
    """One count a link and period: the median of its stations (MTC takes the nearest one, but a single detector can be 10% off)."""
    good = stations.filter(pl.col("dropped").is_null()).with_columns(away=(pl.col("year") - 2015).abs())
    # PeMS moved some postmiles between years: a station that has a link in 2015 doesn't count on another one in another year
    good = good.filter(
        (pl.col("year") == 2015) | ~pl.col("station").is_in(good.filter(pl.col("year") == 2015)["station"].implode())
    )
    good = good.filter(pl.col("away") == pl.col("away").min().over("link_id"))
    good = good.filter(
        pl.col("year") == pl.col("year").min().over("link_id")
    )  # 2014 where 2014 and 2016 are both there
    scale = pl.col("year").replace_strict({2015: 1.0, 2014: growth(stations, 2014), 2016: growth(stations, 2016)})
    links = good.group_by("link_id").agg(
        pl.col("station").alias("stations"),
        pl.col("route", "direction", "year").first(),
        pl.col("abs_pm", "latitude", "longitude").mean(),
        pl.col("lanes").first().alias("lanes_counted"),
        *((pl.col(p) * scale).median() for p in PERIODS),
        *(pl.col(f"days_{p}").min() for p in PERIODS),
        pl.col("screenline").drop_nulls().first(),
    )
    links = links.join(
        roads.select("link_id", "miles", "lanes", "hov_lanes", "beside", "ft", "gl"), on="link_id", validate="1:1"
    )
    links = links.with_columns(
        county=pl.col("gl").replace_strict(dict(enumerate(COUNTIES, 1))),
        road=pl.col("ft").replace_strict(ROAD_TYPES),
        lanes_network=pl.col("lanes") + pl.col("hov_lanes"),
        link_ids=pl.concat_list("link_id", "beside"),
    )
    tall = [links.with_columns(period=pl.lit(p), count=pl.col(p), days=pl.col(f"days_{p}")) for p in PERIODS]
    columns = ["link_ids", "period", "count", "days", "stations", "year", "route", "direction", "county", "road", "lanes_counted",
               "lanes_network", "miles", "abs_pm", "latitude", "longitude", "screenline"]  # fmt: skip
    return (
        pl.concat(tall)
        .with_columns(pl.col("period").cast(pl.Enum(PERIODS)))
        .sort("route", "direction", "abs_pm", "period")
        .select(columns)
    )


def truck_counts(files: dict[str, Path], roads: pl.DataFrame) -> pl.DataFrame:
    """The truck census of 2015 in the Bay Area (Caltrans district 4), by truck size, on the same links."""
    rows = read_rds(files["pems_truck_period_2015.RDS"]).filter(pl.col("District.Identifier") == 4)
    where = {"Census.Substation.Identifier": "station", "Freeway.Identifier": "route", "Freeway.Direction": "direction",
             "Absolute.Postmile": "abs_pm", "Latitude": "latitude", "Longitude": "longitude", "lanes": "lanes"}  # fmt: skip
    rows = rows.rename(where).with_columns(trucks=pl.col("Vehicle.Class").replace_strict(TRUCKS, default=None))
    stations = match(rows.select(where.values()).unique().sort("station"), roads, by_lanes=False)
    stations = drop(stations, "large trucks missing", pl.col("station").is_in(BAD_TRUCKS))
    print(f"Truck census: {len(stations)} stations, dropped {stations['dropped'].drop_nulls().value_counts().rows()}")
    counts = (
        rows.filter(pl.col("trucks").is_not_null())
        .group_by(
            "station",
            pl.col("time_period").cast(pl.Enum(PERIODS)).alias("period"),
            pl.col("trucks").cast(pl.Enum(["small", "medium", "large"])),
        )
        .agg(count=pl.col("avg_flow").sum(), days=pl.col("days_observed").min())
    )
    links = stations.filter(pl.col("dropped").is_null()).join(
        roads.drop("route", "direction", "piece"), on="link_id", validate="m:1"
    )
    return counts.join(links.rename({"lanes": "lanes_counted"}), on="station").select(
        pl.concat_list("link_id", "beside").alias("link_ids"), "period", "trucks", "count", "days", "station", "route", "direction",
        pl.col("gl").replace_strict(dict(enumerate(COUNTIES, 1))).alias("county"), "lanes_counted",
        (pl.col("lanes_right") + pl.col("hov_lanes")).alias("lanes_network"), "miles", "abs_pm", "latitude", "longitude",
    ).sort("route", "direction", "abs_pm", "trucks", "period")  # fmt: skip


def report(stations: pl.DataFrame, counts: pl.DataFrame, roads: pl.DataFrame) -> None:
    """What became of the stations, and how much of the freeways has a count."""
    print(f"2015 over 2014: {growth(stations, 2014):.3f}, over 2016: {growth(stations, 2016):.3f}")
    for year in YEARS:
        of = stations.filter(pl.col("year") == year)
        why = ", ".join(f"{n} {r}" for r, n in of["dropped"].drop_nulls().value_counts(sort=True).rows())
        print(f"{year}: {len(of)} stations, {of['dropped'].null_count()} used; dropped: {why}")
    counted = counts.select(link_id=pl.col("link_ids").list.first(), year="year").unique("link_id")
    miles = roads.filter(pl.col("ft").is_in([2, 8])).select("link_id", "miles")
    share = miles.join(counted, on="link_id")["miles"].sum() / miles["miles"].sum()
    print(
        f"{len(counted)} links with a count, on {share:.0%} of the freeway miles; by year {sorted(counted['year'].value_counts().rows())}"
    )


def main(cache: Path, out: Path) -> None:
    files = {
        **network.fetch(cache, network.SOURCE, network.SHA256),
        **network.fetch(cache, PEMS, PEMS_SHA256),
        **network.fetch(cache, SCREENLINES, SCREENLINES_SHA256),
    }
    roads = with_miles_along(read_roads(files))
    screenlines = read_screenlines(files)
    stations = pl.concat([check(match(read_pems(files, year, screenlines), roads)) for year in YEARS])
    stations = drop(stations, "unlike its other years", unlike_other_years(stations))
    counts = by_link(stations, roads)
    report(stations, counts, roads)
    out.parent.mkdir(parents=True, exist_ok=True)
    counts.write_parquet(out)
    truck_counts(files, roads).write_parquet(out.with_name("trucks.parquet"))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
