"""Compare choicegraph's parking location probabilities with ActivitySim's on prototype_arc.

    python arc_parking_parity.py ASIM_OUT ARC_DATA SPEC_DIR

ASIM_OUT is an ActivitySim prototype_arc output folder from a run with parking_location
switched on (final_*.csv) holding asim_parking_probs.parquet from asim_parking_probs.py.
ARC_DATA holds skims.omx. SPEC_DIR holds the choicegraph spec
(tests/data/parking_location). The script builds a one-package choicegraph project on
ActivitySim's own trips, tours, persons and land use, computes the utilities of the same trips against the
same parking zones and prints one JSON line: trips matched, the largest probability
difference and the share of trips at each parking zone in both."""

import json
import shutil
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np
import polars as pl

from choicegraph.core.project import Project

from choicegraph.core.project_decl import ProjectDecl

from choicegraph.core.step_context import StepContext

asim, data_dir, spec_dir = (Path(a) for a in sys.argv[1:4])
work = Path(tempfile.mkdtemp())

with h5py.File(data_dir / "skims.omx") as f:
    zones = np.asarray(f["lookup/ZONE"][:]).astype(np.int64)
    np.save(work / "dist.npy", np.asarray(f["data/SOV_FREE_DISTANCE__MD"][:], dtype=np.float64))
np.save(work / "zones.npy", zones)

land = pl.read_csv(asim / "final_land_use.csv", infer_schema_length=None)
land.select("zone_id", "areatype", "PARKTOT", "PROPFREE", "PARKLNG", "PARKRATE", "PARKING_ZONE").write_parquet(
    work / "zones.parquet"
)
pl.read_csv(asim / "final_persons.csv", infer_schema_length=None).select(
    "person_id", pl.col("free_parking_at_work").cast(pl.Boolean)
).write_parquet(work / "persons.parquet")
pl.read_csv(asim / "final_tours.csv", infer_schema_length=None).select(
    "tour_id", "tour_type", "tour_category"
).write_parquet(work / "tours.parquet")
pl.read_csv(asim / "final_trips.csv", infer_schema_length=None).select(
    "trip_id", "trip_mode", "tour_id", "person_id", "origin", "destination"
).write_parquet(work / "trips.parquet")

(work / "data.py").write_text(
    f"""
import numpy as np
import polars as pl
from choicegraph.data import Skims

W = {str(work)!r}

def build(world, **_):
    world.add("zones", pl.read_parquet(W + "/zones.parquet"))
    world.use_skims(Skims(np.load(W + "/zones.npy").tolist(),
        {{("SOV_FREE_DISTANCE", "MD"): np.load(W + "/dist.npy")}}), "zones")
    world.add("persons", pl.read_parquet(W + "/persons.parquet"))
    world.add("tours", pl.read_parquet(W + "/tours.parquet"))
    trips = pl.read_parquet(W + "/trips.parquet")
    world.add("trips", trips.select("trip_id", "trip_mode"))
    for link, col in [("tour", "tour_id"), ("person", "person_id"), ("origin", "origin"), ("destination", "destination")]:
        world.link("trips." + link, trips["trip_id"], trips[col])
"""
)
pkg = work / "packages" / "trips"
(pkg / "models").mkdir(parents=True)
for f in spec_dir.iterdir():
    shutil.copy(f, pkg / "models" / f.name)
(pkg / "entities.yaml").write_text(
    """
entities:
  zones: {key: zone_id, attrs: [areatype, PARKTOT, PROPFREE, PARKLNG, PARKRATE, PARKING_ZONE]}
  persons: {key: person_id, attrs: [free_parking_at_work]}
  tours: {key: tour_id, attrs: [tour_type, tour_category]}
  trips:
    key: trip_id
    attrs: [trip_mode]
    links:
      tour: {to: tours}
      person: {to: persons}
      origin: {to: zones}
      destination: {to: zones}
      parking_zone: {to: zones}
"""
)
(pkg / "package.yaml").write_text(
    "package: trips\nskims: [SOV_FREE_DISTANCE]\nsteps:\n"
    "  - use: activitysim.parking_location_choice\n    spec: models/parking_location_choice.yaml\n"
)
(work / "project.yaml").write_text(
    "packages: [trips]\nseed: 1\nmethod: monte_carlo\ndata: data.py:build\nrun: [trips]\n"
)

p = Project(ProjectDecl.load(work))
pdecl = p.declarations.packages["trips"]
step = pdecl.steps[0]
model, compiled = p.compiled(step)
ctx = StepContext(p, pdecl, step, "micro")
snap = p.world.snapshot()
choosers = p._prepare(model, ctx, snap)
bound = compiled.bind(snap.context(model.choosers, choosers=choosers, table=ctx.table), choosers)
mine = pl.DataFrame({"trip_id": bound.ids.astype(np.int64)}).with_columns(
    pl.Series(str(z), bound.probabilities()[:, j]) for j, z in enumerate(bound.alt_ids)
)
# ActivitySim's columns are the parking zones in land use order
parking = land.filter(pl.col("PARKING_ZONE") == 1)["zone_id"].to_list()
theirs = pl.read_parquet(asim / "asim_parking_probs.parquet")
theirs = theirs.rename({str(j): str(z) for j, z in enumerate(parking)}).select("trip_id", *map(str, parking))
mine = mine.select(
    "trip_id", *[pl.col(str(z)) if str(z) in mine.columns else pl.lit(0.0).alias(str(z)) for z in parking]
)
both = theirs.join(mine, on="trip_id", suffix="_cg")
diff = np.abs(np.column_stack([both[str(z)] - both[f"{z}_cg"] for z in parking]))
print(
    json.dumps(
        {
            "asim_trips": theirs.height,
            "choicegraph_trips": mine.height,
            "matched": both.height,
            "max_abs_diff": float(diff.max()),
            "share_asim": {z: round(float(both[str(z)].mean()), 4) for z in parking},
            "share_choicegraph": {z: round(float(both[f"{z}_cg"].mean()), 4) for z in parking},
        }
    )
)
