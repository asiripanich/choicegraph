"""Which trips use one road, or some pieces of the transit lines, after a run: asked by the app, where the people who use them live.

Roads: AequilibraE's select link, on the times that the greatest loads of the run's assignment were made at (paths.npz, warm_start.py). A
share of every trip took the paths that were cheapest at each of them, so how often a trip between two zones uses the road is the
sum of the shares whose path does.

Lines: AequilibraE's optimal strategies skim any number that an edge has along the way of the riders. One that is 1 where the lines are
boarded, or ridden, and 0 elsewhere gives how often a rider between two zones does that.

Both give zones x zones arrays by class, and what to multiply the trips by so that they come to what the run has there.
"""

from __future__ import annotations

import gc

import numpy as np
import polars as pl

from choicegraph.extend import OdMatrices, StepContext

from .roads import MODES, RoadClass, Roads, links_of
from .transit import (
    BOARD,
    ON_KEY,
    Graph,
    Riding,
    _strategies,
    assigned_times,
    in_period,
    lines_and_walks,
    needs_aequilibrae,
    riding,
    skim_zones,
    transit_graph,
    transit_skims,
    with_perceived,
    with_road_times,
)
from .volumes_by_user import _left
from .warm_start import cheapest

# class -> how often a trip between two zones does, and vehicles or riders a trip
Uses = dict[str, tuple[np.ndarray, float]]
HERE = "here"  # what the road is called in AequilibraE


def on_a_road(step: StepContext, measure: str, ids: list[int], period: str, demand: OdMatrices) -> Uses:
    """Which trips drive on the link `ids` in a period of the last road assignment (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    needs_aequilibrae(where)
    opts = step.options
    links = links_of(step, where)
    paths, volumes = _left(step.outputs, links.table["link_id"].to_numpy(), where)
    of_run = volumes.filter((pl.col("period") == period) & pl.col("link_id").is_in(ids))
    at = int(np.searchsorted(links.table["link_id"].to_numpy(), ids[0]))
    if f"time {period}" not in paths or not of_run.height:
        return {}
    zones = skim_zones(step, where)
    roads, out = links.roads(zones, period), {}
    for c in links.classes(step, period, demand, len(zones)):
        volume = float(of_run[f"{measure}_{c.name}"].sum())
        if (c.name, period) not in demand or c.closed[at] or volume <= 0:
            continue
        used = _through(roads, c, at, paths[f"time {period}"], paths[f"share {period}"], int(opts["cores"]))
        if used.sum() > 0:
            each = np.divide(used, c.demand, out=np.zeros_like(used), where=c.demand > 0)
            out[c.name] = each, float(opts["scale"]) * volume / float(used.sum())
    return out


def _through(roads: Roads, cls: RoadClass, at: int, times: np.ndarray, shares: np.ndarray, cores: int) -> np.ndarray:
    """The class's vehicles between every two zones that drive on the link at this place, a share of them on the cheapest paths
    at each of the times."""
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.traffic import TrafficClass
    from aequilibrae.traffic.vdf import bpr

    m = AequilibraeMatrix(index=roads.zones.astype(np.int64))
    m["trips"] = cls.demand * _may_use(roads, cls, at, times)
    a = cheapest(list(times), through=HERE)(
        network=roads.network([cls]),
        classes=[
            TrafficClass(
                name="class",
                mode=MODES[0],
                cost="free_time",
                demand=m,
                fixed_cost_field="fixed_0",
                select_link_sets={HERE: ((at + 1, 1),)},  # Roads.network numbers the links from 1
                select_link_od=True,
            )
        ],
        time_field="free_time",
        capacity_field="capacity",
        vdf=bpr,
        name_mapping={"alpha": "alpha", "beta": "beta"},
        algorithm="all-or-nothing",
    )
    a.execute(cores=cores, log_specification=False)
    whole = float(shares.sum())
    out = np.zeros(cls.demand.shape)
    for share, (found,) in zip(shares, a.assignment.volumes, strict=True):
        out += found.toarray() * (share / whole)
    a.assignment = None
    del a, m
    gc.collect()  # as roads.equilibrium does
    return out


def _may_use(roads: Roads, cls: RoadClass, at: int, times: np.ndarray) -> np.ndarray:
    """zones x zones: False where no cheapest path at any of the times can have the link on it. AequilibraE looks at every pair of
    zones with trips, and the trips of a file are between most of them: without these it takes a quarter of the time.

    A zone whose own cheapest path to the end of the link does not use it has no path that does, and so for the zones it leads to. Where turns take time
    that is not so, and every pair is looked at.
    """
    if roads.turns is not None:
        return np.ones((len(roads.zones),) * 2, bool)
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    n, ends = len(roads.zones), np.concatenate([roads.zones, roads.from_node, roads.to_node]).astype(np.int64)
    nodes = np.unique(ends)
    zones, tail, head = (np.searchsorted(nodes, x) for x in (ends[:n], roads.from_node, roads.to_node))
    # no path leads through a zone: those that end in one do so at a copy of its node
    last = np.arange(len(nodes))
    last[zones] = len(nodes) + np.arange(n)
    head, size, some = last[head], len(nodes) + n, ~cls.closed
    leave, arrive = np.zeros(n, bool), np.zeros(n, bool)
    for time in times:
        cost = np.maximum(time + cls.cost, 1e-9)  # a cost of 0 would be no link
        there = csr_matrix((cost[some], (tail[some], head[some])), shape=(size, size))
        on, near = [tail[at], head[at]], 1e-3 + cost[at] * 1e-5
        to = dijkstra(there.T.tocsr(), indices=on)[:, zones]
        away = dijkstra(there, indices=on)[:, last[zones]]
        leave |= np.isfinite(to[0]) & (to[1] >= to[0] + cost[at] - near)
        arrive |= np.isfinite(away[1]) & (away[0] >= away[1] + cost[at] - near)
    return np.outer(leave, arrive)


def on_lines(step: StepContext, measure: str, ids: list[int], period: str, demand: OdMatrices) -> Uses:
    """Which trips board (measure: boardings) or ride (load) the segments `ids` in a period (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    needs_aequilibrae(where)
    opts, cores = step.options, int(step.options["cores"])
    zones = skim_zones(step, where).astype(np.int64)
    segments, near = lines_and_walks(step, where, [period], opts["walk"], zones)
    segments = in_period(segments, period)
    if opts.get("buses") == "assigned":
        segments = with_road_times(segments, *assigned_times(step, where)[period], where)
    graph = transit_graph(segments, period, near, zones, float(opts["wait"]))
    kinds = list(BOARD) if measure == "boardings" else ["ride"]
    here = (graph.edges["segment_id"].is_in(ids) & graph.edges["kind"].is_in(kinds)).to_numpy()
    of_run = pl.read_parquet(step.outputs / "transit.parquet").filter(
        (pl.col("period") == period) & pl.col("segment_id").is_in(ids)
    )
    out: Uses = {}
    for name in opts["classes"]:
        how, trips = riding(opts, name), demand.get((name, period))
        usable = graph.usable(how.lines)
        riders = float(of_run[f"{measure}_{name}"].sum()) if of_run.height else 0.0
        if trips is None or riders <= 0 or not (here & usable).any():
            continue
        alone = _alone(step, graph, how, name, period, cores) if how.key else np.zeros(trips.shape, bool)
        each = _uses(graph, trips * ~alone, here, usable, how, cores)
        if alone.any():
            each += _uses(graph, trips * alone, here, usable & graph.usable(how.key), how, cores)
        if (total := float((each * trips).sum())) > 0:
            out[name] = each, riders / total
    return out


def _alone(step: StepContext, graph: Graph, how: Riding, name: str, period: str, cores: int) -> np.ndarray:
    """Where the class's riders take its key lines alone, as transit_assign found it: finding it takes longer than all the rest."""
    n, path = len(graph.zones), step.outputs / ON_KEY
    if path.exists():
        with np.load(path) as z:
            if f"{period} {name}" in z.files:
                return np.unpackbits(z[f"{period} {name}"], count=n * n).reshape(n, n).astype(bool)
    return transit_skims(graph, how, [], cores)[1]


def _uses(graph: Graph, trips: np.ndarray, here: np.ndarray, usable: np.ndarray, how: Riding, cores: int) -> np.ndarray:
    """How often a rider between two zones is on the edges `here`, for those that have trips; 0 elsewhere."""
    out = np.zeros(trips.shape)
    used = (trips.sum(axis=0) + trips.sum(axis=1)) > 0
    if not used.any() or not (here & usable).any():
        return out
    some = np.ix_(used, used)
    mine = with_perceived(graph.edges.filter(pl.Series(usable)), how.perceived)
    fields = {"trav_time": mine["cost"].to_numpy(), HERE: here[usable].astype(np.float64)}
    ends = graph.dest_node + np.flatnonzero(used)
    found = _strategies(mine, fields, graph.zones[used], ends, trips[some], cores)[1][HERE]
    out[some] = np.where(np.isfinite(found) & (trips[some] > 0), found, 0.0)
    return out
