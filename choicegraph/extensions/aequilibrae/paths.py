"""Least-cost paths between the zones of a road network: what they cost, what they are made of, and the trips on every
link when all take them.

    paths = Paths(from_node, to_node, zones)                              # once for a network
    [(volumes, lost), ...] = paths.load([(cost, trips), ...])             # for each class of vehicles
    least, sums = paths.skim(cost, {"distance": distance, ...})

A cost is a number for each link, 0 or more; inf closes the link. Links go one way. Paths start and end in zones and
never pass through one. Where links that cost nothing make a circle, a path may go round it.

What depends on the network alone (a customizable contraction hierarchy: Dibbelt, Strasser and Wagner, 2016). Take the
nodes out of the network one at a time, always one with the fewest neighbours, and join the neighbours it leaves to each
other. Number the nodes in this order. Two nodes joined by a link or in this way are an edge, and an edge is two arcs: up,
from its lower node to its higher one, and down. Zones have the lowest numbers, and nothing is joined for them.

What depends on the costs. The arc from a to b costs the least of the links that run along it and of the ways a, x, b by a
node x below both. Worked out from the lowest nodes to the highest, that is the least cost of all paths from a to b by
nodes below them. So one of the least-cost paths between two zones first goes up, from node to higher node, and then only
down, and two passes over the nodes find the least costs from a zone. From the lowest node to the highest, each offers its
label to the nodes it has an edge to above it; from the highest to the lowest, each takes the best offer of those nodes.
Every zone takes the same steps, so LANES zones are done together, in loops over a few numbers that lie side by side,
which the processor does several at a time.

The trips to each zone then go back along the arcs that gave the labels, in the same two passes backwards. They are added
up by arc over all zones, and last of all each arc, from the highest to the lowest, passes its trips on to its link or to
the two arcs it is made of. For a skim, the sums along each arc are worked out first, and then those along the paths.

Of paths that cost the same it takes the first it meets, in an order that only the network decides.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, NamedTuple

import numba
import numpy as np

from choicegraph.extend import positions

INF = np.inf
LANES = 32  # zones worked out together
BLOCK = 2  # a thread does this many times LANES zones before it hands over their sum


class _Net(NamedTuple):
    """The network, with the zones as nodes 0 .. zones - 1. Edges are numbered by their lower node, then by their higher
    one; edge e is arc 2 e up and arc 2 e + 1 down. `x_at[i]` to `x_at[i + 1]` are the places in x of what belongs to i."""

    zones: int
    up_at: np.ndarray  # node -> its edges to higher nodes
    low: np.ndarray  # edge -> its lower node
    high: np.ndarray
    down_at: np.ndarray  # node -> its edges to lower nodes, but for the zones
    down: np.ndarray
    link_at: np.ndarray  # arc -> the links that run along it
    link: np.ndarray


class _Arcs(NamedTuple):
    """What the arcs are at given costs."""

    cost: np.ndarray
    first: np.ndarray  # the two arcs that it is made of, or
    second: np.ndarray  # its link and -1 (both are -1 where no path goes)


class _Room(NamedTuple):
    """Where a thread works out LANES zones. Arrays by node and lane."""

    least: np.ndarray  # the labels: the least cost from the zone
    up: np.ndarray  # the arc that gave a node its label on the way up, or -1
    down: np.ndarray  # the arc that gave it a lower one on the way down, or -1
    held: np.ndarray  # the trips that have come back to the node, or a sum along the path to it
    starts: np.ndarray  # node -> whether a path from one of the zones may go up through it
    ends: np.ndarray  # node -> whether a path to a zone asked for may go down through it


# How the kernels are compiled: as in hyperpaths.py, which says why
_njit: Any = numba.njit  # its stubs lack some of these options
_entry = _njit(cache=True, nogil=True, error_model="numpy", _nrt=False, no_cfunc_wrapper=True)
_kernel = _njit(cache=True, nogil=True, error_model="numpy", _nrt=False, no_cfunc_wrapper=True, no_cpython_wrapper=True)


@_entry
def _weigh(net: _Net, cost: np.ndarray, edge_to: np.ndarray, arcs: _Arcs) -> None:
    """Work out `arcs` at the links' `cost`. `edge_to` is room for a number for each node."""
    up_at, down_at, least, first, second = net.up_at, net.down_at, arcs.cost, arcs.first, arcs.second
    for arc in range(len(least)):
        least[arc], first[arc], second[arc] = INF, -1, -1
        for i in range(net.link_at[arc], net.link_at[arc + 1]):
            c = cost[net.link[i]]
            if c < least[arc]:
                least[arc], first[arc] = c, net.link[i]
    for a in range(net.zones, len(up_at) - 1):  # the edges from a to each b above it
        for e in range(up_at[a], up_at[a + 1]):
            edge_to[net.high[e]] = e
        for i in range(down_at[a], down_at[a + 1]):
            xa = net.down[i]  # from each x below a, and on to each b that x has an edge to: then a has one to b too
            for xb in range(xa + 1, up_at[net.low[xa] + 1]):
                ab = edge_to[net.high[xb]]
                c = least[2 * xa + 1] + least[2 * xb]
                if c < least[2 * ab]:
                    least[2 * ab], first[2 * ab], second[2 * ab] = c, 2 * xa + 1, 2 * xb
                c = least[2 * xb + 1] + least[2 * xa]
                if c < least[2 * ab + 1]:
                    least[2 * ab + 1], first[2 * ab + 1], second[2 * ab + 1] = c, 2 * xb + 1, 2 * xa


@_kernel
def _mark(net: _Net, zone: int, marks: np.ndarray) -> None:
    """Mark the zone and every node that lies above it. From a node on, those are its lowest neighbour above it and the
    nodes above that one."""
    marks[zone] = True
    for e in range(net.up_at[zone], net.up_at[zone + 1]):
        v = net.high[e]
        while not marks[v]:
            marks[v] = True
            if net.up_at[v] < net.up_at[v + 1]:
                v = net.high[net.up_at[v]]


# The loops over lanes are written for LLVM to vectorise, as in hyperpaths.py
@_kernel
def _search(net: _Net, arcs: _Arcs, origins: np.ndarray, room: _Room) -> None:
    """The labels from the zones `origins`, one for each lane (-1 leaves a lane empty), at the nodes marked in `starts`
    and `ends`. Those at `ends` are the least costs."""
    up_at, high, cost, lanes = net.up_at, net.high, arcs.cost, len(origins)
    least, up, down, starts, ends = room.least, room.up, room.down, room.starts, room.ends
    for v in range(len(starts)):
        if starts[v] or ends[v]:
            for k in range(lanes):
                least[v, k], up[v, k], down[v, k] = INF, -1, -1
    for k in range(lanes):
        if origins[k] >= 0:
            least[origins[k], k] = 0.0
    for v in range(len(starts)):
        for e in range(up_at[v], up_at[v + 1] if starts[v] else 0):
            u, arc, c = high[e], 2 * e, cost[2 * e]
            for k in range(lanes if c < INF else 0):
                a, b = least[v, k] + c, least[u, k]
                up[u, k] = arc if a < b else up[u, k]
                least[u, k] = a if a < b else b
    for v in range(len(ends) - 1, -1, -1):
        for e in range(up_at[v], up_at[v + 1] if ends[v] else 0):
            u, arc, c = high[e], 2 * e + 1, cost[2 * e + 1]
            for k in range(lanes if c < INF else 0):
                a, b = least[u, k] + c, least[v, k]
                down[v, k] = arc if a < b else down[v, k]
                least[v, k] = a if a < b else b


@_entry
def _load(net: _Net, arcs: _Arcs, origins: np.ndarray, trips: np.ndarray, room: _Room, on_arc: np.ndarray) -> float:
    """Add the trips from the zones `origins` (rows of `trips`, zones x zones) to `on_arc`. Gives the trips that have no
    path."""
    starts, ends, held, lost, lanes = room.starts, room.ends, room.held, 0.0, len(origins)
    starts[:], ends[:] = False, False
    for k in range(lanes):
        if origins[k] >= 0:
            _mark(net, origins[k], starts)
            for d in range(net.zones):
                if trips[origins[k], d] != 0 and not ends[d]:
                    _mark(net, d, ends)
    _search(net, arcs, origins, room)
    for v in range(len(starts)):
        for k in range(lanes if starts[v] or ends[v] else 0):
            held[v, k] = 0.0
            if v < net.zones and origins[k] >= 0:
                if room.least[v, k] < INF:
                    held[v, k] = trips[origins[k], v]
                else:
                    lost += trips[origins[k], v]
    for v in range(len(ends)):
        for k in range(lanes if ends[v] else 0):
            t, arc = held[v, k], room.down[v, k]
            if t != 0 and arc >= 0:
                held[v, k] = 0.0  # it may hold trips again, on their way back from a node above
                held[net.high[arc >> 1], k] += t
                on_arc[arc] += t
    for v in range(len(starts) - 1, -1, -1):
        for k in range(lanes if starts[v] else 0):
            t, arc = held[v, k], room.up[v, k]
            if t != 0 and arc >= 0:
                held[net.low[arc >> 1], k] += t
                on_arc[arc] += t
    return lost


@_entry
def _unpack(arcs: _Arcs, on_arc: np.ndarray, volumes: np.ndarray) -> None:
    """Add the trips on the arcs to the links in `volumes`."""
    for arc in range(len(on_arc) - 1, -1, -1):  # an arc is made of arcs with a lower number
        t = on_arc[arc]
        if t != 0 and arcs.second[arc] < 0:
            volumes[arcs.first[arc]] += t
        elif t != 0:
            on_arc[arcs.first[arc]] += t
            on_arc[arcs.second[arc]] += t


@_entry
def _sum_arcs(arcs: _Arcs, values: np.ndarray, along: np.ndarray) -> None:
    """The sum of the links' `values` along each arc."""
    for arc in range(len(along)):
        if arcs.second[arc] >= 0:
            along[arc] = along[arcs.first[arc]] + along[arcs.second[arc]]
        else:
            along[arc] = values[arcs.first[arc]] if arcs.first[arc] >= 0 else INF


@_entry
def _skim(
    net: _Net, arcs: _Arcs, origins: np.ndarray, along: np.ndarray, least: np.ndarray, sums: np.ndarray, room: _Room
) -> None:
    """The rows `origins` of `least` (zones x zones) and of each of `sums`, whose values `along` has by arc."""
    starts, ends, held, lanes = room.starts, room.ends, room.held, len(origins)
    starts[:], ends[:] = False, False
    for k in range(lanes):
        if origins[k] >= 0:
            _mark(net, origins[k], starts)
    for d in range(net.zones):
        _mark(net, d, ends)
    _search(net, arcs, origins, room)
    for d in range(net.zones):
        for k in range(lanes):
            if origins[k] >= 0:
                least[origins[k], d] = room.least[d, k]
    for i in range(len(sums)):
        for v in range(len(starts)):
            for k in range(lanes if starts[v] else 0):
                arc = room.up[v, k]
                held[v, k] = held[net.low[arc >> 1], k] + along[i, arc] if arc >= 0 else 0.0
        for v in range(len(ends) - 1, -1, -1):
            for k in range(lanes if ends[v] else 0):
                arc = room.down[v, k]
                if arc >= 0:
                    held[v, k] = held[net.high[arc >> 1], k] + along[i, arc]
        for d in range(net.zones):
            for k in range(lanes):
                if origins[k] >= 0:
                    sums[i, origins[k], d] = held[d, k] if room.least[d, k] < INF else INF


class Paths:
    """The least-cost paths between the zones of a network, at any costs. Results do not depend on the number of threads,
    to the last bit: `cores` is how many to use at most. The arrays that they work in are kept for the next call."""

    def __init__(self, from_node: np.ndarray, to_node: np.ndarray, zones: np.ndarray) -> None:
        """from_node, to_node: the ends of each link. zones: the nodes where trips start and end, in the order of the
        matrices; one that no link names has no paths."""
        n_zones, n_links = len(zones), len(from_node)
        ids = np.append(zones, np.setdiff1d(np.append(from_node, to_node), zones))
        tail, head, link = positions(ids, from_node), positions(ids, to_node), np.arange(n_links)

        # a link from zone to zone goes by a node of its own: it leads there, and link n_links, which is free, leads on
        direct = np.flatnonzero((tail < n_zones) & (head < n_zones))
        middle = len(ids) + np.arange(len(direct))
        tail, head = np.append(tail, middle), np.append(head, head[direct])
        head[direct] = middle
        link = np.append(link, np.full(len(direct), n_links))
        n = len(ids) + len(direct)

        road = (tail >= n_zones) & (head >= n_zones)
        number, low, high = _hierarchy(n - n_zones, tail[road] - n_zones, head[road] - n_zones)
        number = np.append(np.arange(n_zones), number + n_zones)
        apart = tail != head  # a link back to its own node is on no path
        tail, head, link, road = number[tail[apart]], number[head[apart]], link[apart], road[apart]
        below, above = np.minimum(tail, head), np.maximum(tail, head)
        edges = np.unique(np.append((low + n_zones) * n + high + n_zones, (below * n + above)[~road]))
        low, high = np.divmod(edges, n)
        up_at = _group(low, n)[1]
        between_nodes = np.flatnonzero(low >= n_zones)
        down, down_at = _group(high[between_nodes], n)
        along, link_at = _group(2 * np.searchsorted(edges, below * n + above) + (tail > head), 2 * len(edges))
        self._net = _Net(n_zones, up_at, low, high, down_at, between_nodes[down], link_at, link[along])
        self._n_links = n_links
        # zones with their lowest neighbours side by side go up through much the same nodes
        self._near = np.argsort(np.append(high, 0)[up_at[:n_zones]], kind="stable")
        self._rooms: list[_Room] = []

    def load(
        self, classes: Sequence[tuple[np.ndarray, np.ndarray]], cores: int | None = None
    ) -> list[tuple[np.ndarray, float]]:
        """For each class, given its links' costs and its trips (zones x zones, from the rows to the columns): the volume
        of every link when all trips take a least-cost path, and how many trips there is no path for, which are on no
        link. Trips within a zone are on no link either. A number of trips below 0 counts against the
        links of its path. Classes loaded in one call share the threads better."""

        def prepare(cls: tuple[np.ndarray, np.ndarray]) -> tuple[_Arcs, np.ndarray, np.ndarray]:
            cost, trips = cls
            if trips.shape != (self._net.zones,) * 2:
                raise ValueError(f"the trips are {trips.shape}, for {self._net.zones} zones")
            return (
                self._weigh(cost),
                np.ascontiguousarray(trips, np.float64),
                self._blocks(np.asarray(trips.any(axis=1))),
            )

        def solve(job: tuple[int, np.ndarray]) -> tuple[np.ndarray, float]:
            arcs, trips, _ = ready[job[0]]
            on_arc, lost = np.zeros(len(arcs.cost)), 0.0
            with self._room() as room:
                for origins in job[1]:
                    lost += _load(self._net, arcs, origins, trips, room, on_arc)
            return on_arc, lost

        with _threads(cores) as pool:
            ready = list(pool.map(prepare, classes))
            jobs = [(i, zones) for i, (_, _, blocks) in enumerate(ready) for zones in blocks]
            on_arc, lost = np.zeros((len(ready), 2 * len(self._net.low))), [0.0] * len(ready)
            for (i, _), (some, stuck) in zip(jobs, pool.map(solve, jobs), strict=True):  # always in the same order
                on_arc[i] += some
                lost[i] += stuck
            volumes = np.zeros((len(ready), self._n_links + 1))
            list(pool.map(_unpack, [arcs for arcs, _, _ in ready], on_arc, volumes))
        return [(out[:-1], stuck) for out, stuck in zip(volumes, lost, strict=True)]

    def skim(
        self, cost: np.ndarray, values: dict[str, np.ndarray], cores: int | None = None
    ) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """The least cost between every two zones (from the rows to the columns) and each of `values`, a number for each
        link, added up along those paths. 0 within a zone; inf where there is no path."""
        arcs, n = self._weigh(cost), self._net.zones
        along = np.empty((len(values), len(arcs.cost)))
        for one, sums_of in zip(values.values(), along, strict=True):
            _sum_arcs(arcs, np.append(one, 0.0), sums_of)
        least, sums = np.empty((n, n)), np.empty((len(values), n, n))

        def solve(zones: np.ndarray) -> None:
            with self._room() as room:
                for origins in zones:
                    _skim(self._net, arcs, origins, along, least, sums, room)

        with _threads(cores) as pool:
            list(pool.map(solve, self._blocks(np.ones(n, bool))))
        return least, dict(zip(values, sums, strict=True))

    def _weigh(self, cost: np.ndarray) -> _Arcs:
        if not (cost >= 0).all():
            raise ValueError("a link must cost 0 or more; inf closes it")
        if len(cost) != self._n_links:
            raise ValueError(f"{len(cost)} costs for {self._n_links} links")
        n = 2 * len(self._net.low)
        arcs = _Arcs(np.empty(n), np.empty(n, np.int32), np.empty(n, np.int32))
        _weigh(self._net, np.append(cost, 0.0), np.empty(len(self._net.up_at), np.int64), arcs)
        return arcs

    def _blocks(self, wanted: np.ndarray) -> np.ndarray:
        """The zones that are `wanted`, those near each other together: blocks x BLOCK x LANES, filled up with -1."""
        zones = self._near[wanted[self._near]]
        return np.append(zones, np.full(-len(zones) % (BLOCK * LANES), -1)).reshape(-1, BLOCK, LANES)

    @contextmanager
    def _room(self) -> Iterator[_Room]:
        try:
            room = self._rooms.pop()
        except IndexError:
            n = len(self._net.up_at) - 1
            least, held = np.empty((n, LANES)), np.empty((n, LANES))
            up, down = np.empty((n, LANES), np.int64), np.empty((n, LANES), np.int64)
            room = _Room(least, up, down, held, np.zeros(n, bool), np.zeros(n, bool))
        yield room
        self._rooms.append(room)


def _threads(cores: int | None) -> ThreadPoolExecutor:
    """As many threads as this process may use, and no more than `cores`."""
    may = numba.get_num_threads()
    return ThreadPoolExecutor(min(cores or may, may))


def _hierarchy(n: int, tail: np.ndarray, head: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Take the nodes 0 .. n - 1 out one at a time (see the module). Gives each node's number, and the lower and the higher
    node of each edge, in those numbers."""
    near: list[set[int]] = [set() for _ in range(n)]
    for a, b in zip(tail.tolist(), head.tolist(), strict=True):
        near[a].add(b)
        near[b].add(a)
    for v in range(n):
        near[v].discard(v)
    turn = [-1] * n
    order: list[int] = []
    waiting = [(len(near[v]), v) for v in range(n)]
    heapq.heapify(waiting)
    while waiting:
        neighbours, v = heapq.heappop(waiting)
        if turn[v] >= 0 or neighbours != len(near[v]):  # out already, or it has other neighbours by now
            continue
        turn[v] = len(order)
        order.append(v)
        for u in near[v]:
            near[u] |= near[v]
            near[u] -= {u, v}
            heapq.heappush(waiting, (len(near[u]), u))

    # near[v] now holds v's neighbours above it. All but the lowest of them, its parent, are above the parent too, so a node
    # may go at any time before its parent: here the nodes under one parent get numbers side by side, as do their labels
    under: list[list[int]] = [[] for _ in range(n + 1)]
    for v in order:
        under[min(near[v], key=turn.__getitem__, default=n)].append(v)
    number, free, stack = np.empty(n, np.int64), n, under[n]
    while stack:
        v = stack.pop()
        free -= 1
        number[v] = free
        stack += under[v]
    low = np.repeat(np.arange(n), [len(s) for s in near])
    high = np.fromiter((u for s in near for u in s), np.int64, len(low))
    return number, number[low], number[high]


def _group(key: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """The rows in the order of `key` (numbers below n), and where each number's rows start in it, and one more."""
    return np.argsort(key, kind="stable"), np.append(0, np.cumsum(np.bincount(key, minlength=n)))
