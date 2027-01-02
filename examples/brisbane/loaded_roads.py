"""The roads that carry the model's own traffic: fewer than the map has, with how much each can take and what it costs.

A run puts everyone's cars on the roads again and again, and a search of all 750,000 links for the best ways takes most of a minute.
Most of them are streets that no way between two zones goes through. So this keeps the streets that some way takes, at four guesses
of how slow each road may become (`taken`), and joins the pieces of a road between two junctions into one link (`joined`). The best
ways stay the same ones.

`LANES`, `EACH_LANE` and `TOLLS` say what a road can take and costs. No traffic count was looked at for any number here."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import polars as pl
import traffic_lights
from scipy.spatial import cKDTree
from skims import minutes
from traffic import HEAVY
from zones import METRES

from choicegraph.extensions.aequilibrae import roads as r

CORES = 4
# Lanes in one direction, by how many people live and work within 2 km (`BUSY`): of a road for one direction alone, then of one for both.
# Trunk and primary roads: the means over the kilometres of these roads on OpenStreetMap (planet of 14 December 2026), which says it for nine
# in ten. Overture Maps, where the build gets the streets, leaves the lanes out. The smaller roads were not looked up: theirs are a guess
BUSY = 10_000, 25_000, 60_000
LANES = {
    "motorway": ((2.3, 2.3, 2.3, 2.3), (2.0, 2.0, 2.0, 2.0)),
    "trunk": ((2.0, 2.3, 2.4, 2.6), (1.1, 1.1, 1.7, 2.0)),
    "primary": ((1.4, 2.0, 2.3, 2.8), (1.0, 1.1, 1.3, 1.8)),
    "secondary": ((1.4, 1.8, 2.0, 2.0), (1.0, 1.0, 1.2, 1.5)),
    "tertiary": ((1.0, 1.0, 1.5, 1.5), (1.0, 1.0, 1.0, 1.2)),
}
RAMP = 1.3  # of a motorway, a trunk or a primary road
MOTORWAYS = {
    "Pacific Motorway": 3.3,
    "Gateway Motorway": 3.1,
    "Ipswich Motorway": 3.1,
    "Inner City Bypass": 2.8,
    "Riverside Expressway": 2.8,
    "Port Drive": 2.8,
    "Western Freeway": 2.6,
    "Hale Street": 2.6,
}
# Vehicles an hour that a lane takes. Austroads, Guide to Traffic Management: 1,800 on a motorway without control of its ramps (part 2,
# 2015), 900 on a road in town between its junctions (part 3, 2017). The smaller roads are a guess, below that
EACH_LANE = {"motorway": 1800, "trunk": 900, "primary": 900, "secondary": 800, "tertiary": 700, "unclassified": 600}
# A busy zone has a way to its streets for every so many who live or work there, up to a number of them, at the speed that network.py has
EACH_DOOR, MOST_DOORS, DOOR_KMH = 1000, 20, 20
# A truck takes the room of two cars, so a road takes fewer vehicles the more of them are trucks
TRUCKS_TAKE = 2
# A car's prices of July 2026 (AirportlinkM7: of 2026), of Linkt, in dollars. Where the toll is taken: a tunnel, a bridge, or the piece of a
# motorway nearest a point (longitude, latitude). The ramps beside a toll point are free here, and are not in truth
TOLLS: tuple[tuple[str, tuple[float, float] | None, float], ...] = (
    ("Clem Jones Tunnel", None, 6.77),
    ("Legacy Way", None, 7.30),
    ("Airport Link", None, 7.16),
    ("Go Between Bridge", None, 4.22),
    ("Gateway Motorway", (153.1004, -27.4440), 6.02),  # Murarrie, the bridge
    ("Gateway Motorway", (153.0850, -27.6090), 3.55),  # Kuraby
    ("Logan Motorway", (153.1300, -27.6640), 2.28),  # Loganlea
    ("Logan Motorway", (152.9850, -27.6430), 3.76),  # Heathwood
)
# Minutes that a dollar is worth: a driver's hour is 40% of the average full-time wage (Australian Transport Assessment and Planning,
# parameter values for travel time), $2,083.70 for 38 hours in May 2026 (Bureau of Statistics). A truck pays three times as much, and its hour is
# worth three times as much (129.8% of the wage), so a toll keeps it away for as many minutes as a car
MINUTES = 60 / (0.4 * 2083.70 / 38)
# How the time on a road grows as it fills: time x (1 + alpha x (vehicles / capacity) ^ beta). The curve of the US Bureau of Public Roads,
# with its own two numbers. Streets of houses, lanes and the ways out of a zone never fill up: they stand for many more than the map has
# (`beta`, 4, is in ../calibrated/packages/aequilibrae/models/assign.yaml). Where a road comes to traffic lights, it is the queue there that
# grows, as the handbook of traffic_lights.py says, and its alpha is such that the curve has the whole of that queue when the road is full
ALPHA = 0.15


def lanes(links: pl.DataFrame, nodes: pl.DataFrame, zones: pl.DataFrame) -> np.ndarray:
    """Lanes in the direction of each link: `class`, `ramp`, `one_way` and `name` say of what kind of road it is."""
    kind, one_way = links["class"].to_numpy(), links["one_way"].to_numpy()
    main = np.flatnonzero(np.isin(kind, list(LANES)))
    begins = links[main].select(node="from_node").join(nodes, on="node", how="left", maintain_order="left")
    who = (zones["residents"] + zones["jobs"]).to_numpy()
    around = cKDTree(zones.select("x", "y").to_numpy()).query_ball_point(begins.select("x", "y").to_numpy(), 2000)
    busy = np.searchsorted(BUSY, [who[z].sum() for z in around], side="right")
    out = np.ones(len(links))
    out[main] = [LANES[k][not one][b] for k, one, b in zip(kind[main], one_way[main], busy, strict=True)]
    named = links["name"].replace_strict(MOTORWAYS, default=None, return_dtype=pl.Float64).to_numpy()
    out = np.where((kind == "motorway") & ~np.isnan(named), named, out)
    return np.where(links["ramp"].to_numpy(), RAMP, out)


def tolls(links: pl.DataFrame, nodes: pl.DataFrame) -> pl.DataFrame:
    """With each link's `toll` in minutes: a tunnel's shared out over its length, and a toll point's on one link each way."""
    price = np.zeros(len(links))
    ends = links.select("from_node").join(
        nodes, left_on="from_node", right_on="node", how="left", maintain_order="left"
    )
    to = links.select("to_node").join(nodes, left_on="to_node", right_on="node", how="left", maintain_order="left")
    x, y = ((ends[c].to_numpy() + to[c].to_numpy()) / 2 for c in ("x", "y"))
    heading = np.arctan2(to["y"].to_numpy() - ends["y"].to_numpy(), to["x"].to_numpy() - ends["x"].to_numpy())
    name, ramp, km = links["name"].fill_null("").to_numpy(), links["ramp"].to_numpy(), links["km"].to_numpy()
    for road, point, dollars in TOLLS:
        on = np.flatnonzero((name == road) & ~ramp)
        if not len(on):
            print(f"  no {road} on the map: no toll there", flush=True)
            continue
        if point is None:  # both ways are as long as each other, and one drives one of them
            share = km[on] / (km[on].sum() / 2)
        else:
            at = gpd.GeoSeries(gpd.points_from_xy([point[0]], [point[1]]), crs=4326).to_crs(METRES).iloc[0]
            far = np.hypot(x[on] - at.x, y[on] - at.y)
            first = on[far.argmin()]
            back = np.cos(heading[on] - heading[first]) < 0  # the nearest that goes the other way
            on = np.array([first, on[np.where(back, far, np.inf).argmin()]]) if back.any() else np.array([first])
            share = np.ones(len(on))
        price[on] += share * dollars
    return links.with_columns(toll=pl.Series(price * MINUTES))


def taken(links: pl.DataFrame, zones: np.ndarray) -> pl.DataFrame:
    """The links that a best way between two zones goes over: on empty roads, on slow main roads, and at two draws of how slow each road
    is, with tolls and without. Of links side by side, only the quickest counts."""
    links = links.sort("free_flow_time", "link_id").unique(["from_node", "to_node"], keep="first", maintain_order=True)
    kind, n, rng = links["class"].to_numpy(), len(links), np.random.default_rng(0)
    big = np.isin(kind, ["motorway", "trunk", "primary", "secondary"])
    guesses = [
        np.ones(n),
        np.where(big, 1.5, 1.0),
        np.where(kind == "motorway", 1.8, 1.2) * (1 + 0.3 * rng.random(n)),
        1 + rng.random(n),
    ]
    one, used = np.ones(n), np.zeros(n, bool)
    for k, slower in enumerate(guesses):
        pays = links["toll"].to_numpy() * (k % 2 == 0)
        trips = r.RoadClass("one each", np.ones((len(zones), len(zones))), pays, one > 1)
        time = (links["free_flow_time"] * slower + links["wait_MD"]).to_numpy()  # and the lights as at midday
        roads = r.Roads(links["from_node"].to_numpy(), links["to_node"].to_numpy(), time, one, 0 * one, one, zones)
        # one round of the simplest method puts all trips on the best ways of roads that never fill up
        used |= (
            r.equilibrium(roads, [trips], algorithm="msa", gap=1e-9, max_iterations=1, cores=CORES).volumes["one each"]
            > 0
        )
    return links.filter(pl.Series(used))


def more_doors(links: pl.DataFrame, nodes: pl.DataFrame, zones: pl.DataFrame, shapes: gpd.GeoDataFrame) -> pl.DataFrame:
    """Ways between the middle of a busy zone and more of its streets, one for every `EACH_DOOR` who live or work there. network.py joins a
    zone to its four nearest streets, and at the airport one street would have to take everybody."""
    streets = links.filter(pl.col("class").is_in(["secondary", "tertiary", "unclassified", "residential"]))
    corners = nodes.filter(pl.col("node").is_in(streets["from_node"].unique().to_list())).sort("node")
    at = gpd.GeoDataFrame(
        {"node": corners["node"]}, geometry=gpd.points_from_xy(corners["x"], corners["y"]), crs=METRES
    )
    inside = at.sjoin(shapes.to_crs(METRES)[["zone_id", "geometry"]], predicate="within")
    rows = []
    how_many = ((zones["residents"] + zones["jobs"]) / EACH_DOOR).cast(int).clip(0, MOST_DOORS).to_list()
    middle = zones.select("x", "y").to_numpy()
    for zone, here in inside.groupby("zone_id"):
        xy = np.c_[here.geometry.x, here.geometry.y]
        far = first = np.hypot(*(xy - middle[zone - 1]).T)  # each next one is the farthest from those there are
        for _ in range(min(how_many[zone - 1], len(here))):
            k = far.argmax()
            rows.append((zone, int(here["node"].iloc[k]), max(first[k] / 1000, 0.05)))
            far = np.minimum(far, np.hypot(*(xy - xy[k]).T))
    out = pl.DataFrame(rows, schema=["from_node", "to_node", "km"], orient="row")
    out = pl.concat([out, out.select(from_node="to_node", to_node="from_node", km="km")])
    known = links.filter(pl.col("class") == "zone")
    return out.join(known, on=["from_node", "to_node"], how="anti").with_columns(
        free_flow_time=pl.col("km") / DOOR_KMH * 60
    )


EMPTY = tuple(f"empty_{p}" for p in traffic_lights.PERIODS)
SUMS = "km", *EMPTY, "toll", "queue"


def joined(links: pl.DataFrame, zones: np.ndarray) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The links with each road between two junctions as one, and which one each of `links` is now part of (`link_id`, `part_of`).
    A joint is no junction when two roads of the same capacity meet there and nothing else does."""
    a, b = links["from_node"].to_numpy(), links["to_node"].to_numpy()
    names = np.unique(np.r_[a, b, zones])
    a, b, n = np.searchsorted(names, a), np.searchsorted(names, b), len(names)
    capacity, links_n = links["capacity"].to_numpy(), len(links)
    out_n, in_n = np.bincount(a, minlength=n), np.bincount(b, minlength=n)
    # the neighbours of a joint, each counted once
    pairs = np.unique(np.r_[a * n + b, b * n + a])
    around = np.bincount(pairs // n, minlength=n)
    plain = (around == 2) & (out_n == in_n) & (out_n <= 2)
    plain[np.searchsorted(names, zones)] = False
    # the link that goes on from each one: the one out of its end that does not turn back
    after = np.full(links_n, -1)
    by_start = np.argsort(a, kind="stable")
    first = np.searchsorted(a[by_start], np.arange(n))
    for k in range(2):
        at = np.minimum(first[b] + k, links_n - 1)
        there = by_start[at]
        on = plain[b] & (k < out_n[b]) & (b[there] != a) & (capacity[there] == capacity)
        after[on] = there[on]
    # a joint is passed only if every way through it goes on
    whole = np.ones(n, bool)
    np.logical_and.at(whole, b[after < 0], False)
    after[~whole[b]] = -1
    comes = np.zeros(links_n, bool)
    comes[after[after >= 0]] = True
    head, end, sums = (
        np.flatnonzero(~comes),
        np.flatnonzero(~comes),
        {c: links[c].to_numpy()[~comes].copy() for c in SUMS},
    )
    part = np.full(links_n, -1)
    part[head] = np.arange(len(head))
    going = after[end] >= 0
    while going.any():
        end[going] = after[end[going]]
        part[end[going]] = np.flatnonzero(going)
        for c in SUMS:
            sums[c][going] += links[c].to_numpy()[end[going]]
        going &= after[end] >= 0
    made = links[head].select("class", "capacity", "alpha").with_columns(
        link_id=pl.int_range(1, len(head) + 1), from_node=pl.Series(names[a[head]]), to_node=pl.Series(names[b[end]]),
        **{c: pl.Series(v) for c, v in sums.items()},
    )  # fmt: skip
    loop = made["from_node"] == made["to_node"]  # a street that only comes back to where it began
    kept = links.select("link_id").with_columns(part_of=pl.Series(part + 1)).filter(pl.col("part_of") > 0)
    order = ["link_id", "from_node", "to_node", "class", *SUMS, "capacity", "alpha"]
    return made.filter(~loop).select(order), kept


def make(
    links: pl.DataFrame, nodes: pl.DataFrame, zones: pl.DataFrame, shapes: gpd.GeoDataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`road_links`, which a run puts its traffic on, and which of them each link of the whole map is part of. `empty_AM` is the minutes that
    the road takes with nobody else on it, and its lights as they are in the morning peak."""
    ids = zones["zone_id"].to_numpy()
    links = tolls(links.sort("link_id"), nodes)
    links = taken(links, ids)
    each = links["class"].replace_strict(EACH_LANE, default=EACH_LANE["unclassified"], return_dtype=pl.Float64)
    fills = pl.col("class").is_in(list(EACH_LANE))
    room = 1 + HEAVY * (TRUCKS_TAKE - 1)
    links = links.with_columns(
        capacity=each / room * pl.Series(lanes(links, nodes, zones)), alpha=pl.when(fills).then(ALPHA).otherwise(0.0)
    )
    more = more_doors(links, nodes, zones, shapes).with_columns(
        alpha=pl.lit(0.0), toll=pl.lit(0.0),
        **{f"wait_{p}": pl.lit(0.0) for p in traffic_lights.PERIODS}, phases=pl.lit(0, pl.Int8),
        link_id=-1 - pl.int_range(pl.len()), capacity=pl.lit(EACH_LANE["unclassified"], pl.Float64),
        **{"class": pl.lit("zone")},
    )  # fmt: skip
    links = pl.concat([links.select(more.columns), more], how="vertical_relaxed")
    main = links["class"].is_in(traffic_lights.MAIN).to_numpy()
    wait = (
        traffic_lights.queue(
            links["phases"].to_numpy() * traffic_lights.PHASE, traffic_lights.greens(main), links["capacity"].to_numpy()
        )
        / 60
    )
    links = links.with_columns(queue=pl.when(pl.col("phases") > 0).then(pl.Series(wait)).otherwise(0.0))
    made, part_of = joined(links.with_columns(**{f"empty_{p}": minutes(p) for p in traffic_lights.PERIODS}), ids)
    made = made.with_columns(
        alpha=pl.max_horizontal(
            "alpha", pl.col("queue") / pl.col("empty_MD")
        )  # a long road fills between its lights too
    )
    return made.drop("queue"), part_of.filter(pl.col("link_id") > 0)
