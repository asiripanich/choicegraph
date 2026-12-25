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
      bpr: {alpha: 0.15, beta: 4}    # numbers, or columns of links
      classes:                       # classes of the matrices
        car:
          cost: cost_{period}        # minutes added to the time when choosing a path, such as a toll
          closed: no_cars_{period}   # true on links the class can't use
          pce: 1
          skims: {time: CAR_TIME, distance: CAR_DIST}   # time, or a column of links summed on the path
          modes: [drive]             # modes and occupancy are for the od_matrices step that shares this file
      gap: 1e-4                      # stop when drivers could save no more than this share of their time and costs
      max_iterations: 100
      scale: 1                       # times the demand, for a run on a sample of households

The step reads links and od_matrices.<matrices> and writes each skim a class names; the package
does not list them. classes: may be `file.yaml#key`, the file the od_matrices step reads its modes from.
cost:, closed:, pce: and scale: may be left out. Each period is assigned on its own, with
its classes together (equilibrium.py). A class's skims follow the cheapest path at the final times. Within
a zone, a skim is half the one to the nearest other zone.

In a loop, each pass starts from the volumes that the last one ended with. The first pass stops at FIRST_PASS times
the gap: the next one has other trips (the first pass's leave the average), and needs no more than its times.

The run folder's outputs/<package>/links.parquet holds each link's final time and volumes, and its distance when
links: names one (`choicegraph compare` sums volume times distance and volume times time from it).

With transit:, the step also skims the transit lines on the roads as it assigned them, into the same skim
version (models read one version at a time, so road and transit skims come together):

        transit:
          classes: models/classes.yaml#transit   # each with lines: and skims: {measure: SKIM, ...}
          walk: {speed: 3, access: 0.75, transfer: 0.75}
          wait: 0.5                    # the share of the headway a rider waits on average
          per_minute: 100              # the skims' units a minute (MTC's are hundredths); boardings are counts

It reads transit_segments and walk_links (see transit.py). A piece of a line whose road_link names a link
takes that link's time in the period plus the piece's delay; the others keep their minutes.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, replace
from typing import NamedTuple

import numpy as np
import polars as pl

from choicegraph.extend import DataError, OdMatrices, SpecError, StepContext

from .equilibrium import Loaded, RoadClass, Roads, Start, equilibrium
from .transit import (
    check_skims,
    lines_and_walks,
    skim_names,
    skim_transit,
    skim_zones,
    with_road_times,
)

_SETTINGS = {"periods", "links", "bpr", "classes", "gap", "max_iterations"}
_OPTIONAL = {"matrices", "scale", "transit"}
FIRST_PASS = 10  # times gap: is near enough in the first pass of a loop


def skim(roads: Roads, cls: RoadClass, time: np.ndarray, sums: dict[str, np.ndarray]) -> dict:
    """Each of `sums` (link values) added up along the class's cheapest paths at `time`."""
    least, out = roads.paths.skim(cls.costs(time), sums)
    stuck = np.isinf(least)
    if stuck.any():
        pairs = [(int(roads.zones[o]), int(roads.zones[d])) for o, d in np.argwhere(stuck)[:5]]
        raise DataError(f"class {cls.name}: no open path for {int(stuck.sum())} zone pairs, such as {pairs}")
    away = ~np.eye(len(least), dtype=bool)
    for m in out.values():
        if len(m) > 1:
            np.fill_diagonal(m, np.where(away, m, np.inf).min(axis=1) / 2)
    return out


@dataclass
class _Links:
    """The links table, sorted by link, and what the settings make of its columns."""

    table: pl.DataFrame
    opts: dict
    where: str  # what a message starts with

    def column(self, name, what: str) -> np.ndarray:
        """A column of links, or one number for them all."""
        if isinstance(name, (int, float)) and not isinstance(name, bool):
            return np.full(self.table.height, float(name))
        if name not in self.table.columns:
            raise DataError(f"{self.where}: {what}: links has no column {name!r}")
        s = self.table[name]
        if s.null_count():
            raise DataError(f"{self.where}: {what}: {s.null_count()} links have no {name}")
        return s.to_numpy().astype(np.float64)

    def roads(self, zones: np.ndarray) -> Roads:
        """The empty network, with the capacity of an hour."""
        a, b = self.table["from_node"].to_numpy(), self.table["to_node"].to_numpy()
        missing = sorted(set(zones.tolist()) - set(a.tolist()) - set(b.tolist()))
        if missing:
            raise DataError(f"{self.where}: no link reaches zones {missing[:5]}")
        time, capacity = (self.column(self.opts["links"][what], what) for what in ("time", "capacity"))
        alpha, beta = (self.column(self.opts["bpr"][what], f"bpr {what}") for what in ("alpha", "beta"))
        return Roads(a, b, time, capacity, alpha, beta, zones)

    def classes(self, period: str, demand: OdMatrices | None, n_zones: int) -> list[RoadClass]:
        """The classes in the period, with their trips (none without demand)."""
        out, scale = [], float(self.opts["scale"])
        for name, c in self.opts["classes"].items():
            trips = None if demand is None else demand.get((name, period))
            out.append(
                RoadClass(
                    name,
                    np.zeros((n_zones, n_zones)) if trips is None else trips * scale,
                    self.column(_for(c.get("cost", 0), period), f"{name} cost"),
                    self.column(_for(c.get("closed", 0), period), f"{name} closed") > 0,
                    float(c.get("pce", 1)),
                )
            )
        return out


class _Last(NamedTuple):
    """What the step keeps of a pass of the loop, for the next one to start from."""

    links: pl.DataFrame
    demand: OdMatrices
    loaded: dict[str, Loaded]  # by period

    def start(self, period: str, links: pl.DataFrame, scale: float) -> Start | None:
        """The period's equilibrium and its trips; None when the roads are others now."""

        def trips(name: str) -> np.ndarray:
            then, n = self.demand.get((name, period)), len(self.demand.zone_ids)
            return np.zeros((n, n)) if then is None else then * scale

        return Start(self.loaded[period], trips) if links.equals(self.links) else None


def _check_values(where: str, roads: Roads, classes: list[RoadClass]) -> None:
    """Stop at a number that no road can have."""
    wrong = {
        "time: {} links are not above 0, or infinite": (roads.time > 0) & np.isfinite(roads.time),
        "capacity: {} links are not above 0": roads.capacity > 0,
        "bpr alpha: {} links are below 0, or infinite": (roads.alpha >= 0) & np.isfinite(roads.alpha),
        "bpr beta: {} links are below 1, or infinite": (roads.beta >= 1) & np.isfinite(roads.beta),
        **{
            f"{c.name} cost: {{}} open links take less than no time with it, or for ever (closed: closes a link)": c.closed
            | (np.isfinite(c.cost) & (roads.time + c.cost >= 0))
            for c in classes
        },
    }
    for message, fine in wrong.items():
        if not fine.all():
            raise DataError(f"{where}: {message.format(int((~fine).sum()))}")


def assign_roads(step: StepContext) -> None:
    """Assign the matrices a loop summed and write the congested skims (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options
    links = _Links(step.table("links").sort("link_id"), opts, where)
    if not links.table.height:
        raise DataError(f"{where}: the links table is empty")
    demand = _demand(step, opts, where) if "matrices" in opts else None
    gap = float(opts["gap"]) * (FIRST_PASS if step.goes_on else 1)
    last: _Last | None = step.kept() if demand is not None else None
    zones = skim_zones(step, where)
    distance = links.column(opts["links"]["distance"], "distance") if "distance" in opts["links"] else None
    transit = opts.get("transit")
    if transit is not None:
        lines = lines_and_walks(step, where, list(opts["periods"]), transit["walk"], zones.astype(np.int64))
    flows, results = [], {}
    with step.write_skims() as w:
        empty = links.roads(zones)
        for period, hours in opts["periods"].items():
            roads = replace(empty, capacity=empty.capacity * hours)
            roads.paths = empty.paths  # they do not depend on the period
            classes = links.classes(period, demand, len(zones))
            _check_values(where, roads, classes)
            start = None if last is None else last.start(period, links.table, float(opts["scale"]))
            done = equilibrium(roads, classes, gap=gap, max_iterations=opts["max_iterations"], start=start)
            if done.gap > gap:
                warnings.warn(
                    f"{where}: {period}: the assignment stopped after {done.iterations} iterations at a gap of "
                    f"{done.gap:.1e}, above {gap:.1e}; raise max_iterations:",
                    stacklevel=2,
                )
            results[period] = done
            flows.append(_flows(links.table, period, roads, classes, done, distance))
            for c in classes:
                names = opts["classes"][c.name]["skims"]
                sums = {m: done.time if m == "time" else links.column(m, f"{c.name} skims") for m in names}
                for measure, m in skim(roads, c, done.time, sums).items():
                    w.add(names[measure], period, m)
            if transit is not None:  # the lines on the roads as assigned: a bus on a road takes its time
                segments, near = lines
                timed = with_road_times(segments, links.table["link_id"].to_numpy(), done.time, where)
                skims = skim_transit(timed, period, near, zones.astype(np.int64), transit)
                for name, found in skims:
                    for measure, names in transit["classes"][name]["skims"].items():  # written as each is found
                        m = found[measure] * (1.0 if measure == "boardings" else float(transit["per_minute"]))
                        for skim_name in skim_names(names):
                            w.add(skim_name, period, m)
    if demand is None:
        return
    out = pl.concat(flows)
    out.write_parquet(step.outputs / "links.parquet")
    if step.loop:
        step.keep(_Last(links.table, demand, results))
        step.report(
            gap=max(r.gap for r in results.values()),
            assignment_iterations=max(r.iterations for r in results.values()),
            vehicle_hours=float((out["volume"] * out["time"]).sum()) / 60,
        )


def _demand(step: StepContext, opts: dict, where: str) -> OdMatrices:
    """The matrices the step loads, which have every class of the settings and no period the settings leave out."""
    name = opts["matrices"]
    demand = step.matrices(name)
    summed = step.declarations.matrix_classes(name)
    assert summed is not None  # step.matrices found what the step sums
    strange = sorted(set(opts["classes"]) - set(summed))
    if strange:
        raise DataError(f"{where}: od_matrices.{name} has no classes {strange}; it has {sorted(summed)}")
    strange = sorted({p for c, p in demand.keys() if c in opts["classes"]} - set(opts["periods"]))
    if strange:
        raise DataError(f"{where}: the matrices hold trips in periods {strange}, which periods: does not list")
    return demand


def _flows(
    links: pl.DataFrame, period: str, roads: Roads, classes: list[RoadClass], done: Loaded, distance: np.ndarray | None
) -> pl.DataFrame:
    """The links' times and volumes in the period, as links.parquet holds them."""
    volume = sum((c.pce * done.volumes[c.name] for c in classes), np.zeros(links.height))
    return links.select("link_id", "from_node", "to_node").with_columns(
        pl.lit(period).alias("period"),
        pl.Series("time", done.time),
        pl.Series("volume", volume),
        pl.Series("volume_to_capacity", volume / roads.capacity),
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
    for key in ("periods", "classes"):
        if not isinstance(opts[key], dict) or not opts[key]:
            raise SpecError(f"{where}: {key}: is a mapping with at least one entry")
    written: set[str] = set()
    for name, c in opts["classes"].items():
        if not isinstance(c, dict) or not isinstance(c.get("skims"), dict) or not c["skims"]:
            raise SpecError(f"{where}: class {name} needs skims:, such as {{time: CAR_TIME}}")
        extra = sorted(set(c) - {"cost", "closed", "pce", "skims", "modes", "occupancy", "from", "where"})
        if extra:
            raise SpecError(f"{where}: class {name} has unknown keys {extra}")
        if not float(c.get("pce", 1)) > 0:
            raise SpecError(
                f"{where}: class {name}: pce: is how many cars a vehicle counts as, above 0, not {c['pce']}"
            )
        twice = sorted(written & set(c["skims"].values()))
        if twice:
            raise SpecError(f"{where}: two classes write the skims {twice}")
        written |= set(c["skims"].values())
    if "transit" in opts:
        opts = {**opts, "transit": check_skims(where, opts["transit"])}
        twice = sorted(written & set(transit_skim_names(opts)))
        if twice:
            raise SpecError(f"{where}: a road class and a transit class both write the skims {twice}")
    return {"scale": 1.0, **opts}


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
