"""This model and ../calibrated, side by side with what the survey saw of homes that neither was calibrated to.

    uv run --extra aequilibrae python examples/brisbane/tasha/compare.py [--run NAME] [--beside NAME]

Run both models first, and ../targets.py. --beside is the run of ../calibrated, on the survey's travel times (`--flow models`), as here.
It prints the two runs beside the third of the survey's households of 2025 and 2026 that was
kept aside, and writes `compare.csv` in the run's folder: one row for each `measure` and `group`. It only compares.

- How much people go out, how, how far and when, as in ../check.py.
- How far the shares of every summary are from that third. Two halves of one survey are never the same, so the rest of the survey is
  there too: no model can be expected to come nearer than that.
- Whether a day can really be lived: homes with more cars out than they own, children who are driven somewhere while nobody of the
  home drives, and how many stops people make on a tour."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import polars as pl

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import check

SIDES = ["survey", "calibrated", "tasha"]
# counts without the tours that are only for a school, which are no kind of their own here
WITHOUT_SCHOOL_RUNS = ["own_tours_for", "modes_chosen"]


def stops(t: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """The share of the tours from home that have one stop, two, and so on, lifts for others included."""
    trips = t["trips"].group_by("tour_id").agg(stops=(pl.len() - 1).clip(1, 4))
    homes = t["persons"].select("person_id", "household_id").join(t["households"], on="household_id")
    tours = (
        t["tours"]
        .filter(pl.col("tour_category").cast(pl.String) != "atwork")
        .join(homes, on="person_id")
        .join(trips, on="tour_id")
    )
    names = {1: "one stop", 2: "two stops", 3: "three stops", 4: "four stops or more"}
    shares = tours.group_by("stops").agg(n=pl.col("w").sum() / tours["w"].sum()).sort("stops")
    return shares.select(group=pl.col("stops").replace_strict(names, return_dtype=pl.String), n="n")


def tables(folder: Path, run: bool) -> dict[str, pl.DataFrame]:
    """The tables of a run, or of a part of the survey, where each home counts for its weight (`w`)."""
    out = {n: check.made(folder, n) if run else pl.read_parquet(folder / f"{n}.parquet") for n in check.TABLES}
    out["households"] = out["households"].select(
        "household_id", "auto_ownership", w=pl.lit(1.0) if run else pl.col("weight")
    )
    return out


def stops_on(runs: dict[str, Path]) -> pl.DataFrame:
    """How many stops people make on a tour, on each side."""
    both = stops(tables(HERE.parent / "survey/test", False)).rename({"n": SIDES[0]})
    for side in SIDES[1:]:
        found = stops(tables(runs[side], True)).rename({"n": side})
        both = both.join(found, on="group", how="left", maintain_order="left")
    return both.select(pl.lit("stops on a tour").alias("measure"), "group", *SIDES)


def one_kind(table: pl.DataFrame) -> pl.DataFrame:
    """The shares with a tour that is only for a school counted as any other tour to take someone somewhere."""
    if "kind" not in table.columns:
        return table
    keys = [c for c in table.columns if c not in ("count", "share")]
    kind = pl.col("kind").cast(pl.String).replace("school run", "escort")
    table = table.with_columns(kind).group_by(keys, maintain_order=True).agg(pl.col("count").sum())
    return table.with_columns(share=pl.col("count") / pl.col("count").sum().over("kind"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--run", default="base", help="the name of a run of this project")
    parser.add_argument("--beside", default="models", help="the name of a run of ../calibrated")
    parser.add_argument("--work", type=Path, default=HERE.parent / "work", help="the folder that ../build.py worked in")
    args = parser.parse_args()
    runs = {"calibrated": HERE.parent / "calibrated/runs" / args.beside, "tasha": HERE / "runs" / args.run}
    sides = {side: check.compare(run, args.work) for side, run in runs.items()}
    keep = [
        "homes with more cars out than they own",
        "children's rides while someone of the home drives",
        "tours a person a day",
        "trips a person a day",
        "tour mode",
        "trip mode",
        "middle distance of tours, km",
        "half hour a trip leaves",
    ]
    known = sides["calibrated"].rename({"seen": "survey", "model": "calibrated"})
    known = known.join(
        sides["tasha"].select("measure", "group", tasha="model"), on=["measure", "group"], how="full", coalesce=True
    )
    known = known.filter(pl.col("measure").is_in(keep)).with_columns(pl.col(SIDES).fill_null(0.0))
    far = check.gaps(runs["calibrated"], one_kind).rename({"model": "calibrated", "survey": "rest of the survey"})
    far = far.join(check.gaps(runs["tasha"], one_kind).select("summary", tasha="model"), on="summary")
    far = far.filter(~pl.col("summary").is_in(WITHOUT_SCHOOL_RUNS))
    out = pl.concat([known.select("measure", "group", *SIDES), stops_on(runs)])
    out.write_csv(runs["tasha"] / "compare.csv", float_precision=5)
    far.write_csv(runs["tasha"] / "compare_gaps.csv", float_precision=5)
    for (name,), rows in out.group_by("measure", maintain_order=True):
        print(f"\n{name:76}" + "".join(f"{s:>12}" for s in SIDES))
        for row in rows.sort("measure", maintain_order=True).iter_rows():
            print(f"  {row[1]:74}" + "".join(f"{x:12.3f}" for x in row[2:]))
    print(
        f"\n{'how far from the third of the survey kept aside':56}{'rest of the survey':>20}{'calibrated':>12}{'tasha':>12}"
    )
    for name, *shares in far.iter_rows():
        print(f"  {name:54}" + f"{shares[0]:20.1%}" + "".join(f"{x:12.1%}" for x in shares[1:]))


if __name__ == "__main__":
    main()
