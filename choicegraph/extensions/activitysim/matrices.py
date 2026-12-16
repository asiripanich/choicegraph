"""ActivitySim's write_trip_matrices: the matrices an od_matrices step summed, as OMX
files in the run folder's matrices/.

    - od_matrices: {name: trip_matrices, from: trips, ...}   # counts the trips
    - python: matrices.write_trip_matrices
      reads: [od_matrices.trip_matrices]
      writes: []
      with:
        matrices: trip_matrices
        files: {AM: trips_am.omx, PM: trips_pm.omx}   # one file a period
        mapping: zone_number                          # the name of the files' zone lookup

Each file holds one matrix a class, named <class>_<period>, all zeros where no trip
was counted. Needs h5py (the omx extra).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np

from choicegraph.core.project import StepContext
from choicegraph.data import DataError
from choicegraph.skimstore import SkimStoreWriter, export_omx
from choicegraph.spec import SpecError


def write_trip_matrices(step: StepContext) -> None:
    where = "activitysim.write_trip_matrices"
    opts = step.step.options.get("with") or {}
    unknown = sorted(set(opts) - {"matrices", "files", "mapping"})
    if unknown or not isinstance(opts.get("files"), dict) or not opts["files"]:
        raise SpecError(f"{where}: with: takes matrices:, files: (period: file name) and mapping:; unknown: {unknown}")
    name = str(opts.get("matrices", "demand"))
    od = step.matrices(name)
    files = {str(period): str(file) for period, file in opts["files"].items()}
    missing = sorted({period for _, period in od.keys()} - set(files))
    if missing:
        raise DataError(f"{where}: od_matrices.{name} holds periods {missing} that files: gives no file for")
    stepdef = next(  # for its classes, so that a class with no trips is written too
        s
        for package in step.project.declarations.packages.values()
        for s in package.steps
        if s.kind == "od_matrices" and s.target == name
    )
    try:
        import h5py  # noqa: F401  (export_omx needs it)
    except ImportError as e:
        raise DataError(f"{where}: writing OMX needs h5py (install choicegraph[omx])") from e

    zones = np.asarray(od.zone_ids)
    n = len(zones)
    folder = step.project.run_dir / "matrices"
    folder.mkdir(parents=True, exist_ok=True)
    mapping = str(opts.get("mapping", "zone_number"))
    for period, file in files.items():
        with tempfile.TemporaryDirectory(dir=folder, prefix=".store_") as tmp:
            with SkimStoreWriter(Path(tmp) / "store", zones, dtype="float64", overwrite=True) as w:
                for cls in stepdef.options["classes"]:
                    m = od.get((cls, period))  # one dense matrix at a time
                    w.add(cls, period, np.zeros((n, n)) if m is None else m)
                    del m
            export_omx(Path(tmp) / "store", folder / file, sep="_", mapping=mapping)
