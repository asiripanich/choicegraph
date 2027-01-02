"""The AequilibraE extension: roads loaded to an equilibrium worked out by hand, and a
demand and supply loop around them. AequilibraE has no macOS wheels, so on a Mac the
assignment tests run in scripts/container_checks.sh."""

import re
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.core.compare_results import separate_process, where_users_live
from choicegraph.core.saved.results import Results
from choicegraph.core.steps.steps import ShippedStep
from choicegraph.errors import DataError, SpecError
from choicegraph.extend import StepContext
from choicegraph.extensions.aequilibrae import read_links, roads as roads_module
from choicegraph.extensions.aequilibrae.driver_routes import Ways, _Net
from choicegraph.extensions.aequilibrae.roads import (
    RoadClass,
    Roads,
    Turns,
    _Links,
    _refuse_stranded,
    check,
    equilibrium,
    skim,
)
from choicegraph.skimstore import SkimStoreWriter
from roads_city import LOOP, WITH, needs_aequilibrae, project

RUN = {"algorithm": "bfw", "gap": 1e-6, "max_iterations": 500, "cores": 1}


def forced_step(done, trips: float) -> float:
    """Vehicles AequilibraE may move after these small networks reach an exact equilibrium.

    With linear times, BFW lands on the exact equilibrium at its second iteration. Its third
    then finds no step that improves on it and, unless rounding makes that zero improvement
    look negative, takes a forced step of 1 / (100 x iterations) of the way to loading every
    trip on one path. It measures the gap at the times before that step, so the gap still
    reads 0. Whether the step happens differs by platform (752.5 or 750 cars, say)."""
    return trips / (100 * done.iterations)


# ------------------------------------------------------------------ two routes, by hand

# From zone 10 to zone 20 by node 3 (a minute each way on and off, 8 minutes between) or
# by node 4 (13 minutes between): times grow by one minute for every 100 vehicles. The
# zones' order is not their number's.
ZONES = np.array([20, 10])
LINKS = [(10, 3, 1, 0), (3, 5, 8, 800), (5, 20, 1, 0), (10, 4, 1, 0), (4, 5, 13, 1300), (20, 10, 4, 0)]


def roads() -> Roads:
    a, b, time, capacity = (np.array(x) for x in zip(*LINKS, strict=True))
    congests = capacity > 0
    return Roads(a, b, time.astype(float), np.where(congests, capacity, 1.0), congests * 1.0, np.ones(len(a)), ZONES)


def cars(trips: float, name="car", cost=None, closed=None, pce=1.0) -> RoadClass:
    n = len(LINKS)
    cost = np.zeros(n) if cost is None else np.array(cost, float)
    closed = np.zeros(n, bool) if closed is None else np.array(closed, bool)
    return RoadClass(name, np.array([[0.0, 0.0], [trips, 0.0]]), cost, closed, pce)


@needs_aequilibrae
@pytest.mark.slow
def test_two_routes_share_the_traffic_until_they_take_the_same_time():
    # 10 + x / 100 = 15 + (1500 - x) / 100, so x = 1000 by node 3 and 500 by node 4: 20 minutes
    r, c = roads(), cars(1500)
    done = equilibrium(r, [c], **RUN)
    slack = forced_step(done, 1500)
    assert done.volumes["car"] == pytest.approx([1000, 1000, 1500, 500, 500, 0], abs=slack)
    assert done.gap <= 1e-6
    assert done.time == pytest.approx(r.time * (1 + r.alpha * done.volumes["car"] / r.capacity))
    length = np.array([0.1, 3, 0.1, 0.1, 2, 7])
    out = skim(r, c, done.time, {"time": done.time, "length": length, "cost": length}, cores=1)
    assert out["time"][1, 0] == pytest.approx(20, abs=slack / 100)  # a minute per 100 vehicles
    assert (out["cost"] == out["length"]).all()  # a column of links may have any name
    assert out["time"][0, 1] == 4 and out["length"][0, 1] == 7
    assert out["time"][0, 0] == 2  # within a zone: half the time to the nearest other one


@needs_aequilibrae
@pytest.mark.slow
def test_costs_closed_links_and_pce_by_class():
    # a toll worth 5 minutes on node 3's road: 15 + x / 100 = 15 + (1500 - x) / 100
    toll = [0, 5, 0, 0, 0, 0]
    done = equilibrium(roads(), [cars(1500, cost=toll)], **RUN)
    assert done.volumes["car"][1] == pytest.approx(750, abs=forced_step(done, 1500))
    # trucks can't use node 3's road, and each takes the room of two cars:
    # 10 + x / 100 = 15 + (1000 - x + 2 x 250) / 100, so x = 1000 and every car goes by node 3
    closed = [0, 1, 0, 0, 0, 0]
    trucks = cars(250, "truck", closed=closed, pce=2.0)
    done = equilibrium(roads(), [cars(1000), trucks], **RUN)
    slack = forced_step(done, 1000)
    assert done.volumes["car"][[1, 4]] == pytest.approx([1000, 0], abs=slack)
    assert done.volumes["truck"][[1, 4]] == pytest.approx([0, 250], abs=0.01)
    out = skim(roads(), trucks, done.time, {"time": done.time}, cores=1)
    assert out["time"][1, 0] == pytest.approx(20, abs=slack / 100)  # the time alone, without the closing cost


@needs_aequilibrae
@pytest.mark.slow
def test_no_trips_and_no_way_through():
    done = equilibrium(roads(), [cars(0)], **RUN)
    assert done.time.tolist() == roads().time.tolist() and done.volumes["car"].sum() == 0
    # a class with no trips is left out of the assignment and loads nothing
    done = equilibrium(roads(), [cars(1500), cars(0, "truck", closed=[0, 1, 0, 0, 0, 0])], **RUN)
    assert done.volumes["car"][1] == pytest.approx(1000, abs=forced_step(done, 1500))
    assert done.volumes["truck"].tolist() == [0.0] * len(LINKS)
    with pytest.raises(DataError, match=r"class car: no open path for 1 zone pairs, such as \[\(10, 20\)\]"):
        closed = cars(0, closed=[0, 0, 1, 0, 0, 0])
        skim(roads(), closed, roads().time, {"time": roads().time}, cores=1)
    jammed = roads().time * 1e6  # a jam is not a closed road
    assert skim(roads(), cars(0), jammed, {"time": jammed}, cores=1)["time"][1, 0] == pytest.approx(1e7)


def turns(*rows) -> Turns:
    """Turns as (from, by, to, minutes), None where nobody may turn."""
    a, via, b, minutes = zip(*rows, strict=True)
    return Turns(*(np.array(x) for x in (a, via, b)), np.array(minutes, float))


@needs_aequilibrae
@pytest.mark.slow
def test_a_turn_takes_time_or_is_banned():
    # 2 minutes to turn onto node 3's road: 12 + x / 100 = 15 + (1500 - x) / 100, so 900 take it, and 21 minutes
    r, c = replace(roads(), turns=turns((10, 3, 5, 2), (3, 5, 20, 0))), cars(1500)
    done = equilibrium(r, [c], **RUN)
    slack = forced_step(done, 1500)
    assert done.volumes["car"][[1, 4]] == pytest.approx([900, 600], abs=slack)
    assert done.turning["car"] == pytest.approx(1800, abs=2 * slack)
    assert done.time == pytest.approx(
        r.time * (1 + r.alpha * done.volumes["car"] / r.capacity)
    )  # not in the links' times
    length = np.array([0.1, 3, 0.1, 0.1, 2, 7])
    empty = skim(r, cars(0, cost=[0, 1, 0, 0, 0, 0]), r.time, {"time": r.time, "length": length}, cores=1)
    assert empty["time"][1, 0] == pytest.approx(12)  # the turn and no cost
    assert empty["length"][1, 0] == pytest.approx(3.2) and empty["time"][0, 1] == pytest.approx(4)
    # a banned turn sends everybody by node 4, as does one for a class that has no other way
    r = replace(roads(), turns=turns((10, 3, 5, None)))
    assert equilibrium(r, [c], **RUN).volumes["car"][[1, 4]].tolist() == [0, 1500]
    shut = [0, 0, 0, 0, 1, 0]
    with pytest.raises(DataError, match="no open path"):
        _refuse_stranded(r, cars(10, closed=shut), r.time, 1)
    # a turn off a road that trucks can't use is not theirs, and cars still pay it
    r = replace(roads(), turns=turns((10, 3, 5, 2)))
    done = equilibrium(r, [cars(1000), cars(1, "truck", closed=[0, 1, 0, 0, 0, 0])], **RUN)
    assert done.turning["truck"] == 0 < done.turning["car"]
    assert equilibrium(replace(roads(), turns=turns((10, 3, 5, 0))), [c], **RUN).volumes["car"][1] == pytest.approx(
        1000, abs=slack
    )


@needs_aequilibrae
def test_nobody_turns_back_save_where_a_turn_says_so():
    # from 1 to 2, and the turn onto the last road is banned: the way round leads through node 5 and back
    a, b = np.array([(1, 3), (3, 4), (4, 2), (3, 5), (5, 3)]).T
    way = Roads(a, b, np.ones(5), np.ones(5), np.zeros(5), np.ones(5), np.array([1, 2]))
    here = {"closed": np.zeros(5, bool), "cost": np.zeros(5)}
    c = RoadClass("car", np.array([[0.0, 1.0], [0.0, 0.0]]), **here)
    with pytest.raises(DataError, match="no open path"):
        _refuse_stranded(replace(way, turns=turns((1, 3, 4, None))), c, way.time, 1)
    back = replace(way, turns=turns((1, 3, 4, None), (3, 5, 3, 1.5)))
    _refuse_stranded(back, c, way.time, 1)
    assert equilibrium(back, [c], **RUN).turning["car"] == 1.5


@needs_aequilibrae
@pytest.mark.parametrize("turning", [False, True])
def test_a_way_is_as_long_as_the_skim_says(turning):
    """A grid of streets with four zones, one of them in its middle: the way of every trip against AequilibraE's own."""
    rng, side = np.random.default_rng(5), 6
    at = np.arange(side * side).reshape(side, side) + 100
    ways = [
        *zip(at[:, :-1].ravel(), at[:, 1:].ravel(), strict=True),
        *zip(at[:-1].ravel(), at[1:].ravel(), strict=True),
    ]
    zones = np.array([7, 3, 9, 5])
    ways += list(zip(zones, at[[0, 2, 5, 5], [0, 3, 1, 5]], strict=True)) + [(3, at[3, 3])]
    a, b = np.array([*ways, *((b, a) for a, b in ways)]).T
    n = len(a)
    time, length, cost = (rng.uniform(1, 3, n) for _ in range(3))
    r = Roads(a, b, time, np.ones(n), np.zeros(n), np.ones(n), zones)
    c = RoadClass("car", np.zeros((4, 4)), cost, (rng.random(n) < 0.1) & (a >= 100) & (b >= 100))
    if turning:
        some = [(i, v, j) for i, v in zip(a, b, strict=True) for j in b[a == v] if v >= 100 and (i != j or v % 7 == 0)]
        rows = [(*way, None if rng.random() < 0.1 else rng.uniform(0, 4)) for way in some if rng.random() < 0.6]
        r = replace(r, turns=turns(*rows))
    want = skim(r, c, time, {"time": time, "length": length}, cores=1)
    net = _Net(r, c)
    waits = {} if r.turns is None else {tuple(w[:3]): w[3] for w in rows}
    for o, d in ((o, d) for o in range(4) for d in range(4) if o != d):
        way = list(net.path(time, o, d))
        assert a[way[0]] == zones[o] and b[way[-1]] == zones[d] and not c.closed[way].any()
        waited = sum(waits.get((a[i], b[i], b[j]), 0) for i, j in zip(way, way[1:], strict=False))
        assert time[way].sum() + waited == pytest.approx(want["time"][o, d])
        assert length[way].sum() == pytest.approx(want["length"][o, d])


def test_the_turns_of_a_table():
    links = pl.DataFrame(
        {
            "link_id": [1, 2, 3],
            "from_node": [1, 2, 3],
            "to_node": [2, 3, 1],
            "early": [1.0, 2, 3],
            "late": 4.0,
            "room": 1,
        }
    )
    opts = {"links": {"time": "time_{period}", "capacity": "room"}, "bpr": {"alpha": 0, "beta": 1}}
    opts["turns"] = {"minutes": "wait_{period}", "banned": "never"}
    table = pl.DataFrame({"turn_id": [1, 2], "from_node": [1, 2], "via_node": [2, 3], "to_node": [3, 1]})
    table = table.with_columns(wait_early=pl.Series([0.5, 1.0]), wait_late=pl.lit(0.0), never=pl.Series([False, True]))

    def made(period="early", turns=table) -> Roads:
        named = links.rename({"early": "time_early", "late": "time_late"})
        return _Links(named, opts, "assign", turns).roads(np.array([1, 2]), period)

    got = made()
    assert got.time.tolist() == [1, 2, 3] and made("late").time.tolist() == [4, 4, 4]
    assert got.turns is not None and got.turns.via_node.tolist() == [2, 3]
    assert got.turns.minutes.tolist() == pytest.approx([0.5, np.nan], nan_ok=True)
    assert made(period="late").turns.minutes[0] == 0
    refused = [
        ({"turns": table.with_columns(wait_early=-1.0)}, "less than 0 minutes"),
        ({"turns": pl.concat([table, table[:1]])}, "two rows are from 1 by 2 to 3"),
        (
            {"turns": table.with_columns(to_node=pl.lit(9))},
            "2 rows name two nodes that no link joins, such as from 1 by 2 to 9",
        ),
        ({"turns": table.drop("never")}, "turns banned: turns has no column 'never'"),
    ]
    for changes, message in refused:
        with pytest.raises(DataError, match=message):
            made(**changes)
    marks = {_Links(links, opts, "assign", t).mark() for t in (None, table, table.with_columns(wait_late=1.0))}
    assert len(marks) == 3


# ------------------------------------------------------------------ the settings


def settings(**changes) -> dict:
    import yaml

    opts = yaml.safe_load(WITH)
    opts.update(changes)
    return {k: v for k, v in opts.items() if v is not None}


def test_bad_settings_are_refused():
    rows = [
        ({"gap": None}, r"needs \['gap'\]"),
        ({"speed": 1}, r"unknown keys \['speed'\]"),
        ({"bpr": {"alpha": 1}}, "bpr: is a mapping of"),
        ({"links": {"time": "t", "capacity": "c", "length": "d"}}, r"may have \['distance'\]"),
        ({"periods": []}, "periods: is a mapping"),
        ({"periods": {"AM": 0}}, "periods: AM: is how many hours the period lasts"),
        ({"periods": {"AM": "one"}}, "periods: AM: is how many hours the period lasts"),
        ({"turns": {}}, "turns: is a mapping of minutes, banned or both"),
        ({"turns": {"time": "t"}}, "turns: is a mapping of minutes, banned or both"),
        ({"scale": 0}, "scale: is a number above 0"),
        ({"gap": "small"}, "gap: is the relative gap to stop at"),
        ({"gap": -0.1}, "gap: is the relative gap to stop at"),
        ({"algorithm": "bwf"}, "algorithm: is one of .*; did you mean 'bfw'"),
        ({"max_iterations": 0}, "max_iterations: is a whole number, 1 or more"),
        ({"cores": "all"}, "cores: is a whole number"),
        ({"classes": {"car": {"pce": 0, "skims": {"time": "T"}}}}, "class car: pce: is a number above 0"),
        ({"classes": {"car": {}}}, "class car needs skims:"),
        ({"classes": {"car": {"toll": 1, "skims": {"time": "T"}}}}, r"unknown keys \['toll'\]"),
        ({"classes": {"a": {"skims": {"time": "T"}}, "b": {"skims": {"time": "T"}}}}, r"two classes write the skims"),
        ({"classes": {"truck": {"skims": {"time": "T"}, "trips": []}}}, "class truck: trips: names a matrix"),
        ({"classes": {f"c{i}": {"skims": {"time": f"T{i}"}} for i in range(53)}}, "takes 52 at most"),
    ]
    assert check("p.assign", settings())["gap"] == 1e-5  # which YAML reads as text
    for changes, error in rows:
        with pytest.raises(SpecError, match=error):
            check("p.assign", settings(**changes))
            pytest.fail(f"{changes} was taken")


# ------------------------------------------------------------------ in a project

TRUCK = "              truck: {trips: [SMALL, LARGE], pce: 2}"


def test_a_links_file_may_have_whole_lengths_in_a_hundred_rows_before_one_that_is_not(tmp_path):
    added = {}
    links = SimpleNamespace(columns=("link_id", "length"))
    world = SimpleNamespace(decl=SimpleNamespace(entities={"links": links}), add=added.__setitem__)
    (tmp_path / "links.csv").write_text("link_id,length\n" + "".join(f"{i},1\n" for i in range(100)) + "100,0.5\n")
    read_links(world, tmp_path / "links.csv")
    assert added["links"]["length"].to_list() == [1.0] * 100 + [0.5]


@needs_aequilibrae
@pytest.mark.slow
def test_a_loop_with_road_assignment_settles(tmp_path, monkeypatch):
    started, spied = [], roads_module.start_from
    monkeypatch.setattr(roads_module, "start_from", lambda *a: started.append(spied(*a)) or started[-1])
    proj = project(tmp_path, capacity=10.0)
    assert not describe(proj).problems
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 300})
    cg.simulate()
    loops = cg.log.loops
    assert loops["converged"][-1] and loops.height > 2
    assert loops["gap"][0] <= 1e-4 and loops["gap"][1:].max() <= 1e-5  # the first pass may stop at 10 times gap:
    assert loops["vehicle_hours"].min() > 0
    links = pl.read_parquet(tmp_path / "run" / "outputs" / "aequilibrae" / "links.parquet")
    assert 999_999 not in links["from_node"].to_list() + links["to_node"].to_list()
    assert (links["distance"] == 0.5).all()  # links: distance:, for choicegraph compare's vehicle distance
    free = cg.view("links").select("link_id", "minutes")
    worst = links.join(free, on="link_id").select((pl.col("time") / pl.col("minutes")).max()).item()
    assert worst > 1.05  # the roads did fill up
    # what leaves the zones is what the averaged matrices hold
    zones = cg.world.skim_catalog.base().zone_ids.tolist()
    demand = cg.log.demand.filter(pl.col("origin") != pl.col("destination"))["trips"].sum()
    assert links.filter(pl.col("from_node").is_in(zones))["volume"].sum() == pytest.approx(demand, rel=1e-6)
    # some passes started from the one before, and the loop ends where one does whose passes all start from empty roads
    assert any(started)
    monkeypatch.setattr(StepContext, "kept", lambda step: None)
    cg = choicegraph.open(proj, run_dir=tmp_path / "fresh", options={"households": 300})
    cg.simulate()
    fresh = pl.read_parquet(tmp_path / "fresh" / "outputs" / "aequilibrae" / "links.parquet")
    assert cg.log.loops["demand_change"].to_list() == pytest.approx(loops["demand_change"].to_list(), abs=1e-3)
    assert links["time"].to_numpy() == pytest.approx(fresh["time"].to_numpy(), rel=1e-3)


@needs_aequilibrae
@pytest.mark.slow
def test_trips_from_a_file_join_the_traffic(tmp_path):
    """Trucks of a file of their own, laid over the skims, and cars from outside added to the run's: neither is
    scaled, and a class with no skims writes none."""
    with_trips = LOOP.replace("skims: {time: car_time}}", "skims: {time: car_time}, trips: OUTSIDE}\n" + TRUCK).replace(
        "cores: 1", "cores: 1\n            scale: 2"
    )
    proj = project(tmp_path, capacity=10.0, loop=with_trips)
    base = choicegraph.open(proj, options={"households": 1}).world.current_skims()
    n = len(base.zone_ids)
    (proj / "inputs").mkdir(exist_ok=True)
    with SkimStoreWriter(proj / "inputs" / "city", base.zone_ids) as w:
        for name in base.names():
            for period in base.periods():
                w.add(name, period, base.matrix(name, period))
    with SkimStoreWriter(proj / "inputs" / "traffic", base.zone_ids) as w:
        for period in ("AM", "IP"):
            w.add("OUTSIDE", period, np.full((n, n), 0.25))
            w.add("SMALL", period, np.full((n, n), 0.5))
            w.add("LARGE", period, np.full((n, n), 1.0))
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text() + "skims: [city, traffic]\n")
    assert not describe(proj).problems
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    cg.simulate()
    links = pl.read_parquet(tmp_path / "run" / "outputs" / "aequilibrae" / "links.parquet")
    leaving = links.filter(pl.col("from_node").is_in(base.zone_ids.tolist()))
    pairs = n * (n - 1) * 2  # and two periods
    cars = cg.log.demand.filter(pl.col("origin") != pl.col("destination"))["trips"].sum()
    assert leaving["volume_car"].sum() == pytest.approx(2 * cars + 0.25 * pairs, rel=1e-5)
    assert leaving["volume_truck"].sum() == pytest.approx(1.5 * pairs, rel=1e-5)
    # volume counts vehicles, and volume over capacity the room they take: a truck that of two cars
    hours = pl.when(pl.col("period") == "AM").then(1).otherwise(2)
    assert np.allclose(links["volume"], links["volume_car"] + links["volume_truck"])
    room = links.select((pl.col("volume_car") + 2 * pl.col("volume_truck")) / (10.0 * hours)).to_series()
    assert np.allclose(links["volume_to_capacity"], room)


LINES = """            transit:
              classes: {bus: {skims: {in_vehicle: bus_ride, boardings: bus_boards}}}
              walk: {speed: 3, access: 0.2, transfer: 0.1}
              skim_again: 0
"""


def bus_ring(tmp_path: Path) -> tuple[Path, int]:
    """The project of a loop in which a bus goes round the ring, on roads that the morning fills up, and its zones."""
    proj = project(tmp_path, capacity=10.0, loop=LOOP.rstrip() + "\n" + LINES)
    with (proj / "packages" / "roads" / "entities.yaml").open("a") as f:
        f.write("  transit_segments: {key: segment_id, attrs: [road_link, delay, headway_AM, headway_IP]}\n")
    links = pl.read_csv(proj / "links.csv")
    zones = links.filter(pl.col("from_node") < 1000)["from_node"].to_list()
    n = len(zones)
    pl.DataFrame(
        {
            "segment_id": range(1, n + 1),
            "line": ["round"] * n,
            "type": ["local"] * n,
            "seq": range(n),
            "from_node": [1000 + i for i in range(n)],
            "to_node": [1000 + (i + 1) % n for i in range(n)],
            "board": [True] * n,
            "alight": [True] * n,
            "minutes": [3.0] * n,
            "delay": [0.5] * n,
            "road_link": range(1, n + 1),
            "headway_AM": [10.0] * n,
            "headway_IP": [20.0] * n,
        }
    ).write_csv(proj / "segments.csv")
    ways = [(z, 1000 + i) for i, z in enumerate(zones)]
    ways += [(b, a) for a, b in ways]
    pl.DataFrame(
        {
            "walk_id": range(1, len(ways) + 1),
            "from_node": [a for a, _ in ways],
            "to_node": [b for _, b in ways],
            "distance": [0.1] * len(ways),
        }
    ).write_csv(proj / "walks.csv")
    data = proj / "data.py"
    data.write_text(
        data.read_text()
        + f"""
    import polars as pl

    for table, file in (("transit_segments", "segments"), ("walk_links", "walks")):
        world.add(table, pl.read_csv(Path({str(proj)!r}) / (file + ".csv")))
"""
    )
    return proj, n


@needs_aequilibrae
@pytest.mark.slow
def test_a_loop_skims_its_buses_again_only_when_the_roads_have_slowed_them(tmp_path, monkeypatch):
    proj, zones = bus_ring(tmp_path)
    skimmed, skim_lines = [], roads_module.skim_transit
    monkeypatch.setattr(roads_module, "skim_transit", lambda *a: skimmed.append(a[1]) or skim_lines(*a))

    def run(name: str, again: str):
        text = (proj / "packages" / "aequilibrae" / "package.yaml").read_text()
        (proj / "packages" / "aequilibrae" / "package.yaml").write_text(re.sub("skim_again: .*", again, text))
        skimmed.clear()
        cg = choicegraph.open(proj, run_dir=tmp_path / name, options={"households": 300})
        cg.simulate()
        return cg.world.current_skims(), skimmed.copy()

    exact, every = run("exact", "skim_again: 0")
    assert every[:4] == ["AM", "IP", "AM", "IP"]
    kept, periods = run("kept", "skim_again: 0.1")
    assert periods == ["AM", "IP", "AM"]  # the second pass's trips slowed the bus by 0.4 minutes in AM and 0.01 in IP
    for period in ("AM", "IP"):
        ride, true = kept.matrix("bus_ride", period), exact.matrix("bus_ride", period)
        assert np.asarray(true).max() > zones * 3.5 - 3.5 and np.allclose(ride, true, atol=0.1)
        assert np.array_equal(kept.matrix("bus_boards", period), exact.matrix("bus_boards", period))


USERS = f"""
  - stage: users
    od_matrices:
      name: drivers
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
      by: {{income: person.household.income_group, cars: person.household.cars}}
  - use: aequilibrae.road_users
    with:{WITH.replace("matrices: demand", "matrices: drivers")}
  - od_matrices:
      name: riders
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: {{bus: {{modes: [bus, train]}}}}
      by: {{income: income_group}}
  - use: aequilibrae.transit_assign
    with:
      matrices: riders
      periods: [AM, IP]
      classes: {{bus: {{}}}}
      walk: {{speed: 3, access: 0.2, transfer: 0.1}}
      cores: 1
      scale: 10
"""


def with_turns(proj: Path) -> None:
    """Wait to leave a zone for one way round the ring, longer in the morning, and never leave one zone for the other way."""
    package = proj / "packages" / "aequilibrae" / "package.yaml"
    named = "turns: {minutes: 'wait_{period}', banned: never}\n            bpr:"
    package.write_text(package.read_text().replace("bpr:", named))
    with (proj / "packages" / "roads" / "entities.yaml").open("a") as f:
        f.write("  turns: {key: turn_id, attrs: [wait_AM, wait_IP, never]}\n")
    links = pl.read_csv(proj / "links.csv").filter(pl.col("from_node") < 999_999, pl.col("to_node") < 999_999)
    out = links.filter(pl.col("from_node") < 1000).select("from_node", via_node="to_node")
    ring = links.filter(pl.min_horizontal("from_node", "to_node") >= 1000).sort("link_id")
    ways = out.join(ring.select(via_node="from_node", to_node="to_node"), on="via_node", maintain_order="left_right")
    clockwise = ways["to_node"] - ways["via_node"]
    ways.with_row_index("turn_id", 1).with_columns(
        wait_AM=pl.when(clockwise == 1).then(1.0).otherwise(0.0),
        wait_IP=0.25,
        never=pl.Series(clockwise == -1) & (pl.col("via_node") == 1002),
    ).write_csv(proj / "turns.csv")
    data = proj / "data.py"
    data.write_text(
        data.read_text()
        + f"""
    world.add("turns", pl.read_csv(Path({str(proj)!r}) / "turns.csv"))
"""
    )


@needs_aequilibrae
@pytest.mark.slow
@pytest.mark.parametrize("turning", [False, True])
def test_each_group_has_its_part_of_every_road_and_line(tmp_path, monkeypatch, turning):
    proj, _ = bus_ring(tmp_path)
    package = proj / "packages" / "aequilibrae" / "package.yaml"
    package.write_text(package.read_text() + USERS)
    if turning:
        with_turns(proj)
    order = proj / "project.yaml"
    order.write_text(order.read_text().replace("aequilibrae.assign]\n", "aequilibrae.assign]\n  - aequilibrae.users\n"))
    assert not describe(proj).problems
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 300})
    cg.simulate()
    out = tmp_path / "run" / "outputs" / "aequilibrae"
    links, users = pl.read_parquet(out / "links.parquet"), pl.read_parquet(out / "road_users.parquet")
    if turning:  # the third zone's way to the second leads round the ring, and all wait a quarter of a minute to leave
        time = np.asarray(cg.world.current_skims().matrix("car_time", "IP"))
        assert time[2, 1] > 3 * (len(time) - 1) and time[1, 2] == pytest.approx(1 + 0.25 + 3 + 1, abs=0.1)
        assert cg.log.loops["vehicle_hours"][-1] > (links["volume"] * links["time"]).sum() / 60
    # on every road the groups of a split add up to all vehicles
    used = links.filter(pl.col("volume") > 1e-6).select("link_id", "period", "from_node", "volume")
    for by in ("income", "cars"):
        each = users.filter(pl.col("by") == by).group_by("link_id", "period").agg(pl.col("vehicles").sum())
        both = used.join(each, on=["link_id", "period"], how="left")
        assert both["vehicles"].to_numpy() == pytest.approx(both["volume"].to_numpy(), rel=1e-4)
    # and on the road out of a zone they are the shares of the tours that leave it by car in the last pass
    made = cg.log.choices("tour_mode", run=cg.run_id, columns=["model", "key", "option"])
    made = cg.log.labelled(made)  # the last pass's
    tours = cg.view("tours").join(made.select(tour_id="key", mode="label"), on="tour_id")
    tours = tours.filter(pl.col("home_zone") != pl.col("dest_zone"))
    key = ["home_zone", "period", "income_group"]
    drives = tours.filter(pl.col("mode") == "drive_alone").group_by(key).agg(pl.len().alias("tours"))
    leave = links.filter(pl.col("from_node") < 1000).select("link_id", "period", home_zone="from_node")
    first = users.filter(pl.col("by") == "income").join(leave, on=["link_id", "period"])
    first = first.join(drives, left_on=["home_zone", "period", "value"], right_on=key, how="full", coalesce=True)
    of = pl.col("vehicles", "tours", "sampled") / pl.col("vehicles", "tours", "sampled").sum().over(
        "home_zone", "period"
    )
    shares = first.with_columns(of)
    assert shares.height > 20 and shares["vehicles"].to_numpy() == pytest.approx(shares["tours"].to_numpy(), rel=1e-4)
    assert first["sampled"].sum() == pytest.approx(first["vehicles"].sum(), rel=0.2)  # a tour is a vehicle here
    # riders board at the stop of their zone, and are counted ten times (scale:)
    lines, riders = pl.read_parquet(out / "transit.parquet"), pl.read_parquet(out / "transit_users.parquet")
    each = riders.group_by("segment_id", "period").agg(pl.col("boardings", "load").sum())
    both = lines.join(each, on=["segment_id", "period"], how="left", suffix="_by").fill_null(0.0)
    assert both["load_by"].to_numpy() == pytest.approx(both["load"].to_numpy(), rel=1e-4, abs=1e-3)
    stops = lines.filter(pl.col("from_node") > 1000).select(
        "segment_id", "period", stop="from_node"
    )  # at 1000 the line ends too
    zones = links.filter(pl.col("from_node") < 1000).select(home_zone="from_node", stop="to_node").unique()
    boards = tours.filter(pl.col("mode").is_in(["bus", "train"])).group_by(key).agg((10.0 * pl.len()).alias("tours"))
    got = riders.filter(pl.col("boardings") > 1e-3).join(stops, on=["segment_id", "period"]).join(zones, on="stop")
    got = got.join(boards, left_on=["home_zone", "period", "value"], right_on=key, how="left")
    assert got.height > 20 and got["boardings"].to_numpy() == pytest.approx(got["tours"].to_numpy(), rel=1e-4)
    assert (riders["sampled"] / riders["load"]).to_numpy() == pytest.approx(0.1, rel=1e-3)
    # the ways of the drivers between every two zones, each with its share of them, add up to the vehicles on the roads
    step = next(s for s in cg.declarations.packages["aequilibrae"].steps if s.label == "assign")
    step = StepContext(cg, cg.declarations.packages["aequilibrae"], step, "micro")
    demand, driven = step.matrices(step.options["matrices"]), dict.fromkeys(links["link_id"].to_list(), 0.0)
    for lacking in ("aequilibrae", "scipy", "pandas"):  # as in a browser tab, which only looks at a run
        monkeypatch.setitem(sys.modules, lacking, None)
    ways = Ways(step)
    for (cls, period), cells in demand.sparse.items():
        for cell, trips in zip(*cells, strict=True) if period == "AM" else ():
            split = ways.split(cls, period, *(int(demand.zone_ids[at]) for at in divmod(cell, len(demand.zone_ids))))
            assert sum(share for _, share in split) == pytest.approx(1 if split else 0)
            for way, share in split:
                for link in way:
                    driven[link] += share * trips * step.options["scale"]
    monkeypatch.undo()
    whole = links.filter(period="AM")
    assert [driven[i] for i in whole["link_id"]] == pytest.approx(whole["volume"].to_list(), rel=0.02, abs=2)
    # those on one road and on one line are followed to where they live: as many as the run has there, with each group's part
    cg.save()
    run = Results.of(tmp_path / "run", "run")
    assert where_users_live.can(run, where_users_live.LINKS) and where_users_live.can(run, where_users_live.SEGMENTS)
    road = used.filter(pl.col("from_node") > 1000, period="AM").sort("volume").row(-1, named=True)
    line = lines.filter(period="AM").group_by("line").agg("segment_id", pl.col("boardings").sum()).sort("boardings")
    line = line.row(-1, named=True)
    ride = riders.filter(pl.col("segment_id").is_in(line["segment_id"]), period="AM").rename({"boardings": "amount"})
    drive = users.filter(link_id=road["link_id"], period="AM", by="income").rename({"vehicles": "amount"})
    for each, all_of_it, asked in (
        (drive, road["volume"], where_users_live.Used(where_users_live.LINKS, "volume", (road["link_id"],))),
        (
            ride,
            line["boardings"],
            where_users_live.Used(where_users_live.SEGMENTS, "boardings", tuple(line["segment_id"])),
        ),
    ):
        live = where_users_live.users(run, asked, "AM")
        assert live["amount"].sum() == pytest.approx(all_of_it, rel=1e-3)
        groups = live.group_by("income").agg(pl.col("amount").sum()).filter(pl.col("amount") > 1e-3).sort("income")
        theirs = each.group_by("value").agg(pl.col("amount").sum()).filter(pl.col("amount") > 1e-3).sort("value")
        assert groups["income"].to_list() == theirs["value"].to_list()
        assert groups["amount"].to_numpy() == pytest.approx(theirs["amount"].to_numpy(), rel=1e-3)
        assert where_users_live.users(run, asked, "AM").equals(live)  # kept in the run's folder
    shutil.rmtree(run.folder / "state" / where_users_live.FOLDER)
    monkeypatch.setattr(
        separate_process, "PROCESSES", False
    )  # as in a browser tab: the same without a process of its own
    assert where_users_live.users(run, asked, "AM").equals(live)


@needs_aequilibrae
@pytest.mark.slow
def test_a_run_carried_on_from_a_checkpoint_keeps_the_transit_skims_that_one_that_never_stopped_keeps(
    tmp_path, monkeypatch
):
    proj, _ = bus_ring(tmp_path)
    file = proj / "packages" / "aequilibrae" / "package.yaml"
    head, assign = re.sub("skim_again: .*", "skim_again: 0.6", file.read_text()).split("steps:\n")
    empty = assign[assign.index("  - use: aequilibrae.assign") :].replace(
        "use: aequilibrae.assign", "stage: empty\n    use: aequilibrae.free_flow", 1
    )
    file.write_text(f"{head}steps:\n" + re.sub(r"(?m)^ *(matrices|scale):.*\n", "", empty).rstrip() + "\n" + assign)
    text = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(text.replace("  - loop:", "  - aequilibrae.empty\n  - loop:", 1))
    skimmed, skim_lines = [], roads_module.skim_transit
    monkeypatch.setattr(roads_module, "skim_transit", lambda *a: skimmed.append(a[1]) or skim_lines(*a))
    whole = choicegraph.open(proj, run_dir=tmp_path / "whole", options={"households": 300})
    whole.checkpoint_to(tmp_path / "checkpoints").simulate()
    assert skimmed == ["AM", "IP", "AM"]  # the empty roads, and then only the period that the loop fills up
    skimmed.clear()
    first = min(f for f in (tmp_path / "checkpoints").iterdir() if "free_flow" in f.name)
    rest = choicegraph.resume(first, into=tmp_path / "rest").finish()
    assert skimmed == ["AM"]
    skims, again = whole.world.current_skims(), rest.world.current_skims()
    for name in ("bus_ride", "bus_boards", "car_time"):
        for period in ("AM", "IP"):
            assert np.array_equal(skims.matrix(name, period), again.matrix(name, period)), (name, period)


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_with_no_skims_writes_no_version_and_refuses_trips_with_no_way_through(tmp_path):
    proj = project(tmp_path, capacity=1e6, loop=LOOP.replace("skims: {time: car_time}", "trips: car_time"))
    text = (proj / "project.yaml").read_text().replace("demand_change: 0.05", "demand_change: 1")
    (proj / "project.yaml").write_text(text)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})
    cg.simulate()
    assert cg.world.skim_catalog.record()["version"] is None  # an empty one would hide the times of the step before it
    closed = [0, 0, 1, 0, 0, 0]
    _refuse_stranded(roads(), cars(5), roads().time, 1)
    _refuse_stranded(roads(), cars(0, closed=closed), roads().time, 1)
    with pytest.raises(DataError, match=r"class car: 5 trips have no open path, such as between \[\(10, 20\)\]"):
        _refuse_stranded(roads(), cars(5, closed=closed), roads().time, 1)


@needs_aequilibrae
@pytest.mark.slow
def test_a_class_the_matrices_do_not_have_is_refused(tmp_path):
    proj = project(tmp_path, capacity=15.0, loop=LOOP.replace("              car: {cost", "              cars: {cost"))
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})
    with pytest.raises(DataError, match=r"od_matrices.demand has no classes \['cars'\]; it has \['car'\]"):
        cg.simulate()


def test_a_links_file_without_a_declared_column_is_refused(tmp_path):
    proj = project(tmp_path, capacity=15.0)
    links = pl.read_csv(proj / "links.csv").drop("minutes")
    links.write_csv(proj / "links.csv")
    with pytest.raises(DataError, match=r"the links file has no columns \['minutes'\]"):
        choicegraph.open(proj, options={"households": 1})


# ------------------------------------------------------------------ the extension's steps

CLASSES = """classes:
  car: {modes: [drive_alone], cost: "toll_{period}", skims: {time: car_time, distance: car_dist}}
  van: {modes: [van], skims: {time: van_time}, trips: VANS}
  truck: {trips: [TRUCKS, VANS]}
"""


def aequilibrae_package(tmp_path: Path, steps: str):
    from choicegraph.core.steps.package_files import load_package

    pkg = tmp_path / "packages" / "aequilibrae"
    pkg.mkdir(parents=True)
    (pkg / "classes.yaml").write_text(CLASSES)
    (pkg / "package.yaml").write_text("package: aequilibrae\nsteps:\n" + steps)
    return load_package(pkg)


def test_a_use_step_reads_and_writes_what_its_settings_say(tmp_path):
    settings_ = settings(classes="classes.yaml#classes")
    body = "".join(f"      {k}: {v!r}\n" for k, v in settings_.items())
    package = aequilibrae_package(
        tmp_path,
        f"  - stage: free_flow\n    use: aequilibrae.free_flow\n    with:\n{body.replace('      matrices: ' + repr('demand') + chr(10), '')}"
        f"  - use: aequilibrae.assign\n    with:\n{body}",
    )
    free, assign = package.steps
    assert (type(free), free.label, assign.label) == (ShippedStep, "free_flow", "assign")
    assert free.options["reads"] == ["links"]
    assert assign.options["reads"] == ["links", "od_matrices.demand"]
    expected = ["skims.car_time", "skims.car_dist", "skims.van_time"]
    assert free.options["writes"] == assign.options["writes"] == expected
    assert assign.options["with"]["classes"]["car"]["modes"] == ["drive_alone"]  # the file, loaded
    assert assign.options["skims"] == ["VANS", "TRUCKS"] and "skims" not in free.options


def test_free_flow_assigns_no_trips_and_assign_needs_them(tmp_path):
    body = "".join(f"      {k}: {v!r}\n" for k, v in settings(classes="classes.yaml#classes").items())
    with pytest.raises(SpecError, match="free_flow assigns no trips, so it takes no matrices"):
        aequilibrae_package(tmp_path, f"  - use: aequilibrae.free_flow\n    with:\n{body}")
    without = "".join(line for line in body.splitlines(keepends=True) if "matrices" not in line)
    with pytest.raises(SpecError, match="aequilibrae.assign needs matrices:"):
        aequilibrae_package(tmp_path / "again", f"  - use: aequilibrae.assign\n    with:\n{without}")


def test_a_name_the_extension_does_not_have_lists_its_steps(tmp_path):
    with pytest.raises(
        SpecError,
        match=r"has no model or step 'route' .*steps: \['assign', 'free_flow', 'road_users', 'transit_assign'\]",
    ):
        aequilibrae_package(tmp_path, "  - use: aequilibrae.route\n")
    with pytest.raises(SpecError, match="takes with: and description:"):
        aequilibrae_package(tmp_path / "again", "  - use: aequilibrae.assign\n    spec: models/assign.yaml\n")
