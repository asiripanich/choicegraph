"""The AequilibraE extension's own least-cost paths (paths.py), compiled: small networks worked out by hand, the same as
AequilibraE's on random networks, and the same with any number of threads."""

import numpy as np
import pytest

from choicegraph.extensions.aequilibrae.paths import Paths
from roadsdata import needs_aequilibrae, random_roads

INF = np.inf

# Zones 30, 10, 20 (not in the order of their numbers) and 40, which no link names. From 10 to 20 by nodes 1 and 2:
#
#     10 --1--> 1 ==3, 2== > 2 --1--> 20       and by node 3 between 1 and 2: 0.5 + 0.5
#
# Zone 30 has a link from node 1 and one to node 2, which would be a way through it that costs nothing.
ZONES = np.array([30, 10, 20, 40])
A, B, C, D = 1, 0, 2, 3  # the rows of zones 10, 30, 20 and 40
LINKS = {
    "10-1": (10, 1, 1.0),
    "1-2 slow": (1, 2, 3.0),
    "1-2": (1, 2, 2.0),
    "2-20": (2, 20, 1.0),
    "1-3": (1, 3, 0.5),
    "3-2": (3, 2, 0.5),
    "1-30": (1, 30, 0.0),
    "30-2": (30, 2, 0.0),
    "2-1": (2, 1, 7.0),
    "10-30": (10, 30, 4.0),
    "3-9": (3, 9, 0.1),
    "3-3": (3, 3, 0.0),
    "10-10": (10, 10, 0.0),
}
NAMES = list(LINKS)
PATHS = Paths(np.array([a for a, _, _ in LINKS.values()]), np.array([b for _, b, _ in LINKS.values()]), ZONES)


def costs(**changes: float) -> np.ndarray:
    """The links' costs, with those of some links changed."""
    return np.array([changes.get(name, cost) for name, (_, _, cost) in LINKS.items()])


def load(cost: np.ndarray, trips: dict[tuple[int, int], float]) -> tuple[dict[str, float], float]:
    """The links with trips on them, and the trips that have no path."""
    matrix = np.zeros((4, 4))
    for cell, t in trips.items():
        matrix[cell] = t
    [(volumes, lost)] = PATHS.load([(cost, matrix)], cores=1)
    return {name: v for name, v in zip(NAMES, volumes.tolist(), strict=True) if v}, lost


@pytest.mark.slow
def test_paths_by_hand():
    least, sums = PATHS.skim(costs(), {"links": np.ones(len(LINKS)), "cost": costs()}, cores=1)
    # to 20 by node 3 and not through zone 30; to 30 by node 1 and not straight; no link leads to 10 or 40, or out of 20
    #                 30         10    20         40
    assert least.tolist() == [[0, INF, 1, INF], [1, 0, 3, INF], [INF, INF, 0, INF], [INF, INF, INF, 0]]
    assert sums["links"].tolist() == [[0, INF, 2, INF], [2, 0, 4, INF], [INF, INF, 0, INF], [INF, INF, INF, 0]]
    assert np.array_equal(sums["cost"], least)

    volumes, lost = load(costs(), {(A, C): 5, (A, B): 2, (B, C): 1, (A, A): 9})  # those within a zone are on no link
    assert volumes == {"10-1": 7, "1-3": 5, "3-2": 5, "2-20": 6, "1-30": 2, "30-2": 1}
    assert lost == 0


@pytest.mark.slow
def test_closed_links_send_trips_elsewhere_or_lose_them():
    trips = {(A, C): 5.0, (A, B): 2.0, (B, C): 1.0, (C, A): 4.0, (D, A): 8.0}
    volumes, lost = load(costs(**{"3-2": INF}), trips)  # the cheaper of the two links from 1 to 2
    assert volumes == {"10-1": 7, "1-2": 5, "2-20": 6, "1-30": 2, "30-2": 1}
    assert lost == 12  # out of 20, and out of 40, which has no link
    volumes, _ = load(costs(**{"3-2": INF, "1-2": INF}), trips)
    assert volumes == {"10-1": 7, "1-2 slow": 5, "2-20": 6, "1-30": 2, "30-2": 1}
    volumes, _ = load(costs(**{"1-30": INF}), {(A, B): 2})  # a link from zone to zone
    assert volumes == {"10-30": 2}

    cut = costs(**{"10-1": INF, "10-30": INF})  # nothing leads out of 10
    assert load(cut, trips) == ({"30-2": 1, "2-20": 1}, 19)
    least, sums = PATHS.skim(cut, {"links": np.ones(len(LINKS))}, cores=1)
    assert least[A].tolist() == sums["links"][A].tolist() == [INF, 0, INF, INF]
    least, sums = PATHS.skim(np.full(len(LINKS), INF), {"links": np.ones(len(LINKS))}, cores=1)
    assert np.array_equal(least, np.where(np.eye(4, dtype=bool), 0, INF)) and np.array_equal(least, sums["links"])
    assert PATHS.load([], cores=1) == []


@pytest.mark.slow
def test_paths_that_cost_the_same_take_the_first():
    volumes, _ = load(costs(**{"1-2 slow": 1.0, "1-2": 1.0}), {(A, C): 5})  # as much as by node 3
    assert volumes == {"10-1": 5, "1-2 slow": 5, "2-20": 5}
    # links that cost nothing, there and back: here no trip goes round (paths.py says that one may)
    volumes, lost = load(np.zeros(len(LINKS)), {(A, C): 5, (A, B): 2, (A, A): 9})
    assert volumes["2-20"] == 5 and volumes.get("1-30", 0) + volumes.get("10-30", 0) == 2 and lost == 0
    assert not {"2-1", "3-3", "10-10", "30-2"} & set(volumes) and max(volumes.values()) <= 7


def test_costs_or_trips_of_another_network_are_refused():
    with pytest.raises(ValueError, match="12 costs for 13 links"):
        PATHS.skim(costs()[1:], {})
    with pytest.raises(ValueError, match=r"the trips are \(3, 3\), for 4 zones"):
        PATHS.load([(costs(), np.zeros((3, 3)))], cores=1)


@pytest.mark.slow
def test_trips_below_0_come_off_the_links():
    volumes, _ = load(costs(), {(A, C): 5, (A, B): -2})
    assert volumes == {"10-1": 3, "1-3": 5, "3-2": 5, "2-20": 5, "1-30": -2}


@pytest.mark.parametrize("cost", [-1.0, np.nan])
def test_a_cost_below_0_is_refused(cost):
    with pytest.raises(ValueError, match="must cost 0 or more"):
        PATHS.load([(costs(**{"1-2": cost}), np.zeros((4, 4)))], cores=1)


def aequilibrae(
    from_node: np.ndarray,
    to_node: np.ndarray,
    zones: np.ndarray,
    cost: np.ndarray,
    length: np.ndarray,
    trips: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """AequilibraE's least costs, the lengths of those paths, and the volumes when all trips take them."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing import Network
    from aequilibrae.traffic import TrafficAssignment, TrafficClass
    from aequilibrae.traffic.vdf import bpr

    n = len(from_node)
    links = {
        "link_id": np.arange(1, n + 1),
        "a_node": from_node,
        "b_node": to_node,
        "direction": np.ones(n, np.int64),
        "modes": np.where(np.isfinite(cost), "c", ""),
        "cost": np.where(np.isfinite(cost), cost, 1.0),
        "length": length,
        "capacity": np.ones(n),
        "alpha": np.zeros(n),
    }
    network = Network(pd.DataFrame(links), centroids=zones)
    skims = network.build_graph("c", "cost", skimming=["cost", "length"]).compute_skims(cores=1).results.skims
    least, lengths = np.array(skims["cost"]), np.array(skims["length"])
    for m in (least, lengths):
        np.fill_diagonal(m, 0.0)  # inf where no link leads out of the zone
    matrix = AequilibraeMatrix(index=zones)
    matrix["trips"] = np.where(np.isfinite(least), trips, 0.0)
    assignment = TrafficAssignment(
        network=network,
        classes=[TrafficClass(name="cars", mode="c", cost="cost", demand=matrix)],
        time_field="cost",
        capacity_field="capacity",
        vdf=bpr,
        name_mapping={"alpha": "alpha", "beta": "capacity"},
        algorithm="all-or-nothing",
    )
    volumes = assignment.execute(max_iterations=1, cores=1, log_specification=False)["trips_ab"]
    return least, lengths, volumes.reindex(links["link_id"], fill_value=0.0).to_numpy()


@needs_aequilibrae
@pytest.mark.slow
@pytest.mark.parametrize("seed", range(4))
def test_paths_are_those_of_aequilibrae(seed):
    from_node, to_node, zones = random_roads(seed, n_zones=40, n_nodes=300)
    r, n = np.random.default_rng(seed + 100), len(from_node)
    cost = np.where(r.random(n) < 0.05, INF, r.uniform(1, 9, n))  # no two paths cost the same
    length = r.uniform(1, 9, n)
    trips = np.where(r.random((40, 40)) < 0.5, r.uniform(0, 9, (40, 40)), 0.0)
    want_least, want_length, want_volumes = aequilibrae(from_node, to_node, zones, cost, length, trips)
    joined = np.isfinite(want_least)
    assert 0.5 < joined.mean() < 1  # some zones are cut off

    paths = Paths(from_node, to_node, zones)
    least, sums = paths.skim(cost, {"length": length}, cores=2)
    assert np.array_equal(np.isfinite(least), joined) and np.array_equal(np.isfinite(sums["length"]), joined)
    assert least[joined] == pytest.approx(want_least[joined], rel=1e-12)
    assert sums["length"][joined] == pytest.approx(want_length[joined], rel=1e-12)
    [(volumes, lost)] = paths.load([(cost, trips)], cores=2)
    assert volumes == pytest.approx(want_volumes, abs=1e-9)
    assert lost == pytest.approx(trips[~joined].sum())


@pytest.mark.slow
def test_results_do_not_depend_on_the_threads_or_on_the_other_classes():
    r = np.random.default_rng(5)
    from_node, to_node, zones = random_roads(5, n_zones=300, n_nodes=600)
    paths, n = Paths(from_node, to_node, zones), len(from_node)
    classes = [
        (
            np.where(r.random(n) < 0.05, INF, r.integers(1, 9, n)),
            r.uniform(0, 9, (300, 300)) * (r.random((300, 300)) < share),
        )
        for share in (1.0, 0.01, 0.0)
    ]  # many paths cost the same
    alone, (least, sums) = paths.load(classes, cores=1), paths.skim(classes[0][0], {"links": np.ones(n)}, cores=1)
    for (cost, trips), (volumes, lost) in zip(classes, alone, strict=True):
        cheapest, none = paths.skim(cost, {}, cores=1)
        reached = np.isfinite(cheapest)
        assert not none and not volumes[np.isinf(cost)].any()
        assert volumes @ np.nan_to_num(cost, posinf=0.0) == pytest.approx((trips[reached] * cheapest[reached]).sum())
        assert lost == pytest.approx(trips[~reached].sum())
    for cores in (2, 3, 4):
        for (volumes, lost), one in zip(paths.load(classes, cores), classes, strict=True):
            [(volumes_too, lost_too)] = paths.load([one], cores=1)
            assert np.array_equal(volumes, volumes_too) and lost == lost_too
        least_too, sums_too = paths.skim(classes[0][0], {"links": np.ones(n)}, cores)
        assert np.array_equal(least, least_too) and np.array_equal(sums["links"], sums_too["links"])
