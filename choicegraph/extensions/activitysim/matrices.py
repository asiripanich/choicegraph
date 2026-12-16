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

A model that groups its matrices in files by more than the period (ABM3's autotrips_<period>_<bin>.omx)
gives tables: in place of files:
        tables:
          "autotrips_{period}_low.omx": {SOVNOTRPDR: SOVNOTRPDR_low}   # file: {table: class}
        periods: [EA, AM, MD, PM, EV]
A file is written for each period, with {period} in its name filled in, and holds a matrix a table
named <table>_<period>, from the class named. A class in no table is not written.
"""

from __future__ import annotations


import numpy as np

from choicegraph.core.layout import Layout
from choicegraph.core.project import StepContext
from choicegraph.data import DataError
from choicegraph.skimstore import write_omx
from choicegraph.spec import SpecError


def write_trip_matrices(step: StepContext) -> None:
    where = "activitysim.write_trip_matrices"
    opts = step.step.options.get("with") or {}
    unknown = sorted(set(opts) - {"matrices", "files", "tables", "periods", "mapping"})
    by_period = isinstance(opts.get("files"), dict) and bool(opts["files"]) and "tables" not in opts
    by_table = isinstance(opts.get("tables"), dict) and bool(opts["tables"]) and "files" not in opts
    if unknown or by_period == by_table or (by_table and not isinstance(opts.get("periods"), list)):
        raise SpecError(
            f"{where}: with: takes matrices:, mapping:, and either files: (period: file name) or "
            f"tables: (file name with {{period}}: {{table: class}}) with periods:; unknown: {unknown}"
        )
    name = str(opts.get("matrices", "demand"))
    od = step.matrices(name)
    stepdef = next(  # for its classes, so that a class with no trips is written too
        s
        for package in step.project.declarations.packages.values()
        for s in package.steps
        if s.kind == "od_matrices" and s.target == name
    )
    classes = stepdef.options["classes"]
    if by_period:  # one file a period, a matrix a class
        periods = [str(p) for p in opts["files"]]
        jobs = [(str(file), str(p), {c: c for c in classes}) for p, file in opts["files"].items()]
    else:  # a file a period and group of tables
        periods = [str(p) for p in opts["periods"]]
        jobs = []
        for file, tables in opts["tables"].items():
            if "{period}" not in str(file) or not isinstance(tables, dict) or not tables:
                raise SpecError(f"{where}: tables: {file!r} needs {{period}} in the file name and {{table: class}}")
            unknown_classes = sorted({str(c) for c in tables.values()} - set(classes))
            if unknown_classes:
                raise SpecError(
                    f"{where}: tables: {file!r} names classes the od_matrices step lacks: {unknown_classes}"
                )
            jobs += [(str(file).format(period=p), p, {str(t): str(c) for t, c in tables.items()}) for p in periods]
    missing = sorted({period for _, period in od.keys()} - set(periods))
    if missing:
        raise DataError(f"{where}: od_matrices.{name} holds periods {missing} that the files: or periods: leave out")
    try:
        import h5py  # noqa: F401  (write_omx needs it)
    except ImportError as e:
        raise DataError(f"{where}: writing OMX needs h5py (install choicegraph[omx])") from e

    zones = np.asarray(od.zone_ids)
    n = len(zones)
    folder = Layout(step.project.run_dir).matrices
    folder.mkdir(parents=True, exist_ok=True)
    mapping = str(opts.get("mapping", "zone_number"))
    for file, period, tables in jobs:

        def named(period=period, tables=tables):
            for table, cls in tables.items():
                m = od.get((cls, period))  # one dense matrix at a time
                m = np.zeros((n, n)) if m is None else np.asarray(m, dtype=np.float64)
                if m.shape != (n, n):
                    raise DataError(f"{where}: {cls} for {period} has shape {m.shape}, expected {(n, n)}")
                yield f"{table}_{period}", m

        write_omx(folder / file, zones, named(), mapping=mapping)
