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

import numpy as np

from choicegraph.core.project import StepContext
from choicegraph.data import DataError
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
        import h5py
    except ImportError as e:
        raise DataError(f"{where}: writing OMX needs h5py (install choicegraph[omx])") from e

    zones = np.asarray(od.zone_ids)
    n = len(zones)
    folder = step.project.run_dir / "matrices"
    folder.mkdir(parents=True, exist_ok=True)
    for period, file in files.items():
        with h5py.File(folder / file, "w") as f:
            f.attrs["OMX_VERSION"] = np.bytes_("0.2")
            f.attrs["SHAPE"] = np.array([n, n], np.int32)
            f.create_group("lookup").create_dataset(str(opts.get("mapping", "zone_number")), data=zones)
            data = f.create_group("data")
            for cls in stepdef.options["classes"]:
                m = od.cells.get((cls, period))
                data.create_dataset(
                    f"{cls}_{period}", data=np.zeros((n, n)) if m is None else m, compression="gzip", shuffle=True
                )
