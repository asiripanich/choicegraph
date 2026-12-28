"""Who uses each road and each transit line: the volumes of an assignment, split by who makes the trips.

    # models/road_users.yaml, after the loop
    like: assign                     # the roads, classes and periods of the assignment
    with:
      matrices: users                # an od_matrices step with by:, of the trips of the last pass

    # models/users.yaml
    od_matrices:
      ...                            # as the assignment's own
      by: {income: person.household.income_segment, purpose: primary_purpose}

The road assignment leaves the times that its greatest loads were made at (paths.npz, up to start.KEPT of them each period). The step puts
the trips of every group on the paths that were cheapest at each of these times, all groups of a class at once, and shares each
class's volume (links.parquet) out as they find it. So on a road the groups' vehicles add up to the assignment's, and which of several paths
their trips take is as near as those loads come to all of them: a road that only the smaller loads used has no groups. What `trips:` brings to a class from a file has no group, and
is left over.

The run folder's outputs/<package>/road_users.parquet has a row for each link, period and value: `by`, `value`, the `vehicles`, and
`sampled`, about how many trips of the run they stand for, which says how far to trust them.

Transit needs no step of its own: transit_assign writes transit_users.parquet when its matrices have by: (transit.py).
"""

from __future__ import annotations

import gc
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extend import DataError, OdMatrices, SpecError, StepContext

from .roads import MODES, RoadClass, Roads, _Links
from .start import PATHS, cheapest
from .transit import needs_aequilibrae, skim_zones

OTHERS = ("", "")  # what goes by no group: the trips of a file


def road_users(step: StepContext) -> None:
    """Split the volumes of the last road assignment by who drives (see the module)."""
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options
    needs_aequilibrae(where)
    links = _Links(step.table("links").sort("link_id"), opts, where)
    demand = step.matrices(opts["matrices"])
    if demand.groups is None:
        raise SpecError(f"{where}: od_matrices.{opts['matrices']} has no by:, which says how to split the trips")
    paths, volumes = _left(step.outputs, links.table["link_id"].to_numpy(), where)
    zones = skim_zones(step, where)
    roads = links.roads(zones)
    out = []
    for period in opts["periods"]:
        if f"time {period}" not in paths:
            continue
        times, shares = paths[f"time {period}"], paths[f"share {period}"]
        whole = volumes.filter(pl.col("period") == period).sort("link_id")
        found: dict[tuple[str, str], np.ndarray] = {}
        stand_for: dict[tuple[str, str], np.ndarray] = {}
        for c in links.classes(step, period, None, len(zones)):
            groups = _demands(step, links, c.name, period, demand)
            if not groups:
                continue
            loads = _loads(roads, c, list(groups.values()), times, shares, int(opts["cores"]))
            by = next(k for k, _ in groups)
            all_trips = sum(v for (k, _), v in zip(groups, loads, strict=True) if k in (by, OTHERS[0]))
            volume = whole[f"volume_{c.name}"].to_numpy()
            part = np.divide(volume, all_trips, out=np.zeros(len(volume)), where=all_trips > 0)
            trips = float(opts["scale"]) * demand.sparse[c.name, period].trips.sum()
            each = demand.rows[c.name, period] / trips  # sampled trips a vehicle
            for group, load in zip(groups, loads, strict=True):
                if group != OTHERS:
                    found[group] = found.get(group, 0.0) + part * load
                    stand_for[group] = stand_for.get(group, 0.0) + part * load * each
        out += [
            users_table("link_id", whole["link_id"], period, group, {"vehicles": v, "sampled": stand_for[group]})
            for group, v in found.items()
        ]
    if not out:
        raise DataError(f"{where}: no trip of od_matrices.{opts['matrices']} is on a road")
    pl.concat(out).write_parquet(step.outputs / "road_users.parquet")


def users_table(
    key: str, ids: pl.Series, period: str, group: tuple[str, str], measures: dict[str, np.ndarray]
) -> pl.DataFrame:
    """The rows of one group in a period, on the links or pieces of lines that it uses."""
    of = pl.DataFrame({key: ids, **{k: pl.Series(v, dtype=pl.Float32) for k, v in measures.items()}})
    said = [pl.lit(v).alias(k) for k, v in zip(("period", "by", "value"), (period, *group), strict=True)]
    return of.filter(pl.any_horizontal(pl.col(*measures) > 0)).select(key, *said, *measures)


def _left(folder: Path, links: np.ndarray, where: str) -> tuple[dict[str, np.ndarray], pl.DataFrame]:
    """What the package's road assignment left in the run's folder: the times of its loads, and the volumes."""
    if not (folder / PATHS).exists() or not (folder / "links.parquet").exists():
        raise DataError(f"{where}: splits what aequilibrae.assign put on the roads; run that step before this one")
    with np.load(folder / PATHS) as z:
        paths = {k: z[k] for k in z.files}
    if not np.array_equal(paths["links"], links):
        raise DataError(f"{where}: the links are not those of the last assignment; run it again")
    return paths, pl.read_parquet(folder / "links.parquet")


def _demands(
    step: StepContext, links: _Links, name: str, period: str, demand: OdMatrices
) -> dict[tuple[str, str], np.ndarray]:
    """A class's vehicles in the period, by group; and those from a file, which have none. Empty where it has no trips of the
    run."""
    split = demand.split(name, period)
    if not split:
        return {}
    scale = float(links.opts["scale"])
    out = {(by, value): demand.full(cells) * scale for by, its in split.items() for value, cells in its.items()}
    if links.opts["classes"][name]["trips"]:
        none = OdMatrices(demand.name, demand.zone_ids)
        out[OTHERS] = links.trips(step, name, period, none)
    return out


def _loads(
    roads: Roads, cls: RoadClass, trips: list[np.ndarray], times: np.ndarray, shares: np.ndarray, cores: int
) -> list[np.ndarray]:
    """The vehicles of each group on each link: a share of its trips on the paths that are cheapest at each of the times."""
    from aequilibrae.matrix import AequilibraeMatrix
    from aequilibrae.traffic import TrafficClass
    from aequilibrae.traffic.vdf import bpr

    m = AequilibraeMatrix(index=roads.zones.astype(np.int64))
    for i, t in enumerate(trips):  # one path search finds the way of them all
        m[f"group_{i}"] = t
    made = cheapest(list(times), groups=True)
    a = made(
        network=roads.network([cls]),
        classes=[TrafficClass(name="class", mode=MODES[0], cost="free_time", demand=m, fixed_cost_field="fixed_0")],
        time_field="free_time",
        capacity_field="capacity",
        vdf=bpr,
        name_mapping={"alpha": "alpha", "beta": "beta"},
        algorithm="all-or-nothing",
    )
    a.execute(cores=cores, log_specification=False)
    whole = float(shares.sum())
    out = sum(share / whole * loads for share, (loads,) in zip(shares, a.assignment.volumes, strict=True))
    a.assignment = None
    del a, m
    gc.collect()  # as roads.equilibrium does
    return list(np.asarray(out).T)
