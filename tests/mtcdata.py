"""The MTC test data, checked in: a slice of ActivitySim's prototype_mtc and the example configs the importer reads.

`tests/data/mtc/` holds all 25 zones, 200 households with their persons and the skims (see its README.md), so a test
can run the MTC starter whole with no download. `tests/data/asim_configs/` holds the configs folders of ActivitySim
1.6.0's prototype_mtc, prototype_mwcog and prototype_arc.
"""

import os
import shutil
from pathlib import Path

import numpy as np
import polars as pl

DATA = Path(__file__).parent / "data"
SLICE = DATA / "mtc"
SLICE_FILES = ("land_use.csv", "households.csv", "persons.csv", "skims.omx")
ZONES = 25


def asim_configs(example: str) -> Path:
    """ActivitySim's configs folder of `example` (prototype_mtc, prototype_mwcog or prototype_arc), as checked in.

    $ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS (or _ARC_) points at another copy, to try the importer on a newer one."""
    other = os.environ.get(f"ACTIVITYSIM_{example.upper()}_CONFIGS")
    return Path(other) if other else DATA / "asim_configs" / example


def copy_slice(dest: Path) -> Path:
    """The slice's four files in `dest` (made if missing), for a project's `data_dir`."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in SLICE_FILES:
        shutil.copy2(SLICE / name, dest / name)
    return dest


def copy_starter(dest: Path) -> Path:
    """The MTC starter project in `dest`, without what a run or an import leaves beside it."""
    from choicegraph.extensions.activitysim import projects

    shutil.copytree(
        Path(projects.__path__[0]) / "mtc", dest, ignore=shutil.ignore_patterns("__pycache__", "skims", "prototype_mtc")
    )
    return dest


def toy_roads(zones: int = ZONES) -> pl.DataFrame:
    """A small road network for the slice's zones, in the columns of the MTC network (see mtc_small's links table).

    Zone `z` (a centroid, node `z`) joins a junction (node 2000 + `z`) by a free connector. Junctions lie on a square
    grid and each joins its neighbours on a road that congests. It is invented, not MTC's: only to test that the
    parts fit together."""
    side = int(np.ceil(np.sqrt(zones)))
    rows = []  # from, to, minutes, vehicles an hour, alpha, miles
    for z in range(1, zones + 1):
        rows += [(z, 2000 + z, 0.5, 1e6, 0.0, 0.2), (2000 + z, z, 0.5, 1e6, 0.0, 0.2)]
        r, c = divmod(z - 1, side)
        for dr, dc in ((0, 1), (1, 0)):
            n = (r + dr) * side + (c + dc) + 1
            if r + dr < side and c + dc < side and n <= zones:
                rows += [
                    (2000 + z, 2000 + n, 4.0, 1800.0, 0.2 / 0.75**6, 1.0),
                    (2000 + n, 2000 + z, 4.0, 1800.0, 0.2 / 0.75**6, 1.0),
                ]
    a, b, minutes, capacity, alpha, miles = (np.array(x) for x in zip(*rows, strict=True))
    columns: dict[str, object] = {
        "link_id": np.arange(1, len(rows) + 1),
        "from_node": a.astype(np.int64),
        "to_node": b.astype(np.int64),
        "distance": miles,
        "free_flow_time": minutes,
        "capacity": capacity,
        "alpha": alpha,
    }
    for period in ("EA", "AM", "MD", "PM", "EV"):
        for cls in ("DA", "S2", "S3"):
            columns[f"cost_{cls}_{period}"] = miles * 0.55  # minutes of a car's running cost
            columns[f"closed_{cls}_PAY_{period}"] = np.zeros(len(rows), bool)
            columns[f"closed_{cls}_FREE_{period}"] = np.zeros(len(rows), bool)
    return pl.DataFrame(columns)
