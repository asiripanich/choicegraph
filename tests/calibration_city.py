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


def reported(dest: Path, run: tuple[str, ...] = ("modes", "tight")) -> Path:
    """The city with two calibrations, and the runs of those of `run`: `modes` meets its targets, and `tight` may move the
    constants too little to, and reports a target by income that it does not aim at.
    The target has a sample: 300 tours were asked about."""
    city = make(dest)
    csv = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    pl.read_csv(csv).with_columns(n=300).write_csv(csv)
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
    for name in run:
        assert main(["calibrate", name, str(city), "--option", "households=600"]) == 0
    return city


def counted(city: Path, target: float, link: str = "low_train") -> Path:
    """The city with a Python summary (the share of low-income tours by train) as a target, moved by a constant of its
    own, beside the high incomes' shares, which two other constants move."""
    cg = choicegraph.open(city, options={"households": 600})
    cg.run_until("tour_mode")
    call = cg.model("tour_mode").with_coefficients({"asc[*/bike]": -3.3, "asc[*/walk]": 1.3})
    income = cg.view("tours").select(pl.col(call._key).alias("key"), "income_group")
    high = call.probabilities().join(income, on="key").filter(pl.col("income_group") == "high")
    tours = high["key"].n_unique()
    high = high.group_by("income_group", tour_mode="alternative").agg(target=pl.col("prob").sum() / tours)
    travel = city / "packages" / "travel"
    (travel / "counts.py").write_text(
        "import polars as pl\n\n\n"
        "def low_train(tours):\n"
        "    low = tours.filter(pl.col('income_group') == 'low')\n"
        "    return low.select(share=(pl.col('tour_mode') == 'train').mean())\n"
    )
    file = travel / "models" / "summaries.yaml"
    line = "  low_train: {python: counts.low_train, reads: [tours.tour_mode, tours.income_group]}\n"
    file.write_text(file.read_text().replace("targets:\n", line + "targets:\n"))
    (city / "calibrations" / "modes" / "low.csv").write_text(f"target\n{target}\n")
    (city / "calibrations" / "modes" / "calibration.yaml").write_text(
        "targets:\n"
        "  low_train: {file: low.csv, value: share, tolerance: 0.02}\n"
        "  modes_by_income: {tolerance: 0.005, file: high.csv}\n"
        "parameters:\n"
        f"  - {{rows: {{tour_mode: 'asc[low/train]'}}, name: low train, move: [-3, 3]{link and f', link: {link}'}}}\n"
        "  - {rows: {tour_mode: 'asc[*/bike|walk]'}, group: alt, name: asc, move: [-2, 2]}\n"
        "passes: 8\n"
    )
    high.filter(pl.col("tour_mode").is_in(["bike", "walk"])).write_csv(city / "calibrations" / "modes" / "high.csv")
    return city
