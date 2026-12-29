"""Capture what docs/calibration-counts.md shows: a calibration to traffic counts that are made up from a run whose constants are known.

    python docs/capture_calibration_counts.py PROJECT OUT_DIR

PROJECT is a copy of examples/mtc_small with its data (see its README): the people of 25 zones of San Francisco on the roads of the Bay
Area. In the run `truth`, going without a car is better liked than in the project. The cars it puts across five lines are the
counts, each off by 5% at random. The calibration sees three of the lines and is to find the two numbers again; the other two lines are
only looked at. Each household is there four times, as the 5,000 of the example make too few car trips for a steady count. About ten
minutes.

The docs build has none of this data, so the results are kept in docs/calibration_output/.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars as pl

STARTER = Path(__file__).resolve().parents[1] / "choicegraph/extensions/activitysim/projects/mtc"
COEFFICIENTS = STARTER / "packages/activitysim/models/tour_mode_choice.csv"
TIMES = 4  # each household; the example's scale of the traffic is divided by it
TRUTH = {"work": 0.6, "elsewhere": 0.3}  # added to the constants of walking, cycling and walking to transit
FLOW = """\
run:
  roads:
    - aequilibrae.free_flow
    - loop: {name: demand_supply, max_iterations: 10, until: {demand_change: 0.01}, steps: [activitysim, aequilibrae.assign]}
    - activitysim.outputs
"""
# across the middle of San Francisco: (longitude or latitude, where, from, to)
LINES = {"west": ("lon", -122.41, 37.74, 37.82), "south": ("lat", 37.78, -122.45, -122.38), "north": ("lat", 37.79, -122.45, -122.38)}  # fmt: skip
KEPT_BACK = {"east": ("lon", -122.40, 37.74, 37.82), "middle": ("lat", 37.785, -122.45, -122.38)}
CALIBRATION = """\
description: cars across three lines, to traffic counts
run: {flow: roads}
targets:
  lines:
    counts: lines.csv
    by: [line, period]
    tolerance: 5%
  kept_back:
    counts: kept_back.csv
    by: [line, period]
    tolerance: 10%
    objective: false
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/WALK*|BIKE]"}
    name: without a car, to work
    move: [-2, 2]
    link: {target: lines, where: {period: [AM, PM]}, direction: down}
  - rows: {tour_mode_choice: "ASC_*[atwork|eatout|escort|othdiscr|othmaint|school|shopping|social|univ/WALK*|BIKE]"}
    name: without a car, elsewhere
    move: [-2, 2]
    link: {target: lines, where: {period: MD}, direction: down}
"""


def more_people(project: Path) -> None:
    """Each household and its people `TIMES` times, and as much traffic as before."""
    for name, keys in (("households", ["HHID"]), ("persons", ["PERID", "household_id"])):
        file = project / f"inputs/{name}.csv"
        table = pl.read_csv(file, infer_schema_length=None)
        copies = [table.with_columns(pl.col(keys) + k * 10_000_000) for k in range(TIMES)]
        pl.concat(copies).write_csv(file)
    assign = project / "packages/aequilibrae/models/assign.yaml"
    text = assign.read_text(encoding="utf-8")
    assign.write_text(text.replace("scale: 1169.83", f"scale: {1169.83 / TIMES:.4f}"), encoding="utf-8")


def truth(project: Path) -> None:
    """The scenario that the counts are made up from."""
    head, *rows = csv.reader(COEFFICIENTS.open(encoding="utf-8"))
    changed = [("name", "index", "value")]
    for row in rows:
        if row[0].startswith("ASC") and row[1] not in ("*", ""):
            more = TRUTH["work" if row[1] == "work" else "elsewhere"]
            for alt, value in zip(head, row, strict=True):
                if (alt.startswith("WALK") or alt == "BIKE") and value:
                    changed.append((row[0], f"{row[1]}/{alt}", f"{float(value) + more:.7g}"))
    folder = project / "scenarios"
    folder.mkdir(exist_ok=True)
    with (folder / "truth.csv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(changed)
    (folder / "truth.yaml").write_text("coefficients:\n  tour_mode_choice: truth.csv\n", encoding="utf-8")


def counts(project: Path, folder: Path) -> None:
    """The cars of the run across each line, off by 5% at random."""
    nodes = pl.read_parquet(project / "inputs/network/nodes.parquet")
    volumes = pl.read_parquet(project / "runs/truth/outputs/aequilibrae/links.parquet")
    for end in ("from", "to"):
        here = nodes.select(pl.col("node").alias(f"{end}_node"), pl.col("lon", "lat").name.suffix(f"_{end}"))
        volumes = volumes.join(here, on=f"{end}_node")
    rng = np.random.default_rng(720)
    for name, lines in (("lines", LINES), ("kept_back", KEPT_BACK)):
        parts = []
        for line, (axis, where, low, high) in lines.items():
            other = "lat" if axis == "lon" else "lon"
            across = (pl.col(f"{axis}_from") - where) * (pl.col(f"{axis}_to") - where) < 0
            within = pl.mean_horizontal(f"{other}_from", f"{other}_to").is_between(low, high)
            used = pl.col("volume").sum().over("link_id") > 0
            part = volumes.filter(across & within & pl.col("period").is_in(["AM", "MD", "PM"])).filter(used)
            parts.append(part.select("link_id", "period", "volume", line=pl.lit(line)))
        table = pl.concat(parts).sort("line", "link_id", "period")
        off = pl.Series(1 + 0.05 * rng.standard_normal(len(table)))
        table = table.with_columns(count=(pl.col("volume") * off).round(0).cast(pl.Int64), error=pl.lit("5%"))
        table.select("link_id", "period", "count", "error", "line").write_csv(folder / f"{name}.csv")


def choicegraph(*words: str) -> str:
    run = subprocess.run(
        [sys.executable, "-m", "choicegraph", *words], capture_output=True, text=True, encoding="utf-8"
    )
    if run.returncode:
        raise SystemExit(run.stdout + run.stderr)
    return run.stdout


def ready(project: Path) -> None:
    """The project with the run `truth`, the counts made up from it, and the calibration to them."""
    settings = project / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    if FLOW not in text:  # the loop with the roads alone, as the first flow, beside the example's own
        more_people(project)
        before, _, rest = text.partition("run:\n")
        own, _, after = rest.partition("\nsteps:")
        own = "".join(f"  {line}\n" for line in own.splitlines())
        settings.write_text(f"{before}{FLOW}  full:\n{own}steps:{after}", encoding="utf-8")
    truth(project)
    choicegraph("run", str(project), "--scenario", "truth", "--name", "truth")
    folder = project / "calibrations/roads"
    folder.mkdir(parents=True, exist_ok=True)
    counts(project, folder)
    (folder / "calibration.yaml").write_text(CALIBRATION, encoding="utf-8")


def main(project: Path, out: Path) -> None:
    ready(project)
    printed = choicegraph("calibrate", "roads", str(project)).replace(str(project), "PROJECT")
    out.mkdir(parents=True, exist_ok=True)
    (out / "roads.txt").write_text(printed, encoding="utf-8")
    kept = pl.read_csv(project / "runs/roads/calibration/targets.csv")
    kept.select("summary", "row", "target", "tolerance", "before", "after").write_csv(out / "roads.csv")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
