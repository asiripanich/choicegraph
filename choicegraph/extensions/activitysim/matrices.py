"""ActivitySim's write_trip_matrices: the matrices an od_matrices step summed, as OMX
files in the run folder's outputs/<package>/.

    # models/write_trip_matrices.yaml
    with:
      matrices: trip_matrices                       # the od_matrices step that counts the trips (the default)
      files: {AM: trips_am.omx, PM: trips_pm.omx}   # one file a period
      mapping: zone_number                          # the name of the files' zone lookup

Each file holds one matrix a class, named <class>_<period>, all zeros where no trip
was counted. Needs h5py.

A model that groups its matrices in files by more than the period (ABM3's autotrips_<period>_<bin>.omx)
gives tables: in place of files:
      tables:
        "autotrips_{period}_low.omx": {SOVNOTRPDR: SOVNOTRPDR_low}   # file: {table: class}
      periods: [EA, AM, MD, PM, EV]
A file is written for each period, with {period} in its name filled in, and holds a matrix a table
named <table>_<period>, from the class named. A class in no table is not written.
periods: {AM: am, PM: pm} says how the file names spell each period.

named: "{table}" names the matrices without the period (default "{table}_{period}").

parked_trip_ends says between which zones the matrices count a trip where parking_location_choice chose a parking zone: a
trip that parks ends there, and the next trip of the tour starts there if it is a drive trip too.

    # models/parked_trip_ends.yaml
    with: {modes: [DRIVEALONE, SHARED2, SHARED3]}   # the drive modes: AUTO_MODES in ActivitySim's parking_location_choice.yaml
    # models/trip_matrices.yaml
    od_matrices: {from: trips, origin: matrix_origin, destination: matrix_destination, ...}
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import polars as pl

from choicegraph.extend import DataError, SpecError, StepContext, write_omx

from . import settings

KEYS = ("matrices", "files", "tables", "periods", "mapping", "named")  # its with:
_FIELD = re.compile(r"\{(\w*)\}")
NAMED = "{table}_{period}"  # a matrix's name in its file


def options(given: dict, find, where: str) -> dict:
    """write_trip_matrices' with:, checked: matrices: (default trip_matrices), mapping: (default zone_number), named:, and files:
    or tables: with periods:."""
    where = f"{where}: activitysim.write_trip_matrices"
    unknown = sorted(set(given) - set(KEYS))
    by_period = isinstance(given.get("files"), dict) and bool(given["files"]) and "tables" not in given
    by_table = isinstance(given.get("tables"), dict) and bool(given["tables"]) and "files" not in given
    if unknown or by_period == by_table or (by_table and not isinstance(given.get("periods"), (list, dict))):
        raise SpecError(
            f"{where}: with: takes matrices:, mapping:, named:, and either files: (period: file name) or "
            f"tables: (file name with {{period}}: {{table: class}}) with periods:; unknown: {unknown}"
        )
    for file, tables in (given.get("tables") or {}).items():
        if "{period}" not in str(file) or not isinstance(tables, dict) or not tables:
            raise SpecError(f"{where}: tables: {file!r} needs {{period}} in the file name and {{table: class}}")
    for period in given.get("periods") or ():
        settings.one_value(f"{where}: periods:", period)
    for at, name in _files(given):
        settings.name(f"{where}: {at}", name)
    for file, periods in _shared(given):
        raise SpecError(
            f"{where}: with: the periods {', '.join(periods)} all go to {file}, so it would hold only the last of them: "
            "give each period a file of its own"
        )
    named = given.get("named", NAMED)
    if not isinstance(named, str) or "{table}" not in named or set(_FIELD.findall(named)) - {"table", "period"}:
        raise SpecError(f'{where}: named: is a matrix\'s name with {{table}} in it, such as "{NAMED}", not {named!r}')
    out = {"matrices": "trip_matrices", "mapping": "zone_number", **given, "named": named}
    for key in ("matrices", "mapping"):
        settings.name(f"{where}: with: {key}:", out[key])
    return out


def _files(given: dict) -> list[tuple[str, Any]]:
    """Where a file or a class of trips is named, and what the setting says."""
    if by_period := given.get("files"):
        return [(f"files: {period}:", file) for period, file in by_period.items()]
    return [
        (f"tables: {file!r}: {name}:", of) for file, tables in given["tables"].items() for name, of in tables.items()
    ]


def _shared(given: dict) -> list[tuple[str, list[str]]]:
    """Each file name that several periods have, and which."""
    if by_period := given.get("files"):
        names = [(str(file), str(p)) for p, file in by_period.items()]
    else:
        periods = _spelt(given["periods"])
        names = [(str(file).format(period=s), p) for file in given["tables"] for p, s in periods.items()]
    of: dict[str, list[str]] = {}
    for file, period in names:
        of.setdefault(file, []).append(period)
    return [(file, periods) for file, periods in of.items() if len(periods) > 1]


def _spelt(periods: list | dict) -> dict[str, str]:
    """period -> how the file names spell it."""
    return {str(p): str(periods[p] if isinstance(periods, dict) else p) for p in periods}


def check(opts: dict, decl, known) -> list[str]:
    """What check says about the settings: the od_matrices step they name and the classes their tables name."""
    classes = decl.matrix_classes(opts["matrices"])
    if classes is None:  # no such matrices, which the step's reads: say
        return []
    return [
        f"with: tables: {file!r} names classes the od_matrices step lacks: {missing}"
        for file, tables in (opts.get("tables") or {}).items()
        if (missing := sorted({str(c) for c in tables.values()} - set(classes)))
    ]


ENDS = ("matrix_origin", "matrix_destination")  # the trips columns that parked_trip_ends writes
ENDS_READS = ("tour", "outbound", "trip_num", "origin", "destination", "trip_mode", "parking_zone")


def ends_options(given: dict, find, where: str) -> dict:
    """parked_trip_ends' with:, checked: modes:, the trip modes whose trips start where the car was left."""
    modes = given.get("modes")
    if set(given) != {"modes"} or not isinstance(modes, list) or not modes:
        raise SpecError(f"{where}: activitysim.parked_trip_ends: with: takes modes:, a list of the drive modes")
    return {"modes": [str(m) for m in modes]}


def parked_trip_ends(step: StepContext) -> None:
    """The zones between which the matrices count each trip: its own, or the parking zone where the car is left."""
    trips = step.table("trips").sort("tour", ~pl.col("outbound"), "trip_num")
    drives = pl.col("trip_mode").cast(pl.String).is_in(step.options["modes"])
    left_at = pl.when(drives).then(pl.col("parking_zone").shift(1).over("tour"))
    ends = (pl.coalesce(left_at, "origin"), pl.coalesce("parking_zone", "destination"))
    step.attach("trips", trips.select(step.key("trips"), **dict(zip(ENDS, ends, strict=True))))


def write_trip_matrices(step: StepContext) -> None:
    where = f"{step.package.name}.{step.step.label}"
    opts = step.options  # checked by options()
    name = opts["matrices"]
    od = step.matrices(name)
    classes = step.declarations.matrix_classes(name)  # so that a class with no trips is written too
    assert classes is not None  # check and the run's check of reads: say so before
    by_period = "files" in opts
    if by_period:  # one file a period, a matrix a class
        periods = [str(p) for p in opts["files"]]
        jobs = [(str(file), str(p), {c: c for c in classes}) for p, file in opts["files"].items()]
    else:  # a file a period and group of tables
        spelt = _spelt(opts["periods"])
        periods = list(spelt)
        jobs = []
        for file, tables in opts["tables"].items():
            unknown_classes = sorted({str(c) for c in tables.values()} - set(classes))
            if unknown_classes:
                raise SpecError(
                    f"{where}: tables: {file!r} names classes the od_matrices step lacks: {unknown_classes}"
                )
            jobs += [
                (str(file).format(period=spelt[p]), p, {str(t): str(c) for t, c in tables.items()}) for p in periods
            ]
    missing = sorted({period for _, period in od.keys()} - set(periods))
    if missing:
        raise DataError(f"{where}: od_matrices.{name} holds periods {missing} that the files: or periods: leave out")
    try:
        import h5py  # noqa: F401  (write_omx needs it)
    except ImportError as e:
        raise DataError(f"{where}: writing OMX needs h5py") from e

    zones = np.asarray(od.zone_ids)
    n = len(zones)
    folder = step.outputs
    mapping = opts["mapping"]
    for file, period, tables in jobs:

        def named(period=period, tables=tables):
            for table, cls in tables.items():
                m = od.get((cls, period))  # one dense matrix at a time
                m = np.zeros((n, n)) if m is None else np.asarray(m, dtype=np.float64)
                if m.shape != (n, n):
                    raise DataError(f"{where}: {cls} for {period} has shape {m.shape}, expected {(n, n)}")
                yield opts["named"].format(table=table, period=period), m

        write_omx(folder / file, zones, named(), mapping=mapping)
