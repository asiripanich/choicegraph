"""What the part Roads and transit of the Results screen asks: what each road and each piece of the transit network carries in a
run, and in another beside it, by period.

The numbers are core.dashboard.network's and the places core.diary.nodes', on the map that the other screens draw the zones on
(households.py). This module puts them together, leaves out the links that only join a zone to the roads, and finds the names.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import TYPE_CHECKING

import numpy as np

from ..errors import ChoicegraphError, SpecError
from .dashboard import Dashboard, plain_value
from .households import Households
from .workspace import shorter

if TYPE_CHECKING:
    import polars as pl

    from ..core.dashboard.network import Net, Users, Who
    from ..core.diary.nodes import Nodes

NAME = "name"  # the column of a link's or a line's name, in the file that fills its table
LINKS, SEGMENTS = ("links", "link_id"), ("transit_segments", "segment_id")  # the tables of the network, and their keys


class Roads:
    def __init__(self, dashboard: Dashboard, households: Households) -> None:
        self.dashboard, self.households = dashboard, households

    # ------------------------------------------------------------------ questions
    def view(self, base: str, run: str, anyway: bool) -> dict:
        """The network with what it carries in the base and in the run beside it (run: "" for the base alone). `nodes`, x and y,
        are on the map that `map` answers for the base; where the zones have no points they have one of their own (`own`).
        A run of other people is not shown unless it is asked for `anyway`, and `refused` says why."""
        from ..core.dashboard import network
        from ..core.saved.beside import OtherPeople

        refused = ""
        try:
            runs = self.dashboard.board.on_network(base, run, anyway)
        except OtherPeople as exc:
            refused, runs = exc.why, self.dashboard.board.on_network(base)
        found, words = network.side_by_side(runs), self.dashboard._words()
        out: dict = {
            "base": base,
            "run": "" if refused else run,
            "refused": refused,
            "periods": [{"name": p, "said": plain_value(words, p, p, "period")} for p in found.periods],
            "totals": found.totals,
            "why": "",
            "splits": self._splits(network.averages(runs)),
        }
        if found.roads is None and found.transit is None:
            return {**out, "why": f"{base} put no trips on roads or lines"}
        try:
            nodes = self._nodes(base)
        except (ChoicegraphError, OSError) as exc:
            return {**out, "why": shorter(str(exc), self.dashboard.workspace.root)}
        places = nodes.places
        zones, drawn = np.array(places.ids, dtype=np.int64), _Drawn(nodes)
        roads = None if found.roads is None else drawn.add(found.roads, zones)
        transit = None if found.transit is None else drawn.add(found.transit, np.empty(0, np.int64))
        if roads is not None:
            roads |= _named(self._file(*LINKS), roads["id"])
        if transit is not None:
            transit["types"] = {t: plain_value(words, t, t, "type") for t in dict.fromkeys(transit["type"])}
            transit["lines"] = self._lines(found.lines)
        own = None
        if places.x is None:
            own = {"unit": places.unit, "globe": None if isinstance(places.globe, str) else asdict(places.globe)}
        return {**out, "nodes": drawn.points(), "own": own, "roads": roads, "transit": transit, "lost": drawn.lost}

    def at(self, base: str, run: str, anyway: bool, what: str, of: str) -> dict:
        """One of them alone. what, of: `link` and its number, `piece` and FROM-TO-TYPE, or `line` and its name."""
        import polars as pl

        from ..core.dashboard import network

        runs, words = self.dashboard.board.on_network(base, run, anyway), self.dashboard._words()
        if what == "link":
            link = _number(of)
            who = network.who(runs, network.ROADS, pl.col("link_id") == link, "vehicles")
            return {"runs": network.road(runs, link), "who": who}
        if what == "piece":
            start, end, kind = _piece(of)
            names = self._line_names()
            lines = network.lines_at(runs, start, end, kind)
            here = (pl.col("from_node") == start) & (pl.col("to_node") == end) & (pl.col("type") == kind)
            return {
                "type": plain_value(words, kind, kind, "type"),
                "lines": [{"line": line, "name": names.get(line, line), "riders": by} for line, by in lines.items()],
                "who": network.who(runs, network.TRANSIT, here, "load"),
            }
        found = network.line(runs, of) if what == "line" else None
        if found is None:
            raise SpecError(f"there is no {what} {of!r} in {' or '.join(runs)}")
        return {
            "line": of,
            "name": self._line_names().get(of, of),
            "type": plain_value(words, found.kind, found.kind, "type"),
            "pieces": [f"{a}-{b}-{found.kind}" for a, b in found.ends],
            "boardings": found.boardings,
            "load": found.load,
            "who": network.who(runs, network.TRANSIT, pl.col("line") == of, "boardings"),
        }

    def who(self, base: str, run: str, anyway: bool, what: str, by: str, value: str) -> dict:
        """One group on all the roads (what: roads), or on the pieces of the lines and on whole lines (transit): in each run and
        period those that people of the run use, with the group's part, everybody's, and about how many sampled trips that is."""
        from ..core.dashboard import network

        if what not in (network.ROADS, network.TRANSIT):
            raise SpecError(f"what: is roads or transit, not {what[:40]!r}")
        found = network.group(self.dashboard.board.on_network(base, run, anyway), what, by, value)
        return {
            kind: {name: {p: _using(kind, u) for p, u in periods.items()} for name, periods in each.items()}
            for kind, each in found.items()
        }

    def _splits(self, averages: Mapping[str, Mapping[str, Who]]) -> dict:
        """How the trips on the roads and on the lines are split by who makes them, in words, with each group's share of all of
        it: roads or transit -> [{by, said, values: [{value, said, share: {run: {period: share}}}]}]."""
        words, columns = self.dashboard._words(), self._columns()
        out = {}
        for what, runs in averages.items():
            splits: dict[str, dict[str, dict]] = {}
            for run, bys in runs.items():
                for by, values in bys.items():
                    for value, share in values.items():
                        splits.setdefault(by, {}).setdefault(value, {})[run] = share
            out[what] = [
                {
                    "by": by,
                    "said": plain_value(words, by, by),
                    "values": [
                        {"value": v, "said": plain_value(words, v, v, columns.get(by, by), by), "share": shares}
                        for v, shares in _in_order(values)
                    ],
                }
                for by, values in splits.items()
            ]
        return out

    def _columns(self) -> dict[str, str]:
        """The column that each name in by: stands for, as the project is now."""
        now = self.dashboard.workspace.state().loaded
        steps = [] if now is None else [s for p in now.declarations.packages.values() for s in p.steps]
        return {name: str(column) for s in steps for name, column in (_by(s.options) or {}).items()}

    # ------------------------------------------------------------------ the map
    def _nodes(self, run: str) -> Nodes:
        """The nodes on the map of the run's zones; a run that keeps no tables has no zones, and a map of the network alone."""
        from ..core.diary import nodes
        from ..core.diary.places import Places

        try:
            places, given = self.households.ground(run)
        except ChoicegraphError:
            now = self.dashboard.workspace.state().loaded
            places, given = Places(), now.decl.zone_map if now is not None else None
        return nodes.onto(places, given)

    def _file(self, table: str, key: str) -> pl.DataFrame | None:
        """The file that fills this table, as the project is now."""
        from ..core.diary.places import input_rows

        now = self.dashboard.workspace.state().loaded
        return None if now is None else input_rows(now.decl, now.decl.options, table, key)

    def _lines(self, net: Net | None) -> dict:
        if net is None:
            return {"id": [], "name": [], "type": [], "runs": {}}
        ids, names = net.rows["line"].cast(str).to_list(), self._line_names()
        runs = {name: {m: _rounded(v, m) for m, v in each.items()} for name, each in net.values.items()}
        return {"id": ids, "name": [names.get(i, i) for i in ids], "type": net.rows["type"].to_list(), "runs": runs}

    def _line_names(self) -> dict[str, str]:
        rows = self._file(*SEGMENTS)
        if rows is None or not {"line", NAME} <= set(rows.columns):
            return {}
        return {str(line): str(name) for line, name in rows.select("line", NAME).unique("line").iter_rows() if name}


def _by(options: Mapping) -> dict | None:
    by = options.get("by")
    return by if isinstance(by, dict) else None


def _in_order(values: Mapping[str, dict]) -> list[tuple[str, dict]]:
    """Numbered groups by their number, others with the largest first."""
    if all(re.fullmatch(r"-?[0-9]+", v) for v in values):
        return sorted(values.items(), key=lambda at: int(at[0]))
    return sorted(values.items(), key=lambda at: -next(iter(at[1].values())).get("all", 0.0))


def _using(kind: str, users: Users) -> dict:
    ids = users.ids.rows()
    named = [str(i[0]) if kind != "pieces" else f"{i[0]}-{i[1]}-{i[2]}" for i in ids]
    # a tenth of a vehicle, as a group is often a small part of a small road
    numbers = {k: np.round(v, 1).tolist() for k, v in (("part", users.part), ("all", users.all))}
    return {"id": named, **numbers, "sampled": np.floor(users.sampled + 1e-6).astype(int).tolist()}


class _Drawn:
    """Which of the nodes are used, so that no others are sent."""

    def __init__(self, nodes: Nodes) -> None:
        self.nodes = nodes
        self._used: dict[int, int] = {}  # a node's place in `nodes` -> its place in what is sent
        self.lost = 0  # links and pieces with an end that the file does not have

    def add(self, net: Net, zones: np.ndarray) -> dict:
        """The links or pieces as columns, without those that end in one of these zones."""
        start, end = (net.rows[c].to_numpy() for c in ("from_node", "to_node"))
        roads = ~(np.isin(start, zones) | np.isin(end, zones))
        a, b = self.nodes.find(start), self.nodes.find(end)
        keep = roads & (a >= 0) & (b >= 0)
        self.lost += int((roads & ~keep).sum())
        ends = {"from": [self._place(i) for i in a[keep].tolist()], "to": [self._place(i) for i in b[keep].tolist()]}
        rows = net.rows.filter(keep)
        if "link_id" in rows.columns:
            what: dict = {"id": rows["link_id"].to_list()}
        else:
            what = {
                "id": [f"{a}-{b}-{t}" for a, b, t in rows.select("from_node", "to_node", "type").iter_rows()],
                "type": rows["type"].to_list(),
            }
        runs = {name: {m: _rounded(v[:, keep], m) for m, v in each.items()} for name, each in net.values.items()}
        return {**what, **ends, "runs": runs}

    def points(self) -> dict:
        at = np.fromiter(self._used, dtype=np.int64, count=len(self._used))
        return {
            "x": np.rint(self.nodes.x[at]).astype(int).tolist(),
            "y": np.rint(self.nodes.y[at]).astype(int).tolist(),
        }

    def _place(self, node: int) -> int:
        return self._used.setdefault(node, len(self._used))


def _rounded(values: np.ndarray, measure: str) -> list[list[float | None]]:
    """By period. Volumes and riders are whole numbers, and `full` is in percent with one decimal, cut and not rounded, so that no road below 90%
    counts as 90% full: far fewer letters to send."""
    if measure == "full":
        return [
            [None if v != v else v / 10 if v % 10 else int(v / 10) for v in row]
            for row in np.floor(values * 1000 + 1e-6).tolist()
        ]
    return [[None if v != v else int(v) for v in row] for row in np.rint(values).tolist()]


def _named(rows: pl.DataFrame | None, ids: Sequence[int]) -> dict:
    """The names of these links: `names`, and the place in it of each one's (-1: it has none). rows: of the file of links"""
    if rows is None or NAME not in rows.columns:
        return {"names": [], "name": []}
    said = dict(rows.select(LINKS[1], NAME).iter_rows())
    names: dict[str, int] = {}
    each = [names.setdefault(str(name), len(names)) if (name := said.get(i)) else -1 for i in ids]
    return {"names": list(names), "name": each}


# --------------------------------------------------------------------------- the routes
def ask(roads: Roads, route: str, query: Mapping[str, str]) -> dict | None:
    """The answer to GET /api/network, /api/network/at and /api/network/who; None for no such route."""
    asked = query.get("base", ""), query.get("run", ""), query.get("anyway") == "1"
    if route == "network":
        return roads.view(*asked)
    if route == "network/at":
        return roads.at(*asked, query.get("what", ""), query.get("of", ""))
    if route == "network/who":
        return roads.who(*asked, query.get("what", ""), query.get("by", ""), query.get("value", ""))
    return None


def _number(text: str) -> int:
    if not re.fullmatch(r"-?[0-9]{1,18}", text):
        raise SpecError(f"a link has a whole number, not {text[:40]!r}")
    return int(text)


def _piece(text: str) -> tuple[int, int, str]:
    found = re.fullmatch(r"([0-9]{1,18})-([0-9]{1,18})-(.*)", text)
    if found is None:
        raise SpecError(f"a piece of a line is FROM-TO-TYPE, not {text[:40]!r}")
    return int(found[1]), int(found[2]), found[3]
