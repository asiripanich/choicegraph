"""How far apart the zones are: by car, on foot, by transit and by car to a station, in minutes and kilometres.

AequilibraE finds the paths, called through choicegraph's extension. No traffic is assigned here: that needs everybody's trips, and
the survey has a sample's. A car's time is its time on empty roads times what drivers of the survey took over it in that period."""

from __future__ import annotations

import time
from pathlib import Path

import h5py
import numpy as np
import polars as pl

from choicegraph.extensions.aequilibrae import roads as r, transit as t

CORES = 4
PERIODS = "EA", "AM", "MD", "PM", "EV"
# The survey's 137,000 car trips took 3 minutes to get in, out and parked, and this many times the time on empty roads. The run of
# calibrated/ starts from these times, and keeps only the night's: its own cars make the others
IN_AND_OUT = 3
SLOWER = {"EA": 1.14, "AM": 1.31, "MD": 1.24, "PM": 1.37, "EV": 1.14}
WALK_KMH, TO_BUS, TO_TRAIN, CHANGE = 4.8, 1.2, 2.0, 0.5  # the farthest walks to a stop and between stops, in km
FELT = {"walk": 2, "wait": 2, "transfer": 5}  # a minute's walk or wait feels like two on board, a change like five
STATIONS = "train", "ferry"  # what people drive to
# A minute driving to a station feels like this many on board. Large, as it stands for all that keeps people from driving on towards the
# city: traffic and full car parks. With 4, half of the survey's park-and-ride tours drive less than 5.4 km, and the survey says 5.5
DRIVE_FEELS = 4


def car(links: pl.DataFrame, zones: np.ndarray) -> dict[str, np.ndarray]:
    """Minutes and kilometres by car on empty roads, and the shortest distance on foot or by bike."""
    column = lambda name: links[name].to_numpy().astype(np.float64)
    ones = np.ones(links.height)
    roads = r.Roads(
        links["from_node"].to_numpy(), links["to_node"].to_numpy(), column("free_flow_time"), ones, ones, ones, zones
    )
    driving = r.RoadClass("car", np.zeros((1, 1)), 0 * ones, 0 * ones > 0)
    return r.skim(roads, driving, roads.time, {"time": roads.time, "distance": column("km")}, CORES)


def on_foot(walks: pl.DataFrame, zones: np.ndarray) -> np.ndarray:
    """Kilometres along streets and paths, for people who walk or cycle."""
    km = walks["distance"].to_numpy().astype(np.float64) + 1e-6
    ones, open_ = np.ones(walks.height), np.zeros(walks.height, bool)
    paths = r.Roads(walks["from_node"].to_numpy(), walks["to_node"].to_numpy(), km, ones, ones, ones, zones)
    return r.skim(paths, r.RoadClass("feet", np.zeros((1, 1)), 0 * ones, open_), km, {"distance": km}, CORES)[
        "distance"
    ]


def lines(segments: pl.DataFrame, walks: pl.DataFrame, zones: np.ndarray):
    """Per period: minutes on board, waiting and walking, and boardings; 0 where no line goes."""
    stops = np.union1d(segments["from_node"].to_numpy(), segments["to_node"].to_numpy())
    reach = t.access_by_stop(segments, stops, TO_BUS, dict.fromkeys(STATIONS, TO_TRAIN))
    near = t.walks(walks, zones, stops, WALK_KMH, reach, CHANGE)
    how = t.Riding(perceived=FELT)
    measures = [
        "in_vehicle",
        "first_wait",
        "transfer_wait",
        "access",
        "egress",
        "transfer_walk",
        "boardings",
    ]
    for period in PERIODS:
        found, _ = t.transit_skims(t.transit_graph(segments, period, near, zones, 0.5), how, measures, CORES)
        yield period, found


def through(drive: np.ndarray, ride: dict[str, np.ndarray], stations: np.ndarray, back: bool) -> dict[str, np.ndarray]:
    """Drive from home to the best station and ride from there (`back`: ride to the station and drive home). `stations` are the
    zones that have one."""
    turn = (lambda m: m.T) if back else (lambda m: m)
    drive, ride = turn(drive), {k: turn(m) for k, m in ride.items()}
    felt = ride["ride"] + 2 * ride["wait"] + 2 * ride["walk"] + 5 * (ride["boards"] - 1)
    felt = np.where(ride["boards"] > 0, felt, np.inf).astype(np.float32)
    n = len(drive)
    best, at = np.full((n, n), np.inf, np.float32), np.zeros((n, n), np.int32)
    for k in stations:
        cost = (DRIVE_FEELS * drive[:, k, None]).astype(np.float32) + felt[k]
        better = cost < best
        best[better], at[better] = cost[better], k
    rows, columns = np.arange(n)[:, None], np.arange(n)[None]
    out = {"DRIVE": drive[rows, at], **{k.upper(): m[at, columns] for k, m in ride.items()}}
    return {k: turn(np.where(np.isfinite(best), m, 0)) for k, m in out.items()}


def make(zones: pl.DataFrame, links: pl.DataFrame, segments: pl.DataFrame, walks: pl.DataFrame, out: Path):
    """Write the skims."""
    ids, began = zones["zone_id"].to_numpy(), time.time()
    say = lambda what: print(f"  {time.time() - began:5.0f} s  {what}", flush=True)
    out.unlink(missing_ok=True)
    with h5py.File(out, "w") as f:
        f.attrs["OMX_VERSION"], f.attrs["SHAPE"] = np.bytes_(b"0.2"), np.array([len(ids)] * 2, np.int32)
        f.create_dataset("lookup/zone_id", data=ids.astype(np.int32))
        put = lambda name, m: f.create_dataset(f"data/{name}", data=np.round(m, 2).astype(np.float32))
        by_car = car(links, ids)
        put("CAR_DIST", by_car["distance"])
        say("cars")
        put("WALK_DIST", on_foot(walks, ids))
        say("feet")
        trains = segments.filter(pl.col("type").is_in(STATIONS))
        stops = np.union1d(trains["from_node"].to_numpy(), trains["to_node"].to_numpy())
        near = t.walks(walks, ids, stops, 60.0, 1.0, 0.0).access[0]  # zones with a station within a kilometre's walk
        stations = np.searchsorted(ids, np.unique(near))
        for period, m in lines(segments, walks, ids):
            minutes = by_car["time"] * SLOWER[period]
            put(f"CAR_TIME__{period}", minutes)
            ride = {"ride": m["in_vehicle"], "wait": m["first_wait"] + m["transfer_wait"],
                    "walk": m["access"] + m["egress"] + m["transfer_walk"], "boards": m["boardings"]}  # fmt: skip
            for k, v in ride.items():
                put(f"TRANSIT_{k.upper()}__{period}", v)
            for name, back in (("PARK_OUT", False), ("PARK_BACK", True)):
                for k, v in through(minutes, ride, stations, back).items():
                    put(f"{name}_{k}__{period}", v)
            say(
                f"transit {period}: {(ride['boards'] > 0).mean():.0%} of zone pairs, {len(stations)} zones with a station"
            )
