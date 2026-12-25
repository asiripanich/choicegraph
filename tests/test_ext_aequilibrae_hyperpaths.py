"""The AequilibraE extension's own optimal strategies (hyperpaths.py), compiled: the same as AequilibraE's on random
networks, and the same with any number of threads. test_ext_aequilibrae_transit.py has networks worked out by hand."""

import heapq
import warnings

import numpy as np
import polars as pl
import pytest

from choicegraph.extensions.aequilibrae.transit import BOARD, Graph, Walks, transit_graph, with_perceived
from roadsdata import needs_aequilibrae

FELT = {"walk": 2, "wait": 1.5, "transfer": 5, "ride": {"local": 1.5}}


def random_graph(seed: int, n_zones: int = 20, n_stops: int = 30, n_lines: int = 12, ties: bool = False) -> Graph:
    """Lines through 3 to 8 stops each, every 4 to 40 minutes, that pass some stops without letting riders on or off, and
    walks from stops to zones and to other stops. No two ways take the same time; some zones have no stop in reach. With
    `ties`, everything takes 0 to 4 whole minutes, lines run every 5, 10 or 20, and some pass a stop more than once."""
    r = np.random.default_rng(seed)
    zones, stops = np.arange(1, n_zones + 1), 100 + np.arange(n_stops)
    lines = [(r.choice(stops, 9) if ties else r.permutation(stops))[: r.integers(3, 9)] for _ in range(n_lines)]
    every = r.choice([5.0, 10.0, 20.0], n_lines) if ties else r.uniform(4, 40, n_lines)

    def minutes(n: int) -> np.ndarray:
        return r.integers(0, 5, n).astype(float) if ties else r.uniform(1, 12, n)

    rows = [
        (f"L{j}", ["local", "rail"][j % 2], i, a, b, r.random() < 0.85, r.random() < 0.85, minutes(1)[0], headway)
        for j, (line, headway) in enumerate(zip(lines, every, strict=True))
        for i, (a, b) in enumerate(zip(line[:-1], line[1:], strict=True))
    ]
    names = ["line", "type", "seq", "from_node", "to_node", "board", "alight", "minutes", "headway_AM"]
    segments = pl.DataFrame(rows, schema=names, orient="row").with_row_index("segment_id", 1)
    zone, stop = np.nonzero(r.random((n_zones, n_stops)) < 0.08)
    a, b = np.nonzero(r.random((n_stops, n_stops)) < 0.06)
    walks = Walks(
        (zones[zone], stops[stop], minutes(len(zone))),
        (stops[stop], zones[zone], minutes(len(zone))),
        (stops[a], stops[b], np.where(a == b, 0.0, minutes(len(a)))),
    )
    return transit_graph(segments, "AM", walks, zones, wait=0.5)


def aequilibrae(edges: pl.DataFrame, graph: Graph, trips: np.ndarray, fields: dict) -> tuple[np.ndarray, dict]:
    """The riders on each edge and the skims of `fields` (a number for each edge) by AequilibraE's optimal strategies."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing.transit_graph import TransitGraph
    from aequilibrae.transit.transit_assignment import TransitAssignment
    from aequilibrae.transit.transit_class import TransitClass

    network = pd.DataFrame(
        {
            "link_id": np.arange(1, edges.height + 1),
            "a_node": edges["head"].to_numpy(),  # AequilibraE's transit graph: a_node is the head
            "b_node": edges["tail"].to_numpy(),
            "direction": np.ones(edges.height, np.int8),
            "freq": edges["pfreq"].to_numpy(),
            **fields,
        }
    )
    z = graph.zones
    ends = pd.DataFrame({"taz_id": z, "o_node_id": z, "d_node_id": graph.dest_node + np.arange(len(z))})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # about zones no line reaches
        g = TransitGraph(
            network,
            centroids=z,
            time_field=next(iter(fields)),
            frequency_field="freq",
            od_node_mapping=ends,
            skimming_fields=list(fields),
        )
        m = AequilibraeMatrix(index=z)
        m["trips"] = trips
        riders = TransitClass(name="riders", matrix=m, graph=g)
        run = TransitAssignment()
        run.set_classes([riders])
        run.set_algorithm("os")
        run.set_cores(1)
        run.execute(log_specification=False)
    loads = riders.results.get_load_results()["volume"].reindex(network["link_id"]).fillna(0.0)
    return loads.to_numpy(), {k: np.asarray(riders.results.skims[k], np.float64) for k in fields}


@needs_aequilibrae
@pytest.mark.slow
@pytest.mark.parametrize("perceived", [FELT, {}], ids=["felt", "real"])
@pytest.mark.parametrize("seed", range(4))
def test_strategies_are_those_of_aequilibrae(seed, perceived):
    from choicegraph.extensions.aequilibrae.hyperpaths import Network

    graph = random_graph(seed)
    edges = with_perceived(graph.edges, perceived)
    trips = np.random.default_rng(seed).uniform(0, 9, (len(graph.zones),) * 2)
    kind, cost = edges["kind"], edges["cost"].to_numpy()
    every_line = pl.when(pl.col("kind").is_in(BOARD)).then(pl.col("pfreq")).otherwise(0.0).sum().over("tail")
    all_wait = edges.select(1 / every_line).to_series().to_numpy()  # the wait at a stop of riders who take every line
    want = {
        "felt": cost,  # its skim also counts the waits
        "no waits": cost,
        "boards": kind.is_in(BOARD).to_numpy().astype(float),
        "ride": np.where(kind == "ride", edges["minutes"], 0.0),
        **{k: np.where(kind == k, cost, 0.0) for k in ("access", "transfer", "egress")},
        "first_wait": np.where(kind == "board", all_wait, 0.0),
        "later_wait": np.where(kind == "board again", all_wait, 0.0),
    }
    loads, skims = aequilibrae(edges, graph, trips, want)
    joined = np.isfinite(skims["felt"]) & (skims["boards"] > 0)
    assert 0.3 < joined.mean() < 0.95  # some zones are out of reach
    assert skims["boards"].max() > 2.5  # and some trips change more than once

    network = Network(edges, graph.zones, graph.dest_node)
    ride = edges.filter(kind="ride")
    felt, sums = network.skims({"boards": np.ones(ride.height)}, {"ride": ride["minutes"].to_numpy()}, cores=2)
    assert (np.isfinite(felt) == joined).all()
    skims["wait"] = skims["felt"] - skims["no waits"]
    assert felt[joined] == pytest.approx(skims["felt"][joined], rel=1e-10)
    assert set(sums) == set(skims) - {"felt", "no waits"}
    for name, got in sums.items():
        assert got[joined] == pytest.approx(skims[name][joined], abs=1e-9), name
        assert not got[~joined].any()

    felt_too, riders = network.loads(trips, cores=2)
    assert np.array_equal(felt_too, felt)
    assert riders == pytest.approx(loads, abs=1e-9)


def textbook(edges: pl.DataFrame, destination: int, n_nodes: int) -> np.ndarray:
    """The felt minutes from every node to the destination by Spiess and Florian (1989): take the edges by how soon they
    get there, and add each to its tail's strategy when that makes the tail nearer."""
    tail, head, cost, runs = (edges[c].to_list() for c in ("tail", "head", "cost", "pfreq"))
    into: dict[int, list[int]] = {}
    for a, node in enumerate(head):
        into.setdefault(node, []).append(a)
    least, often = np.full(n_nodes, np.inf), np.zeros(n_nodes)
    least[destination] = 0.0
    waiting, done = [(cost[a], a) for a in into.get(destination, [])], set()
    heapq.heapify(waiting)
    while waiting:
        at, a = heapq.heappop(waiting)
        node, by = tail[a], least[head[a]] + cost[a]
        if a in done or at > by or by > least[node]:
            continue
        done.add(a)
        if np.isinf(runs[a]):  # a walk, or the ride itself: no wait
            least[node] = by
        else:
            before = 1.0 if often[node] == 0 else often[node] * least[node]
            often[node] += runs[a]
            least[node] = (before + runs[a] * by) / often[node]
        for b in into.get(node, []):
            heapq.heappush(waiting, (least[node] + cost[b], b))
    return least


@pytest.mark.slow
@pytest.mark.parametrize("perceived", [FELT, {}], ids=["felt", "real"])
def test_strategies_are_the_textbooks_where_ways_tie(perceived):
    """Whole minutes, so that many ways feel the same. Which of them riders take is the kernel's to say, but no other way is
    better: the riders' minutes add up to the least that the textbook finds."""
    from choicegraph.extensions.aequilibrae.hyperpaths import Network

    for seed in range(20):
        graph = random_graph(seed, n_zones=8, n_stops=12, n_lines=7, ties=True)
        edges = with_perceived(graph.edges, perceived)
        n_nodes = int(max(edges["tail"].max(), edges["head"].max(), graph.dest_node + 7)) + 1
        network, trips = (
            Network(edges, graph.zones, graph.dest_node),
            np.random.default_rng(seed).integers(0, 9, (8, 8)),
        )
        cost, runs, tail = (edges[c].to_numpy() for c in ("cost", "pfreq", "tail"))
        for d in range(8):
            felt, riders = network.loads(np.where(np.arange(8) == d, trips, 0.0))
            least = textbook(edges, graph.dest_node + d, n_nodes)[graph.zones]
            assert felt[:, d] == pytest.approx(least, rel=1e-12)
            wait = np.zeros(
                n_nodes
            )  # of the riders at a stop: the longest that a line they take needs for its share of them
            np.maximum.at(wait, tail, riders / runs)
            there = np.isfinite(least)
            assert (riders * cost).sum() + wait.sum() == pytest.approx((trips[there, d] * least[there]).sum())


@pytest.mark.slow
def test_results_do_not_depend_on_the_threads():
    from choicegraph.extensions.aequilibrae.hyperpaths import Network

    graph = random_graph(5, n_zones=100, n_stops=60, n_lines=30)
    network = Network(with_perceived(graph.edges, FELT), graph.zones, graph.dest_node)
    trips = np.random.default_rng(5).uniform(0, 9, (100, 100))
    minutes = graph.edges.filter(kind="ride")["minutes"].to_numpy()
    (felt, sums), (_, riders) = network.skims({}, {"ride": minutes}, cores=1), network.loads(trips, cores=1)
    assert riders.sum() > 0
    for cores in (2, 3, 4):
        felt_too, sums_too = network.skims({}, {"ride": minutes}, cores)
        assert np.array_equal(felt, felt_too) and all(np.array_equal(sums[k], sums_too[k]) for k in sums)
        assert np.array_equal(riders, network.loads(trips, cores)[1])


@pytest.mark.parametrize(
    "kind, column, value, error",
    [
        ("board", "cost", 1.0, "first line must cost 0 to board"),
        ("board again", "cost", 1.0, "each later one the same"),
        ("alight", "cost", 1.0, "getting off 0"),
        ("board again", "pfreq", 9.0, "must run as often for riders who changed"),
        ("ride", "cost", -1.0, "no edge may cost less than 0"),
    ],
)
def test_a_network_whose_stops_need_more_than_one_label_is_refused(kind, column, value, error):
    from choicegraph.extensions.aequilibrae.hyperpaths import Network

    graph = random_graph(0)
    edges = with_perceived(graph.edges, FELT).with_row_index("row")
    last = edges.filter(kind=kind)["row"].max()
    changed = pl.when(pl.col("row") == last).then(value).otherwise(pl.col(column)).alias(column)
    with pytest.raises(ValueError, match=error):
        Network(edges.with_columns(changed), graph.zones, graph.dest_node)
