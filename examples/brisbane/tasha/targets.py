"""What this model is calibrated to: the survey of 2025 and 2026, without the third of its homes that compare.py looks at.

    uv run --extra aequilibrae --with access-parser==0.0.6 python examples/brisbane/tasha/targets.py [--work FOLDER]

Run survey_days.py first. It writes the target files beside each calibration.yaml in `calibrations/`, and git keeps none of them."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE / "packages/tasha")]
import counts
import survey_days
import targets as known

SURVEY = HERE.parent / "survey"


def part(name: str) -> dict[str, pl.DataFrame]:
    """The tables of one part of the survey, `calibrate` or `test`, with the names of a run's columns."""
    tables = {t: pl.read_parquet(SURVEY / name / f"{t}.parquet") for t in ("households", "persons", "tours", "trips")}
    weights = tables["households"].select("household_id", "weight")
    tables["persons"] = tables["persons"].drop("weight", strict=False).join(weights, on="household_id")
    return tables


def trips_for(tables: dict[str, pl.DataFrame], per_record: float) -> pl.DataFrame:
    """Trips a person by what they are for, with how far off the survey may be."""
    tours, trips = tables["tours"].rename({"person_id": "person"}), tables["trips"].rename({"tour_id": "tour"})
    found = counts.trips_for(tables["persons"], tours, trips)
    people = tables["persons"].filter(pl.col("cdap_activity").is_not_null())["weight"].sum() / per_record
    share = pl.col("trips")
    return found.select(
        "purpose",
        target=share,
        n=pl.lit(round(people)),
        tolerance=pl.max_horizontal(0.03 * share, 2 * (share / people).sqrt()).round(4),
    )


def ways(tables: dict[str, pl.DataFrame], legs: pl.DataFrame, per_record: float) -> pl.DataFrame:
    """How the trips of each kind of tour are made. On what several do together, a car of the home counts as driven by them."""
    joint = pl.col("tour_category") == "joint"
    kind = (
        pl.when(joint)
        .then(pl.lit("together"))
        .when((pl.col("tour_type") == "school") & (pl.col("school_segment") == 3))
        .then(pl.lit("university"))
    )
    kind = (
        kind.when(pl.col("tour_type").is_in(["work", "school", "escort"])).then("tour_type").otherwise(pl.lit("other"))
    )
    tours = (
        tables["tours"]
        .filter(pl.col("tour_category") != "atwork")
        .join(tables["persons"].select("person_id", "school_segment"), on="person_id")
    )
    tours = tours.select("tour_id", "person_id", "tour_category", kind=kind)
    trips = (
        legs.with_columns(tour_id=pl.col("person_id") * 1000 + pl.col("tour") * 10)
        .select("tour_id", "way")
        .drop_nulls()
        .join(tours, on="tour_id")
    )
    trips = trips.join(tables["persons"].select("person_id", "weight"), on="person_id")
    trips = trips.with_columns(way=pl.when(joint & (pl.col("way") == "LIFT")).then(pl.lit("CAR")).otherwise("way"))
    found = (
        trips.group_by("kind", "way")
        .agg(count=pl.col("weight").sum())
        .with_columns(share=pl.col("count") / pl.col("count").sum().over("kind"))
    )
    return known.target(found.sort("kind", "way"), per_record)


def write(work: Path) -> None:
    tables = part("calibrate")
    weight = tables["households"]["weight"]
    per_record = (weight**2).sum() / weight.sum()
    legs = survey_days.read(survey_days.pooled(work), survey_days.zone_of(work))["legs"]
    made = {
        "day/trips_for": trips_for(tables, per_record),
        "modes/ways": ways(tables, legs, per_record),
    }
    for name, table in made.items():
        table.write_csv(HERE / "calibrations" / f"{name}.csv")
        print(f"{name}: {len(table)} numbers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", type=Path, default=HERE.parent / "work", help="the folder that build.py worked in")
    write(parser.parse_args().work)
