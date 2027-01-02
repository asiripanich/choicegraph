"""The roads that the drivers between two zones took in a run: asked by the app, which draws somebody's car trips on them.

The assignment keeps no path of a trip. A share of all drivers between two zones took the paths that were cheapest at the times of each
of its loads (paths.npz, warm_start.py). So their paths are found again at these times, each with its share, and nothing says which of them a
given driver took.

A path is searched from link to link and not from node to node, so that turns that take time or are banned count as they do in the
assignment. AequilibraE answers for every pair of zones at once, and this for one in some milliseconds, with nothing that an app which
only looks at a run may lack: neither AequilibraE nor SciPy, as in a browser tab.
"""

from __future__ import annotations

from heapq import heappop, heappush

import numpy as np

from choicegraph.extend import StepContext

from .roads import RoadClass, Roads, links_of
from .transit import skim_zones
from .volumes_by_user import _left

NETS = 12  # classes and periods whose roads are kept for the next trip
PAIRS = 5000  # answers that are kept


class Ways:
    def __init__(self, step: StepContext) -> None:
        where = f"{step.package.name}.{step.step.label}"
        self._step, self._links = step, links_of(step, where)
        self._ids = self._links.table["link_id"].to_numpy()
        self._loads, _ = _left(step.outputs, self._ids, where)
        self._zones = skim_zones(step, where)
        self._place = {int(zone): at for at, zone in enumerate(self._zones)}
        self._nets: dict[tuple[str, str], _Net] = {}
        self._found: dict[tuple, list[tuple[list[int], float]]] = {}

    def split(self, cls: str, period: str, origin: int, destination: int) -> list[tuple[list[int], float]]:
        """The paths that the drivers of a class took between two zones, the most used first: the link_id of each road in turn, and the
        share of the drivers. Empty where there are none. The shares are of the loads that were kept, which hold nearly all drivers."""
        asked = cls, period, origin, destination
        if asked not in self._found:
            if len(self._found) >= PAIRS:
                self._found.clear()
            self._found[asked] = self._split(*asked)
        return self._found[asked]

    def _split(self, cls: str, period: str, origin: int, destination: int) -> list[tuple[list[int], float]]:
        o, d, net = self._place.get(origin), self._place.get(destination), self._net(cls, period)
        if net is None or o is None or d is None or o == d:
            return []
        shares: dict[tuple[int, ...], float] = {}
        for time, share in zip(self._loads[f"time {period}"], self._loads[f"share {period}"].tolist(), strict=True):
            path = net.path(time, o, d)
            if path is not None:
                shares[path] = shares.get(path, 0.0) + share
        whole = sum(shares.values())
        return [
            (self._ids[list(path)].tolist(), share / whole)
            for path, share in sorted(shares.items(), key=lambda p: -p[1])
        ]

    def _net(self, cls: str, period: str) -> _Net | None:
        """The roads of a class in a period; None where the run assigned no trips in it."""
        if f"time {period}" not in self._loads:
            return None
        if (cls, period) not in self._nets:
            if len(self._nets) >= NETS:
                self._nets.clear()
            roads = self._links.roads(self._zones, period)
            its = next(c for c in self._links.classes(self._step, period, None, 0) if c.name == cls)
            self._nets[cls, period] = _Net(roads, its)
        return self._nets[cls, period]


class _Net:
    """What may follow what: a point of the graph is a link, or a zone, which every link out of it may follow. No path leads
    through a zone."""

    def __init__(self, roads: Roads, cls: RoadClass) -> None:
        self._links, self._cost, turns = len(roads.from_node), cls.cost, roads.turns
        nodes = np.unique(np.concatenate([roads.from_node, roads.to_node, roads.zones]))
        tail, head, zones = (np.searchsorted(nodes, x) for x in (roads.from_node, roads.to_node, roads.zones))
        opened = np.flatnonzero(~cls.closed)
        by_tail = opened[np.argsort(tail[opened], kind="stable")]
        through = np.ones(len(nodes), bool)
        through[zones] = False

        def followed_by(at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            """For each of these nodes the links out of it: which of the nodes, and which link."""
            first, last = (np.searchsorted(tail[by_tail], at, side=side) for side in ("left", "right"))
            n = last - first
            which = np.repeat(np.arange(len(at)), n)
            return which, by_tail[np.repeat(first - np.cumsum(n) + n, n) + np.arange(n.sum())]

        come = opened[through[head[opened]]]
        at, after = followed_by(head[come])
        before = come[at]
        minutes = np.where(tail[before] == head[after], np.nan, 0.0)  # nobody turns back
        if turns is not None and len(turns.minutes):
            # a turn's place among those of the table, by its three nodes; what has none takes no time
            key = lambda a, b, c: (a.astype(np.int64) * len(nodes) + b) * len(nodes) + c
            ways = key(*(np.searchsorted(nodes, x) for x in (turns.from_node, turns.via_node, turns.to_node)))
            order = np.argsort(ways)
            mine = key(tail[before], head[before], head[after])
            found = np.minimum(np.searchsorted(ways[order], mine), len(ways) - 1)
            has = ways[order][found] == mine
            minutes[has] = turns.minutes[order][found][has]
        may = ~np.isnan(minutes)
        zone, out = followed_by(zones)
        before, after = np.concatenate([before[may], self._links + zone]), np.concatenate([after[may], out])
        minutes, size = np.concatenate([minutes[may], np.zeros(len(out))]), self._links + len(zones)
        order = np.argsort(before, kind="stable")
        self._after, self._minutes = after[order], minutes[order]
        # what follows a point: its part of `_after`, between two of these numbers
        self._from = np.searchsorted(before[order], np.arange(size + 1)).tolist()
        self._next = self._after.tolist()
        self._opened, self._head, self._zones = opened, head[opened], zones

    def path(self, time: np.ndarray, origin: int, destination: int) -> tuple[int, ...] | None:
        """The places of the links on the cheapest path at these times, between two zones by their places."""
        cost = (np.maximum(time + self._cost, 0.0)[self._after] + self._minutes).tolist()
        ends = set(self._opened[self._head == self._zones[destination]].tolist())
        start = self._links + origin
        far, came, done, near = {start: 0.0}, {start: start}, set(), [(0.0, start)]
        while near:
            so_far, at = heappop(near)
            if at in done:
                continue
            done.add(at)
            if at in ends:
                way = [at]
                while (at := came[at]) != start:
                    way.append(at)
                return tuple(way[::-1])
            for k in range(self._from[at], self._from[at + 1]):
                link, then = self._next[k], so_far + cost[k]
                if then < far.get(link, np.inf):
                    far[link], came[link] = then, at
                    heappush(near, (then, link))
        return None
