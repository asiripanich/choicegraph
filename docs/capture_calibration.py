"""Capture what docs/calibration.md shows of targets from few observations: eight small surveys, each calibrated to twice.

    python docs/capture_calibration.py WORK OUT_DIR INPUTS_DIR SKIMS_DIR

INPUTS_DIR has the tables of 5,000 households of the MTC region (households, persons and land_use), SKIMS_DIR its skims (as skims.omx or a store). The
project is the MTC starter. One run of it with known shifts (RIGHT) plays the region: each survey is 400 of that run's
work tours, drawn at random, so the shifts a calibration should find are known. Each survey is calibrated to with its
sample size counting (`widen: true`) and not (`widen: false`), four at a time: about ten minutes on four cores. The docs
build has none of this data, so the results are kept in docs/calibration_output/.
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import polars as pl

RIGHT = {
    "shared ride": 0.4,
    "walk": -0.6,
    "bike": 0.6,
    "walk to transit": 0.5,
    "drive to transit": -0.5,
    "ride hail": -0.7,
}
CELLS = {
    "shared ride": "SHARED*",
    "walk": "WALK",
    "bike": "BIKE",
    "walk to transit": "WALK_*",
    "drive to transit": "DRIVE_*",
    "ride hail": "T*",
}
SURVEYS, TOURS, SHOWN = 8, 400, 1  # the surveys, the tours in each, and the one the page shows

FILES = {
    "project.yaml": "extends: activitysim/mtc\n",
    "packages/activitysim/entities.yaml": """\
entities:
  tours:
    key: tour_id
    derived:
      car_group: where(person.household.auto_ownership == 0, 'no car', where(person.household.auto_ownership < person.household.num_workers, 'fewer cars than workers', 'a car each'))
      way: where(tour_mode in ['DRIVEALONEFREE', 'DRIVEALONEPAY'], 'drive alone', where(tour_mode in ['SHARED2FREE', 'SHARED2PAY', 'SHARED3FREE', 'SHARED3PAY'], 'shared ride', where(tour_mode == 'WALK', 'walk', where(tour_mode == 'BIKE', 'bike', where(tour_mode in ['TAXI', 'TNC_SINGLE', 'TNC_SHARED'], 'ride hail', where(tour_mode in ['WALK_LOC', 'WALK_LRF', 'WALK_EXP', 'WALK_HVY', 'WALK_COM'], 'walk to transit', 'drive to transit'))))))
""",
    "packages/activitysim/models/summaries.yaml": """\
summaries:
  work_modes: {from: tours, where: tour_type == 'work', share_of: way, within: [car_group]}
""",
}


def main(work: Path, out: Path, inputs: str, skims: str) -> None:
    project, data = work / "small_surveys", ["--option", f"inputs_dir={inputs}", "--option", f"skims_dir={skims}"]
    for name, body in FILES.items():
        _write(project / name, body)
    names = {(s, widen): f"survey_{s}_{widen}" for s in range(1, SURVEYS + 1) for widen in ("true", "false")}

    def command(*argv: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", "choicegraph", *argv, str(project), *data], capture_output=True, text=True
        )
        if done.returncode:
            raise SystemExit(f"choicegraph {' '.join(argv)} failed:\n{done.stdout}{done.stderr}")
        return done.stdout + done.stderr

    # the cells and their values now, as lint lists them, then a run of the project with the right shifts
    _write(project / "calibrations/cells/survey.csv", "car_group,way,target\nno car,bike,0.05\n")
    _write(project / "calibrations/cells/calibration.yaml", _calibration("true"))
    command("lint", "--calibration", "cells")
    cells = pl.read_csv(project / "calibrations/cells/parameters.csv")
    _scenario(project, cells)
    command("run", "--scenario", "region", "--name", "region")
    region = pl.read_csv(project / "runs/region/outputs/activitysim/summaries/work_modes.csv")
    for (s, widen), name in names.items():
        _write(project / f"calibrations/{name}/survey.csv", _survey(region, s).write_csv())
        _write(project / f"calibrations/{name}/calibration.yaml", _calibration(widen))
    with ThreadPoolExecutor(4) as pool:
        printed = dict(zip(names, pool.map(lambda name: command("calibrate", name), names.values())))

    out.mkdir(parents=True, exist_ok=True)
    found = []
    for (s, widen), name in names.items():
        for shift, value in (
            pl.read_csv(project / f"runs/{name}/calibration/shifts.csv").select("shift", "value").rows()
        ):
            found.append((s, widen, shift, RIGHT[shift], round(value, 4)))
    pl.DataFrame(found, ["survey", "widen", "shift", "right", "found"], orient="row").write_csv(out / "shifts.csv")
    targets = pl.read_csv(project / f"runs/{names[SHOWN, 'true']}/calibration/targets.csv")
    group = pl.col("row").str.splitn(", ", 2).struct
    targets.select(
        group.field("field_0").alias("car_group"),
        group.field("field_1").alias("way"),
        "target",
        "n",
        pl.col("error").round(4),
        pl.col("tolerance").round(4),
    ).write_csv(out / "survey.csv")
    _write(out / "printed.txt", printed[SHOWN, "true"].replace(str(project), "small_surveys"))


def _calibration(widen: str) -> str:
    rows = "".join(f'  - {{rows: {{tour_mode_choice: "ASC_*[work/{c}]"}}, name: {n}}}\n' for n, c in CELLS.items())
    return (
        "description: the ways to work of a small survey\n"
        f"targets:\n  work_modes: {{file: survey.csv, tolerance: 0.01, widen: {widen}}}\n"
        f"parameters:\n{rows}passes: 4\n"
    )


def _scenario(project: Path, cells: pl.DataFrame) -> None:
    right = pl.col("value") + pl.col("shift").replace_strict(RIGHT, return_dtype=pl.Float64)
    index = pl.col("index") + "/" + pl.col("alt")
    _write(project / "scenarios/region.csv", cells.select("name", index=index, value=right.round(6)).write_csv())
    _write(project / "scenarios/region.yaml", "description: the region\ncoefficients: {tour_mode_choice: region.csv}\n")


def _survey(region: pl.DataFrame, seed: int) -> pl.DataFrame:
    """TOURS of the region's work tours, drawn at random: the share of each way in each car group, and the group's tours."""
    region = region.sort("car_group", "way")
    chance = region["count"].to_numpy() / region["count"].sum()
    seen = region.with_columns(seen=pl.Series(np.random.default_rng(seed).multinomial(TOURS, chance)))
    seen = seen.with_columns(n=pl.col("seen").sum().over("car_group")).filter(pl.col("n") > 0)
    share = (pl.col("seen") / pl.col("n") * 1e5).floor() / 1e5  # rounded down, so that they add up to 1 at most
    return seen.select("car_group", "way", target=share.round(5), n="n")


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), *(str(Path(a).resolve()) for a in sys.argv[3:5]))
