"""Road assignment: a loop's trip matrices onto the links table, and the congested
times back into the skims.

    # models/assign.yaml, for the step assign; the step free_flow, with no matrices:, for the skims of the empty network
    with:
      matrices: demand               # the od_matrices step it loads
      periods: {AM: 4, MD: 5}        # the skims' periods, and how many hours each lasts
      links:                         # columns of links
        time: free_flow_time         # minutes
        capacity: capacity           # vehicles an hour
        distance: distance           # optional: written to links.parquet, for vehicle distance (VMT)
      turns: {minutes: wait_{period}, banned: no_turn}   # optional: columns of turns, either or both
      bpr: {alpha: 0.15, beta: 4}    # numbers, or columns of links
      classes:                       # classes of the matrices
        car:
          cost: cost_{period}        # minutes added to the time when choosing a path, such as a toll
          closed: no_cars_{period}   # true on links the class can't use
          pce: 1
          skims: {time: CAR_TIME, distance: CAR_DIST}   # time, or a column of links summed on the path
          modes: [drive]             # modes and occupancy are for the od_matrices step that shares this file
          trips: OUTSIDE_CARS        # matrices of the skims whose vehicles are added, a name or a list
        truck: {trips: [SMALL_TRUCKS, LARGE_TRUCKS], pce: 2}   # a class may have no trips but these, and no skims:
      algorithm: bfw                 # any of AequilibraE's
      gap: 1e-4                      # stop at this relative gap
      max_iterations: 100
      cores: 4
      scale: 1                       # times the demand, for a run on a sample of households

The step reads links and od_matrices.<matrices> and writes each skim a class names; the package
does not list them. classes: may be `file.yaml#key`, the file the od_matrices step reads its modes from.
cost:, closed:, pce: and scale: may be left out. {period} may stand in any column but distance:. Each period is assigned on its own, with
its classes together. A class's skims follow the cheapest path at the final times. Within
a zone, a skim is half the one to the nearest other zone.

turns: names columns of the table turns, whose rows are ways from one link onto the next (from_node, via_node, to_node).
Its minutes count for the path and for the skims named time, not for the links' own times. With it, nobody turns back at a node,
save where a row goes back to its from_node and isn't banned.

trips: adds traffic that the models do not make (trucks, cars from outside the region). Its matrices are vehicles in
each period of periods:, for everyone and not for the sample, so scale: leaves them alone. They are read from the
run's skims, usually a file of their own in the list of skims:, and are the same in every pass of a loop.

In a loop, a pass goes on from the volumes the last one ended with (see warm_start.py): AequilibraE starts with the part of
the last trips that are still made on their roads, and the new trips on the paths that carried most. The first pass stops
at 10 times the gap: (at 0.01 at most, where gap: is narrower), since the loop's averages leave its trips out, and the second
starts from empty roads as a rule, since its trips are all new.

The run folder's outputs/<package>/links.parquet holds each link's final time and volumes in vehicles (the volume over
capacity counts each by its pce), and its distance when links: names one (`choicegraph compare` sums volume times
distance and volume times time from it).

With transit:, the step also skims the transit lines on the roads as it assigned them, into the same skim
version (models read one version at a time, so road and transit skims come together):

        transit:
          classes: classes.yaml#transit   # each with lines: and skims: {measure: SKIM, ...}
          walk: {speed: 3, access: 0.75, transfer: 0.75}
          wait: 0.5                    # the share of the headway a rider waits on average
          per_minute: 100              # the skims' units a minute (MTC's are hundredths); boardings are counts

It reads transit_segments and walk_links (see transit.py). A piece of a line whose road_link names a link
takes that link's time in the period plus the piece's delay; the others keep their minutes. A period whose lines
take the times they had when it was last skimmed, give or take skim_again: minutes, keeps its transit skims.
"""

from __future__ import annotations

import gc
import warnings
import zlib
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

import numpy as np
import polars as pl

from choicegraph.extend import DataError, OdMatrices, SpecError, StepContext, near

from .transit import (
    Skimmed,
    check_skims,
    in_period,
    is_number,
    lines_and_walks,
    needs_aequilibrae,
    skim_names,
    skim_transit,
    skim_zones,
    with_road_times,
)
from .warm_start import LOADS, Load, Start, assignment, cheapest, save_paths, spread, still_there

MODES = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"  # AequilibraE's mode letters, one per class
_SETTINGS = {"periods", "links", "bpr", "classes", "algorithm", "gap", "max_iterations", "cores"}
_OPTIONAL = {"matrices", "scale", "transit", "turns"}
ALGORITHMS = ("all-or-nothing", "msa", "frank-wolfe", "fw", "cfw", "bfw")  # AequilibraE's
FIRST_PASS = 10  # times gap: is near enough in the first pass of a loop,
FIRST_GAP = 0.01  # up to here: a wider gap leaves times that the second pass's trips should not be made on


@dataclass
class RoadClass:
    """One class of vehicles in one period, its arrays in the order of the links."""

    name: str
    demand: np.ndarray  # vehicles, zones x zones
    cost: np.ndarray  # minutes a link adds to its time
    closed: np.ndarray
    pce: float = 1.0


@dataclass
class Turns:
    """Ways from one link onto the next that take time or are banned, one entry per turn."""

    from_node: np.ndarray
    via_node: np.ndarray
    to_node: np.ndarray
    minutes: np.ndarray  # NaN where nobody may turn


@dataclass
class Roads:
    """The network in one period, one entry per link."""

    from_node: np.ndarray
    to_node: np.ndarray
    time: np.ndarray  # minutes with no traffic
    capacity: np.ndarray  # vehicles in the period
    alpha: np.ndarray
    beta: np.ndarray
    zones: np.ndarray  # the nodes where trips start and end, in the skims' order
    turns: Turns | None = None

    def network(self, classes: list[RoadClass], sums: dict[str, np.ndarray] | None = None):
        """AequilibraE's network. The i-th class is mode MODES[i], on the links it may use,
        so its paths never take a closed link; fixed_i is its cost."""
        import pandas as pd
        from aequilibrae.routing import Network

        n = len(self.from_node)
        modes = np.full(n, "", dtype=object)
        for mode, c in zip(MODES, classes, strict=False):
            modes[~c.closed] += mode
        return Network(
            pd.DataFrame(
                {
                    "link_id": np.arange(1, n + 1),
                    "a_node": self.from_node.astype(np.int64),
                    "b_node": self.to_node.astype(np.int64),
                    "direction": np.ones(n, np.int64),
                    "modes": modes,
                    "free_time": self.time,
                    "capacity": self.capacity,
                    "alpha": self.alpha,
                    "beta": self.beta,
                    **{f"fixed_{i}": c.cost for i, c in enumerate(classes)},
                    **{f"sum_{k}": v for k, v in (sums or {}).items()},
                }
            ),
            centroids=self.zones.astype(np.int64),
            turn_restrictions=self._turns(modes),
        )

    def _turns(self, modes: np.ndarray):
        """The turns as AequilibraE takes them, each for the classes that may use a link before it and one after it."""
        import pandas as pd

        t = self.turns
        if t is None or not len(t.minutes):
            return None
        open_to: dict[tuple[int, int], set[str]] = {}
        at = np.isin(self.from_node, t.via_node) | np.isin(self.to_node, t.via_node)
        for a, b, m in zip(self.from_node[at].tolist(), self.to_node[at].tolist(), modes[at].tolist(), strict=True):
            open_to.setdefault((a, b), set()).update(m)
        ways = zip(t.from_node.tolist(), t.via_node.tolist(), t.to_node.tolist(), strict=True)
        return pd.DataFrame(
            {
                "modes": ["".join(sorted(open_to[a, v] & open_to[v, b])) for a, v, b in ways],
                "from_node": t.from_node.astype(np.int64),
                "via_node": t.via_node.astype(np.int64),
                "to_node": t.to_node.astype(np.int64),
                "penalty": t.minutes,
            }
        )


@dataclass
class Loaded:
    """What an assignment leaves on the links, in their order."""

    time: np.ndarray
    volumes: dict[str, np.ndarray] = field(default_factory=dict)  # by class, vehicles
    gap: float = 0.0
    iterations: int = 0
    loads: list[Load] = field(default_factory=list)  # what the volumes are a mean of (warm_start.py)
    turning: dict[str, float] = field(default_factory=dict)  # by class, the minutes its vehicles spend at turns


def equilibrium(
    roads: Roads,
    classes: list[RoadClass],
    *,
    algorithm: str,
    gap: float,
    max_iterations: int,
    cores: int,
    start: Start | None = None,
) -> Loaded:
    """Assign the classes together until no driver could save time on another path. `start` has the volumes of the
    classes that have trips."""
    n = len(roads.time)
    volumes = {c.name: np.zeros(n) for c in classes}
    driven = [c for c in classes if c.demand.sum() > 0]  # a class with no trips costs a path search each iteration
    if not driven:
        return Loaded(roads.time.copy(), volumes)
    a = _aequilibrae(assignment(start), roads, driven, [c.demand for c in driven], algorithm)
    out = a.execute(max_iterations=max_iterations, rgap=gap, cores=cores, log_specification=False)
    for i, c in enumerate(driven):
        volumes[c.name] = _by_link(out, i, n)
    report = a.assignment.convergence_report
    found = float(report["rgap"][-1]), int(report["iteration"][-1])
    turning = dict(zip((c.name for c in driven), a.assignment.turning(), strict=True))
    loaded = Loaded(np.array(a.congested_time), volumes, *found, a.assignment.loads(), turning)
    del a, out
    gc.collect()  # AequilibraE's objects refer to each other, and would hold these matrices beside the next period's
    return loaded


def start_from(
    roads: Roads, classes: list[RoadClass], last: Loaded, was: Callable[[str], np.ndarray], cores: int
) -> Start | None:
    """Volumes of the classes' trips to start their assignment from, near where it ends (warm_start.py). `last` is the
    equilibrium of other trips on the same roads, and was(class) are those trips. None when no part of them is left."""
    driven = [c for c in classes if c.demand.sum() > 0]
    # a class at a time: the matrices are large
    part = min((still_there(was(c.name), c.demand) for c in driven), default=0.0)
    if part <= 0 or not last.loads:
        return None
    greatest = last.loads[:LOADS]
    volumes = [part * last.volumes[c.name] for c in driven]
    turning = np.array([part * last.turning.get(c.name, 0.0) for c in driven])
    new = [np.maximum(c.demand - part * was(c.name), 0.0) for c in driven]
    whole = sum(load.share for load in greatest)
    for load, found in zip(greatest, _cheapest(roads, driven, new, greatest, cores), strict=True):
        for i, (v, minutes) in enumerate(found):
            volumes[i] += load.share / whole * v
            turning[i] += load.share / whole * minutes
    return Start(volumes, spread(part, greatest), turning)


def _cheapest(
    roads: Roads, classes: list[RoadClass], trips: list[np.ndarray], loads: list[Load], cores: int
) -> list[list[tuple[np.ndarray, float]]]:
    """For each load, the vehicles on each link, and their minutes at turns, when each class's `trips` take the paths that are
    cheapest at its times."""
    some = [i for i, t in enumerate(trips) if t.any()]
    found = [[(np.zeros(len(roads.time)), 0.0) for _ in classes] for _ in loads]
    if some:
        made = cheapest([load.time for load in loads])
        a = _aequilibrae(made, roads, [classes[i] for i in some], [trips[i] for i in some], "all-or-nothing")
        a.execute(cores=cores, log_specification=False)
        for each, *of_load in zip(found, a.assignment.volumes, a.assignment.turning, strict=True):
            for i, *of_class in zip(some, *of_load, strict=True):
                each[i] = tuple(of_class)
        a.assignment = None  # the two refer to each other, which would hold their matrices beside the next ones
    return found


def _aequilibrae(made, roads: Roads, classes: list[RoadClass], trips: list[np.ndarray], algorithm: str):
    """AequilibraE's assignment of the classes' `trips`, together on the roads: `made`, its class, or one of warm_start.py's."""
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.traffic import TrafficClass
    from aequilibrae.traffic.vdf import bpr

    loaded = []
    for i, (c, t) in enumerate(zip(classes, trips, strict=True)):
        m = AequilibraeMatrix(index=roads.zones.astype(np.int64))
        m[f"trips_{i}"] = t.astype(np.float64, copy=False)  # names of its own, so that any class name works
        loaded.append(
            TrafficClass(
                name=f"class_{i}", mode=MODES[i], cost="free_time", demand=m, pce=c.pce, fixed_cost_field=f"fixed_{i}"
            )
        )
    return made(
        network=roads.network(classes),
        classes=loaded,
        time_field="free_time",
        capacity_field="capacity",
        vdf=bpr,
        name_mapping={"alpha": "alpha", "beta": "beta"},
        algorithm=algorithm,
    )


def _by_link(out, i: int, n: int) -> np.ndarray:
    """The vehicles of the i-th class on each link, from AequilibraE's table."""
    return out[f"trips_{i}_ab"].reindex(np.arange(1, n + 1), fill_value=0.0).to_numpy(np.float64)


def skim(roads: Roads, cls: RoadClass, time: np.ndarray, sums: dict[str, np.ndarray], cores: int) -> dict:
    """Each of `sums` (link values) added up along the class's cheapest paths at `time`; one named time has the minutes at turns too."""
    cost = time + cls.cost
    turning = {"links alone": cost} if roads.turns is not None and "time" in sums else {}
    fields = [f"sum_{k}" for k in (*sums, *turning)] + (["free_time"] if turning else [])
    g = roads.network([cls], {**sums, **turning}).build_graph(MODES[0], "free_time", skimming=fields)
    g.set_costs(np.where(cls.closed, np.inf, cost))  # an infinite cost closes a link
    skims = g.compute_skims(cores=cores).results.skims
    away = ~np.eye(len(roads.zones), dtype=bool)
    # a pair with no open path has infinite sums
    stuck = away & ~np.isfinite(np.array(skims[f"sum_{next(iter(sums))}"]))
    if stuck.any():
        pairs = [(int(roads.zones[o]), int(roads.zones[d])) for o, d in np.argwhere(stuck)[:5]]
        raise DataError(f"class {cls.name}: no open path for {int(stuck.sum())} zone pairs, such as {pairs}")
    out = {}
    for name in sums:
        m = np.array(skims[f"sum_{name}"])
        if name == "time" and turning:  # only the cost that paths are chosen by, free_time's place, has the turns in it
            with np.errstate(invalid="ignore"):  # a zone's way to itself may be infinite
                m += np.maximum(skims["free_time"] - skims["sum_links alone"], 0.0)
        if len(m) > 1:
            np.fill_diagonal(m, np.where(away, m, np.inf).min(axis=1) / 2)
        out[name] = m
    return out


@dataclass
class _Links:
    """The links table, sorted by link, and what the settings make of its columns."""

    table: pl.DataFrame
    opts: dict
    where: str  # what a message starts with
    turns: pl.DataFrame | None = None  # with turns: in the settings
    given: dict[tuple[str, str], list[int]] = field(default_factory=dict)  # a checksum of each matrix of trips: read

    def mark(self) -> int:
        """A checksum of the links, and of the turns."""
        mark = 0
        for table in (self.table, self.turns):
            if table is not None:
                mark = zlib.crc32(np.ascontiguousarray(table.hash_rows().to_numpy()).data, mark)
        return mark

    def column(self, name, what: str, of: str = "links") -> np.ndarray:
        """A column of links (or of turns), or one number for them all."""
        table = self.table if of == "links" else self.turns
        assert table is not None
        if isinstance(name, (int, float)) and not isinstance(name, bool):
            return np.full(table.height, float(name))
        if name not in table.columns:
            raise DataError(f"{self.where}: {what}: {of} has no column {name!r}{near(str(name), table.columns)}")
        s = table[name]
        if s.null_count():
            raise DataError(f"{self.where}: {what}: {s.null_count()} {of} have no {name}")
        return s.to_numpy().astype(np.float64)

    def roads(self, zones: np.ndarray, period: str) -> Roads:
        """The empty network in the period, with the capacity of an hour."""
        a, b = self.table["from_node"].to_numpy(), self.table["to_node"].to_numpy()
        missing = sorted(set(zones.tolist()) - set(a.tolist()) - set(b.tolist()))
        if missing:
            raise DataError(f"{self.where}: no link reaches zones {missing[:5]}")
        time, capacity = (self.column(_for(self.opts["links"][what], period), what) for what in ("time", "capacity"))
        alpha, beta = (self.column(_for(self.opts["bpr"][what], period), f"bpr {what}") for what in ("alpha", "beta"))
        return Roads(a, b, time, capacity, alpha, beta, zones, self._turns(period))

    def _turns(self, period: str) -> Turns | None:
        if self.turns is None:
            return None
        named = self.opts["turns"]
        minutes = self.column(_for(named.get("minutes", 0), period), "turns minutes", "turns")
        banned = self.column(_for(named.get("banned", 0), period), "turns banned", "turns") > 0
        if not (np.isfinite(minutes) & (minutes >= 0))[~banned].all():
            raise DataError(f"{self.where}: turns minutes: some turns have less than 0 minutes, or no number")
        ways = self.turns.select("from_node", "via_node", "to_node")
        if ways.is_duplicated().any():
            raise DataError(f"{self.where}: turns: two rows are {_way(ways.filter(ways.is_duplicated()))}")
        links = self.table.select("from_node", "to_node")
        for leg in (["from_node", "via_node"], ["via_node", "to_node"]):
            lost = ways.join(links, left_on=leg, right_on=["from_node", "to_node"], how="anti")
            if lost.height:
                raise DataError(
                    f"{self.where}: turns: {lost.height} rows name two nodes that no link joins, such as {_way(lost)}"
                )
        a, via, b = (way.to_numpy() for way in ways)
        return Turns(a, via, b, np.where(banned, np.nan, minutes))

    def classes(self, step: StepContext, period: str, demand: OdMatrices | None, n_zones: int) -> list[RoadClass]:
        """The classes in the period, with their trips (none without demand)."""
        return [
            RoadClass(
                name,
                np.zeros((n_zones, n_zones)) if demand is None else self.trips(step, name, period, demand),
                self.column(_for(c.get("cost", 0), period), f"{name} cost"),
                self.column(_for(c.get("closed", 0), period), f"{name} closed") > 0,
                float(c.get("pce", 1)),
            )
            for name, c in self.opts["classes"].items()
        ]

    def trips(self, step: StepContext, name: str, period: str, demand: OdMatrices) -> np.ndarray:
        """A class's vehicles in the period: those of the matrices the run summed, times scale:, and those that trips:
        names in the skims, as they are."""
        summed, n = demand.get((name, period)), len(demand.zone_ids)
        trips = np.zeros((n, n)) if summed is None else summed * float(self.opts["scale"])
        marks = []
        for matrix in self.opts["classes"][name]["trips"]:
            if step.skims.whole.has(matrix, ""):  # it would be loaded once in each period
                raise DataError(f"{self.where}: class {name}: trips: {matrix} has no period; give {matrix}__{period}")
            more = np.asarray(step.skims.whole.matrix(matrix, period), np.float64)
            if not (np.isfinite(more).all() and more.min() >= 0):
                raise DataError(f"{self.where}: class {name}: trips: {matrix} has cells below 0 or missing in {period}")
            trips += more
            if (name, period) not in self.given:
                marks.append(zlib.crc32(np.ascontiguousarray(more).data))
        self.given.setdefault((name, period), marks)
        return trips


def _way(turns: pl.DataFrame) -> str:
    """The first of these turns, in words."""
    return "from {} by {} to {}".format(*turns.row(0))


def links_of(step: StepContext, where: str) -> _Links:
    """The links of the step's settings, and the turns when they name them."""
    turns = step.table("turns") if "turns" in step.options else None
    return _Links(step.table("links").sort("link_id"), step.options, where, turns)


class _Last(NamedTuple):
    """What the step keeps of a pass of the loop, for the next one to start from."""

    links: int  # a checksum of their table, and of the turns
    given: dict[tuple[str, str], list[int]]
    demand: OdMatrices
    loaded: dict[str, Loaded]  # by period

    def start(
        self, step: StepContext, period: str, links: _Links, roads: Roads, classes: list[RoadClass]
    ) -> Start | None:
        """Where to start the period's assignment; None when the roads are others now, or the trips of trips: (a step of
        the loop may write them). None for msa too, whose second iteration takes half of any start away."""
        same = all(self.given[name, period] == links.given[name, period] for name in links.opts["classes"])
        if not same or links.mark() != self.links or links.opts["algorithm"] == "msa":
            return None

        def was(name: str) -> np.ndarray:
            return links.trips(step, name, period, self.demand)

        return start_from(roads, classes, self.loaded[period], was, links.opts["cores"])


def assign_roads(step: StepContext) -> None:
    """Assign the matrices a loop summed and write the congested skims (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options
    needs_aequilibrae(where)
    links = links_of(step, where)
    if not links.table.height:
        raise DataError(f"{where}: the links table is empty")
    demand = _demand(step, opts, where) if "matrices" in opts else None
    gap = float(opts["gap"])
    if step.goes_on:
        gap = max(gap, min(FIRST_PASS * gap, FIRST_GAP))
    run: dict[str, Any] = {k: opts[k] for k in ("algorithm", "max_iterations", "cores")} | {"gap": gap}
    keeps = bool(demand is not None and step.loop and step.team.alone)
    last: _Last | None = step.kept() if keeps else None
    zones = skim_zones(step, where)
    distance = links.column(opts["links"]["distance"], "distance") if "distance" in opts["links"] else None
    transit = opts.get("transit")
    if transit is not None:
        lines = lines_and_walks(step, where, list(opts["periods"]), transit["walk"], zones.astype(np.int64))
        before = Skimmed(step, transit, lines)
    flows, results = [], {}
    written = transit is not None or any(c["skims"] for c in opts["classes"].values())
    # a version with no skims would hide the last one, which has the loop's road times
    with step.write_skims() if written else nullcontext() as w:
        for period, hours in opts["periods"].items():
            empty = links.roads(zones, period)
            roads = replace(empty, capacity=empty.capacity * hours)
            for what, values in (("time", roads.time), ("capacity", roads.capacity)):
                if not (values > 0).all():
                    raise DataError(f"{where}: {what}: {int((~(values > 0)).sum())} links are not above 0")
            classes = links.classes(step, period, demand, len(zones))
            start = None if last is None else last.start(step, period, links, roads, classes)
            done = equilibrium(roads, classes, **run, start=start)
            if done.gap > run["gap"]:
                warnings.warn(
                    f"{where}: {period}: the assignment stopped after {done.iterations} iterations at a gap of "
                    f"{done.gap:.1e}, above gap: {run['gap']:.1e}; raise max_iterations:",
                    stacklevel=2,
                )
            results[period] = done
            flows.append(_flows(links.table, period, roads, classes, done, distance))
            for c in classes:
                names = opts["classes"][c.name]["skims"]
                if not names:
                    _refuse_stranded(roads, c, done.time, opts["cores"])
                    continue
                assert w is not None
                sums = {m: done.time if m == "time" else links.column(m, f"{c.name} skims") for m in names}
                for measure, m in skim(roads, c, done.time, sums, opts["cores"]).items():
                    w.add(names[measure], period, m)
            if transit is not None:  # the lines on the roads as assigned: a bus on a road takes its time
                segments, near = lines
                timed = with_road_times(
                    in_period(segments, period), links.table["link_id"].to_numpy(), done.time, where
                )
                assert w is not None
                if before.keeps(timed, period):
                    for skim_name in transit_skim_names(opts):
                        w.add(skim_name, period, before.skim(skim_name, period))
                    continue
                skims = skim_transit(timed, period, near, zones.astype(np.int64), transit, int(opts["cores"]))
                for name, found in skims:
                    for measure, names in transit["classes"][name]["skims"].items():  # written as each is found
                        m = found[measure] * (1.0 if measure == "boardings" else float(transit["per_minute"]))
                        for skim_name in skim_names(names):
                            w.add(skim_name, period, m)
    if transit is not None:
        before.save()
    if demand is None:
        return
    out = pl.concat(flows)
    out.write_parquet(step.outputs / "links.parquet")
    save_paths(step.outputs, links.table["link_id"].to_numpy(), {k: r.loads for k, r in results.items()})
    if step.loop:
        turning = sum(sum(r.turning.values()) for r in results.values())
        if keeps:
            step.keep(_Last(links.mark(), links.given, demand, results))
        step.report(
            gap=max(r.gap for r in results.values()),
            assignment_iterations=max(r.iterations for r in results.values()),
            vehicle_hours=(float((out["volume"] * out["time"]).sum()) + turning) / 60,
        )


def _refuse_stranded(roads: Roads, cls: RoadClass, time: np.ndarray, cores: int) -> None:
    """Stop when some of a class's trips have no open path: AequilibraE leaves them out. (skim() checks the other classes.)"""
    if not cls.demand.any():
        return
    g = roads.network([cls], {"none": np.zeros(len(time))}).build_graph(MODES[0], "free_time", skimming=["sum_none"])
    g.set_costs(np.where(cls.closed, np.inf, time + cls.cost))
    stuck = (cls.demand > 0) & ~np.isfinite(np.array(g.compute_skims(cores=cores).results.skims["sum_none"]))
    np.fill_diagonal(stuck, False)  # trips within a zone take no road
    if stuck.any():
        pairs = [(int(roads.zones[o]), int(roads.zones[d])) for o, d in np.argwhere(stuck)[:5]]
        raise DataError(
            f"class {cls.name}: {cls.demand[stuck].sum():,.0f} trips have no open path, such as between {pairs}"
        )


def _demand(step: StepContext, opts: dict, where: str) -> OdMatrices:
    """The matrices the step loads, which have every class of the settings but those of a file's trips alone, and no period the
    settings leave out."""
    name = opts["matrices"]
    demand = step.matrices(name)
    summed = step.declarations.matrix_classes(name)
    assert summed is not None  # step.matrices found what the step sums
    # as od_matrices reads the same classes: one with trips: alone, or with modes: [], takes none of the run's trips
    of_run = {
        k: c
        for k, c in opts["classes"].items()
        if not c["trips"] or c.get("modes") != [] and (c["skims"] or {"modes", "where", "from"} & set(c))
    }
    strange = sorted(set(of_run) - set(summed))
    if strange:
        more = "; a class with trips: that takes none of the run's trips says modes: []"
        more = more if any(of_run[k]["trips"] for k in strange) else ""
        raise DataError(f"{where}: od_matrices.{name} has no classes {strange}; it has {sorted(summed)}{more}")
    strange = sorted({p for c, p in demand.keys() if c in opts["classes"]} - set(opts["periods"]))
    if strange:
        raise DataError(f"{where}: the matrices hold trips in periods {strange}, which periods: does not list")
    return demand


def _flows(
    links: pl.DataFrame, period: str, roads: Roads, classes: list[RoadClass], done: Loaded, distance: np.ndarray | None
) -> pl.DataFrame:
    """The links' times and volumes (vehicles) in the period, as links.parquet holds them."""
    empty = np.zeros(links.height)
    room = sum((c.pce * done.volumes[c.name] for c in classes), empty)
    return links.select("link_id", "from_node", "to_node").with_columns(
        pl.lit(period).alias("period"),
        pl.Series("time", done.time),
        pl.Series("volume", sum(done.volumes.values(), empty)),
        pl.Series("volume_to_capacity", room / roads.capacity),
        *([pl.Series("distance", distance)] if distance is not None else []),
        *(pl.Series(f"volume_{k}", v) for k, v in done.volumes.items()),
    )


def _for(name, period: str):
    """A column name with its {period} filled in."""
    return name.replace("{period}", period) if isinstance(name, str) else name


def check(where: str, opts: dict) -> dict:
    """The settings of assign and free_flow, checked and complete."""
    missing, unknown = sorted(_SETTINGS - set(opts)), sorted(set(opts) - _SETTINGS - _OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: with: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    shapes = {"links": ({"time", "capacity"}, {"distance"}), "bpr": ({"alpha", "beta"}, set())}
    for key, (want, optional) in shapes.items():
        if not isinstance(opts[key], dict) or not want <= set(opts[key]) <= want | optional:
            more = f", and may have {sorted(optional)}" if optional else ""
            raise SpecError(f"{where}: {key}: is a mapping of {sorted(want)}{more}")
    if "turns" in opts:
        named = opts["turns"]
        if not isinstance(named, dict) or not named or not set(named) <= {"minutes", "banned"}:
            raise SpecError(f"{where}: turns: is a mapping of minutes, banned or both to columns of turns")
    for key in ("periods", "classes"):
        if not isinstance(opts[key], dict) or not opts[key]:
            raise SpecError(f"{where}: {key}: is a mapping with at least one entry")
    for period, hours in opts["periods"].items():
        if not is_number(hours) or hours <= 0:
            raise SpecError(f"{where}: periods: {period}: is how many hours the period lasts, above 0, not {hours!r}")
    if str(opts["algorithm"]).lower() not in ALGORITHMS:
        raise SpecError(
            f"{where}: algorithm: is one of {', '.join(ALGORITHMS)}, not {opts['algorithm']!r}"
            f"{near(str(opts['algorithm']), ALGORITHMS)}"
        )
    opts = {**opts, "algorithm": str(opts["algorithm"]).lower(), "gap": _gap(opts["gap"], where)}
    rounds, cores = opts["max_iterations"], opts["cores"]
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
        raise SpecError(f"{where}: max_iterations: is a whole number, 1 or more, not {rounds!r}")
    if isinstance(cores, bool) or not isinstance(cores, int):
        raise SpecError(f"{where}: cores: is a whole number, not {cores!r}")
    if "scale" in opts and not (is_number(opts["scale"]) and opts["scale"] > 0):
        raise SpecError(f"{where}: scale: is a number above 0, not {opts['scale']!r}")
    if len(opts["classes"]) > len(MODES):
        raise SpecError(f"{where}: classes: has {len(opts['classes'])} entries; AequilibraE takes {len(MODES)} at most")
    written: set[str] = set()
    classes = {}
    for name, c in opts["classes"].items():
        if not isinstance(c, dict) or not ("trips" in c or c.get("skims")) or not isinstance(c.get("skims", {}), dict):
            raise SpecError(f"{where}: class {name} needs skims:, such as {{time: CAR_TIME}}, or trips:")
        extra = sorted(set(c) - {"cost", "closed", "pce", "skims", "trips", "modes", "occupancy", "from", "where"})
        if extra:
            raise SpecError(f"{where}: class {name} has unknown keys {extra}")
        if not is_number(c.get("pce", 1)) or c.get("pce", 1) <= 0:
            raise SpecError(f"{where}: class {name}: pce: is a number above 0, not {c['pce']!r}")
        trips = c.get("trips", [])
        trips = [trips] if isinstance(trips, str) else trips
        if not isinstance(trips, list) or not all(isinstance(t, str) for t in trips) or ("trips" in c and not trips):
            raise SpecError(f"{where}: class {name}: trips: names a matrix of the skims, or a list of them")
        classes[name] = {**c, "skims": c.get("skims", {}), "trips": trips}
        twice = sorted(written & set(classes[name]["skims"].values()))
        if twice:
            raise SpecError(f"{where}: two classes write the skims {twice}")
        written |= set(classes[name]["skims"].values())
    opts = {**opts, "classes": classes}
    if "transit" in opts:
        opts = {**opts, "transit": check_skims(where, opts["transit"])}
        twice = sorted(written & set(transit_skim_names(opts)))
        if twice:
            raise SpecError(f"{where}: a road class and a transit class both write the skims {twice}")
    return {"scale": 1.0, **opts}


def _gap(given, where: str) -> float:
    """gap: as a number: YAML reads 1e-4, which has no decimal point, as text."""
    try:
        gap = float("nan" if isinstance(given, bool) else given)
    except (TypeError, ValueError):
        gap = float("nan")
    if not gap >= 0:
        raise SpecError(f"{where}: gap: is the relative gap to stop at, such as 0.0001, not {given!r}")
    return gap


def transit_skim_names(opts: dict) -> list[str]:
    """The skims transit: writes, in its classes' order."""
    t = opts.get("transit")
    if not isinstance(t, dict) or not isinstance(t.get("classes"), dict):
        return []
    return [
        name
        for c in t["classes"].values()
        if isinstance(c, dict) and isinstance(c.get("skims"), dict)
        for names in c["skims"].values()
        for name in skim_names(names)
    ]
