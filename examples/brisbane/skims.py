"""How far apart the zones are: by car, on foot, by transit and by car to a station, in minutes and kilometres.

AequilibraE finds the paths, called through choicegraph's extension. No traffic is assigned here: that needs everybody's trips, and
the survey has a sample's. A car's time is its time on empty roads times what drivers of the survey took over it in that period."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extensions.aequilibrae import roads as r, transit as t
from choicegraph.omx import write_omx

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
# city: traffic and full car parks. With 4, half of the survey's park-and-ride tours drive less than 5.7 km, and the survey says 5.5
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


def best_station(
    drive: dict[str, np.ndarray], ride: dict[str, dict[str, np.ndarray]], stations: np.ndarray
) -> np.ndarray:
    """The station that people of each zone (a row) leave their car at for each place they go to (a column), as its row; -1 where no
    line goes. It is the best one for a day at work, there in the morning peak and back in the evening. A tour has one station, whenever it
    goes and comes back: the car is where it was left. `stations` are the rows of the zones that have one."""

    def felt(ride: dict[str, np.ndarray]) -> np.ndarray:
        minutes = ride["ride"] + FELT["wait"] * ride["wait"] + FELT["walk"] * ride["walk"]
        minutes = minutes + FELT["transfer"] * (ride["boards"] - 1)
        return np.where(ride["boards"] > 0, minutes, np.inf).astype(np.float32)

    there, back = felt(ride["AM"]), felt(ride["PM"])
    by_car = (DRIVE_FEELS * (drive["AM"] + drive["PM"].T)).astype(np.float32)  # from home and home again
    best, at = np.full(by_car.shape, np.inf, np.float32), np.full(by_car.shape, -1)
    for k in stations:
        cost = by_car[:, k, None] + (there[k] + back[:, k])
        better = cost < best
        best[better], at[better] = cost[better], k
    return at


def through(drive: np.ndarray, ride: dict[str, np.ndarray], at: np.ndarray, back: bool) -> dict[str, np.ndarray]:
    """Drive from home to the station `at` and ride from there (`back`: ride to it and drive home), in one period of the day."""
    turn = (lambda m: m.T) if back else (lambda m: m)
    drive, ride = turn(drive), {k: turn(m) for k, m in ride.items()}
    homes, places = np.arange(len(at))[:, None], np.arange(len(at))[None]
    out = {"DRIVE": drive[homes, at], **{k.upper(): m[at, places] for k, m in ride.items()}}
    goes = (at >= 0) & (out["BOARDS"] > 0)
    return {k: turn(np.where(goes, m, 0)) for k, m in out.items()}


def make(zones: pl.DataFrame, links: pl.DataFrame, segments: pl.DataFrame, walks: pl.DataFrame, out: Path):
    """Write the skims, compressed: a fifth of their size, with every number as it is."""
    ids = zones["zone_id"].to_numpy()
    tables = ((name, np.round(m, 2).astype(np.float32)) for name, m in between(ids, links, segments, walks))
    write_omx(out, ids.astype(np.int32), tables, mapping="zone_id")


def between(
    ids: np.ndarray, links: pl.DataFrame, segments: pl.DataFrame, walks: pl.DataFrame
) -> Iterator[tuple[str, np.ndarray]]:
    """Every table between the zones `ids`, by its name, one after another."""
    began = time.time()
    say = lambda what: print(f"  {time.time() - began:5.0f} s  {what}", flush=True)
    by_car = car(links, ids)
    yield "CAR_DIST", by_car["distance"]
    say("cars")
    yield "WALK_DIST", on_foot(walks, ids)
    say("feet")
    trains = segments.filter(pl.col("type").is_in(STATIONS))
    stops = np.union1d(trains["from_node"].to_numpy(), trains["to_node"].to_numpy())
    near = t.walks(walks, ids, stops, 60.0, 1.0, 0.0).access[0]  # zones with a station within a kilometre's walk
    stations = np.searchsorted(ids, np.unique(near))
    drive = {period: by_car["time"] * slower for period, slower in SLOWER.items()}
    rides = {}
    for period, m in lines(segments, walks, ids):
        yield f"CAR_TIME__{period}", drive[period]
        ride = {"ride": m["in_vehicle"], "wait": m["first_wait"] + m["transfer_wait"],
                "walk": m["access"] + m["egress"] + m["transfer_walk"], "boards": m["boardings"]}  # fmt: skip
        rides[period] = {k: v.astype(np.float32) for k, v in ride.items()}
        for k, v in ride.items():
            yield f"TRANSIT_{k.upper()}__{period}", v
        say(f"transit {period}: {(ride['boards'] > 0).mean():.0%} of zone pairs")
    at = best_station(drive, rides, stations)
    yield "STATION", np.where(at >= 0, ids[at], 0)  # the zone to leave the car in, 0 for none
    for period in PERIODS:
        for name, back in (("PARK_OUT", False), ("PARK_BACK", True)):
            for k, v in through(drive[period], rides[period], at, back).items():
                yield f"{name}_{k}__{period}", v
    say(f"park and ride at {len(stations)} zones with a station: {(at >= 0).mean():.0%} of zone pairs")
