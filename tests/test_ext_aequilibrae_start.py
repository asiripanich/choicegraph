"""Roads that start where the last pass left them (extensions/aequilibrae/start.py), on random networks: the start holds the
trips of the pass and no others, and the assignment ends where one from empty roads does, in fewer iterations."""

import importlib.util
import sys
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import scipy.sparse as sp
from scipy.optimize import linprog
from scipy.sparse.csgraph import shortest_path

from choicegraph.core.tables.matrices import Cells
from choicegraph.extend import OdMatrices
from choicegraph.extensions.aequilibrae import roads as roads_module
from choicegraph.extensions.aequilibrae.roads import (
    Loaded,
    RoadClass,
    Roads,
    _cheapest,
    _Last,
    _Links,
    equilibrium,
    start_from,
)
from choicegraph.extensions.aequilibrae.start import LOADS, Load, greatest, spread, still_there

# skipped on a Mac only: on Linux a missing AequilibraE must fail, not skip
needs_aequilibrae = pytest.mark.skipif(
    sys.platform == "darwin" and importlib.util.find_spec("aequilibrae") is None,
    reason="AequilibraE has no macOS wheels",
)
RUN = {"algorithm": "bfw", "max_iterations": 1000, "cores": 1}


def test_what_is_still_there_is_that_of_the_pair_that_lost_most():
    was = np.array([[0.0, 4.0], [10.0, 0.0]])
    assert still_there(was, np.array([[2.0, 6.0], [7.0, 0.0]])) == 0.7
    assert still_there(was, 2 * was) == 1  # never more than all
    assert still_there(was, np.array([[9.0, 0.0], [10.0, 0.0]])) == 0
    assert still_there(np.zeros((2, 2)), was) == 1  # a class that had no trips lost none


def test_new_trips_take_the_paths_of_the_greatest_loads():
    times = [np.full(2, float(i)) for i in range(LOADS + 2)]
    shares = np.append([0.0, 0.05, 0.3, 0.2], np.full(LOADS - 2, 0.45 / (LOADS - 2)))
    best = greatest(shares, times)
    assert len(best) == LOADS and best[0].share == 0.3 and best[0].time is times[2] and best[1].time is times[3]
    # half of the trips stay, 0.3 + 0.2 of them on these loads; the other half goes on them as 3 to 2
    got = spread(0.5, [Load(0.3, times[2]), Load(0.2, times[3])])
    assert [load.share for load in got] == pytest.approx([0.15 + 0.3, 0.1 + 0.2])


def open_ways(roads: Roads, closed: np.ndarray) -> np.ndarray:
    """Which zones reach which; a way may not pass through a zone."""
    ids = np.unique(np.concatenate([roads.from_node, roads.to_node, roads.zones]))
    a, b, z = (np.searchsorted(ids, x) for x in (roads.from_node, roads.to_node, roads.zones))
    out = np.zeros((len(z), len(z)), bool)
    for i, zone in enumerate(z):
        may = ~closed & (~np.isin(a, z) | (a == zone))
        g = sp.csr_array((np.ones(may.sum()), (a[may], b[may])), (len(ids), len(ids)))
        out[i] = np.isfinite(shortest_path(g, unweighted=True, indices=zone)[z])
    return out & ~np.eye(len(z), dtype=bool)


def random_city(seed: int, n_zones: int = 12, n_nodes: int = 60) -> tuple[Roads, list[RoadClass]]:
    """Streets between points near each other that fill up, some one way and some doubled, and three classes: one pays a toll
    and one may not use some of the streets."""
    r = np.random.default_rng(seed)
    at = r.random((n_zones + n_nodes, 2))
    far = ((at[:, None] - at[None]) ** 2).sum(axis=2) + 9 * np.eye(len(at))
    near = np.argsort(far[:, n_zones:], axis=1) + n_zones  # the points that are no zones, the nearest first
    streets = np.array([(v, u) for v in range(n_zones, len(at)) for u in near[v, :3]])
    zonal = np.array([(z, u) for z in range(n_zones) for u in near[z, :2]])
    back = streets[r.random(len(streets)) < 0.7][:, ::-1]
    links = np.concatenate([streets, back, streets[:9], zonal, zonal[:, ::-1]])
    ids = r.permutation(5 * len(at))[: len(at)] + 1  # no order that a mistake could hide in
    (a, b), n = ids[r.permutation(links)].T, len(links)
    alpha = np.where(r.random(n) < 0.1, 0.0, 0.15)
    roads = Roads(a, b, r.uniform(1, 5, n), r.uniform(200, 600, n), alpha, np.full(n, 4.0), ids[:n_zones])
    closed = r.random(n) < 0.05
    free, toll = np.zeros(n, bool), np.where(r.random(n) < 0.2, 3.0, 0.0)
    trips = [r.gamma(0.5, 60.0, (n_zones, n_zones)) * (r.random((n_zones, n_zones)) < 0.7) for _ in range(3)]
    return roads, [
        RoadClass("car", trips[0] * open_ways(roads, free), np.zeros(n), free),
        RoadClass("toll", trips[1] * open_ways(roads, free), toll, free),
        RoadClass("van", trips[2] / 4 * open_ways(roads, closed), np.zeros(n), closed, pce=2.0),
    ]


def off_the_trips(roads: Roads, c: RoadClass, volumes: np.ndarray) -> float:
    """How far the class's volumes are from the nearest that its trips can make, in vehicles over the links: a linear program
    with the trips from each zone apart, which may not pass through a zone."""
    n, k = len(roads.time), len(roads.zones)
    nodes, ends = np.unique([roads.from_node, roads.to_node], return_inverse=True)
    tail, head = ends.reshape(2, -1)
    zone = np.array([np.flatnonzero(roads.zones == node).max(initial=-1) for node in nodes])  # -1: no zone
    into = sp.csr_array((np.repeat([1.0, -1.0], n), (np.append(head, tail), np.tile(np.arange(n), 2))), (len(nodes), n))
    arrive = [np.where(zone == o, -t.sum(), np.where(zone >= 0, t[zone], 0.0)) for o, t in enumerate(c.demand)]
    may = [~c.closed & ((zone[tail] < 0) | (zone[tail] == o)) & (zone[head] != o) for o in range(k)]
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


@needs_aequilibrae
@pytest.mark.parametrize("algorithm", ["bfw", "cfw", "frank-wolfe", "msa"])
def test_the_volumes_are_the_mean_that_the_loads_say(algorithm):
    """Every trip on the cheapest paths at the times of each load, by the loads' shares, makes the volumes."""
    roads, classes = random_city(1)
    done = equilibrium(roads, classes, gap=0.0, **RUN | {"max_iterations": LOADS, "algorithm": algorithm})
    assert done.iterations == LOADS and sum(load.share for load in done.loads) == pytest.approx(1)
    each = list(_cheapest(roads, classes, [c.demand for c in classes], done.loads, 1))
    for i, c in enumerate(classes):
        mean = sum(load.share * volumes[i] for load, volumes in zip(done.loads, each, strict=True))
        assert mean == pytest.approx(done.volumes[c.name], rel=1e-5, abs=1e-3)


@needs_aequilibrae
@pytest.mark.slow
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_chain_of_passes_ends_where_a_fresh_start_does(seed):
    """As in a loop, the trips are a mean over passes, so they change by less and less, and each assignment starts from the one
    before. The volumes are ones that the trips can make, at the start too."""
    roads, classes = random_city(seed)
    ways = [c.demand > 0 for c in classes]
    r = np.random.default_rng(seed)
    done = equilibrium(roads, classes, gap=1e-3, **RUN)
    warm, cold = 0, 0
    for turn in range(2, 7):
        was = {c.name: c.demand for c in classes}
        for c, way in zip(classes, ways, strict=True):  # some pairs have no trips in a pass
            now = c.demand * r.uniform(0.7, 1.3, way.shape) * (r.random(way.shape) < 0.8) + way * r.gamma(
                0.5, 5.0, way.shape
            )
            c.demand = c.demand + (now - c.demand) / turn
        if turn == 4:
            classes[2].demand = np.zeros_like(classes[2].demand)  # the vans stay at home, and are back in the next pass
        start = start_from(roads, classes, done, was.__getitem__, 1)
        assert start is not None and sum(load.share for load in start.loads) <= 1 + 1e-9
        driven = [c for c in classes if c.demand.any()]
        began = equilibrium(roads, classes, gap=1.0, start=start, **RUN | {"max_iterations": 1})
        for c, volumes in zip(driven, start.volumes, strict=True):
            assert began.volumes[c.name] == pytest.approx(volumes, abs=1e-9)  # AequilibraE's first load is the start
            assert off_the_trips(roads, c, volumes) < 1e-5 * volumes.sum()
        near, afresh = (equilibrium(roads, classes, gap=1e-3, start=at, **RUN) for at in (start, None))
        warm, cold = warm + near.iterations, cold + afresh.iterations
        done = equilibrium(roads, classes, gap=1e-5, start=start, **RUN)
        fresh = equilibrium(roads, classes, gap=1e-5, **RUN)
        assert max(done.gap, fresh.gap) <= 1e-5
        for c in driven:
            assert off_the_trips(roads, c, done.volumes[c.name]) < 1e-5 * done.volumes[c.name].sum()
        volume = sum(c.pce * fresh.volumes[c.name] for c in classes)
        assert np.average(np.abs(done.time - fresh.time), weights=volume) < 1e-3 * np.average(
            fresh.time, weights=volume
        )
    assert warm < 0.8 * cold


def test_a_pass_on_other_roads_or_with_other_trips_from_a_file_starts_afresh(monkeypatch):
    links = pl.DataFrame({"link_id": [1, 2], "closed": [False, False]})
    zones = np.array([20, 10])
    demand = OdMatrices("demand", zones, {("car", "AM"): Cells(np.array([1, 2]), np.array([3.0, 1.0]))})
    file = {"OUTSIDE": np.array([[0.0, 5.0], [0.0, 0.0]])}
    whole = SimpleNamespace(has=lambda name, period: period == "AM", matrix=lambda name, period: file[name])
    step = SimpleNamespace(skims=SimpleNamespace(whole=whole))
    opts = {
        "algorithm": "bfw",
        "scale": 2.0,
        "cores": 1,
        "classes": {"car": {"trips": ["OUTSIDE"]}, "truck": {"trips": []}},
    }
    monkeypatch.setattr(roads_module, "start_from", lambda roads, classes, last, was, cores: (last, was))

    def a_pass(table):
        now = _Links(table, opts, "assign")
        return now, now.classes(step, "AM", demand, 2)

    then, trips = a_pass(links)
    assert [c.demand.tolist() for c in trips] == [[[0, 11], [2, 0]], [[0, 0], [0, 0]]]  # scale: is not for the file's
    last = _Last(then.mark(), then.given, demand, {"AM": Loaded(np.ones(2))})
    loaded, was = last.start(step, "AM", a_pass(links.clone())[0], None, trips)
    assert loaded is last.loaded["AM"] and all(np.array_equal(was(c.name), c.demand) for c in trips)
    assert last.start(step, "AM", a_pass(links.with_columns(closed=pl.Series([False, True])))[0], None, trips) is None
    msa = _Links(links, opts | {"algorithm": "msa"}, "assign")
    assert last.start(step, "AM", msa, None, msa.classes(step, "AM", demand, 2)) is None  # it soon forgets its start
    file["OUTSIDE"] = np.array([[0.0, 4.0], [1.0, 0.0]])  # as a truck model in the loop would write them
    assert last.start(step, "AM", a_pass(links)[0], None, trips) is None


def test_nothing_left_of_the_last_trips_starts_afresh():
    n = 3
    last = Loaded(np.ones(n), {"car": np.ones(n)}, loads=[Load(1.0, np.ones(n))])
    car = RoadClass("car", np.array([[0.0, 0.0], [4.0, 0.0]]), np.zeros(n), np.zeros(n, bool))
    assert start_from(None, [car], last, lambda name: np.array([[0.0, 1.0], [4.0, 0.0]]), 1) is None
