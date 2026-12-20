"""Transit assignment: a loop's transit trip matrices onto the lines, by optimal strategies
(Spiess and Florian, AequilibraE's hyperpaths).

    - use: aequilibrae.transit_assign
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
Transit times don't change with the riders (there is no crowding), so the step writes no skims: the road
assignment writes them, on the roads it found (roads.py, `transit:`; skim_transit below).

A piece of a line whose road_link names a road link takes that link's time plus the piece's delay (a bus on a
street); the others keep their minutes.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
import warnings
from dataclasses import dataclass
from functools import partial
from typing import Any

import numpy as np
import polars as pl

from choicegraph.core.layout import Layout
from choicegraph.core.step_context import StepContext
from choicegraph.data import DataError
from choicegraph.spec import SpecError

_SETTINGS = {"matrices", "periods", "classes", "walk", "cores"}
_OPTIONAL = {"wait", "scale", "buses", "perceived", "ride_share", "key_within"}
_WALK = {"speed", "access", "transfer"}
BATCH = 256  # walks worked out at a time: 256 x the walk network's nodes of distances
SEGMENT_COLUMNS = ["line", "type", "seq", "from_node", "to_node", "board", "alight", "minutes"]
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


def graph_edges(
    segments: pl.DataFrame, period: str, walk: Walks, zones: np.ndarray, wait: float
) -> tuple[pl.DataFrame, int]:
    """The edges of one period's hyperpath graph, from tail to head: zone (its number) -> walk -> stop
    where riders board -> board -> the line at that stop -> ride -> the line at the next stop -> get
    off -> stop where riders get off -> walk -> zone (another number) or the next stop where riders board.
    Stops have three nodes (riders from a zone board at one, riders who changed lines at another, riders
    get off at the third), so that no trip walks from zone to zone without boarding and the first wait
    is told from the waits to change. Also returns the node of the first zone's end (the others follow
    in the zones' order)."""
    live = segments.filter(pl.col(f"headway_{period}") > 0).sort("line", "seq")
    stops = np.unique(np.concatenate([walk.access[1], walk.egress[0], walk.transfer[0], walk.transfer[1]]))
    stops = np.union1d(stops, np.concatenate([live["from_node"].to_numpy(), live["to_node"].to_numpy()]))
    first = int(zones.max()) + 1
    n = len(stops)
    board_node = {int(s): first + i for i, s in enumerate(stops)}  # where riders from a zone wait to board
    again_node = {int(s): first + n + i for i, s in enumerate(stops)}  # where riders who changed wait
    off_node = {int(s): first + 2 * n + i for i, s in enumerate(stops)}  # where riders get off
    dest_node = first + 3 * n  # + the zone's position: where trips end
    on_line = dest_node + len(zones)  # + the piece's position: the line at the piece's first node
    rows: list[tuple] = []  # tail, head, minutes, frequency, kind, segment_id

    def add(tails, heads, minutes, freq, kind, seg):
        rows.extend(zip(tails, heads, minutes, freq, [kind] * len(tails), seg, strict=True))

    zpos = {int(z): i for i, z in enumerate(zones)}
    nz = len(walk.access[0])
    add(walk.access[0], [board_node[int(s)] for s in walk.access[1]], walk.access[2], [np.inf] * nz, "access", [0] * nz)
    ne = len(walk.egress[0])
    add(
        [off_node[int(s)] for s in walk.egress[0]],
        [dest_node + zpos[int(z)] for z in walk.egress[1]],
        walk.egress[2],
        [np.inf] * ne,
        "egress",
        [0] * ne,
    )
    nt = len(walk.transfer[0])
    add(
        [off_node[int(s)] for s in walk.transfer[0]],
        [again_node[int(s)] for s in walk.transfer[1]],
        walk.transfer[2],
        [np.inf] * nt,
        "transfer",
        [0] * nt,
    )
    seg_ids = live["segment_id"].to_numpy()
    lines, seqs = live["line"].to_numpy(), live["seq"].to_numpy()
    starts = live["from_node"].to_numpy()
    ends = live["to_node"].to_numpy()
    minutes = live["minutes"].to_numpy().astype(np.float64)
    board, alight = live["board"].to_numpy(), live["alight"].to_numpy()
    freq = 1.0 / (wait * live[f"headway_{period}"].to_numpy().astype(np.float64))
    for k in range(live.height):
        here = on_line + k
        # the line at the piece's last node is the next piece's first, or a node of its own at the line's end
        last = k + 1 == live.height or lines[k + 1] != lines[k] or seqs[k + 1] != seqs[k] + 1
        there = on_line + live.height + k if last else on_line + k + 1
        if board[k]:
            rows.append((board_node[int(starts[k])], here, 0.0, freq[k], "board", int(seg_ids[k])))
            rows.append((again_node[int(starts[k])], here, 0.0, freq[k], "board again", int(seg_ids[k])))
        rows.append((here, there, minutes[k], np.inf, "ride", int(seg_ids[k])))
        if alight[k]:
            rows.append((there, off_node[int(ends[k])], 0.0, np.inf, "alight", int(seg_ids[k])))
    edges = pl.DataFrame(
        rows,
        schema={
            "tail": pl.Int64,
            "head": pl.Int64,
            "minutes": pl.Float64,
            "freq": pl.Float64,
            "kind": pl.String,
            "segment_id": pl.Int64,
        },
        orient="row",
    )
    return edges.with_columns(pl.int_range(1, pl.len() + 1).alias("link_id")), dest_node


@dataclass
class Loads:
    """Riders on each edge of a period's graph, by class, and the trips that found no way."""

    edges: pl.DataFrame
    riders: dict[str, np.ndarray]
    stranded: dict[str, float]


def with_perceived(edges: pl.DataFrame, perceived: dict | None) -> pl.DataFrame:
    """The edges with the minutes a rider perceives on each (cost) and the frequencies that make waits feel
    as long as `perceived` says (pfreq). perceived: walk, wait (factors), ride ({line type: factor}) and
    transfer (minutes added to each boarding after the first); every factor 1 and no penalty when left out.
    Riders take the strategy that is shortest as perceived; skims measure the real minutes."""
    p = perceived or {}
    ride = pl.lit(1.0)
    for kind, factor in (p.get("ride") or {}).items():
        ride = pl.when(pl.col("type") == kind).then(float(factor)).otherwise(ride)
    factor = (
        pl.when(pl.col("kind").is_in(["access", "egress", "transfer"]))
        .then(float(p.get("walk", 1)))
        .when(pl.col("kind") == "ride")
        .then(ride)
        .otherwise(1.0)
    )
    penalty = pl.when(pl.col("kind") == "board again").then(float(p.get("transfer", 0))).otherwise(0.0)
    return edges.with_columns(
        (pl.col("minutes") * factor + penalty).alias("cost"), (pl.col("freq") / float(p.get("wait", 1))).alias("pfreq")
    )


def _strategies(mine: pl.DataFrame, fields: dict, zones: np.ndarray, dest: np.ndarray, trips: np.ndarray, cores: int):
    """AequilibraE's optimal strategies on the edges `mine` for trips between `zones` (whose ends are the nodes
    `dest`): the riders on each edge (by link_id) and the skims of `fields` (edge columns)."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing.transit_graph import TransitGraph
    from aequilibrae.transit.transit_assignment import TransitAssignment
    from aequilibrae.transit.transit_class import TransitClass

    network = pd.DataFrame(
        {
            "link_id": mine["link_id"].to_numpy(),
            "a_node": mine["head"].to_numpy(),  # AequilibraE's transit graph: a_node is the head
            "b_node": mine["tail"].to_numpy(),
            "direction": np.ones(mine.height, np.int8),
            "freq": mine["pfreq"].to_numpy(),
            **fields,
        }
    )
    z = zones.astype(np.int64)
    mapping = pd.DataFrame({"taz_id": z, "o_node_id": z, "d_node_id": dest})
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
    a.execute(log_specification=False)
    skims = {k: np.asarray(cls.results.skims[k], np.float64) for k in fields}
    return cls.results.get_load_results()["volume"], skims


def run_each(jobs: dict, cores: int) -> Iterator[tuple]:
    """Run each job (a function of the cores it may use), one after another, giving (key, result) as each
    is done: AequilibraE spreads each over the cores itself. (Jobs on threads of Python's own were faster
    for a few zones, but each thread kept its own heap of freed memory: 2 to 3 GB more on the 25-zone
    example.) Its warnings about zones no line reaches are hushed: callers count those trips themselves."""
    for key, job in jobs.items():
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            done = job(cores)
        yield key, done


def run_all(jobs: dict, cores: int) -> dict:
    """run_each's results, by key."""
    return dict(run_each(jobs, cores))


def optimal_strategies(edges: pl.DataFrame, dest_node: int, zones: np.ndarray, demand: dict, cores: int) -> Loads:
    """Assign each class's trips (zones x zones, in `zones`' order) on the edges its lines allow.
    `demand` maps a class to (trips, a mask of the edges it may use[, how it perceives times: with_perceived])."""
    jobs = {
        name: _assign_job(edges, dest_node, zones, how[0], how[1], how[2] if len(how) > 2 else None)
        for name, how in demand.items()
    }
    done = run_all({k: v for k, v in jobs.items() if v is not None}, cores)
    riders, stranded = {}, {}
    for name in demand:
        riders[name], stranded[name] = done.get(name, (np.zeros(edges.height), 0.0))
    return Loads(edges, riders, stranded)


def _assign_job(
    edges: pl.DataFrame,
    dest_node: int,
    zones: np.ndarray,
    trips: np.ndarray,
    usable: np.ndarray,
    perceived: dict | None = None,
):
    """A job for run_all that assigns one class's trips: (riders on each edge, trips that found no way)."""
    if trips.sum() <= 0:
        return None
    # only the zones the class's trips start or end in: a hyperpath is worked out for each destination
    used = (trips.sum(axis=0) + trips.sum(axis=1)) > 0
    trips = trips[np.ix_(used, used)]
    mine = with_perceived(edges.filter(pl.Series(usable)), perceived)
    fields = {"trav_time": mine["cost"].to_numpy(), "boards": mine["kind"].is_in(BOARD).cast(pl.Float64).to_numpy()}

    def job(cores: int):
        loads, skims = _strategies(mine, fields, zones[used], dest_node + np.flatnonzero(used), trips, cores)
        got = np.zeros(edges.height)
        got[mine["link_id"].to_numpy() - 1] = loads.reindex(mine["link_id"].to_numpy()).fillna(0.0).to_numpy()
        boarded = skims["boards"]
        return got, float(trips[~(np.isfinite(boarded) & (boarded > 0))].sum())  # no way: no boarding

    return job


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


def typed(edges: pl.DataFrame, segments: pl.DataFrame) -> pl.DataFrame:
    """The edges with the type of the line of each piece (null on walks)."""
    return edges.join(segments.select("segment_id", "type"), on="segment_id", how="left", maintain_order="left")


def usable_by(edges: pl.DataFrame, lines: list[str] | None) -> np.ndarray:
    """Which edges of typed() edges a class that rides `lines` (every type when None or empty) may use."""
    if not lines:
        return np.ones(edges.height, bool)
    return (
        edges["kind"].is_in(["access", "egress", "transfer"]) | edges["type"].is_in(lines).fill_null(False)
    ).to_numpy()


def transit_skims(
    edges: pl.DataFrame,
    dest_node: int,
    zones: np.ndarray,
    usable: np.ndarray,
    measures: list[str],
    ride_share: float = 0.0,
    perceived: dict | None = None,
    cores: int = 1,
    key: list[str] | None = None,
    key_within: float = 0.0,
) -> dict[str, np.ndarray]:
    """Each measure (MEASURES, or "in_vehicle on TYPES") between every two zones (in `zones`' order) on
    the strategies of the edges `usable` allows (edges with the type of each piece's line, typed()): the
    expected minutes or boardings over the lines a rider takes. 0 within a zone and between zones no line
    joins within the walks, as MTC's skims have. An "in_vehicle on" measure is 0 where fewer than
    `ride_share` boardings a rider are on those types: a strategy may wait for any of several lines, so a
    line type most riders never take still adds a little time on average, where one best path (MTC's
    skims) would add none.

    With `key` (the class's own line types), where too few riders board them, the skims are of the
    best strategy on the key lines alone if it feels at most `key_within` minutes longer: MTC's skims
    take a mode's own lines where they come close, as its riders do."""
    best = _one_strategy(edges, dest_node, zones, usable, measures, ride_share, perceived, cores, key)
    if not key:
        return best["value"]
    alone = _one_strategy(
        edges, dest_node, zones, usable & on_key_lines(edges, key), measures, ride_share, perceived, cores, key
    )
    near = alone["ok"] & (alone["felt"] <= best["felt"] + key_within)
    use = near & (best["key_boards"] < max(ride_share, 1e-9))  # the key lines alone, where the best misses them
    return {m: np.where(use, alone["value"][m], best["value"][m]) for m in measures}


def on_key_lines(edges: pl.DataFrame, key: list[str]) -> np.ndarray:
    """The walks and the pieces of the `key` line types among typed() edges."""
    return (
        edges["kind"].is_in(["access", "egress", "transfer"]) | edges["type"].is_in(key).fill_null(False)
    ).to_numpy()


def key_pairs(
    edges: pl.DataFrame,
    dest_node: int,
    zones: np.ndarray,
    usable: np.ndarray,
    key: list[str],
    ride_share: float,
    key_within: float,
    perceived: dict | None,
    cores: int,
) -> np.ndarray:
    """Where (zones x zones) a class's riders take its key lines alone, as transit_skims skims them."""
    best = _one_strategy(edges, dest_node, zones, usable, [], ride_share, perceived, cores, key)
    alone = _one_strategy(
        edges, dest_node, zones, usable & on_key_lines(edges, key), [], ride_share, perceived, cores, key
    )
    return alone["ok"] & (alone["felt"] <= best["felt"] + key_within) & (best["key_boards"] < max(ride_share, 1e-9))


def _one_strategy(edges, dest_node, zones, usable, measures, ride_share, perceived, cores, key) -> dict:
    """transit_skims on one set of edges: the measures, where a strategy joins two zones (ok), how long
    it feels (felt: the perceived minutes, waits included) and the boardings a rider makes on `key`'s
    line types (key_boards)."""
    mine = with_perceived(edges.filter(pl.Series(usable)), perceived)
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
    if key:
        fields["board_key"] = (kind.is_in(BOARD) & mine["type"].is_in(key).fill_null(False)).cast(pl.Float64).to_numpy()
    on = {m: ts for m in measures if (ts := on_types(m)) is not None}
    for i, ts in enumerate(on.values()):
        typed_ = mine["type"].is_in(ts).fill_null(False)
        fields[f"ride_{i}"] = np.where((kind == "ride") & typed_, minutes, 0.0)
        fields[f"board_{i}"] = (kind.is_in(BOARD) & typed_).cast(pl.Float64).to_numpy()
    n = len(zones)
    out: dict[str, Any] = {
        "value": {m: np.zeros((n, n)) for m in measures},
        "ok": np.zeros((n, n), bool),
        "felt": np.full((n, n), np.inf),
        "key_boards": np.zeros((n, n)),
    }
    present = np.isin(zones, mine["tail"].to_numpy())  # zones with a stop in reach (others have no skims)
    if not present.any():
        return out
    z = zones[present]
    _, got = _strategies(mine, fields, z, dest_node + np.flatnonzero(present), np.zeros((len(z), len(z))), cores)
    ok = np.isfinite(got["trav_time"]) & (got["boards"] > 0)
    np.fill_diagonal(ok, False)
    walked = got["acc"] + got["egr"] + got["xwalk"]
    weight = float((perceived or {}).get("wait", 1))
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
        value[measure] = np.where(got[f"board_{i}"] >= ride_share, got[f"ride_{i}"], 0.0)
    idx = np.ix_(present, present)
    for measure in measures:
        block = np.zeros_like(got["trav_time"])
        block[ok] = value[measure][ok]
        out["value"][measure][idx] = block
    out["ok"][idx] = ok
    out["felt"][idx] = np.where(ok, got["trav_time"], np.inf)
    if key:
        out["key_boards"][idx] = np.where(ok, got["board_key"], 0.0)
    return out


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
    path = Layout(step.project.run_dir).of_package(step.package.name) / "links.parquet"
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


def perceived_by(settings: dict, c: dict) -> dict:
    """A class's perceived: the step's, with the class's own laid over it (ride factors merged by line type)."""
    base, own = settings.get("perceived") or {}, c.get("perceived") or {}
    return {**base, **own, "ride": {**(base.get("ride") or {}), **(own.get("ride") or {})}}


def skim_transit(
    timed: dict[str, pl.DataFrame], near: Walks, zones: np.ndarray, settings: dict, cores: int
) -> Iterator[tuple[tuple[str, str], dict[str, np.ndarray]]]:
    """Each class's skims (settings: classes with skims:, wait) in each period, as ((period, class),
    {measure: matrix}), one at a time so that each can be written before the next is found, from `timed`:
    each period's pieces, with that period's minutes."""
    jobs = {}
    for period, segments in timed.items():
        edges, dest_node = graph_edges(segments, period, near, zones, float(settings.get("wait", 0.5)))
        edges = typed(edges, segments)
        for name, c in settings["classes"].items():
            usable = usable_by(edges, c.get("lines"))
            share = float(settings.get("ride_share", 0.0))
            how = perceived_by(settings, c)
            key, within = c.get("key"), float(settings.get("key_within", 0.0))
            jobs[(period, name)] = partial(
                transit_skims, edges, dest_node, zones, usable, list(c["skims"]), share, how, key=key, key_within=within
            )
    return run_each(jobs, cores)


def assign_transit(step: StepContext) -> None:
    """Assign the transit trip matrices a loop summed to the lines (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.step.options.get("with") or {}
    check(where, opts)
    os.environ.setdefault("AEQ_SHOW_PROGRESS", "FALSE")  # its progress bars would fill a run's output
    try:
        import aequilibrae  # noqa: F401 - only to say plainly that it is missing
    except ImportError as e:
        raise DataError(f"{where}: needs AequilibraE (install choicegraph[aequilibrae])") from e
    skims = step.project.world.current_skims()
    if skims is None:
        raise DataError(f"{where}: the project has no skims to take the zones from")
    zones = np.asarray(skims.whole.zone_ids).astype(np.int64)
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
        if not road:
            return segments
        if period not in road:
            raise DataError(f"{where}: buses: assigned, but the road assignment has no period {period}")
        return with_road_times(segments, *road[period], where)

    scale, wait = float(opts.get("scale", 1)), float(opts.get("wait", 0.5))
    out: list[pl.DataFrame] = []
    stranded: dict[str, float] = {}
    for period in opts["periods"]:
        edges, dest_node = graph_edges(timed(period), period, near, zones, wait)
        edges = typed(edges, segments)
        trips, alone = {}, {}
        for name, c in opts["classes"].items():
            usable, how = usable_by(edges, c.get("lines")), perceived_by(opts, c)
            m = demand.get((name, period))
            m = np.zeros((len(zones),) * 2) if m is None else m * scale
            if c.get("key") and m.sum() > 0:  # riders take the key lines alone where the skims say they do
                share, within = float(opts.get("ride_share", 0.0)), float(opts.get("key_within", 0.0))
                cores = int(opts["cores"])
                use = key_pairs(edges, dest_node, zones, usable, c["key"], share, within, how, cores)
                alone[name] = (m * use, usable & on_key_lines(edges, c["key"]), how)
                m = m * ~use
            trips[name] = (m, usable, how)
        done = optimal_strategies(edges, dest_node, zones, trips, int(opts["cores"]))
        riders, lost_by = dict(done.riders), dict(done.stranded)
        if alone:
            more = optimal_strategies(edges, dest_node, zones, alone, int(opts["cores"]))
            for name in alone:
                riders[name] = riders[name] + more.riders[name]
                lost_by[name] = lost_by[name] + more.stranded[name]
        for name, lost in lost_by.items():
            stranded[name] = stranded.get(name, 0.0) + lost
        minutes = timed(period).select("segment_id", "minutes")
        out.append(_by_segment(edges, riders, period).join(minutes, on="segment_id", how="left"))
    first = ["segment_id", "line", "type", "period", "from_node", "to_node", "minutes"]
    first += ["distance"] if "distance" in segments.columns else []
    table = pl.concat(out).join(
        segments.select(c for c in first if c not in ("period", "minutes")), on="segment_id", how="left"
    )
    table = table.select(*first, pl.exclude(first))
    folder = Layout(step.project.run_dir).of_package(step.package.name)
    folder.mkdir(parents=True, exist_ok=True)
    table.write_parquet(folder / "transit.parquet")
    lost = sum(stranded.values())
    if lost > 0:
        warnings.warn(
            f"{where}: {lost:,.0f} transit trips (scaled) are between zones no line joins within the walks "
            f"(by class: {', '.join(f'{k} {v:,.0f}' for k, v in stranded.items() if v)}); they ride nowhere",
            stacklevel=2,
        )
    if step.loop:
        step.report(boardings=float(table["boardings"].sum()))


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


def check(where: str, opts: dict) -> None:
    """Check transit_assign's settings."""
    missing, unknown = sorted(_SETTINGS - set(opts)), sorted(set(opts) - _SETTINGS - _OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: with: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    periods = opts["periods"]
    if not isinstance(periods, list) or not periods or not all(isinstance(p, str) for p in periods):
        raise SpecError(f"{where}: periods: lists the periods of the matrices, such as [AM, MD]")
    if "buses" in opts and opts["buses"] != "assigned":
        raise SpecError(f"{where}: buses: is `assigned` (the road times the road assignment found), or left out")
    if "scale" in opts and not (_number(opts["scale"]) and opts["scale"] > 0):
        raise SpecError(f"{where}: scale: is a number above 0")
    _check_common(where, opts, skims=False)


_SKIM_SETTINGS = {"classes", "walk"}
_SKIM_OPTIONAL = {"wait", "per_minute", "ride_share", "key_within", "perceived"}


def check_skims(where: str, opts) -> None:
    """Check the transit: settings of a road assignment, which skims the lines on the roads it assigned."""
    if not isinstance(opts, dict):
        raise SpecError(f"{where}: transit: is a mapping with classes:, walk: and wait:")
    missing, unknown = sorted(_SKIM_SETTINGS - set(opts)), sorted(set(opts) - _SKIM_SETTINGS - _SKIM_OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: transit: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    if "per_minute" in opts and not (_number(opts["per_minute"]) and opts["per_minute"] > 0):
        raise SpecError(f"{where}: transit: per_minute: is a number above 0 (100 for MTC's hundredths of a minute)")
    _check_common(f"{where} transit:", opts, skims=True)


def _check_common(where: str, opts: dict, skims: bool) -> None:
    walk = opts["walk"]
    shape = "{speed: 3, access: 0.75, transfer: 0.75}, each a number above 0"
    if not isinstance(walk, dict) or not _WALK <= set(walk) or set(walk) - _WALK - {"access_by_type"}:
        raise SpecError(f"{where}: walk: is {shape}, and may have access_by_type")
    if not all(_number(walk[k]) and walk[k] > 0 for k in _WALK):
        raise SpecError(f"{where}: walk: is {shape}")
    farther = walk.get("access_by_type", {})
    if not isinstance(farther, dict) or not all(_number(v) and v > 0 for v in farther.values()):
        raise SpecError(f"{where}: walk: access_by_type: maps line types to miles, such as {{heavy_rail: 1.1}}")
    if "wait" in opts and not (_number(opts["wait"]) and opts["wait"] > 0):
        raise SpecError(f"{where}: wait: is a number above 0")
    if "ride_share" in opts and not (_number(opts["ride_share"]) and 0 <= opts["ride_share"] <= 1):
        raise SpecError(f"{where}: ride_share: is a number from 0 to 1")
    if "key_within" in opts and not (_number(opts["key_within"]) and opts["key_within"] >= 0):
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


def _check_perceived(where: str, p) -> None:
    if p is None:
        return
    shape = "{walk: 2, wait: 2, transfer: 20, ride: {local: 1.5}}"
    if not isinstance(p, dict) or set(p) - {"walk", "wait", "transfer", "ride"}:
        raise SpecError(f"{where}: perceived: is a mapping such as {shape}")
    for key in ("walk", "wait"):
        if key in p and not (_number(p[key]) and p[key] > 0):
            raise SpecError(f"{where}: perceived: {key}: is a number above 0")
    if "transfer" in p and not (_number(p["transfer"]) and p["transfer"] >= 0):
        raise SpecError(f"{where}: perceived: transfer: is minutes, 0 or more")
    ride = p.get("ride", {})
    if not isinstance(ride, dict) or not all(_number(v) and v > 0 for v in ride.values()):
        raise SpecError(f"{where}: perceived: ride: maps line types to factors above 0, such as {{local: 1.5}}")


def skim_names(names) -> list[str]:
    """The skims a measure goes to: one name or a list of names."""
    if isinstance(names, str):
        return [names]
    if isinstance(names, list) and all(isinstance(n, str) for n in names):
        return list(names)
    return []


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)
