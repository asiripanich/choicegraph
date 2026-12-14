"""Travel outside the region (SANDAG ABM3's external_* models).

People leave the region through external stations, zones on its edge. ABM3 looks up
each chooser's nearest station; nearest_station does it once per zone instead, so every
model that asks reads a zone column:

    - python: external.nearest_station
      description: each zone's nearest station on the region's edge
      skims: [DIST]
      reads: [zones]
      writes: [zones.closest_external_zone, zones.dist_to_external_zone]
      with: {stations: external_MAZ, nearest: {skim: DIST, period: MD}}

stations: names the zones column that is above 0 at the stations.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.spec import SpecError


def nearest_station(ctx) -> None:
    opts = ctx.step.options.get("with") or {}
    where = f"{ctx.package.name}.external.nearest_station"
    if "stations" not in opts or "skim" not in (opts.get("nearest") or {}):
        raise SpecError(f"{where}: with: needs stations: and nearest: {{skim: ..., period: ...}}")
    key = ctx.project.declarations.entities["zones"].key
    zones = ctx.table("zones").sort(key)
    ids = zones[key].to_numpy()
    stations = zones.filter(pl.col(opts["stations"]) > 0)[key].to_numpy()
    if not len(stations):
        raise SpecError(f"{where}: no zone has {opts['stations']} above 0")
    skims, how = ctx.skims, opts["nearest"]
    d = np.asarray(skims.matrix(str(how["skim"]), how.get("period")))
    d = d[np.ix_(skims.positions(ids), skims.positions(stations))]
    at = d.argmin(axis=1)
    distance = d[np.arange(len(ids)), at].astype(np.float64)
    ctx.world.update("zones", pl.DataFrame({key: ids, "dist_to_external_zone": distance}), ctx.year)
    ctx.world.link("zones.closest_external_zone", ids, stations[at], ctx.year)
