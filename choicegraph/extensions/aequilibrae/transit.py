"""Transit assignment: a loop's transit trip matrices onto the lines, by optimal strategies
(Spiess and Florian, AequilibraE's hyperpaths).

    # models/transit_assign.yaml
    with:
      matrices: transit_trips            # the od_matrices step it loads
      periods: [AM, MD]                  # the periods of the matrices; a line runs in a period when
                                         #   its headway_<period> (minutes between vehicles) is above 0
      classes:                           # classes of the matrices
        local: {lines: [local]}          # the line types the class may ride; every type when left out
        rail: {lines: [local, heavy_rail]}
      walk:
        speed: 3                         # miles an hour
        access: 0.75                     # the farthest walk, in miles, from a zone to a stop and back
        transfer: 0.75                   # the farthest walk between two stops
      wait: 0.5                          # the share of the headway a rider waits on average
      buses: assigned                    # optional: buses on streets take the last road assignment's times
      cores: 4
      scale: 1                           # times the trips, for a run on a sample of households

The step reads two tables the project's inputs fill: transit_segments, one row for each piece of a
line between two nodes (line, type, seq, from_node, to_node, board, alight, minutes, headway_<period>),
and walk_links, where people walk (from_node, to_node, distance in miles). A zone is the node of
its number. A rider walks from the zone to a stop, boards, rides, gets off and walks on to another
line or to the zone: every trip boards at least once. A trip between zones that no line joins
within these walks is left out and counted.

The run folder's outputs/<package>/transit.parquet holds, for each piece of a line and period that the
line runs in, its minutes (and distance, when transit_segments has one) and the riders who board at its
first node, get off at its last, and ride it (load), in all and by class. `choicegraph compare` sums
boardings, passenger hours and passenger distance from it.
When the matrices have by: (core.tables.matrices), outputs/<package>/transit_users.parquet says who rides: a row for each piece,
period and value, with its boardings, load and `sampled`, about how many riders of the run the load stands for.
Transit times don't change with the riders (there is no crowding), so the step writes no skims: the road
assignment writes them, on the roads it found (roads.py, `transit:`; skim_transit below).

Where lines take longer at some times of day, a minutes_<period> column holds the piece's minutes in that period, in place of
minutes. A piece of a line whose road_link names a road link takes that link's time plus the piece's delay (a bus on a
street); the others keep their minutes.
"""

from __future__ import annotations

import json
import os
import warnings
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl

from choicegraph.extend import DataError, OdMatrices, SpecError, StepContext, positions

ON_KEY = "key_lines.npz"  # by period and class, the pairs of zones whose riders take the class's key lines alone, as bits (trips_on_a_road.py)
_SETTINGS = {"matrices", "periods", "classes", "walk", "cores"}
_DEFAULTS = {"wait": 0.5, "ride_share": 0.0, "key_within": 0.0}  # the settings that may be left out
_OPTIONAL = {*_DEFAULTS, "scale", "buses", "perceived"}
_WALK = {"speed", "access", "transfer"}
BATCH = 256  # walks worked out at a time: 256 x the walk network's nodes of distances
SEGMENT_COLUMNS = ["line", "type", "seq", "from_node", "to_node", "board", "alight", "minutes"]
WALK = ["access", "egress", "transfer"]  # the edges where riders walk
BOARD = ["board", "board again"]  # the edges where riders board: from a zone, and after changing lines


@dataclass
class Walks:
    """Walks in minutes: zone -> stop (access), stop -> zone (egress) and stop -> stop (transfer),
    each as (from, to, minutes) arrays of node numbers."""

    access: tuple[np.ndarray, np.ndarray, np.ndarray]
    egress: tuple[np.ndarray, np.ndarray, np.ndarray]
    transfer: tuple[np.ndarray, np.ndarray, np.ndarray]


def walks(
    links: pl.DataFrame,
    zones: np.ndarray,
    stops: np.ndarray,
    speed: float,
    access: float | np.ndarray,
    transfer: float,
) -> Walks:
    """The shortest walks along `links` (from_node, to_node, distance) from each zone to the stops
    within `access` miles (one distance, or one for each stop), back, and between stops within
    `transfer` miles (a stop to itself too)."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    nodes = np.unique(np.concatenate([links["from_node"].to_numpy(), links["to_node"].to_numpy(), zones, stops]))
    at = {int(n): i for i, n in enumerate(nodes)}
    links = links.group_by("from_node", "to_node").agg(pl.col("distance").min())  # csr_matrix adds up repeated pairs
    a = np.searchsorted(nodes, links["from_node"].to_numpy())
    b = np.searchsorted(nodes, links["to_node"].to_numpy())
    graph = csr_matrix((links["distance"].to_numpy().astype(np.float64) + 1e-9, (a, b)), shape=(len(nodes),) * 2)
    stop_at = np.searchsorted(nodes, stops)

    def near(sources: np.ndarray, limit, reverse: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        g = graph.T.tocsr() if reverse else graph
        each = np.broadcast_to(np.asarray(limit, np.float64), stops.shape)  # the farthest walk to each stop
        found = []
        for k in range(0, len(sources), BATCH):  # a batch's distances to every node at a time, not all sources'
            batch = sources[k : k + BATCH]
            d = dijkstra(g, indices=np.array([at[int(s)] for s in batch]), limit=float(each.max()))[:, stop_at]
            i, j = np.nonzero(d <= each)
            found.append((batch[i], stops[j], d[i, j] / speed * 60))
        if not found:
            return np.array([]), np.array([]), np.array([])
        f, t, m = (np.concatenate(x) for x in zip(*found, strict=True))
        return f, t, m

    out = near(zones, access, False)
    back = near(zones, access, True)
    across = near(stops, transfer, False)
    return Walks(out, (back[1], back[0], back[2]), across)


# an edge of the graph; piece: 0 for a walk, else the place of the line's piece among those that run
_EDGE = {
    "tail": pl.Int64,
    "head": pl.Int64,
    "minutes": pl.Float64,
    "freq": pl.Float64,
    "kind": pl.String,
    "segment_id": pl.Int64,
    "type": pl.String,
    "piece": pl.Int64,
}


@dataclass(frozen=True)
class Graph:
    """One period's hyperpath graph: its `edges`, from tail to head, with the type of the line of each piece (null on
    walks), the `zones` trips go between, and the node of the first zone's end (`dest_node`; the others follow in the
    zones' order)."""

    edges: pl.DataFrame
    dest_node: int
    zones: np.ndarray

    def usable(self, lines: list[str] | None) -> np.ndarray:
        """The edges for riders of the line types `lines` (every type when None or empty): the walks and those lines."""
        if not lines:
            return np.ones(self.edges.height, bool)
        kind, type_ = self.edges["kind"], self.edges["type"]
        return (kind.is_in(WALK) | type_.is_in(lines).fill_null(False)).to_numpy()


def transit_graph(segments: pl.DataFrame, period: str, walk: Walks, zones: np.ndarray, wait: float) -> Graph:
    """One period's graph: zone (its number) -> walk -> stop
    where riders board -> board -> the line at that stop -> ride -> the line at the next stop -> get
    off -> stop where riders get off -> walk -> zone (another number) or the next stop where riders board.
    Stops have three nodes (riders from a zone board at one, riders who changed lines at another, riders
    get off at the third), so that no trip walks from zone to zone without boarding and the first wait
    is told from the waits to change. Where riders get both on and off a line, those who arrive on it are
    at a node before the one where others board, so that no one boards without riding."""
    live = segments.filter(pl.col(f"headway_{period}") > 0).sort("line", "seq")
    starts, ends, m = live["from_node"].to_numpy(), live["to_node"].to_numpy(), live.height
    stops = np.unique(np.concatenate([walk.access[1], walk.egress[0], *walk.transfer[:2], starts, ends]))
    first, n = int(zones.max()) + 1, len(stops)
    dest_node = first + 3 * n  # + the zone's position: where trips end
    on_line = dest_node + len(zones)  # + the piece's position: the line at the piece's first node

    def waits(stop: np.ndarray) -> np.ndarray:  # where riders from a zone wait to board
        return first + np.searchsorted(stops, stop)

    def waits_again(stop: np.ndarray) -> np.ndarray:  # where riders who changed wait
        return waits(stop) + n

    def gets_off(stop: np.ndarray) -> np.ndarray:
        return waits(stop) + 2 * n

    def edges(kind: str, tail, head, minutes=0.0, freq=np.inf, segment_id=0, type=None, piece=0) -> pl.DataFrame:
        columns = (tail, head, minutes, freq, kind, segment_id, type, piece)
        return pl.DataFrame(dict(zip(_EDGE, columns, strict=True)), schema=_EDGE)

    here = on_line + np.arange(m)
    # the line at the piece's last node is the next piece's first, or a node of its own at the line's end and where riders
    # both get off and on (those who stay on go from it to the next piece's first)
    goes_on = (pl.col("line") == pl.col("line").shift(-1)) & (pl.col("seq") + 1 == pl.col("seq").shift(-1))
    off_and_on = (pl.col("alight") & pl.col("board").shift(-1)).fill_null(False)
    stays, joined = live.select(stays=goes_on & off_and_on, joined=goes_on & ~off_and_on).fill_null(False)
    there = np.where(joined.to_numpy(), here + 1, here + m)
    of = {"segment_id": live["segment_id"], "type": live["type"], "piece": np.arange(1, m + 1)}
    board, alight = live["board"], live["alight"]
    freq = 1.0 / (wait * live[f"headway_{period}"].to_numpy().astype(np.float64))
    every = pl.concat(
        [
            edges("access", walk.access[0], waits(walk.access[1]), walk.access[2]),
            edges("egress", gets_off(walk.egress[0]), dest_node + positions(zones, walk.egress[1]), walk.egress[2]),
            edges("transfer", gets_off(walk.transfer[0]), waits_again(walk.transfer[1]), walk.transfer[2]),
            edges("board", waits(starts), here, freq=freq, **of).filter(board),
            edges("board again", waits_again(starts), here, freq=freq, **of).filter(board),
            edges("ride", here, there, live["minutes"], **of),
            edges("alight", there, gets_off(ends), **of).filter(alight),
            edges("stay", there, here + 1, **of).filter(stays),
        ]
    ).sort("piece", maintain_order=True)  # the walks, then each piece's edges in the order above
    return Graph(every.drop("piece").with_columns(pl.int_range(1, pl.len() + 1).alias("link_id")), dest_node, zones)


@dataclass(frozen=True)
class Riding:
    """How a class rides: the line types it may use (`lines`, every type when None or empty) and how long its minutes
    feel (`perceived`, see with_perceived). Where fewer than `ride_share` boardings a rider are on its `key` line types,
    its riders take the key lines alone if those feel at most `key_within` minutes longer."""

    lines: list[str] | None = None
    perceived: dict[str, Any] = field(default_factory=dict)
    key: list[str] | None = None
    ride_share: float = 0.0
    key_within: float = 0.0


def riding(settings: dict, name: str) -> Riding:
    """How the settings say class `name` rides: its own perceived: is laid over the step's, ride factors by line type."""
    c = settings["classes"][name]
    base, own = settings.get("perceived") or {}, c.get("perceived") or {}
    perceived = {**base, **own, "ride": {**(base.get("ride") or {}), **(own.get("ride") or {})}}
    share, within = float(settings["ride_share"]), float(settings["key_within"])
    return Riding(c.get("lines"), perceived, c.get("key"), share, within)


def with_perceived(edges: pl.DataFrame, perceived: dict[str, Any]) -> pl.DataFrame:
    """The edges with the minutes a rider perceives on each (cost) and the frequencies that make waits feel
    as long as `perceived` says (pfreq). perceived: walk, wait (factors), ride ({line type: factor}) and
    transfer (minutes added to each boarding after the first); a factor left out is 1, and the penalty 0.
    Riders take the strategy that is shortest as perceived; skims measure the real minutes."""
    p = perceived
    ride = pl.lit(1.0)
    for kind, factor in (p.get("ride") or {}).items():
        ride = pl.when(pl.col("type") == kind).then(float(factor)).otherwise(ride)
    factor = (
        pl.when(pl.col("kind").is_in(WALK))
        .then(float(p.get("walk", 1)))
        .when(pl.col("kind") == "ride")
        .then(ride)
        .otherwise(1.0)
    )
    penalty = pl.when(pl.col("kind") == "board again").then(float(p.get("transfer", 0))).otherwise(0.0)
    return edges.with_columns(
        (pl.col("minutes") * factor + penalty).alias("cost"), (pl.col("freq") / float(p.get("wait", 1))).alias("pfreq")
    )


class _NoThread:
    """Stands in for the thread in which AequilibraE draws a progress bar beside each search."""

    def __init__(self, target: Any = None):
        pass

    def start(self) -> None:
        pass

    join = start


@contextmanager
def _at_once() -> Iterator[None]:
    """AequilibraE's searches without their progress thread. It sleeps half a second at a time and is waited for, so that a
    search of 20 milliseconds takes 500. Its bar is not seen in a run; what is lost is that Ctrl-C ends a search in the
    middle: it now ends the run after the search. Nothing in AequilibraE 2.0 turns the thread off."""
    from aequilibrae.utils.cython import bridge

    threads = bridge.threading
    bridge.threading = SimpleNamespace(Thread=_NoThread)
    try:
        yield
    finally:
        bridge.threading = threads


def _strategies(mine: pl.DataFrame, fields: dict, zones: np.ndarray, dest: np.ndarray, trips: np.ndarray, cores: int):
    """AequilibraE's optimal strategies on the edges `mine` for trips between `zones` (whose ends are the nodes
    `dest`): the riders on each edge (by link_id) and the skims of `fields` (edge columns).

    AequilibraE spreads the work over the cores itself, so callers find one class's strategies after another's: threads
    of Python's own were faster for a few zones, but each kept its own heap of freed memory, 2 to 3 GB more on the
    25-zone example. Its warnings about zones no line reaches are hushed: callers count those trips themselves."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing.transit_graph import TransitGraph
    from aequilibrae.transit.transit_assignment import TransitAssignment
    from aequilibrae.transit.transit_class import TransitClass

    order = np.argsort(zones)  # AequilibraE takes the zones in the order of their numbers
    zones, dest, trips = zones[order], dest[order], trips[np.ix_(order, order)]
    # AequilibraE leaves out a zone, as an origin and as a destination, when its node or its end is on no edge: two edges
    # for each zone that nobody can use, to its end from a node that nothing reaches and from it to a node with no way on
    n, link_id, head, tail = len(zones), *(mine[c].to_numpy() for c in ("link_id", "head", "tail"))
    beyond = 1 + max(int(nodes.max(initial=0)) for nodes in (dest, head, tail))
    network = pd.DataFrame(
        {
            "link_id": np.append(link_id, link_id.max(initial=0) + np.arange(1, 2 * n + 1)),
            "a_node": np.concatenate([head, dest, np.full(n, beyond)]),  # a_node is the head in a transit graph
            "b_node": np.concatenate([tail, np.full(n, beyond + 1), zones]),
            "direction": np.ones(mine.height + 2 * n, np.int8),
            "freq": np.append(mine["pfreq"].to_numpy(), np.full(2 * n, np.inf)),
            **{k: np.append(v, np.zeros(2 * n)) for k, v in fields.items()},
        }
    )
    z = zones.astype(np.int64)
    mapping = pd.DataFrame({"taz_id": z, "o_node_id": z, "d_node_id": dest})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        g = TransitGraph(
            network,
            centroids=z,
            time_field="trav_time",
            frequency_field="freq",
            od_node_mapping=mapping,
            skimming_fields=list(fields),
        )
        m = AequilibraeMatrix(index=z)
        m["trips"] = trips.astype(np.float64)
        cls = TransitClass(name="riders", matrix=m, graph=g)
        a = TransitAssignment()
        a.set_classes([cls])
        a.set_algorithm("os")
        a.set_cores(cores)
        with _at_once():
            a.execute(log_specification=False)
    skims = {k: np.asarray(cls.results.skims[k], np.float64) for k in fields}
    if (np.diff(order) < 0).any():  # in the order they were given in
        back = np.ix_(np.argsort(order), np.argsort(order))
        skims = {k: m[back] for k, m in skims.items()}
    return cls.results.get_load_results()["volume"], skims


def assign_class(
    graph: Graph, trips: np.ndarray, usable: np.ndarray, perceived: dict[str, Any], cores: int
) -> tuple[np.ndarray, float]:
    """Assign one class's trips (zones x zones, in the zones' order) on the edges `usable` allows: the riders on each
    edge of the graph, and the trips that found no way."""
    got = np.zeros(graph.edges.height)
    if trips.sum() <= 0:
        return got, 0.0
    # only the zones the class's trips start or end in: a hyperpath is worked out for each destination
    used = (trips.sum(axis=0) + trips.sum(axis=1)) > 0
    trips = trips[np.ix_(used, used)]
    mine = with_perceived(graph.edges.filter(pl.Series(usable)), perceived)
    fields = {"trav_time": mine["cost"].to_numpy(), "boards": mine["kind"].is_in(BOARD).cast(pl.Float64).to_numpy()}
    ends = graph.dest_node + np.flatnonzero(used)
    loads, skims = _strategies(mine, fields, graph.zones[used], ends, trips, cores)
    got[mine["link_id"].to_numpy() - 1] = loads.reindex(mine["link_id"].to_numpy()).fillna(0.0).to_numpy()
    boarded = skims["boards"]
    return got, float(trips[~(np.isfinite(boarded) & (boarded > 0))].sum())  # no way: no boarding


# the measures a class's skims: may name; "in_vehicle on TYPE, TYPE" is the time on those line types alone
MEASURES = {
    "total": "minutes from zone to zone: walks, waits and rides",
    "in_vehicle": "minutes on board",
    "wait": "minutes waiting: the first wait and the waits to change",
    "first_wait": "minutes waiting for the first line",
    "transfer_wait": "minutes waiting to change lines",
    "access": "minutes walking from the zone to the first stop",
    "egress": "minutes walking from the last stop to the zone",
    "transfer_walk": "minutes walking between stops to change lines",
    "boardings": "lines boarded",
}
ON = "in_vehicle on "


def on_types(measure: str) -> list[str] | None:
    """The line types of an "in_vehicle on light_rail, ferry" measure; None for any other measure."""
    if not measure.startswith(ON):
        return None
    return [t for t in measure[len(ON) :].replace(",", " ").split() if t]


def in_period(segments: pl.DataFrame, period: str) -> pl.DataFrame:
    """The pieces with the minutes that they take in a period, where the project says so: minutes_<period> in place of minutes."""
    own = f"minutes_{period}"
    return segments.with_columns(minutes=own) if own in segments.columns else segments


def with_road_times(segments: pl.DataFrame, link_id: np.ndarray, minutes: np.ndarray, where: str) -> pl.DataFrame:
    """The pieces with the minutes of a road's times: a piece whose road_link names a road takes that road's
    minutes plus its delay (the minutes a bus adds to a car's); the others keep their minutes."""
    if "road_link" not in segments.columns:
        return segments
    roads = pl.DataFrame({"road_link": np.asarray(link_id, np.int64), "_road": np.asarray(minutes, np.float64)})
    out = segments.join(roads, on="road_link", how="left", maintain_order="left")
    lost = out.filter(pl.col("road_link").is_not_null() & pl.col("_road").is_null())
    if lost.height:
        raise DataError(
            f"{where}: transit_segments: road_link names links the road network does not have, such as "
            f"{lost['road_link'].head(3).to_list()}"
        )
    delay = pl.col("delay").fill_null(0.0) if "delay" in out.columns else pl.lit(0.0)
    return out.with_columns(
        pl.when(pl.col("road_link").is_not_null())
        .then(pl.col("_road") + delay)
        .otherwise(pl.col("minutes"))
        .alias("minutes")
    ).drop("_road")


def transit_skims(
    graph: Graph, how: Riding, measures: list[str], cores: int = 1
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Each measure (MEASURES, or "in_vehicle on TYPES") between every two zones (in the zones' order) on the
    strategies of a class that rides as `how` says: the expected minutes or boardings over the lines a rider
    takes. 0 within a zone and between zones no line joins within the walks, as MTC's skims have. An
    "in_vehicle on" measure is 0 where fewer than `how.ride_share` boardings a rider are on those types: a strategy
    may wait for any of several lines, so a line type most riders never take still adds a little time on average,
    where one best path (MTC's skims) would add none.

    The second result is where (zones x zones) the riders take the class's key lines alone: there the skims are of the
    best strategy on those lines. MTC's skims take a mode's own lines where they come close, as its riders do."""
    usable = graph.usable(how.lines)
    best = _best_strategy(graph, how, usable, measures, cores)
    if not how.key:
        return best.measures, np.zeros_like(best.ok)
    alone = _best_strategy(graph, how, usable & graph.usable(how.key), measures, cores)
    near = alone.ok & (alone.felt <= best.felt + how.key_within)
    use = near & (best.key_boards < max(how.ride_share, 1e-9))
    return {m: np.where(use, alone.measures[m], best.measures[m]) for m in measures}, use


@dataclass(frozen=True)
class _Strategy:
    """The best strategies between every two zones: their measures, where there is one (ok), how long it feels (the
    perceived minutes, waits included; inf where there is none) and the boardings a rider makes on the key lines."""

    measures: dict[str, np.ndarray]
    ok: np.ndarray
    felt: np.ndarray
    key_boards: np.ndarray


def _best_strategy(graph: Graph, how: Riding, usable: np.ndarray, measures: list[str], cores: int) -> _Strategy:
    """transit_skims on the edges `usable` allows."""
    mine = with_perceived(graph.edges.filter(pl.Series(usable)), how.perceived)
    kind, minutes = mine["kind"], mine["minutes"].to_numpy()
    # the wait at a stop if every line the class may board there came: the shares of first and later waits
    combined = (
        mine.select(pl.when(pl.col("kind").is_in(BOARD)).then(pl.col("freq")).otherwise(0.0).sum().over("tail"))
        .to_series()
        .to_numpy()
    )
    wait = np.divide(1.0, combined, out=np.zeros_like(combined), where=combined > 0)
    fields = {
        "trav_time": mine["cost"].to_numpy(),  # its skim also counts the waits, as perceived
        "felt": mine["cost"].to_numpy(),  # the same, but with no waits
        "boards": kind.is_in(BOARD).cast(pl.Float64).to_numpy(),
        "ride": np.where(kind == "ride", minutes, 0.0),
        "acc": np.where(kind == "access", minutes, 0.0),
        "egr": np.where(kind == "egress", minutes, 0.0),
        "xwalk": np.where(kind == "transfer", minutes, 0.0),
        "w_first": np.where(kind == "board", wait, 0.0),
        "w_again": np.where(kind == "board again", wait, 0.0),
    }
    if how.key:
        on_key = kind.is_in(BOARD) & mine["type"].is_in(how.key).fill_null(False)
        fields["board_key"] = on_key.cast(pl.Float64).to_numpy()
    on = {m: ts for m in measures if (ts := on_types(m)) is not None}
    for i, ts in enumerate(on.values()):
        on_type = mine["type"].is_in(ts).fill_null(False)
        fields[f"ride_{i}"] = np.where((kind == "ride") & on_type, minutes, 0.0)
        fields[f"board_{i}"] = (kind.is_in(BOARD) & on_type).cast(pl.Float64).to_numpy()
    if not measures:  # only who takes which lines: each sum takes time to find
        fields = {k: v for k, v in fields.items() if k in ("trav_time", "boards", "board_key")}
    shape = (len(graph.zones),) * 2
    found = {m: np.zeros(shape) for m in measures}
    out = _Strategy(found, np.zeros(shape, bool), np.full(shape, np.inf), np.zeros(shape))
    # zones with a walk to a stop or from one (others have no skims)
    present = np.isin(graph.zones, mine["tail"].to_numpy())
    present |= np.isin(graph.dest_node + np.arange(len(graph.zones)), mine["head"].to_numpy())
    if not present.any():
        return out
    z, ends = graph.zones[present], graph.dest_node + np.flatnonzero(present)
    _, got = _strategies(mine, fields, z, ends, np.zeros((len(z), len(z))), cores)
    ok = np.isfinite(got["trav_time"]) & (got["boards"] > 0)
    np.fill_diagonal(ok, False)
    idx = np.ix_(present, present)
    out.ok[idx] = ok
    out.felt[idx] = np.where(ok, got["trav_time"], np.inf)
    if how.key:
        out.key_boards[idx] = np.where(ok, got["board_key"], 0.0)
    if not measures:
        return out
    walked = got["acc"] + got["egr"] + got["xwalk"]
    weight = float(how.perceived.get("wait", 1))
    waited = np.clip(got["trav_time"] - got["felt"], 0.0, None) / weight  # the time skim counts the waits too
    each = got["w_first"] + got["w_again"]
    # the first wait's share: exact when the lines a rider would take at each stop are all the class may board
    first = np.divide(got["w_first"], each, out=np.ones_like(each), where=each > 0)
    value = {
        "total": got["ride"] + walked + waited,
        "in_vehicle": got["ride"],
        "wait": waited,
        "first_wait": waited * first,
        "transfer_wait": waited * (1 - first),
        "access": got["acc"],
        "egress": got["egr"],
        "transfer_walk": got["xwalk"],
        "boardings": got["boards"],
    }
    for i, measure in enumerate(on):  # only where enough riders board those lines (ride_share)
        value[measure] = np.where(got[f"board_{i}"] >= how.ride_share, got[f"ride_{i}"], 0.0)
    for measure in measures:
        block = np.zeros_like(got["trav_time"])
        block[ok] = value[measure][ok]
        out.measures[measure][idx] = block
    return out


def needs_aequilibrae(where: str) -> None:
    """Get AequilibraE ready for a step, or say plainly that it is missing."""
    os.environ.setdefault("AEQ_SHOW_PROGRESS", "FALSE")  # its progress bars would fill a run's output
    try:
        import aequilibrae  # noqa: F401 - only to see that it is there
    except ImportError as e:
        raise DataError(
            f"{where} needs AequilibraE, which is not installed. To install it, run this in a terminal: "
            'pip install "choicegraph[aequilibrae]"'
        ) from e


def skim_zones(step: StepContext, where: str) -> np.ndarray:
    """The zones trips start and end in, in the order of the skims."""
    skims = step.world.current_skims()
    if skims is None:
        raise DataError(f"{where}: the project has no skims to take the zones from")
    return np.asarray(skims.whole.zone_ids)


def lines_and_walks(
    step: StepContext, where: str, periods, walk: dict, zones: np.ndarray
) -> tuple[pl.DataFrame, Walks]:
    """The transit_segments table, checked, and the walks between the zones and its stops."""
    segments = step.table("transit_segments")
    missing = sorted(set(SEGMENT_COLUMNS + [f"headway_{p}" for p in periods]) - set(segments.columns))
    if missing:
        raise DataError(f"{where}: transit_segments has no columns {missing}")
    if not segments.height:
        raise DataError(f"{where}: the transit_segments table is empty")
    links = step.table("walk_links")
    stops = np.unique(segments["from_node"].to_numpy().astype(np.int64))
    stops = np.union1d(stops, segments["to_node"].to_numpy().astype(np.int64))
    access = access_by_stop(segments, stops, float(walk["access"]), walk.get("access_by_type") or {})
    near = walks(links, zones, stops, float(walk["speed"]), access, float(walk["transfer"]))
    return segments, near


def access_by_stop(segments: pl.DataFrame, stops: np.ndarray, access: float, by_type: dict) -> np.ndarray:
    """The farthest walk to each of `stops` (sorted): `access` miles, or the most of `by_type`'s
    {line type: miles} for the types that stop there (as MTC walks up to 1.1 miles to a train)."""
    out = np.full(len(stops), access)
    if not by_type:
        return out
    ends = pl.concat(
        [
            segments.select(pl.col("from_node").alias("stop"), "type"),
            segments.select(pl.col("to_node").alias("stop"), "type"),
        ]
    )
    farther = (
        ends.with_columns(
            pl.col("type").replace_strict(by_type, default=access, return_dtype=pl.Float64).alias("miles")
        )
        .group_by("stop")
        .agg(pl.col("miles").max())
    )
    at = np.searchsorted(stops, farther["stop"].to_numpy().astype(np.int64))
    out[at] = np.maximum(out[at], farther["miles"].to_numpy())
    return out


def assigned_times(step: StepContext, where: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Each period's road times (link ids, minutes) from the links.parquet the package's road assignment
    (aequilibrae.assign) wrote last in the run folder's outputs."""
    path = step.outputs / "links.parquet"
    if not path.exists():
        raise DataError(
            f"{where}: buses: assigned takes the road times of the package's road assignment, but {path} "
            "is not there; run aequilibrae.assign before this step"
        )
    links = pl.read_parquet(path, columns=["link_id", "period", "time"])
    return {
        str(period): (part["link_id"].to_numpy(), part["time"].to_numpy())
        for (period,), part in links.partition_by("period", as_dict=True).items()
    }


def skim_transit(
    segments: pl.DataFrame, period: str, near: Walks, zones: np.ndarray, settings: dict, cores: int
) -> Iterator[tuple[str, dict[str, np.ndarray]]]:
    """Each class's skims in a period (settings: what check_skims returns), as (class, {measure: matrix}), one at a
    time so that each can be written before the next is found. `segments` have that period's minutes."""
    graph = transit_graph(segments, period, near, zones, float(settings["wait"]))
    for name, c in settings["classes"].items():
        yield name, transit_skims(graph, riding(settings, name), list(c["skims"]), cores)[0]


class Skimmed:
    """The minutes of the lines that this run's last skim version was made with, for a period to keep its skims.

    Skimming the lines takes most of a pass. Their skims change with the minutes of the buses on the roads alone, and those
    hardly change in the quiet periods and in a loop's later passes: `skim_again` is how many minutes a line may gain or lose
    first. The minutes are kept beside the skims, in their version's folder, and stay those that the skims were made with
    for as long as the skims are kept, so small changes can't add up. A checkpoint takes them along, so a run that carries on
    keeps what it would have kept. A scenario that starts from the skims of its base run makes its own first, as only the
    skims are linked into its folder, so that `compare` finds a change that is smaller than `skim_again`."""

    FILE = "lines.npz"

    def __init__(self, step: StepContext, settings: dict, lines: tuple[pl.DataFrame, Walks]):
        self._step, (segments, near) = step, lines
        settings = dict(settings)
        self._may_change = float(settings.pop("skim_again"))
        self._line = segments["line"].rank("dense").to_numpy() - 1
        mark = zlib.crc32(json.dumps(settings, sort_keys=True).encode())
        walked = [a for part in (near.access, near.egress, near.transfer) for a in part]
        for a in (segments.hash_rows().to_numpy(), *walked):
            mark = zlib.crc32(np.ascontiguousarray(a).data, mark)
        self._made_with = mark
        self._minutes: dict[str, np.ndarray] = {}
        self._last: dict[str, np.ndarray] = {}
        versions = step.world.skim_catalog.versions()
        if versions and (versions[-1].folder / self.FILE).exists():
            with np.load(versions[-1].folder / self.FILE) as f:
                if f["of"].tolist() == self._of(versions[-1].digest):
                    self._last = {k: f[k] for k in f.files if k != "of"}
                    self._skims = versions[-1].store

    def _of(self, skims: str) -> list[str]:
        """What the minutes belong to: the lines and settings, and the skims (their digest) that they lie beside."""
        return [str(self._made_with), skims]

    def keeps(self, timed: pl.DataFrame, period: str) -> bool:
        """Whether the last version's skims of the period are near enough for the lines with these minutes."""
        runs = (timed[f"headway_{period}"] > 0).to_numpy()
        now, was = np.where(runs, timed["minutes"].to_numpy(), 0.0), self._last.get(period)
        if was is None or np.bincount(self._line, np.abs(now - was)).max(initial=0.0) > self._may_change:
            self._minutes[period] = now
            return False
        self._minutes[period] = was
        return True

    def skim(self, name: str, period: str) -> np.ndarray:
        return np.asarray(self._skims.matrix(name, period))

    def save(self) -> None:
        """Keep the minutes beside the version that the step has just written."""
        written = self._step.world.skim_catalog.versions()[-1]
        np.savez(written.folder / self.FILE, of=self._of(written.digest), **self._minutes)  # type: ignore[arg-type]  # numpy's flags


def assign_transit(step: StepContext) -> None:
    """Assign the transit trip matrices a loop summed to the lines (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options
    needs_aequilibrae(where)
    zones = skim_zones(step, where).astype(np.int64)
    segments, near = lines_and_walks(step, where, opts["periods"], opts["walk"], zones)
    demand = step.matrices(opts["matrices"])
    strange = sorted({c for c, _ in demand.keys()} - set(opts["classes"]))
    if strange:
        raise DataError(f"{where}: the matrices hold classes {strange}, which classes: does not list")
    strange = sorted({p for _, p in demand.keys()} - set(opts["periods"]))
    if strange:
        raise DataError(f"{where}: the matrices hold trips in periods {strange}, which periods: does not list")
    road = assigned_times(step, where) if opts.get("buses") == "assigned" else {}

    def timed(period: str) -> pl.DataFrame:
        pieces = in_period(segments, period)
        if not road:
            return pieces
        if period not in road:
            raise DataError(f"{where}: buses: assigned, but the road assignment has no period {period}")
        return with_road_times(pieces, *road[period], where)

    scale, wait, cores = float(opts["scale"]), float(opts["wait"]), int(opts["cores"])
    out: list[pl.DataFrame] = []
    users: list[pl.DataFrame] = []
    on_key: dict[str, np.ndarray] = {}
    stranded: dict[str, float] = {}
    for period in opts["periods"]:
        pieces = timed(period)
        graph = transit_graph(pieces, period, near, zones, wait)
        riders: dict[str, np.ndarray] = {}
        groups: dict[tuple[str, str], np.ndarray] = {}
        for name in opts["classes"]:
            how = riding(opts, name)
            usable, whole = graph.usable(how.lines), demand.get((name, period))
            m = np.zeros((len(zones),) * 2) if whole is None else whole * scale
            alone = np.zeros_like(m, dtype=bool)
            if how.key and m.sum() > 0:  # riders take the key lines alone where the skims say they do
                alone = transit_skims(graph, how, [], cores)[1]
                on_key[f"{period} {name}"] = np.packbits(alone)
            riders[name], lost = _ride(graph, m, alone, usable, how, cores)
            stranded[name] = stranded.get(name, 0.0) + lost
            for by, its in demand.split(name, period).items():
                # a search for each zone where trips end: the group with the most of them is what the others leave
                left = riders[name]
                *few, most = sorted(its, key=lambda v: len(np.unique(its[v].cell % len(zones))))
                for value in few:
                    got = _ride(graph, demand.full(its[value]) * scale, alone, usable, how, cores)[0]
                    left = left - got
                    groups[by, value] = groups.get((by, value), 0.0) + got
                groups[by, most] = groups.get((by, most), 0.0) + np.maximum(left, 0.0)
        if groups:
            users.append(_users(graph.edges, groups, period, _rows_a_trip(demand, period) / scale))
        minutes = pieces.select("segment_id", "minutes")
        out.append(_by_segment(graph.edges, riders, period).join(minutes, on="segment_id", how="left"))
    first = ["segment_id", "line", "type", "period", "from_node", "to_node", "minutes"]
    first += ["distance"] if "distance" in segments.columns else []
    table = pl.concat(out).join(
        segments.select(c for c in first if c not in ("period", "minutes")), on="segment_id", how="left"
    )
    table = table.select(*first, pl.exclude(first))
    table.write_parquet(step.outputs / "transit.parquet")
    np.savez_compressed(step.outputs / ON_KEY, **on_key)  # type: ignore[arg-type]  # numpy types the keyword names as flags
    if users:
        pl.concat(users).write_parquet(step.outputs / "transit_users.parquet")
    lost = sum(stranded.values())
    if lost > 0:
        warnings.warn(
            f"{where}: {lost:,.0f} transit trips (scaled) are between zones no line joins within the walks "
            f"(by class: {', '.join(f'{k} {v:,.0f}' for k, v in stranded.items() if v)}); they ride nowhere",
            stacklevel=2,
        )
    if step.loop:
        step.report(boardings=float(table["boardings"].sum()))


def _ride(
    graph: Graph, trips: np.ndarray, alone: np.ndarray, usable: np.ndarray, how: Riding, cores: int
) -> tuple[np.ndarray, float]:
    """assign_class on the lines `usable` allows, or where `alone` says so on the class's key lines."""
    got, lost = assign_class(graph, trips * ~alone, usable, how.perceived, cores)
    if not how.key:
        return got, lost
    on_key, more = assign_class(graph, trips * alone, usable & graph.usable(how.key), how.perceived, cores)
    return got + on_key, lost + more


def _rows_a_trip(demand: OdMatrices, period: str) -> float:
    """How many rows of the run a trip of its matrices stands for in the period, before scale:."""
    trips = sum(c.trips.sum() for (_, when), c in demand.sparse.items() if when == period)
    return sum(n for (_, when), n in demand.rows.items() if when == period) / max(float(trips), 1e-9)


def _users(edges: pl.DataFrame, groups: dict[tuple[str, str], np.ndarray], period: str, sampled: float) -> pl.DataFrame:
    """Boardings and load of each group on each piece of a line, for the pieces that it rides."""
    named = {f"g{i}": group for i, group in enumerate(groups)}
    wide = _by_segment(edges, {k: groups[group] for k, group in named.items()}, period)
    out = []
    for k, (by, value) in named.items():
        of = wide.select(
            "segment_id",
            pl.lit(period).alias("period"),
            pl.lit(by).alias("by"),
            pl.lit(value).alias("value"),
            pl.col(f"boardings_{k}").cast(pl.Float32).alias("boardings"),
            pl.col(f"load_{k}").cast(pl.Float32).alias("load"),
            (pl.col(f"load_{k}") * sampled).cast(pl.Float32).alias("sampled"),
        )
        out.append(of.filter(pl.max_horizontal("boardings", "load") > 1e-6))
    return pl.concat(out)


def _by_segment(edges: pl.DataFrame, riders: dict[str, np.ndarray], period: str) -> pl.DataFrame:
    """Boardings, alightings and load on each piece of a line that runs in the period, in all and by class."""
    total = sum(riders.values(), np.zeros(edges.height))
    frame = edges.select("kind", "segment_id").with_columns(
        pl.Series("all", total), *(pl.Series(f"c_{k}", v) for k, v in riders.items())
    )
    cols = ["all"] + [f"c_{k}" for k in riders]
    frame = frame.with_columns(pl.col("kind").replace("board again", "board"))
    per = {
        kind: frame.filter(pl.col("kind") == kind).group_by("segment_id").agg(pl.col(c).sum() for c in cols)
        for kind in ("board", "alight", "ride")
    }
    names = {"board": "boardings", "alight": "alightings", "ride": "load"}
    out = per["ride"].select("segment_id")
    for kind, df in per.items():
        out = out.join(
            df.rename({c: names[kind] if c == "all" else f"{names[kind]}_{c[2:]}" for c in cols}),
            on="segment_id",
            how="left",
        )
    return out.with_columns(pl.exclude("segment_id").fill_null(0.0), pl.lit(period).alias("period")).sort("segment_id")


def check(where: str, opts: dict) -> dict:
    """transit_assign's settings, checked and complete."""
    missing, unknown = sorted(_SETTINGS - set(opts)), sorted(set(opts) - _SETTINGS - _OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: with: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    periods = opts["periods"]
    if not isinstance(periods, list) or not periods or not all(isinstance(p, str) for p in periods):
        raise SpecError(f"{where}: periods: lists the periods of the matrices, such as [AM, MD]")
    if "buses" in opts and opts["buses"] != "assigned":
        raise SpecError(f"{where}: buses: is `assigned` (the road times the road assignment found), or left out")
    if "scale" in opts and not (is_number(opts["scale"]) and opts["scale"] > 0):
        raise SpecError(f"{where}: scale: is a number above 0")
    return {"scale": 1.0, **_check_common(where, opts, skims=False)}


_SKIM_SETTINGS = {"classes", "walk"}
_SKIM_OPTIONAL = {*_DEFAULTS, "per_minute", "perceived", "skim_again"}


def check_skims(where: str, opts) -> dict:
    """The transit: settings of a road assignment, which skims the lines on the roads it assigned, checked and
    complete."""
    if not isinstance(opts, dict):
        raise SpecError(f"{where}: transit: is a mapping with classes:, walk: and wait:")
    missing, unknown = sorted(_SKIM_SETTINGS - set(opts)), sorted(set(opts) - _SKIM_SETTINGS - _SKIM_OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: transit: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    if "per_minute" in opts and not (is_number(opts["per_minute"]) and opts["per_minute"] > 0):
        raise SpecError(f"{where}: transit: per_minute: is a number above 0 (100 for MTC's hundredths of a minute)")
    if "skim_again" in opts and not (is_number(opts["skim_again"]) and opts["skim_again"] >= 0):
        raise SpecError(f"{where}: transit: skim_again: is minutes, 0 or more")
    return {"per_minute": 1.0, "skim_again": 0.0, **_check_common(f"{where} transit:", opts, skims=True)}


def _check_common(where: str, opts: dict, skims: bool) -> dict:
    walk = opts["walk"]
    shape = "{speed: 3, access: 0.75, transfer: 0.75}, each a number above 0"
    if not isinstance(walk, dict) or not _WALK <= set(walk) or set(walk) - _WALK - {"access_by_type"}:
        raise SpecError(f"{where}: walk: is {shape}, and may have access_by_type")
    if not all(is_number(walk[k]) and walk[k] > 0 for k in _WALK):
        raise SpecError(f"{where}: walk: is {shape}")
    farther = walk.get("access_by_type", {})
    if not isinstance(farther, dict) or not all(is_number(v) and v > 0 for v in farther.values()):
        raise SpecError(f"{where}: walk: access_by_type: maps line types to miles, such as {{heavy_rail: 1.1}}")
    if "wait" in opts and not (is_number(opts["wait"]) and opts["wait"] > 0):
        raise SpecError(f"{where}: wait: is a number above 0")
    if "ride_share" in opts and not (is_number(opts["ride_share"]) and 0 <= opts["ride_share"] <= 1):
        raise SpecError(f"{where}: ride_share: is a number from 0 to 1")
    if "key_within" in opts and not (is_number(opts["key_within"]) and opts["key_within"] >= 0):
        raise SpecError(f"{where}: key_within: is minutes, 0 or more")
    classes = opts["classes"]
    if not isinstance(classes, dict) or not classes:
        raise SpecError(f"{where}: classes: is a mapping with at least one entry")
    _check_perceived(where, opts.get("perceived"))
    for name, c in classes.items():
        if isinstance(c, dict):
            _check_perceived(f"{where} class {name}", c.get("perceived"))
    written: set[str] = set()
    for name, c in classes.items():
        if not isinstance(c, dict):
            raise SpecError(f"{where}: class {name} must be a mapping, such as {{lines: [local]}}")
        extra = sorted(set(c) - {"lines", "modes", "occupancy", "from", "where", "skims", "perceived", "key"})
        if extra:
            raise SpecError(f"{where}: class {name} has unknown keys {extra}")
        for setting in ("lines", "key"):
            types = c.get(setting)
            if types is not None and (not isinstance(types, list) or not all(isinstance(x, str) for x in types)):
                raise SpecError(f"{where}: class {name}: {setting}: lists line types, such as [local, heavy_rail]")
        if not skims:
            continue
        given = c.get("skims")
        if not isinstance(given, dict) or not given:
            raise SpecError(f"{where}: class {name} needs skims:, such as {{in_vehicle: WLK_LOC_WLK_TOTIVT}}")
        for measure, names in given.items():
            if measure not in MEASURES and not on_types(str(measure)):
                raise SpecError(
                    f"{where}: class {name}: skims: has no measure {measure!r}; the measures are "
                    f"{sorted(MEASURES)} and 'in_vehicle on TYPE, TYPE'"
                )
            names = skim_names(names)
            if not names:
                raise SpecError(f"{where}: class {name}: skims: {measure}: names a skim or a list of skims")
            twice = sorted(written & set(names))
            if twice:
                raise SpecError(f"{where}: two measures write the skims {twice}")
            written |= set(names)
    return {**_DEFAULTS, **opts}


def _check_perceived(where: str, p) -> None:
    if p is None:
        return
    shape = "{walk: 2, wait: 2, transfer: 20, ride: {local: 1.5}}"
    if not isinstance(p, dict) or set(p) - {"walk", "wait", "transfer", "ride"}:
        raise SpecError(f"{where}: perceived: is a mapping such as {shape}")
    for key in ("walk", "wait"):
        if key in p and not (is_number(p[key]) and p[key] > 0):
            raise SpecError(f"{where}: perceived: {key}: is a number above 0")
    if "transfer" in p and not (is_number(p["transfer"]) and p["transfer"] >= 0):
        raise SpecError(f"{where}: perceived: transfer: is minutes, 0 or more")
    ride = p.get("ride", {})
    if not isinstance(ride, dict) or not all(is_number(v) and v > 0 for v in ride.values()):
        raise SpecError(f"{where}: perceived: ride: maps line types to factors above 0, such as {{local: 1.5}}")


def skim_names(names) -> list[str]:
    """The skims a measure goes to: one name or a list of names."""
    if isinstance(names, str):
        return [names]
    if isinstance(names, list) and all(isinstance(n, str) for n in names):
        return list(names)
    return []


def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)
