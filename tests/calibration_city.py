"""The test city with a target for its mode shares and a calibration that can meet it."""

from pathlib import Path

import polars as pl

import choicegraph
from choicegraph.cli import main
from citydata import copy_city

TRUTH = {"asc[*/train]": 0.4, "asc[low/train]": 0.7, "asc[*/bike]": -3.3, "asc[high/bike]": -3.8, "asc[*/walk]": 1.3}
SUMMARIES = """  mode_shares: {from: tours, share_of: tour_mode}
  modes_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
  cost_by_mode: {from: tours, value: 10 * (period == 'am'), stat: mean, by: [tour_mode]}
"""
CALIBRATION = """description: mode shares to invented targets
targets: [mode_shares]
parameters:
  - rows: {tour_mode: "asc[*/train|bike|walk]"}
    group: alt
    move: [-2, 2]
    name: asc
watch: [modes_by_income]
"""


def make(dest: Path) -> Path:
    """The test city with the mode choice written to tours.tour_mode, summaries of it, a target for the mode shares
    (the shares its probabilities give at TRUTH's constants) and a calibration that moves three of the constants."""
    proj = copy_city(dest)
    package = proj / "packages" / "travel" / "package.yaml"
    step = "  - model: models/tour_mode.yaml\n"
    assert step in package.read_text()
    package.write_text(package.read_text().replace(step, step + "    as: tour_mode\n"))
    models = proj / "packages" / "travel" / "models"
    (models / "summaries.yaml").write_text((models / "summaries.yaml").read_text() + SUMMARIES)
    cg = choicegraph.open(proj, options={"households": 600})
    cg.run_until("tour_mode")
    shares = cg.model("tour_mode").with_coefficients(TRUTH).shares()
    (models / "targets").mkdir()
    shares.select(pl.col("alternative").alias("tour_mode"), pl.col("share").alias("target")).write_csv(
        models / "targets" / "mode_shares.csv"
    )
    with (models / "summaries.yaml").open("a") as f:
        f.write("targets:\n  mode_shares: {file: targets/mode_shares.csv, tolerance: 0.005, source: invented}\n")
    (proj / "calibrations" / "modes").mkdir(parents=True)
    (proj / "calibrations" / "modes" / "calibration.yaml").write_text(CALIBRATION)
    return proj


def reported(dest: Path) -> Path:
    """The city with two calibrations run: `modes` meets its targets, and `tight` may move the constants too little to, and
    reports a target by income that it does not aim at.
    The rows of the target have a sample: small for train, large for walk, and not given for the others."""
    city = make(dest)
    csv = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    n = pl.col("tour_mode").replace_strict({"train": 300, "walk": 1_000_000}, default=None, return_dtype=pl.Int64)
    pl.read_csv(csv).with_columns(n=n).write_csv(csv)
    tight = city / "calibrations" / "tight"
    tight.mkdir()
    (tight / "by_income.csv").write_text("income_group,tour_mode,target\nlow,train,0.5\n")
    aims = """targets:
  mode_shares:
  by_income:
    summary: {from: tours, share_of: tour_mode, within: [income_group]}
    file: by_income.csv
    tolerance: 0.02
    objective: false
"""
    rules = CALIBRATION.replace("targets: [mode_shares]\n", aims).replace("[-2, 2]", "[-0.1, 0.1]")
    (tight / "calibration.yaml").write_text(rules)
    for name in ("modes", "tight"):
        assert main(["calibrate", name, str(city), "--option", "households=600"]) == 0
    return city
