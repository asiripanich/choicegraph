"""Make docs/fractional_output/ again, which the picture of docs/concepts/micro-fractional.md is drawn from
(docs/_fractional_figures.py): a fractional run of examples/mtc/shares, its data brought as the example's README says.

    uv run python docs/capture_fractional.py
"""

import shutil
import subprocess
import sys
from pathlib import Path

import polars as pl

DOCS = Path(__file__).resolve().parent
EXAMPLE = DOCS.parent / "examples" / "mtc" / "shares"
OUT = DOCS / "fractional_output"
RUN = EXAMPLE / "runs" / "capture"
ZONE, HOUSEHOLDS, WORKERS = 17, 24, 2  # the segment of the picture, by its zone, size and workers


def main() -> None:
    argv = [sys.executable, "-m", "choicegraph", "run", str(EXAMPLE), "--mode", "fractional", "--name", RUN.name]
    subprocess.run(argv, check=True)
    OUT.mkdir(exist_ok=True)
    shutil.copy(RUN / "outputs/report/summaries/cars_by_zone.csv", OUT / "cars_by_zone.csv")
    world = RUN / "state/world/entity"
    households = pl.read_parquet(world / "households.parquet")
    persons = pl.read_parquet(world / "persons.parquet")
    one = households.filter(
        (pl.col("home_zone_id") == ZONE) & (pl.col("weight") == HOUSEHOLDS) & (pl.col("num_workers") == WORKERS)
    ).row(0, named=True)
    ages = persons.filter(pl.col("household") == one["household_id"])["age"].sort()
    log = pl.read_parquet(RUN / "state/log/choices/iteration=0/model=car_ownership/part.parquet")
    probs = log.filter(pl.col("key") == one["household_id"]).select(cars=pl.col("option").cast(pl.Int64), prob="prob")
    probs.sort("cars").select(
        zone=pl.lit(ZONE),
        households=pl.lit(HOUSEHOLDS),
        workers=pl.lit(one["num_workers"]),
        ages=pl.lit(" and ".join(str(a) for a in ages)),
        cars="cars",
        prob="prob",
    ).write_csv(OUT / "segment.csv")


if __name__ == "__main__":
    main()
