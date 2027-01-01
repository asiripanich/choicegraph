"""Traffic lights: where they are, how long one waits at them by time of day, and how much longer for a turn across the traffic.

The places are OpenStreetMap's, out of Overture Maps. No list of the region's signal plans is public that we know of, so the waits are those of a
handbook for places that have none: the Planning and Preliminary Engineering Applications Guide to the Highway Capacity Manual (NCHRP
report 825, 2016), called the guide below. It is from the United States. Austroads' Guide to Traffic Management, part 3, has the same wait for
a car with nobody else there, and its rounds come from counts at each junction, which we don't have. The rounds here are within what Queensland's
department of roads says of Brisbane. No time that anybody drove was looked at for any number here."""

from __future__ import annotations

from heapq import heappop, heappush
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import polars as pl
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial import cKDTree
from zones import METRES

ONE_JUNCTION = 60  # metres: lights nearer to each other belong to one junction,
REACH = 40  # and a road comes to it where it gets this near to their middle
MAIN = "trunk", "primary", "secondary"
NO_LIGHTS = "motorway", "zone", *("service", "living_street")
# Seconds of a round of the lights for each of its phases (the guide, equation 89), and how many of them nobody moves in (equation 90)
PHASE, LOST = 30, 4
# The part of a round that a road has green: the guide's for a main road, and for a smaller one in town (exhibit 128)
GREEN = {True: 0.45, False: 0.41}
# Of each road's share of the green, what an arrow for the turn across the traffic gets: one in ten turns (the Highway Capacity Manual's),
# from a lane of its own beside two that go on, and green is given out by the cars of each lane (the guide, equation 91)
ARROW = 0.1 / (0.1 + 0.9 / 2) / 2 * (1 - LOST / PHASE)
# Before six in the morning and after seven in the evening lights go round as quickly as Brisbane's ever do (60 to 160 seconds: Queensland's
# department of roads, Options for reducing pedestrian delays at traffic signals, 2021), and a gap to turn in is soon there
PERIODS = "EA", "AM", "MD", "PM", "EV"
QUIET, QUICK = ("EA", "EV"), 60


def wait(round_, green):
    """The mean seconds that a car waits which comes at any moment, with nobody else there (the guide, equation 61)."""
    return 0.5 * round_ * (1 - green) ** 2


def queue(round_, green, capacity):
    """How many seconds longer it waits when as many cars come as the green lets through, `capacity` an hour: there is a queue at each red, and by
    chance some rounds leave cars for the next (the guide, equations 61 and 98)."""
    return 0.5 * round_ * (1 - green) * green + 225 * np.sqrt(16 / capacity)


def greens(main: np.ndarray) -> np.ndarray:
    return np.where(main, GREEN[True], GREEN[False])


def points(path: Path) -> np.ndarray:
    """Where the lights of the map are, in metres."""
    at = pl.read_parquet(path, columns=["bbox"])["bbox"].struct
    here = gpd.GeoSeries(gpd.points_from_xy(at.field("xmin"), at.field("ymin")), crs=4326).to_crs(METRES)
    return np.c_[here.x, here.y]


def junctions(points: np.ndarray) -> np.ndarray:
    """The middle of each junction with lights. The map has a point for each light, often one on every road that comes in."""
    of = fcluster(linkage(points, "average"), ONE_JUNCTION, "distance") - 1
    n = np.bincount(of)
    return np.c_[np.bincount(of, points[:, 0]) / n, np.bincount(of, points[:, 1]) / n]


def _at(ids: np.ndarray, nodes: pl.DataFrame, middles: np.ndarray) -> np.ndarray:
    """The junction that each node is at, -1 for none."""
    xy = pl.DataFrame({"node": ids}).join(nodes, on="node", how="left", maintain_order="left")
    far, near = cKDTree(middles).query(xy.select("x", "y").fill_null(1e12).to_numpy())
    return np.where(far < REACH, near, -1)


def _bearing(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(b[:, 1] - a[:, 1], b[:, 0] - a[:, 0]))


def add(links: pl.DataFrame, nodes: pl.DataFrame, points: np.ndarray) -> pl.DataFrame:
    """The links with `wait_<period>`, minutes at the lights that each one comes to with nobody else there. What network.py
    has for the joints there goes. `phases` says how many the lights have: 4 where two main roads cross, each with an arrow for the turn
    across the traffic; 3 where a smaller road meets a main one, which has the arrow; 2 where two smaller ones meet. A light with no other road
    is for people on foot, and nobody waits there."""
    middles = junctions(points)
    a, b = (_at(links[c].to_numpy(), nodes, middles) for c in ("from_node", "to_node"))
    drives = ~links["class"].is_in(NO_LIGHTS).to_numpy()
    comes, main = (b >= 0) & (a != b) & drives, links["class"].is_in(MAIN).to_numpy()
    # the roads of a junction are those that come in from other sides: the way in and the way back of one are on one line
    xy = [
        links.select(node=c).join(nodes, on="node", how="left", maintain_order="left").select("x", "y").to_numpy()
        for c in ("from_node", "to_node")
    ]
    which = np.flatnonzero(comes)
    from_side = _bearing(middles[b[which]], xy[0][which])
    sides = pd.DataFrame({"j": b[which], "main": main[which], "line": np.round(from_side / 45).astype(int) % 8})
    sides = sides.groupby(["j", "line"])["main"].any().reset_index()
    mains = np.bincount(sides["j"], sides["main"], minlength=len(middles))
    others = np.bincount(sides["j"], ~sides["main"], minlength=len(middles))
    phases = np.where(mains >= 3, 4, np.where((mains > 0) & (others > 0), 3, np.where(mains + others >= 3, 2, 0)))
    here = np.where(comes, phases[b], 0)
    waits = {}
    for period in PERIODS:
        round_ = QUICK if period in QUIET else PHASE * here
        waits[f"wait_{period}"] = pl.Series(np.where(here > 0, wait(round_, greens(main)), 0.0) / 60)
    lit = drives & (b >= 0) & (phases[b] > 0)
    return links.with_columns(
        free_flow_time=pl.when(pl.Series(lit)).then(pl.col("km") / pl.col("speed") * 60).otherwise("free_flow_time"),
        phases=pl.Series(here.astype(np.int8)),
        junction=pl.Series(np.where(lit, b, -1)),
        **waits,
    )


def turns(
    roads: pl.DataFrame, links: pl.DataFrame, part_of: pl.DataFrame, nodes: pl.DataFrame, points: np.ndarray
) -> pl.DataFrame:
    """The table `turns`: how much longer than straight on one waits for the arrow to turn right, across the traffic, by period. `roads` are
    the links that a run puts its traffic on, and `part_of` says which of them each of `links` (from `add`) is part of. A road with a strip in
    its middle meets another in up to four joints, so a turn is a way through the whole junction. It is paid at the first bend that nobody
    takes who goes on or turns left."""
    middles, place = junctions(points), dict(zip(nodes["node"], nodes.select("x", "y").rows(), strict=True))
    start, end = (_at(roads[c].to_numpy(), nodes, middles) for c in ("from_node", "to_node"))
    a, b = roads["from_node"].to_list(), roads["to_node"].to_list()
    lit = (
        links.filter(pl.col("phases") >= 3)
        .join(part_of, on="link_id")
        .unique("part_of", keep="first", maintain_order=True)
    )
    arrow = lit.filter((pl.col("phases") == 4) | pl.col("class").is_in(MAIN))
    # where a road comes into a junction and where it goes out: its own ends may be far away, round a bend
    pieces = links.filter(~pl.col("class").is_in(NO_LIGHTS)).join(part_of, on="link_id")
    from_, to = (_at(pieces[c].to_numpy(), nodes, middles) for c in ("from_node", "to_node"))
    edge = {}
    for way_in, node in ((True, "from_node"), (False, "to_node")):
        at = pieces.with_columns(j=pl.Series(to if way_in else from_)).filter(
            pl.Series((from_ != to) & ((to if way_in else from_) >= 0))
        )
        for part, k, far in at.select("part_of", "j", node).iter_rows():
            edge[way_in, part, k] = place[far]
    phases = dict(arrow.select("part_of", "phases").iter_rows())
    row = {link: i for i, link in enumerate(roads["link_id"])}
    ids, km = roads["link_id"].to_list(), roads["km"].to_list()
    inside: dict[int, list[int]] = {}  # the links that start at a node of a junction
    for i in np.flatnonzero((start >= 0) & ~roads["class"].is_in(NO_LIGHTS).to_numpy()).tolist():
        inside.setdefault(a[i], []).append(i)
    comes: dict[int, list[int]] = {}
    for link in arrow["part_of"]:
        if link in row and end[row[link]] >= 0:
            comes.setdefault(int(end[row[link]]), []).append(row[link])
    rows = []
    for j, ins in comes.items():
        bends: dict[tuple[int, int, int], set[bool]] = {}
        ways = []
        every = np.flatnonzero((end == j) & (start != j)).tolist()
        for i in every:
            if (first := edge.get((True, ids[i], j))) is None:
                continue
            ahead, been = [(0.0, (i,))], set()  # the shortest way through to each road that goes out
            while ahead:
                far, way = heappop(ahead)
                k = way[-1]
                if k in been:
                    continue
                been.add(k)
                if end[k] == j:
                    for on in inside.get(b[k], ()):
                        if b[on] != a[k]:
                            heappush(ahead, (far + km[on] * (end[on] == j), (*way, on)))
                elif (last := edge.get((False, ids[k], j))) is not None:
                    line = np.array([first, middles[j], last])
                    come, go = _bearing(line[:2], line[1:])
                    angle = (go - come + 180) % 360 - 180
                    if abs(angle) > 150:
                        continue  # turning back, which has the bends of a right turn and more
                    right = angle < -45
                    for x, y in pairwise(way):
                        bends.setdefault((a[x], b[x], b[y]), set()).add(right)
                    if right and i in ins:
                        ways.append((way, phases[ids[i]]))
        for whole, n in ways:
            own = (t for x, y in pairwise(whole) if bends[t := (a[x], b[x], b[y])] == {True})
            if (bend := next(own, None)) is not None:
                rows.append((*bend, n))
    found = pl.DataFrame(rows, schema=["from_node", "via_node", "to_node", "phases"], orient="row")
    found = found.group_by("from_node", "via_node", "to_node", maintain_order=True).agg(pl.col("phases").max())
    n = found["phases"].to_numpy() * PHASE
    longer = pl.Series((wait(n, ARROW) - wait(n, GREEN[True])) / 60)
    more = {f"wait_{p}": 0 * longer if p in QUIET else longer for p in PERIODS}
    return found.select(
        pl.int_range(1, pl.len() + 1).alias("turn_id"), "from_node", "via_node", "to_node"
    ).with_columns(**more)
