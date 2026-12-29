"""What the models are calibrated to: the survey of 2025 and 2026, counted by the summaries that every run writes. Only the cars of
a household are of the census: it counted them in every home, and the survey hears from too few homes with three cars or more.

    uv run --extra aequilibrae python examples/brisbane/targets.py [--work FOLDER]

The base year's households are split. Two of every three go to `survey/calibrate/`, and the calibrations in `calibrated/calibrations/` meet
what they did. The third goes to `survey/test/`, and check.py compares a calibrated run with it. Both hold survey records, so git
keeps neither, and not the target files that this writes beside each calibration.yaml."""

from __future__ import annotations

import argparse
from pathlib import Path

import census
import polars as pl
import yaml

import choicegraph as cg

HERE = Path(__file__).resolve().parent
PARTS = {"calibrate": pl.col("household_id") % 3 != 0, "test": pl.col("household_id") % 3 == 0}
LINKED = {"persons": "household_id", "tours": "person_id", "trips": "tour_id", "joint_tour_participants": "tour_id"}


def split(kept: Path, survey: Path) -> None:
    """The households of `kept` whose whole day is known, in two parts. Each stands for the others of its size too, whose
    day is not. Every table gets the household's `weight`, which the summaries count by."""
    w = pl.col("weight")
    homes = pl.read_parquet(kept / "households.parquet").filter(w > 0)
    homes = homes.with_columns(w * w.sum().over("hhsize") / w.filter("day_known").sum().over("hhsize"))
    homes = homes.with_columns(pl.col("joint_tour_frequency").fill_null("2_DD"))  # empty where they made three or more
    for part, which in PARTS.items():
        above = homes.filter("day_known").filter(which)
        folder = survey / part
        folder.mkdir(exist_ok=True)
        above.write_parquet(folder / "households.parquet")
        weights = {"household_id": above.select("household_id", "weight")}
        for name, key in LINKED.items():
            table = pl.read_parquet(kept / f"{name}.parquet").join(weights[key], on=key, maintain_order="left")
            table.write_parquet(folder / f"{name}.parquet")
            if name in ("persons", "tours"):
                own = name.removesuffix("s") + "_id"
                weights[own] = table.select(own, "weight")


def counted(survey: Path, part: str) -> dict[str, pl.DataFrame]:
    """What a run's summaries count, of one part of the survey."""
    project = cg.open(survey, inputs_dir=survey / part)
    project.simulate()
    return project.summaries()


def target(table: pl.DataFrame, per_record: float) -> pl.DataFrame:
    """The target file of a summary. `n` is how many records stand behind each row, if all had the same weight."""
    if "kind" in table.columns:
        # no calibration moves what the tours from work do, and the survey has few of them. A school run goes in the school's hours
        table = table.filter(~pl.col("kind").is_in(["from work", "school run"]))
    value = table.columns[-1]
    groups = [c for c in table.columns[:-2] if c not in ("lo", "hi")]
    within = groups if "lo" in table.columns else groups[:-1]  # the last column of a share is what is shared
    of = pl.col("count").sum().over(within or pl.lit(1))
    n = (pl.col("count") if value == "mean" else of) / per_record
    out = table.with_columns(n=n.round().cast(pl.Int64)).rename({value: "target"}).drop("count")
    if value == "mean":  # tours a person: a count, so its error is about the root of the tours seen
        error = (pl.col("target") / pl.col("n")).sqrt()
        out = out.with_columns(tolerance=pl.max_horizontal(0.03 * pl.col("target"), 2 * error).round(4))
    else:  # rounded down, so that the shares of a group never add to more than 1
        out = out.with_columns((pl.col("target") * 1e5).floor() / 1e5)
    return out


def write(work: Path, home: Path) -> None:
    """The two parts of the base year, and the target files of every calibration."""
    split(work / "base_year", home / "survey")
    tables = counted(home / "survey", "calibrate")
    w = pl.read_parquet(home / "survey/calibrate/households.parquet")["weight"]
    per_record = (w**2).sum() / w.sum()  # more than the mean weight: a survey of uneven weights knows less
    zones, homes = (pl.read_parquet(home / "project/inputs" / f"{name}.parquet") for name in ("zones", "households"))
    cars = census.cars(zones, pl.read_parquet(work / "census.parquet"), homes)
    cars = cars.with_columns((pl.col("target") * 1e5).floor() / 1e5)
    for file in sorted((home / "calibrated/calibrations").glob("*/calibration.yaml")):
        names = yaml.safe_load(file.read_text(encoding="utf-8"))["targets"]
        made = {name: target(tables[name], per_record) for name in names}
        if "cars" in made:
            made["cars"] = cars
        for name, table in made.items():
            table.write_csv(file.parent / f"{name}.csv")
        print(f"{file.parent.name}: {sum(map(len, made.values()))} numbers in {len(made)} files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", type=Path, default=HERE / "work", help="the folder that build.py worked in")
    write(parser.parse_args().work, HERE)
