"""Road assignment: a loop's trip matrices onto the links table, and the congested
times back into the skims.

    - python: supply.assign            # the project's function, which calls assign_roads(step)
      reads: [links, od_matrices.demand]
      writes: [skims.CAR_TIME, skims.CAR_DIST]
      with:
        matrices: demand               # leave out for the skims of the empty network
        periods: {AM: 4, MD: 5}        # the skims' periods, and how many hours each lasts
        links:                         # columns of links
          time: free_flow_time         # minutes
          capacity: capacity           # vehicles an hour
        bpr: {alpha: 0.15, beta: 4}    # numbers, or columns of links
        classes:                       # classes of the matrices
          car:
            cost: cost_{period}        # minutes added to the time when choosing a path, such as a toll
            closed: no_cars_{period}   # true on links the class can't use
            pce: 1
            skims: {time: CAR_TIME, distance: CAR_DIST}   # time, or a column of links summed on the path
        algorithm: bfw                 # any of AequilibraE's
        gap: 1e-4                      # stop at this relative gap
        max_iterations: 100
        cores: 4
        scale: 1                       # times the demand, for a run on a sample of households

cost:, closed:, pce: and scale: may be left out. Each period is assigned on its own, with
its classes together. A class's skims follow the cheapest path at the final times. Within
a zone, a skim is half the one to the nearest other zone.

The run folder's assignment/links.parquet holds each link's final time and volumes.
"""

from __future__ import annotations

import os
import warnings
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from choicegraph.core.project import StepContext
from choicegraph.data import DataError
from choicegraph.spec import SpecError

CLOSED = 1e9  # minutes added to a link a class can't use, so that no path with another way takes it
_SETTINGS = {"periods", "links", "bpr", "classes", "algorithm", "gap", "max_iterations", "cores"}
_OPTIONAL = {"matrices", "scale"}


@dataclass
class RoadClass:
    """One class of vehicles in one period, its arrays in the order of the links."""

    name: str
    demand: np.ndarray  # vehicles, zones x zones
    cost: np.ndarray  # minutes a link adds to its time
    closed: np.ndarray
    pce: float = 1.0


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

    def graph(self, cls: RoadClass, time: np.ndarray, sums: dict[str, np.ndarray] | None = None):
        """AequilibraE's graph for a class, its paths chosen on `time` and the class's costs."""
        import pandas as pd
        from aequilibrae.paths import Graph

        n = len(self.from_node)
        fixed = cls.cost + np.where(cls.closed, CLOSED, 0.0)
        g = Graph()
        g.mode = "c"
        g.network = pd.DataFrame(
            {
                "link_id": np.arange(1, n + 1),
                "a_node": self.from_node,
                "b_node": self.to_node,
                "direction": np.ones(n, np.int8),
                "free_time": self.time,
                "capacity": self.capacity,
                "alpha": self.alpha,
                "beta": self.beta,
                "fixed": fixed,
                "cost": time + fixed,
                "closed": cls.closed.astype(np.float64),
                **{f"sum_{k}": v for k, v in (sums or {}).items()},  # so that a skim named cost stays its own
            }
        )
        g.prepare_graph(self.zones.astype(np.int64))
        g.set_blocked_centroid_flows(True)
        return g


@dataclass
class Loaded:
    """What an assignment leaves on the links, in their order."""

    time: np.ndarray
    volumes: dict[str, np.ndarray] = field(default_factory=dict)  # by class, vehicles
    gap: float = 0.0
    iterations: int = 0


def equilibrium(
    roads: Roads, classes: list[RoadClass], *, algorithm: str, gap: float, max_iterations: int, cores: int
) -> Loaded:
    """Assign the classes together until no driver could save time on another path."""
    n = len(roads.time)
    volumes = {c.name: np.zeros(n) for c in classes}
    driven = [c for c in classes if c.demand.sum() > 0]  # a class with no trips costs a path search each iteration
    if not driven:
        return Loaded(roads.time.copy(), volumes)
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.paths import TrafficAssignment, TrafficClass

    loaded = []
    for c in driven:
        m = AequilibraeMatrix()
        m.create_empty(zones=len(roads.zones), matrix_names=["trips"], memory_only=True)
        m.index[:] = roads.zones
        m.matrix["trips"][:, :] = c.demand
        m.computational_view(["trips"])
        g = roads.graph(c, roads.time)
        g.set_graph("free_time")
        g.set_skimming([])
        tc = TrafficClass(c.name, g, m)
        tc.set_pce(c.pce)
        tc.set_fixed_cost("fixed")
        loaded.append(tc)
    a = TrafficAssignment()
    a.set_classes(loaded)
    a.set_vdf("BPR")
    a.set_vdf_parameters({"alpha": "alpha", "beta": "beta"})
    a.set_capacity_field("capacity")
    a.set_time_field("free_time")
    a.set_algorithm(algorithm)
    a.set_cores(cores)
    a.max_iter = max_iterations
    a.rgap_target = gap
    a.execute(log_specification=False)
    report = a.report()
    for c, tc in zip(driven, loaded, strict=True):
        v = tc.results.get_load_results()["trips_ab"]
        volumes[c.name] = v.reindex(np.arange(1, n + 1), fill_value=0.0).to_numpy(np.float64)
    last = report.iloc[-1]
    return Loaded(np.array(a.congested_time), volumes, float(last["rgap"]), int(last["iteration"]))


def skim(roads: Roads, cls: RoadClass, time: np.ndarray, sums: dict[str, np.ndarray], cores: int) -> dict:
    """Each of `sums` (link values) added up along the class's cheapest paths at `time`."""
    g = roads.graph(cls, time, sums)
    g.set_graph("cost")
    g.set_skimming(["cost", "closed", *(f"sum_{name}" for name in sums)])
    skims = g.compute_skims(cores=cores).results.skims
    cost = np.array(skims.matrix["cost"])
    away = ~np.eye(len(roads.zones), dtype=bool)
    # a closed link on the cheapest path, not a high cost: jammed roads can cost anything
    stuck = away & ((np.array(skims.matrix["closed"]) > 0) | ~np.isfinite(cost))
    if stuck.any():
        pairs = [(int(roads.zones[o]), int(roads.zones[d])) for o, d in np.argwhere(stuck)[:5]]
        raise DataError(f"class {cls.name}: no open path for {int(stuck.sum())} zone pairs, such as {pairs}")
    out = {}
    for name in sums:
        m = np.array(skims.matrix[f"sum_{name}"])
        if len(m) > 1:
            np.fill_diagonal(m, np.where(away, m, np.inf).min(axis=1) / 2)
        out[name] = m
    return out


def assign_roads(step: StepContext) -> None:
    """Assign the matrices a loop summed and write the congested skims (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.step.options.get("with") or {}
    _check(where, opts)
    os.environ.setdefault("AEQ_SHOW_PROGRESS", "FALSE")  # its progress bars would fill a run's output
    try:
        import aequilibrae  # noqa: F401 - only to say plainly that it is missing
    except ImportError as e:
        raise DataError(f"{where}: needs AequilibraE (install choicegraph[aequilibrae])") from e

    links = step.table("links").sort("link_id")
    if not links.height:
        raise DataError(f"{where}: the links table is empty")

    def column(name, what: str) -> np.ndarray:
        """A column of links, or one number for them all."""
        if isinstance(name, (int, float)) and not isinstance(name, bool):
            return np.full(links.height, float(name))
        if name not in links.columns:
            raise DataError(f"{where}: {what}: links has no column {name!r}")
        s = links[name]
        if s.null_count():
            raise DataError(f"{where}: {what}: {s.null_count()} links have no {name}")
        return s.to_numpy().astype(np.float64)

    demand = step.matrices(opts["matrices"]) if "matrices" in opts else None
    if demand is not None:
        summed = next(
            s.options["classes"]
            for package in step.project.declarations.packages.values()
            for s in package.steps
            if s.kind == "od_matrices" and s.target == opts["matrices"]
        )
        strange = sorted(set(opts["classes"]) - set(summed))
        if strange:
            raise DataError(
                f"{where}: od_matrices.{opts['matrices']} has no classes {strange}; it has {sorted(summed)}"
            )
        strange = sorted({p for c, p in demand.keys() if c in opts["classes"]} - set(opts["periods"]))
        if strange:
            raise DataError(f"{where}: the matrices hold trips in periods {strange}, which periods: does not list")
    run = {k: opts[k] for k in ("algorithm", "max_iterations", "cores")} | {"gap": float(opts["gap"])}
    flows, results = [], []
    skims = step.project.world.skims_for(step.year)
    if skims is None:
        raise DataError(f"{where}: the year has no skims to take the zones from")
    zones = np.asarray(skims.whole.zone_ids)
    with step.write_skims() as w:
        ends = np.concatenate([links["from_node"].to_numpy(), links["to_node"].to_numpy()])
        missing = sorted(set(zones.tolist()) - set(ends.tolist()))
        if missing:
            raise DataError(f"{where}: no link reaches zones {missing[:5]}")
        for period, hours in opts["periods"].items():
            roads = Roads(
                links["from_node"].to_numpy(),
                links["to_node"].to_numpy(),
                column(opts["links"]["time"], "time"),
                column(opts["links"]["capacity"], "capacity") * hours,
                column(opts["bpr"]["alpha"], "bpr alpha"),
                column(opts["bpr"]["beta"], "bpr beta"),
                zones,
            )
            for what, values in (("time", roads.time), ("capacity", roads.capacity)):
                if not (values > 0).all():
                    raise DataError(f"{where}: {what}: {int((~(values > 0)).sum())} links are not above 0")
            classes = []
            for name, c in opts["classes"].items():
                trips = demand.cells.get((name, period)) if demand is not None else None
                classes.append(
                    RoadClass(
                        name,
                        np.zeros((len(zones),) * 2) if trips is None else trips * float(opts.get("scale", 1)),
                        column(_for(c.get("cost", 0), period), f"{name} cost"),
                        column(_for(c.get("closed", 0), period), f"{name} closed") > 0,
                        float(c.get("pce", 1)),
                    )
                )
            done = equilibrium(roads, classes, **run)
            results.append(done)
            if done.gap > run["gap"]:
                warnings.warn(
                    f"{where}: {period}: the assignment stopped after {done.iterations} iterations at a gap of "
                    f"{done.gap:.1e}, above gap: {run['gap']:.1e}; raise max_iterations:",
                    stacklevel=2,
                )
            volume = sum((c.pce * done.volumes[c.name] for c in classes), np.zeros(links.height))
            flows.append(
                links.select("link_id", "from_node", "to_node").with_columns(
                    pl.lit(period).alias("period"),
                    pl.Series("time", done.time),
                    pl.Series("volume", volume),
                    pl.Series("volume_to_capacity", volume / roads.capacity),
                    *(pl.Series(f"volume_{k}", v) for k, v in done.volumes.items()),
                )
            )
            for c in classes:
                names = opts["classes"][c.name]["skims"]
                sums = {m: done.time if m == "time" else column(m, f"{c.name} skims") for m in names}
                for measure, m in skim(roads, c, done.time, sums, opts["cores"]).items():
                    w.add(names[measure], period, m)
    if demand is None:
        return
    out = pl.concat(flows)
    folder = step.project.run_dir / "assignment"
    folder.mkdir(parents=True, exist_ok=True)
    out.write_parquet(folder / "links.parquet")
    if step.step.options.get("loop"):
        step.report(
            gap=max(r.gap for r in results),
            assignment_iterations=max(r.iterations for r in results),
            vehicle_hours=float((out["volume"] * out["time"]).sum()) / 60,
        )


def _for(name, period: str):
    """A column name with its {period} filled in."""
    return name.replace("{period}", period) if isinstance(name, str) else name


def _check(where: str, opts: dict) -> None:
    missing, unknown = sorted(_SETTINGS - set(opts)), sorted(set(opts) - _SETTINGS - _OPTIONAL)
    if missing or unknown:
        raise SpecError(f"{where}: with: needs {missing or 'nothing more'} and has unknown keys {unknown or 'none'}")
    shapes = {"links": {"time", "capacity"}, "bpr": {"alpha", "beta"}}
    for key, want in shapes.items():
        if not isinstance(opts[key], dict) or set(opts[key]) != want:
            raise SpecError(f"{where}: {key}: is a mapping of {sorted(want)}")
    for key in ("periods", "classes"):
        if not isinstance(opts[key], dict) or not opts[key]:
            raise SpecError(f"{where}: {key}: is a mapping with at least one entry")
    written: set[str] = set()
    for name, c in opts["classes"].items():
        if not isinstance(c, dict) or not isinstance(c.get("skims"), dict) or not c["skims"]:
            raise SpecError(f"{where}: class {name} needs skims:, such as {{time: CAR_TIME}}")
        extra = sorted(set(c) - {"cost", "closed", "pce", "skims"})
        if extra:
            raise SpecError(f"{where}: class {name} has unknown keys {extra}")
        twice = sorted(written & set(c["skims"].values()))
        if twice:
            raise SpecError(f"{where}: two classes write the skims {twice}")
        written |= set(c["skims"].values())
