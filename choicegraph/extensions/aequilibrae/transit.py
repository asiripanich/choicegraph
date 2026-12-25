"""Transit assignment: a loop's transit trip matrices onto the lines, by optimal strategies
(Spiess and Florian; hyperpaths.py finds them).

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

import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from choicegraph.extend import DataError, SpecError, StepContext, positions

_SETTINGS = {"matrices", "periods", "classes", "walk"}
_DEFAULTS = {"wait": 0.5, "ride_share": 0.0, "key_within": 0.0}  # the settings that may be left out
ROUNDING = 1e-9  # boardings or minutes this close are the same: sums of shares miss a round number by a little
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
    is told from the waits to change."""
    live = segments.filter(pl.col(f"headway_{period}") > 0).sort("line", "seq")
    goes_on = (pl.col("line") == pl.col("line").shift(-1)) & (pl.col("seq") + 1 == pl.col("seq").shift(-1))
    _check_pieces(live, period, goes_on)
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
    # the line at the piece's last node is the next piece's first, or a node of its own at the line's end
    there = np.where(live.select(goes_on.fill_null(False)).to_series().to_numpy(), here + 1, here + m)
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
        ]
    ).sort("piece", maintain_order=True)  # the walks, then each piece's edges in the order above
    return Graph(every.drop("piece").with_columns(pl.int_range(1, pl.len() + 1).alias("link_id")), dest_node, zones)


def _check_pieces(live: pl.DataFrame, period: str, goes_on: pl.Expr) -> None:
    """Stop at pieces of lines that nothing can run: `live`, by line and seq, and whether the next row `goes_on` from one."""
    minutes, headway = pl.col("minutes"), pl.col(f"headway_{period}")
    wrong = {
        "have no minutes, or not 0 or more": ~(minutes.is_finite() & (minutes >= 0)).fill_null(False),
        f"have a headway_{period} that is not a number of minutes": ~headway.cast(pl.Float64).is_finite(),
        "end at a node that the line's next piece does not start from": goes_on.fill_null(False)
        & (pl.col("to_node") != pl.col("from_node").shift(-1)),
    }
    for what, rows in wrong.items():
        bad = live.filter(rows)
        if bad.height:
            line, seq = bad.row(0, named=True)["line"], bad["seq"][0]
            raise DataError(f"transit_segments: {bad.height} pieces {what}, such as line {line}, seq {seq} ({period})")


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

    def too_few(self, boardings: np.ndarray) -> np.ndarray:
        """Where these boardings a rider are fewer than `ride_share`, by more than rounding makes them."""
        return boardings < self.ride_share - ROUNDING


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


def assign_class(
    graph: Graph, trips: np.ndarray, usable: np.ndarray, perceived: dict[str, Any]
) -> tuple[np.ndarray, float]:
    """Assign one class's trips (zones x zones, in the zones' order) on the edges `usable` allows: the riders on each
    edge of the graph, and the trips that found no way."""
    from .hyperpaths import Network  # only now: Numba is loaded for a kernel alone

    riders = np.zeros(graph.edges.height)
    if trips.sum() <= 0:
        return riders, 0.0
    mine = with_perceived(graph.edges.filter(pl.Series(usable)), perceived)
    felt, riders[usable] = Network(mine, graph.zones, graph.dest_node).loads(trips)
    return riders, float(trips[~np.isfinite(felt)].sum())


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


def transit_skims(graph: Graph, how: Riding, measures: list[str]) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Each measure (MEASURES, or "in_vehicle on TYPES") between every two zones (in the zones' order) on the
    strategies of a class that rides as `how` says: the expected minutes or boardings over the lines a rider
    takes. 0 within a zone and between zones no line joins within the walks, as MTC's skims have. An
    "in_vehicle on" measure is 0 where fewer than `how.ride_share` boardings a rider are on those types: a strategy
    may wait for any of several lines, so a line type most riders never take still adds a little time on average,
    where one best path (MTC's skims) would add none.

    The second result is where (zones x zones) the riders take the class's key lines alone: there the skims are of the
    best strategy on those lines. MTC's skims take a mode's own lines where they come close, as its riders do."""
    usable = graph.usable(how.lines)
    best = _best_strategy(graph, how, usable, measures)
    if not how.key:
        return best.measures, np.zeros(best.felt.shape, bool)
    alone = _best_strategy(graph, how, usable & graph.usable(how.key), measures)
    near = np.isfinite(alone.felt) & (alone.felt <= best.felt + how.key_within + ROUNDING)
    use = near & (how.too_few(best.key_boards) | (best.key_boards < ROUNDING))
    for m in measures:
        best.measures[m][use] = alone.measures[m][use]
    return best.measures, use


@dataclass(frozen=True)
class _Strategy:
    """The best strategies between every two zones: their measures, how long they feel (the perceived minutes, waits
    included; inf within a zone and where there is no way) and the boardings a rider makes on the key lines."""

    measures: dict[str, np.ndarray]
    felt: np.ndarray
    key_boards: np.ndarray


def _best_strategy(graph: Graph, how: Riding, usable: np.ndarray, measures: list[str]) -> _Strategy:
    """transit_skims on the edges `usable` allows."""
    from .hyperpaths import Network  # only now: Numba is loaded for a kernel alone

    mine = with_perceived(graph.edges.filter(pl.Series(usable)), how.perceived)
    pieces = mine.filter(pl.col("kind") == "ride")
    minutes = pieces["minutes"].to_numpy()

    def on(types: list[str] | None) -> np.ndarray:  # 1 on the pieces of those line types
        return pieces["type"].is_in(types or []).fill_null(False).cast(pl.Float64).to_numpy()

    boarding, riding = {"boardings": np.ones(pieces.height), "on key": on(how.key)}, {"ride": minutes}
    for measure in measures:
        types = on_types(measure)
        if types is not None:
            boarding[f"boardings {measure}"], riding[measure] = on(types), minutes * on(types)
    felt, made_of = Network(mine, graph.zones, graph.dest_node).skims(boarding, riding)
    for m in (felt, *made_of.values()):  # no trip within a zone
        np.fill_diagonal(m, np.inf if m is felt else 0.0)

    walk, wait = (float(how.perceived.get(k, 1)) for k in ("walk", "wait"))
    for part, factor in (("access", walk), ("egress", walk), ("transfer", walk), ("wait", wait)):
        made_of[part] /= factor  # from felt minutes to real ones
    waited, first = made_of["wait"], made_of["first_wait"]
    # the first wait's share: exact when the lines a rider would take at each stop are all the class may board
    both = first + made_of["later_wait"]
    np.divide(first, both, out=first, where=both > 0)
    first *= waited
    value = {
        "in_vehicle": made_of["ride"],
        "wait": waited,
        "first_wait": first,
        "transfer_wait": waited - first,
        "access": made_of["access"],
        "egress": made_of["egress"],
        "transfer_walk": made_of["transfer"],
        "boardings": made_of["boardings"],
    }
    for measure in measures:
        if measure == "total":
            value[measure] = made_of["ride"] + made_of["access"] + made_of["egress"] + made_of["transfer"] + waited
        elif on_types(measure) is not None:  # only where enough riders board those lines (ride_share)
            value[measure] = made_of[measure]
            value[measure][how.too_few(made_of[f"boardings {measure}"])] = 0.0
    return _Strategy({m: value[m] for m in measures}, felt, made_of["on key"])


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
    segments: pl.DataFrame, period: str, near: Walks, zones: np.ndarray, settings: dict
) -> Iterator[tuple[str, dict[str, np.ndarray]]]:
    """Each class's skims in a period (settings: what check_skims returns), as (class, {measure: matrix}), one at a
    time so that each can be written before the next is found. `segments` have that period's minutes."""
    graph = transit_graph(segments, period, near, zones, float(settings["wait"]))
    for name, c in settings["classes"].items():
        yield name, transit_skims(graph, riding(settings, name), list(c["skims"]))[0]


def assign_transit(step: StepContext) -> None:
    """Assign the transit trip matrices a loop summed to the lines (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options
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
        if not road:
            return segments
        if period not in road:
            raise DataError(f"{where}: buses: assigned, but the road assignment has no period {period}")
        return with_road_times(segments, *road[period], where)

    scale, wait = float(opts["scale"]), float(opts["wait"])
    out: list[pl.DataFrame] = []
    stranded: dict[str, float] = {}
    for period in opts["periods"]:
        pieces = timed(period)
        graph = transit_graph(pieces, period, near, zones, wait)
        riders = {}
        for name in opts["classes"]:
            how = riding(opts, name)
            usable, m = graph.usable(how.lines), demand.get((name, period))
            m = np.zeros((len(zones),) * 2) if m is None else m * scale
            alone = np.zeros_like(m, dtype=bool)
            if how.key and m.sum() > 0:  # riders take the key lines alone where the skims say they do
                alone = transit_skims(graph, how, [])[1]
            riders[name], lost = assign_class(graph, m * ~alone, usable, how.perceived)
            if how.key:
                on_key, lost_too = assign_class(graph, m * alone, usable & graph.usable(how.key), how.perceived)
                riders[name], lost = riders[name] + on_key, lost + lost_too
            stranded[name] = stranded.get(name, 0.0) + lost
        minutes = pieces.select("segment_id", "minutes")
        out.append(_by_segment(graph.edges, riders, period).join(minutes, on="segment_id", how="left"))
    first = ["segment_id", "line", "type", "period", "from_node", "to_node", "minutes"]
    first += ["distance"] if "distance" in segments.columns else []
    table = pl.concat(out).join(
        segments.select(c for c in first if c not in ("period", "minutes")), on="segment_id", how="left"
    )
    table = table.select(*first, pl.exclude(first))
    table.write_parquet(step.outputs / "transit.parquet")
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
    if "scale" in opts and not (_number(opts["scale"]) and opts["scale"] > 0):
        raise SpecError(f"{where}: scale: is a number above 0")
    return {"scale": 1.0, **_check_common(where, opts, skims=False)}


_SKIM_SETTINGS = {"classes", "walk"}
_SKIM_OPTIONAL = {*_DEFAULTS, "per_minute", "perceived"}


def check_skims(where: str, opts) -> dict:
    """The transit: settings of a road assignment, which skims the lines on the roads it assigned, checked and
    complete."""
    if not isinstance(opts, dict):
        raise SpecError(f"{where}: transit: is a mapping with classes:, walk: and wait:")
    missing, unknown = sorted(_SKIM_SETTINGS - set(opts)), sorted(set(opts) - _SKIM_SETTINGS - _SKIM_OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: transit: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    if "per_minute" in opts and not (_number(opts["per_minute"]) and opts["per_minute"] > 0):
        raise SpecError(f"{where}: transit: per_minute: is a number above 0 (100 for MTC's hundredths of a minute)")
    return {"per_minute": 1.0, **_check_common(f"{where} transit:", opts, skims=True)}


def _check_common(where: str, opts: dict, skims: bool) -> dict:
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
    return {**_DEFAULTS, **opts}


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
