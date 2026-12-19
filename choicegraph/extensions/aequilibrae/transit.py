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
Transit times don't change with the riders (there is no crowding), so the step writes no skims.
"""

from __future__ import annotations

import os
import warnings
from dataclasses import dataclass

import numpy as np
import polars as pl

from choicegraph.core.layout import Layout
from choicegraph.core.step_context import StepContext
from choicegraph.data import DataError
from choicegraph.spec import SpecError

_SETTINGS = {"matrices", "periods", "classes", "walk", "cores"}
_OPTIONAL = {"wait", "scale"}
_WALK = {"speed", "access", "transfer"}
BATCH = 256  # walks worked out at a time: 256 x the walk network's nodes of distances
SEGMENT_COLUMNS = ["line", "type", "seq", "from_node", "to_node", "board", "alight", "minutes"]


@dataclass
class Walks:
    """Walks in minutes: zone -> stop (access), stop -> zone (egress) and stop -> stop (transfer),
    each as (from, to, minutes) arrays of node numbers."""

    access: tuple[np.ndarray, np.ndarray, np.ndarray]
    egress: tuple[np.ndarray, np.ndarray, np.ndarray]
    transfer: tuple[np.ndarray, np.ndarray, np.ndarray]


def walks(links: pl.DataFrame, zones: np.ndarray, stops: np.ndarray, speed: float, access: float, transfer: float):
    """The shortest walks along `links` (from_node, to_node, distance) from each zone to the stops
    within `access` miles, back, and between stops within `transfer` miles (a stop to itself too)."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    nodes = np.unique(np.concatenate([links["from_node"].to_numpy(), links["to_node"].to_numpy(), zones, stops]))
    at = {int(n): i for i, n in enumerate(nodes)}
    a = np.searchsorted(nodes, links["from_node"].to_numpy())
    b = np.searchsorted(nodes, links["to_node"].to_numpy())
    graph = csr_matrix((links["distance"].to_numpy().astype(np.float64) + 1e-9, (a, b)), shape=(len(nodes),) * 2)
    stop_at = np.searchsorted(nodes, stops)

    def near(sources: np.ndarray, limit: float, reverse: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        g = graph.T.tocsr() if reverse else graph
        found = []
        for k in range(0, len(sources), BATCH):  # a batch's distances to every node at a time, not all sources'
            batch = sources[k : k + BATCH]
            d = dijkstra(g, indices=np.array([at[int(s)] for s in batch]), limit=limit)[:, stop_at]
            i, j = np.nonzero(np.isfinite(d))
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
    Stops have two nodes, so that no trip walks from zone to zone without boarding. Also returns the
    node of the first zone's end (the others follow in the zones' order)."""
    live = segments.filter(pl.col(f"headway_{period}") > 0).sort("line", "seq")
    stops = np.unique(np.concatenate([walk.access[1], walk.egress[0], walk.transfer[0], walk.transfer[1]]))
    stops = np.union1d(stops, np.concatenate([live["from_node"].to_numpy(), live["to_node"].to_numpy()]))
    first = int(zones.max()) + 1
    board_node = {int(s): first + i for i, s in enumerate(stops)}  # where riders wait to board
    off_node = {int(s): first + len(stops) + i for i, s in enumerate(stops)}  # where riders get off
    dest_node = first + 2 * len(stops)  # + the zone's position: where trips end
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
        [board_node[int(s)] for s in walk.transfer[1]],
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


def optimal_strategies(edges: pl.DataFrame, dest_node: int, zones: np.ndarray, demand: dict, cores: int) -> Loads:
    """Assign each class's trips (zones x zones, in `zones`' order) on the edges its lines allow.
    `demand` maps a class to (trips, a mask of the edges it may use)."""
    import pandas as pd
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.routing.transit_graph import TransitGraph
    from aequilibrae.transit.transit_assignment import TransitAssignment
    from aequilibrae.transit.transit_class import TransitClass

    riders, stranded = {}, {}
    for name, (trips, usable) in demand.items():
        riders[name] = np.zeros(edges.height)
        stranded[name] = 0.0
        if trips.sum() <= 0:
            continue
        # only the zones the class's trips start or end in: a hyperpath is worked out for each destination
        used = (trips.sum(axis=0) + trips.sum(axis=1)) > 0
        trips = trips[np.ix_(used, used)]
        mapping = pd.DataFrame(
            {"taz_id": zones[used], "o_node_id": zones[used], "d_node_id": dest_node + np.flatnonzero(used)}
        )
        mine = edges.filter(pl.Series(usable))
        network = pd.DataFrame(
            {
                "link_id": mine["link_id"].to_numpy(),
                "a_node": mine["head"].to_numpy(),  # AequilibraE's transit graph: a_node is the head
                "b_node": mine["tail"].to_numpy(),
                "direction": np.ones(mine.height, np.int8),
                "trav_time": mine["minutes"].to_numpy(),
                "freq": mine["freq"].to_numpy(),
                "boards": (mine["kind"] == "board").cast(pl.Float64).to_numpy(),
            }
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # a zone with no stop in reach: its trips are counted below
            g = TransitGraph(
                network,
                centroids=zones[used].astype(np.int64),
                time_field="trav_time",
                frequency_field="freq",
                od_node_mapping=mapping,
                skimming_fields=["boards"],
            )
            m = AequilibraeMatrix(index=zones[used].astype(np.int64))
            m["trips"] = trips.astype(np.float64)
            cls = TransitClass(name="riders", matrix=m, graph=g)
            a = TransitAssignment()
            a.set_classes([cls])
            a.set_algorithm("os")
            a.set_cores(cores)
            a.execute(log_specification=False)
        loads = cls.results.get_load_results()["volume"]
        got = np.zeros(edges.height)
        got[mine["link_id"].to_numpy() - 1] = loads.reindex(mine["link_id"].to_numpy()).fillna(0.0).to_numpy()
        riders[name] = got
        boarded = np.asarray(cls.results.skims["boards"])
        stranded[name] = float(trips[~(np.isfinite(boarded) & (boarded > 0))].sum())  # no way: no boarding
    return Loads(edges, riders, stranded)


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
    segments = step.table("transit_segments")
    missing = sorted(set(SEGMENT_COLUMNS + [f"headway_{p}" for p in opts["periods"]]) - set(segments.columns))
    if missing:
        raise DataError(f"{where}: transit_segments has no columns {missing}")
    if not segments.height:
        raise DataError(f"{where}: the transit_segments table is empty")
    links = step.table("walk_links")
    skims = step.project.world.current_skims()
    if skims is None:
        raise DataError(f"{where}: the project has no skims to take the zones from")
    zones = np.asarray(skims.whole.zone_ids).astype(np.int64)
    demand = step.matrices(opts["matrices"])
    strange = sorted({c for c, _ in demand.keys()} - set(opts["classes"]))
    if strange:
        raise DataError(f"{where}: the matrices hold classes {strange}, which classes: does not list")
    strange = sorted({p for _, p in demand.keys()} - set(opts["periods"]))
    if strange:
        raise DataError(f"{where}: the matrices hold trips in periods {strange}, which periods: does not list")
    w = opts["walk"]
    stops = np.unique(segments["from_node"].to_numpy().astype(np.int64))
    stops = np.union1d(stops, segments["to_node"].to_numpy().astype(np.int64))
    near = walks(links, zones, stops, float(w["speed"]), float(w["access"]), float(w["transfer"]))
    scale, wait = float(opts.get("scale", 1)), float(opts.get("wait", 0.5))
    types = segments.select("segment_id", "type")
    out: list[pl.DataFrame] = []
    stranded: dict[str, float] = {}
    for period in opts["periods"]:
        edges, dest_node = graph_edges(segments, period, near, zones, wait)
        kinds = edges.join(types, on="segment_id", how="left")["type"]
        trips = {}
        for name, c in opts["classes"].items():
            usable = (
                edges["kind"].is_in(["access", "egress", "transfer"]) | kinds.is_in(c.get("lines") or [])
            ).to_numpy()
            if not c.get("lines"):
                usable[:] = True
            m = demand.get((name, period))
            trips[name] = (np.zeros((len(zones),) * 2) if m is None else m * scale, usable)
        done = optimal_strategies(edges, dest_node, zones, trips, int(opts["cores"]))
        for name, lost in done.stranded.items():
            stranded[name] = stranded.get(name, 0.0) + lost
        out.append(_by_segment(edges, done.riders, period))
    first = ["segment_id", "line", "type", "period", "from_node", "to_node", "minutes"]
    first += ["distance"] if "distance" in segments.columns else []
    table = pl.concat(out).join(segments.select(c for c in first if c != "period"), on="segment_id", how="left")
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
    missing, unknown = sorted(_SETTINGS - set(opts)), sorted(set(opts) - _SETTINGS - _OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: with: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    periods = opts["periods"]
    if not isinstance(periods, list) or not periods or not all(isinstance(p, str) for p in periods):
        raise SpecError(f"{where}: periods: lists the periods of the matrices, such as [AM, MD]")
    walk = opts["walk"]
    if not isinstance(walk, dict) or set(walk) != _WALK or not all(_number(v) and v > 0 for v in walk.values()):
        raise SpecError(f"{where}: walk: is {{speed: 3, access: 0.75, transfer: 0.75}}, each a number above 0")
    for key in ("wait", "scale"):
        if key in opts and not (_number(opts[key]) and opts[key] > 0):
            raise SpecError(f"{where}: {key}: is a number above 0")
    classes = opts["classes"]
    if not isinstance(classes, dict) or not classes:
        raise SpecError(f"{where}: classes: is a mapping with at least one entry")
    for name, c in classes.items():
        if not isinstance(c, dict):
            raise SpecError(f"{where}: class {name} must be a mapping, such as {{lines: [local]}}")
        extra = sorted(set(c) - {"lines", "modes", "occupancy", "from", "where"})
        if extra:
            raise SpecError(f"{where}: class {name} has unknown keys {extra}")
        lines = c.get("lines")
        if lines is not None and (not isinstance(lines, list) or not all(isinstance(x, str) for x in lines)):
            raise SpecError(f"{where}: class {name}: lines: lists line types, such as [local, heavy_rail]")


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)
