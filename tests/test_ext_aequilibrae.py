"""The AequilibraE extension: roads loaded to an equilibrium worked out by hand, and a
demand and supply loop around them. test_ext_aequilibrae_equilibrium.py has more roads, and AequilibraE's own answers."""

import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.steps.steps import ShippedStep
from choicegraph.core.tables.matrices import Cells
from choicegraph.errors import DataError, SpecError
from choicegraph.extend import OdMatrices, StepContext
from choicegraph.extensions.aequilibrae import roads as roads_module
from choicegraph.extensions.aequilibrae.equilibrium import Loaded
from choicegraph.extensions.aequilibrae.roads import RoadClass, Roads, _Last, _Links, check, equilibrium, skim
from choicegraph.skimstore import SkimStoreWriter
from citydata import copy_city

RUN = {"gap": 1e-6, "max_iterations": 500}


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


def test_two_routes_share_the_traffic_until_they_take_the_same_time(plain_paths):
    # 10 + x / 100 = 15 + (1500 - x) / 100, so x = 1000 by node 3 and 500 by node 4: 20 minutes
    r, c = roads(), cars(1500)
    done = equilibrium(r, [c], **RUN)
    assert done.volumes["car"] == pytest.approx([1000, 1000, 1500, 500, 500, 0])
    assert done.gap <= 1e-6
    assert done.time == pytest.approx(r.time * (1 + r.alpha * done.volumes["car"] / r.capacity))
    length = np.array([0.1, 3, 0.1, 0.1, 2, 7])
    out = skim(r, c, done.time, {"time": done.time, "length": length, "cost": length})
    assert out["time"][1, 0] == pytest.approx(20)
    assert (out["cost"] == out["length"]).all()  # a column of links may have any name
    assert out["time"][0, 1] == 4 and out["length"][0, 1] == 7
    assert out["time"][0, 0] == 2  # within a zone: half the time to the nearest other one


def test_costs_closed_links_and_pce_by_class(plain_paths):
    # a toll worth 5 minutes on node 3's road: 15 + x / 100 = 15 + (1500 - x) / 100
    toll = [0, 5, 0, 0, 0, 0]
    done = equilibrium(roads(), [cars(1500, cost=toll)], **RUN)
    assert done.volumes["car"][1] == pytest.approx(750)
    # trucks can't use node 3's road, and each takes the room of two cars:
    # 10 + x / 100 = 15 + (1000 - x + 2 x 250) / 100, so x = 1000 and every car goes by node 3
    closed = [0, 1, 0, 0, 0, 0]
    trucks = cars(250, "truck", closed=closed, pce=2.0)
    done = equilibrium(roads(), [cars(1000), trucks], **RUN)
    assert done.volumes["car"][[1, 4]] == pytest.approx([1000, 0], abs=1e-3)
    assert done.volumes["truck"][[1, 4]] == pytest.approx([0, 250])
    out = skim(roads(), trucks, done.time, {"time": done.time})
    assert out["time"][1, 0] == pytest.approx(20)  # the time alone, without the closing cost


def test_no_trips_and_no_way_through(plain_paths):
    done = equilibrium(roads(), [cars(0)], **RUN)
    assert done.time.tolist() == roads().time.tolist() and done.volumes["car"].sum() == 0
    # a class with no trips is left out of the assignment and loads nothing
    done = equilibrium(roads(), [cars(1500), cars(0, "truck", closed=[0, 1, 0, 0, 0, 0])], **RUN)
    assert done.volumes["car"][1] == pytest.approx(1000)
    assert done.volumes["truck"].tolist() == [0.0] * len(LINKS)
    with pytest.raises(DataError, match=r"class car: no open path for 1 zone pairs, such as \[\(10, 20\)\]"):
        closed = cars(0, closed=[0, 0, 1, 0, 0, 0])
        skim(roads(), closed, roads().time, {"time": roads().time})
    jammed = roads().time * 1e6  # a jam is not a closed road
    assert skim(roads(), cars(0), jammed, {"time": jammed})["time"][1, 0] == pytest.approx(1e7)


# ------------------------------------------------------------------ the settings

WITH = """
            matrices: demand
            periods: {AM: 1, IP: 2}
            links: {time: minutes, capacity: capacity, distance: 0.5}
            bpr: {alpha: 0.5, beta: 4}
            classes:
              car: {cost: "toll_{period}", skims: {time: car_time}}
            gap: 1e-5
            max_iterations: 200
"""


def settings(**changes) -> dict:
    import yaml

    opts = yaml.safe_load(WITH)
    opts.update(changes)
    return {k: v for k, v in opts.items() if v is not None}


@pytest.mark.parametrize(
    "changes, error",
    [
        ({"gap": None}, r"needs \['gap'\]"),
        ({"speed": 1}, r"unknown keys \['speed'\]"),
        ({"bpr": {"alpha": 1}}, "bpr: is a mapping of"),
        ({"links": {"time": "t", "capacity": "c", "length": "d"}}, r"may have \['distance'\]"),
        ({"periods": []}, "periods: is a mapping"),
        ({"classes": {"car": {}}}, "class car needs skims:"),
        ({"classes": {"car": {"toll": 1, "skims": {"time": "T"}}}}, r"unknown keys \['toll'\]"),
        ({"classes": {"a": {"skims": {"time": "T"}}, "b": {"skims": {"time": "T"}}}}, r"two classes write the skims"),
        ({"classes": {"car": {"pce": 0, "skims": {"time": "T"}}}}, "class car: pce: is how many cars"),
        ({"classes": {"truck": {"skims": {"time": "T"}, "trips": []}}}, "class truck: trips: names a matrix"),
    ],
)
def test_bad_settings_are_refused(changes, error):
    check("p.assign", settings())
    with pytest.raises(SpecError, match=error):
        check("p.assign", settings(**changes))


# ------------------------------------------------------------------ in a project

RUN_ORDER = """run:
  - travel
  - roads
  - loop:
      name: demand_supply
      max_iterations: 8
      until: {demand_change: 0.05}
      steps: [travel.demand_supply, aequilibrae.assign]
"""
LOOP = f"""package: aequilibrae
steps:
  - stage: assign
    od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - use: aequilibrae.assign
    with:{WITH}"""


TRUCK = "              truck: {trips: [SMALL, LARGE], pce: 2}"


def project(tmp_path, capacity: float, loop: str = LOOP) -> Path:
    """The city's travel package with a ring of roads: each zone has a node on it, a minute away."""
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    text = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        text.replace(
            "  - model: models/tour_mode.yaml\n", "  - stage: demand_supply\n    model: models/tour_mode.yaml\n"
        )
    )
    aeq = proj / "packages" / "aequilibrae"
    aeq.mkdir()
    (aeq / "package.yaml").write_text(loop)
    (aeq / "supply.yaml").write_text("classes:\n  car: {modes: [drive_alone]}\n")
    roads = proj / "packages" / "roads"
    roads.mkdir()
    (roads / "package.yaml").write_text("package: roads\nsteps: []\n")
    (roads / "entities.yaml").write_text(
        "entities:\n  links:\n    key: link_id\n    attrs: [minutes, capacity, toll_AM, toll_IP]\n"
    )
    y = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(re.sub(r"^run: .*\n", RUN_ORDER, y, flags=re.M))
    zones = choicegraph.open(proj, options={"households": 1}).world.skim_catalog.base().zone_ids
    n = len(zones)
    nodes = [1000 + i for i in range(n)]
    ring = [(nodes[i], nodes[(i + 1) % n], 3.0) for i in range(n)]
    ways = ring + [(b, a, t) for a, b, t in ring]
    ways += [(int(z), k, 1.0) for z, k in zip(zones, nodes, strict=True)]
    ways += [(k, int(z), 1.0) for z, k in zip(zones, nodes, strict=True)]
    ways += [(999_999, nodes[0], 0.1), (nodes[2], 999_999, 0.1)]  # a zone the run doesn't have
    links = pl.DataFrame(ways, schema=["from_node", "to_node", "minutes"], orient="row").with_columns(
        link_id=pl.int_range(1, len(ways) + 1), capacity=pl.lit(capacity), toll_AM=pl.lit(0.0), toll_IP=pl.lit(0.0)
    )
    links.write_csv(proj / "links.csv")
    inputs = proj / "data.py"
    inputs.write_text(
        inputs.read_text()
        + f"""

_build = build


def build(world, **options):
    from pathlib import Path

    from choicegraph.extensions.aequilibrae import read_links

    _build(world, **options)
    zones = {[int(z) for z in zones]}
    read_links(world, Path(__file__).parent / "links.csv", zones=zones, centroids=(999_000, 999_999))
"""
    )
    return proj


@pytest.mark.slow
def test_a_loop_with_road_assignment_settles(tmp_path, monkeypatch):
    proj = project(tmp_path, capacity=10.0)
    assert not describe(proj).problems
    starts, found = [], []

    def spy(*args, start=None, **more):
        starts.append(start)
        found.append(equilibrium(*args, start=start, **more))
        return found[-1]

    monkeypatch.setattr(roads_module, "equilibrium", spy)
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
    # each pass started from the volumes of the one before
    n = len(found) // loops.height  # periods
    assert starts[:n] == [None] * n and all(s.loaded is f for s, f in zip(starts[n:], found, strict=False))
    # and it ends where a pass that starts from empty roads does
    monkeypatch.setattr(StepContext, "kept", lambda step: None)
    cg = choicegraph.open(proj, run_dir=tmp_path / "fresh", options={"households": 300})
    cg.simulate()
    fresh = pl.read_parquet(tmp_path / "fresh" / "outputs" / "aequilibrae" / "links.parquet")
    assert cg.log.loops["demand_change"].to_list() == pytest.approx(loops["demand_change"].to_list(), abs=1e-3)
    assert links["time"].to_numpy() == pytest.approx(fresh["time"].to_numpy(), rel=1e-3)


@pytest.mark.slow
def test_an_assignment_that_stops_early_says_so(tmp_path):
    proj = project(tmp_path, capacity=1.0, loop=LOOP.replace("max_iterations: 200", "max_iterations: 3"))
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 300})
    with pytest.warns(
        UserWarning, match="assign: AM: the assignment stopped after 3 iterations at a gap of .*, above 1.0e-05"
    ):
        cg.simulate()


def test_a_pass_on_other_roads_or_with_other_trips_from_a_file_starts_afresh():
    links = pl.DataFrame({"link_id": [1, 2], "closed": [False, False]})
    demand = OdMatrices("demand", ZONES, {("car", "AM"): Cells(np.array([1, 2]), np.array([3.0, 1.0]))})
    file = {"OUTSIDE": np.array([[0.0, 5.0], [0.0, 0.0]])}
    whole = SimpleNamespace(has=lambda name, period: period == "AM", matrix=lambda name, period: file[name])
    step = SimpleNamespace(skims=SimpleNamespace(whole=whole))
    opts = {"scale": 2.0, "classes": {"car": {"trips": ["OUTSIDE"]}, "truck": {"trips": []}}}

    def a_pass(table):
        now = _Links(table, opts, "assign")
        return now, {c.name: c.demand.tolist() for c in now.classes(step, "AM", demand, 2)}

    then, trips = a_pass(links)
    assert trips == {"car": [[0, 11], [2, 0]], "truck": [[0, 0], [0, 0]]}  # scale: is not for the file's
    last = _Last(links, then.given, demand, {"AM": Loaded(np.ones(2))})
    start = last.start(step, "AM", a_pass(links.clone())[0])
    assert start is not None and start.loaded is last.loaded["AM"]
    assert {name: start.demand(name).tolist() for name in trips} == trips
    assert last.start(step, "AM", a_pass(links.with_columns(closed=pl.Series([False, True])))[0]) is None
    file["OUTSIDE"] = np.array([[0.0, 4.0], [1.0, 0.0]])  # as a truck model in the loop would write them
    assert last.start(step, "AM", a_pass(links)[0]) is None


@pytest.mark.slow
def test_trips_from_a_file_join_the_traffic(tmp_path):
    """Trucks of a file of their own, laid over the skims, and cars from outside added to the run's: neither is
    scaled, and a class with no skims writes none."""
    with_trips = LOOP.replace("skims: {time: car_time}}", "skims: {time: car_time}, trips: OUTSIDE}\n" + TRUCK).replace(
        "max_iterations: 200", "max_iterations: 200\n            scale: 2"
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


@pytest.mark.slow
def test_a_class_with_no_skims_writes_no_version(tmp_path):
    proj = project(tmp_path, capacity=1e6, loop=LOOP.replace("skims: {time: car_time}", "trips: car_time"))
    text = (proj / "project.yaml").read_text().replace("demand_change: 0.05", "demand_change: 1")
    (proj / "project.yaml").write_text(text)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 50})
    cg.simulate()
    assert cg.world.skim_catalog.record()["version"] is None  # an empty one would hide the times of the step before it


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
        SpecError, match=r"has no model or step 'route' .*steps: \['assign', 'free_flow', 'transit_assign'\]"
    ):
        aequilibrae_package(tmp_path, "  - use: aequilibrae.route\n")
    with pytest.raises(SpecError, match="takes with: and description:"):
        aequilibrae_package(tmp_path / "again", "  - use: aequilibrae.assign\n    spec: models/assign.yaml\n")
