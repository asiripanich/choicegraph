"""The extension's own road equilibrium (equilibrium.py): networks worked out by hand, a start from other trips' volumes, and
the same times and volumes as AequilibraE's on random networks. test_ext_aequilibrae.py has two routes, tolls and a loop."""

import numpy as np
import pytest

from choicegraph.errors import DataError
from choicegraph.extensions.aequilibrae import equilibrium as module
from choicegraph.extensions.aequilibrae.equilibrium import RoadClass, Roads, Start, equilibrium
from roadsdata import needs_aequilibrae, random_roads

ZONES = np.array([1, 2])


def side_by_side(minutes: list[float], alpha: float = 0.01, beta: float = 1.0) -> Roads:
    """Links from zone 1 to zone 2, each `minutes` long when empty and alpha x minutes longer for a vehicle on it."""
    n = len(minutes)
    ends = np.full(n, 1), np.full(n, 2)
    return Roads(*ends, np.array(minutes, float), np.ones(n), np.full(n, alpha), np.full(n, beta), ZONES)


def drivers(trips: float, roads: Roads, name: str = "car", **more) -> RoadClass:
    n = len(roads.time)
    return RoadClass(name, np.array([[3.0, trips], [0.0, 0.0]]), np.zeros(n), np.zeros(n, bool), **more)


def total_time(roads: Roads, done: module.Loaded) -> float:
    return float(sum((v * done.time).sum() for v in done.volumes.values()))


def test_every_road_in_use_takes_the_same_time(plain_paths):
    # minutes m (1 + v / 100) of 10, 12, 20 and 40: 10 + v1 / 10 = 12 + 0.12 v2 = 20 + v3 / 5 = t, and v1 + v2 + v3 = 300
    # give t = (300 + 100 + 100 + 100) / (10 + 1 / 0.12 + 5) = 25.714, which is under the 40 of the last one, empty
    roads = side_by_side([10, 12, 20, 40])
    done = equilibrium(roads, [drivers(300, roads)], gap=1e-9, max_iterations=100)
    t = 600 / (10 + 1 / 0.12 + 5)
    assert done.time == pytest.approx([t, t, t, 40])
    assert done.volumes["car"] == pytest.approx([(t - 10) * 10, (t - 12) / 0.12, (t - 20) * 5, 0])
    assert done.gap <= 1e-9 and done.iterations < 30


def test_a_stop_before_the_gap_says_how_far_it_is(plain_paths):
    roads = side_by_side([10, 12, 20], beta=4)
    drive = [drivers(300, roads)]
    done = equilibrium(roads, drive, gap=1e-9, max_iterations=2)
    best = done.time.min() * 300  # what all would pay on the cheapest road at the final times
    assert done.iterations == 2 and done.gap == pytest.approx(1 - best / total_time(roads, done)) and done.gap > 1e-3
    assert done.time == pytest.approx(roads.delay(done.volumes["car"])[0]) and done.volumes["car"].sum() == 300
    # trips that stay in their zone, and none but these
    home = RoadClass("car", np.diag([5.0, 0.0]), np.zeros(3), np.zeros(3, bool))
    done = equilibrium(roads, [home], gap=1e-9, max_iterations=10)
    assert (done.gap, done.iterations) == (0.0, 1) and not done.volumes["car"].any()


def test_a_class_that_changes_little_starts_near_its_equilibrium(plain_paths):
    roads = side_by_side([10, 12, 20], beta=2)
    first = equilibrium(
        roads, [drivers(300, roads), drivers(20, roads, "truck", pce=2.0)], gap=1e-8, max_iterations=200
    )
    now = [drivers(306, roads), drivers(18, roads, "truck", pce=2.0)]
    then = {"car": drivers(300, roads).demand, "truck": drivers(20, roads).demand}
    warm = equilibrium(roads, now, gap=1e-4, max_iterations=200, start=Start(first, then.__getitem__))
    cold = equilibrium(roads, now, gap=1e-4, max_iterations=200)
    exact = equilibrium(roads, now, gap=1e-9, max_iterations=500)
    assert warm.iterations < cold.iterations and warm.gap <= 1e-4
    assert warm.time == pytest.approx(exact.time, rel=2e-3)
    assert [v.sum() for v in warm.volumes.values()] == pytest.approx([306, 18])


def test_trips_come_off_the_roads_that_have_them(plain_paths):
    """The loads that found the paths give back the trips that are gone, each by its share."""
    roads = side_by_side([10, 10, 10, 10])
    minutes = np.array([[1, 2, 2, 2], [2, 1, 2, 2], [2, 2, 1, 2], [2, 2, 2, 1.0]])
    then = drivers(100, roads).demand
    loaded = module.Loaded(
        roads.time, {"car": np.array([40, 30, 20, 10.0])}, loads=list(zip([0.4, 0.3, 0.2, 0.1], minutes))
    )
    # 30 are gone: the first two loads have twice as many, so 4 / 7 of the 30 come off the first road and 3 / 7 off the second
    volumes, shares, times = module._moved(roads.paths, [drivers(70, roads)], Start(loaded, lambda _: then))
    assert volumes.tolist() == [pytest.approx([40 - 120 / 7, 30 - 90 / 7, 20, 10])]
    # what they have left is that share of the 70 or more
    assert (shares * 70).tolist() == pytest.approx(volumes[0, :2]) and np.array_equal(times, minutes[:2])
    # 20 more go the same ways
    volumes, shares, _ = module._moved(roads.paths, [drivers(120, roads)], Start(loaded, lambda _: then))
    assert volumes.tolist() == [pytest.approx([60, 30, 20, 10])] and shares.tolist() == [0.4]
    # more trucks are gone than the loads have: of every class 60% go on, and the rest take the best road of the last times
    loaded.loads, loaded.time = loaded.loads[2:], minutes[1]
    loaded.volumes["truck"] = loaded.volumes["car"] / 10
    now, was = [drivers(100, roads), drivers(6, roads, "truck")], {"car": then, "truck": then / 10}
    volumes, shares, times = module._moved(roads.paths, now, Start(loaded, was.__getitem__))
    assert volumes.tolist() == [pytest.approx([24, 18 + 40, 12, 6]), pytest.approx([2.4, 1.8, 1.2, 0.6])]
    assert shares.tolist() == [0.0] and times == [loaded.time]
    done = equilibrium(roads, now, gap=1e-9, max_iterations=200, start=Start(loaded, was.__getitem__))
    assert sum(done.volumes.values()) == pytest.approx([26.5] * 4)


def test_trips_can_start_from_roads_that_had_none(plain_paths):
    roads = side_by_side([10, 12])
    then = {"car": np.zeros((2, 2))}
    empty = equilibrium(roads, [RoadClass("car", then["car"], np.zeros(2), np.zeros(2, bool))], gap=0, max_iterations=9)
    done = equilibrium(roads, [drivers(120, roads)], gap=1e-9, max_iterations=99, start=Start(empty, then.__getitem__))
    assert done.time[0] == pytest.approx(done.time[1]) and done.volumes["car"].sum() == pytest.approx(120)


def test_trips_with_no_open_road_stop_the_run(plain_paths):
    roads = side_by_side([10, 12])
    truck = RoadClass("truck", np.array([[0.0, 8.0], [0.0, 0.0]]), np.zeros(2), np.ones(2, bool))
    with pytest.raises(
        DataError, match=r"class truck: no open path for the trips of 1 zone pairs, such as \[\(1, 2\)\]"
    ):
        equilibrium(roads, [drivers(5, roads), truck], gap=1e-4, max_iterations=5)


def random_city(seed: int) -> tuple[Roads, list[RoadClass]]:
    """Streets that fill up, three classes, one with a toll and one kept off some of them."""
    r = np.random.default_rng(seed)
    a, b, zones = random_roads(seed, 12, 60)
    n = len(a)
    roads = Roads(
        a, b, r.uniform(1, 5, n), r.uniform(200, 600, n), np.where(r.random(n) < 0.1, 0.0, 0.15), np.full(n, 4.0), zones
    )
    reach = np.isfinite(roads.paths.skim(np.ones(n), {})[0]) & ~np.eye(len(zones), dtype=bool)
    closed = r.random(n) < 0.05
    open_to_vans = np.isfinite(roads.paths.skim(np.where(closed, np.inf, 1.0), {})[0]) & reach
    trips = [r.gamma(0.5, 60.0, reach.shape) * (r.random(reach.shape) < 0.7) for _ in range(3)]
    return roads, [
        RoadClass("car", trips[0] * reach, np.zeros(n), np.zeros(n, bool)),
        RoadClass("toll", trips[1] * reach, np.where(r.random(n) < 0.2, 3.0, 0.0), np.zeros(n, bool)),
        RoadClass("van", trips[2] / 4 * open_to_vans, np.zeros(n), closed, pce=2.0),
    ]


def off_the_trips(roads: Roads, c: RoadClass, volumes: np.ndarray) -> float:
    """How far the class's volumes are from the nearest that its trips can make, in vehicles over the links: a linear program
    with the trips from each zone apart, which may not pass through a zone."""
    import scipy.sparse as sp
    from scipy.optimize import linprog

    trips = np.where(np.eye(len(roads.zones), dtype=bool), 0.0, c.demand)
    origins = np.flatnonzero(trips.any(axis=1))
    if not len(origins):
        return volumes.sum()
    n, k = len(roads.time), len(origins)
    nodes, ends = np.unique([roads.from_node, roads.to_node], return_inverse=True)
    tail, head = ends.reshape(2, -1)
    zone = np.array([np.flatnonzero(roads.zones == node).max(initial=-1) for node in nodes])  # -1: no zone
    into = sp.csr_array((np.repeat([1.0, -1.0], n), (np.append(head, tail), np.tile(np.arange(n), 2))), (len(nodes), n))
    arrive = [np.where(zone == o, -trips[o].sum(), np.where(zone >= 0, trips[o][zone], 0.0)) for o in origins]
    may = [~c.closed & ((zone[tail] < 0) | (zone[tail] == o)) & (zone[head] != o) for o in origins]
    each = sp.eye_array(n)
    found = linprog(
        np.repeat([0.0, 1.0], [n * k, 2 * n]),
        A_eq=sp.block_array(
            [[sp.kron(sp.eye_array(k), into), None, None], [sp.kron(np.ones((1, k)), each), each, -each]]
        ),
        b_eq=np.append(arrive, volumes),
        bounds=[(0, None if free else 0) for free in np.append(may, np.ones(2 * n, bool))],
    )
    assert found.status == 0
    return found.fun


@pytest.mark.slow
@needs_aequilibrae
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_chain_of_changes_ends_where_a_fresh_start_does(seed):
    """As in a loop: the trips change by less and less, and each assignment starts from the one before. However long the chain,
    its volumes are ones that the trips can make, at the start too; with vans that come late and toll payers that stay at home
    in the end."""
    roads, classes = random_city(seed)
    car, toll, van = classes
    r = np.random.default_rng(seed)
    vans, van.demand = van.demand, np.zeros_like(van.demand)
    done = equilibrium(roads, classes, gap=1e-3, max_iterations=500)
    for turn in range(2, 9):  # some pairs lose their trips little by little and others get some that had none
        then = {c.name: c.demand for c in classes}
        for c in (car, toll):
            c.demand = (
                c.demand + (np.where(r.random(c.demand.shape) < 0.2, 0.0, r.permutation(c.demand)) - c.demand) / turn
            )
            c.demand[np.isinf(roads.paths.skim(c.costs(roads.time), {})[0])] = 0.0
        van.demand = vans if turn > 3 else van.demand
        toll.demand = toll.demand if turn < 8 else np.zeros_like(toll.demand)
        start = Start(done, then.__getitem__)
        began = equilibrium(roads, classes, gap=0.0, max_iterations=1, start=start)
        done = equilibrium(roads, classes, gap=1e-5, max_iterations=2000, start=start)
        for c, volumes in [(c, d.volumes[c.name]) for d in (began, done) for c in classes]:
            assert off_the_trips(roads, c, volumes) < 1e-7 * (1 + volumes.sum())
        assert min(v.min() for v in done.volumes.values()) >= 0 and 0 <= done.gap <= 1e-5
    fresh = equilibrium(roads, classes, gap=1e-5, max_iterations=2000)
    volume, volume_too = (sum(c.pce * d.volumes[c.name] for c in classes) for d in (done, fresh))
    assert (volume * done.time).sum() == pytest.approx((volume_too * fresh.time).sum(), rel=1e-3)
    assert np.average(np.abs(done.time - fresh.time), weights=volume_too) < 1e-3 * np.average(
        fresh.time, weights=volume_too
    )


@pytest.mark.slow
@needs_aequilibrae
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_equilibrium_is_that_of_aequilibrae(seed):
    roads, classes = random_city(seed)
    done = equilibrium(roads, classes, gap=1e-6, max_iterations=3000)
    time, volumes = aequilibrae(roads, classes)
    volume, volume_too = (sum(c.pce * v[c.name] for c in classes) for v in (done.volumes, volumes))
    assert done.gap <= 1e-6 and done.time == pytest.approx(time, rel=5e-3)
    assert (volume * done.time).sum() == pytest.approx((volume_too * time).sum(), rel=1e-4)
    assert np.abs(volume - volume_too).sum() < 5e-3 * volume_too.sum()


def aequilibrae(roads: Roads, classes: list[RoadClass]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """The links' times and each class's volumes by AequilibraE's bi-conjugate Frank-Wolfe."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing import Network
    from aequilibrae.traffic import TrafficAssignment, TrafficClass
    from aequilibrae.traffic.vdf import bpr

    n, letters = len(roads.time), "abc"
    modes = np.full(n, "", dtype=object)
    for letter, c in zip(letters, classes, strict=True):
        modes[~c.closed] += letter
    links = {
        "link_id": np.arange(1, n + 1),
        "a_node": roads.from_node.astype(np.int64),
        "b_node": roads.to_node.astype(np.int64),
        "direction": np.ones(n, np.int64),
        "modes": modes,
        "free_time": roads.time,
        "capacity": roads.capacity,
        "alpha": roads.alpha,
        "beta": roads.beta,
        **{f"fixed_{letter}": c.cost for letter, c in zip(letters, classes, strict=True)},
    }
    loaded = []
    for letter, c in zip(letters, classes, strict=True):
        m = AequilibraeMatrix(index=roads.zones.astype(np.int64))
        m[f"trips_{letter}"] = c.demand
        loaded.append(
            TrafficClass(
                name=letter, mode=letter, cost="free_time", demand=m, pce=c.pce, fixed_cost_field=f"fixed_{letter}"
            )
        )
    a = TrafficAssignment(
        network=Network(pd.DataFrame(links), centroids=roads.zones.astype(np.int64)),
        classes=loaded,
        time_field="free_time",
        capacity_field="capacity",
        vdf=bpr,
        name_mapping={"alpha": "alpha", "beta": "beta"},
        algorithm="bfw",
    )
    out = a.execute(max_iterations=3000, rgap=1e-6, cores=1, log_specification=False)
    volumes = {
        c.name: out[f"trips_{letter}_ab"].reindex(np.arange(1, n + 1), fill_value=0.0).to_numpy(np.float64)
        for letter, c in zip(letters, classes, strict=True)
    }
    return np.array(a.congested_time), volumes
