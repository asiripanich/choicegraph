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
ASIM_RUN = SLICE / "activitysim_run"  # the tables of ActivitySim 1.6.0's run of prototype_mtc on the slice


def asim_configs(example: str) -> Path:
    """ActivitySim's configs folder of `example`, as checked in (tests/data/asim_configs has five).

    $ACTIVITYSIM_PROTOTYPE_MTC_CONFIGS (or _ARC_) points at another copy, to try the importer on a newer one."""
    other = os.environ.get(f"ACTIVITYSIM_{example.upper()}_CONFIGS")
    return Path(other) if other else DATA / "asim_configs" / example


def copy_slice(dest: Path) -> Path:
    """The slice's four files in `dest` (made if missing), for a project's `inputs`."""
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


def run_starter(folder: Path) -> None:
    """The MTC starter at `folder`/mtc, run whole on the slice in one piece (see the fixture `starter_run`)."""
    from choicegraph.cli import main

    project, data = copy_starter(folder / "mtc"), copy_slice(folder / "data")
    assert main(["run", str(project), "--inputs-dir", str(data), "--no-compile"]) in (0, None)


def toy_roads(zones: int = ZONES) -> pl.DataFrame:
    """A small road network for the slice's zones, in the columns of the MTC network (see examples/mtc/loop's links table).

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


def toy_transit(zones: int = ZONES) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Transit for toy_roads' grid, in the columns of the MTC transit tables (see examples/mtc/loop's transit_segments):
    a bus along each row and each column of junctions and a train down the first column, both ways, and walks on
    every road.
    Invented, as the roads are."""
    side = int(np.ceil(np.sqrt(zones)))
    lines = []  # name, type, mode, junctions
    for r in range(side):
        row = [2000 + r * side + c + 1 for c in range(side) if r * side + c + 1 <= zones]
        down = [2000 + k * side + r + 1 for k in range(side) if k * side + r + 1 <= zones]
        lines += [(f"bus {r}", "local", 21, row), (f"bus {r} back", "local", 21, row[::-1])]
        lines += [(f"bus down {r}", "local", 21, down), (f"bus up {r}", "local", 21, down[::-1])]
    column = [2000 + r * side + 1 for r in range(side) if r * side + 1 <= zones]
    lines += [("train", "heavy_rail", 120, column), ("train back", "heavy_rail", 120, column[::-1])]
    roads = toy_roads(zones)
    on = dict(
        zip(
            zip(roads["from_node"].to_list(), roads["to_node"].to_list(), strict=True),
            roads["link_id"].to_list(),
            strict=True,
        )
    )
    rows = []
    for name, kind, mode, nodes in lines:
        for seq, (a, b) in enumerate(zip(nodes, nodes[1:], strict=False)):
            road = on.get((a, b)) if kind == "local" else None  # a bus takes its road's time and a minute more
            rows.append((name, kind, mode, seq, a, b, True, True, 2.0 if kind == "heavy_rail" else 5.0, 1.0, road, 1.0))
    columns = ["line", "type", "mode", "seq", "from_node", "to_node", "board", "alight", "minutes", "distance"]
    segments = pl.DataFrame(
        rows,
        schema=[*columns, "road_link", "delay"],
        orient="row",
    ).with_columns(
        pl.col("road_link").cast(pl.Int64),
        *(pl.lit(10.0).alias(f"headway_{p}") for p in ("EA", "AM", "MD", "PM", "EV")),
    )
    walks = roads.select(pl.col("link_id").alias("walk_id"), "from_node", "to_node", "distance")
    return segments.select(pl.int_range(1, pl.len() + 1).alias("segment_id"), pl.all()), walks
