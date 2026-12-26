"""How a run compares with what is known of the region: the survey of 2025 and 2026, which no model was fitted on, and the census.

    uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/project/runs/NAME [--work FOLDER]

Prints both sides, and writes them to `check.csv` in the run's folder: one row for each `measure` and `group`, with its number as
`seen` and in the `model`. Of the survey, those count whose whole day is known, each by the survey's own weight.

It only compares. The models are as the survey of 2017 to 2024 made them, and nothing here moves them to fit."""

from __future__ import annotations

import argparse
from pathlib import Path

import jobs
import numpy as np
import openmatrix as omx
import polars as pl

HERE = Path(__file__).resolve().parent
TABLES = "households", "persons", "tours", "trips"


class Side:
    """The tables of one side, and its share or rate by group of anything. A household counts for its `weight`."""

    def __init__(self, tables: dict[str, pl.DataFrame], km):
        h, p, t, r = (tables[name].rename({"destination_id": "destination"}, strict=False) for name in TABLES)
        self.households = h.filter(pl.col("weight") > 0)
        p = p.join(self.households.select("household_id", "home_zone_id", "weight"), on="household_id")
        self.persons = p.filter(pl.col("cdap_activity").is_not_null())
        who = self.persons.select("person_id", "home_zone_id", "workplace_zone_id", "weight")
        text = pl.col("tour_type", "tour_category", "tour_mode").cast(pl.String)
        t = t.join(who, on="person_id").with_columns(text)
        at_work = pl.col("tour_category") == "atwork"
        kind = pl.when(pl.col("tour_category").is_in(["atwork", "joint"])).then("tour_category").otherwise("tour_type")
        t = t.with_columns(
            kind=kind.replace({"atwork": "from work", "joint": "together"}),
            start_zone=pl.when(at_work).then("workplace_zone_id").otherwise("home_zone_id"),
            weight=pl.col("weight") * pl.col("number_of_participants").fill_null(1),
        )
        self.tours = t.with_columns(km=km(t["start_zone"], t["destination"]))
        self.trips = r.join(t.select("tour_id", "kind", "weight"), on="tour_id")

    def people(self) -> float:
        return self.persons["weight"].sum()

    def share(self, table: str, by: str) -> pl.DataFrame:
        rows = getattr(self, table).filter(pl.col(by).is_not_null())
        rows = rows.group_by(pl.col(by).cast(pl.String).alias("group")).agg(n=pl.col("weight").sum())
        return rows.with_columns(pl.col("n") / pl.col("n").sum())

    def rate(self, table: str) -> pl.DataFrame:
        rows = getattr(self, table).group_by(group="kind").agg(n=pl.col("weight").sum() / self.people())
        return pl.concat([rows, rows.select(group=pl.lit("all"), n=pl.col("n").sum())])

    def middle(self) -> pl.DataFrame:
        """The distance that half of the tours of each kind go beyond."""
        rows = self.tours.filter(pl.col("km").is_not_null()).sort("km")
        half = pl.col("weight").cum_sum() >= pl.col("weight").sum() / 2
        return rows.group_by(group="kind", maintain_order=True).agg(n=pl.col("km").filter(half).first())


def made(run: Path, name: str) -> pl.DataFrame:
    return pl.read_parquet(run / "outputs/activitysim" / f"synthetic_{name}.parquet")


def distances(project: Path):
    """The kilometres by road between two columns of zones."""
    zone = pl.read_parquet(project / "inputs/zones.parquet")["zone_id"].to_numpy()
    with omx.open_file(str(project / "inputs/skims.omx")) as f:
        by_road = np.asarray(f[next(m for m in f.list_matrices() if m.startswith("CAR_DIST"))])

    def km(a: pl.Series, b: pl.Series) -> pl.Series:
        known = (a.is_in(zone.tolist()) & b.is_in(zone.tolist())).fill_null(False)
        out = np.full(len(a), np.nan)
        i, j = (np.searchsorted(zone, s.filter(known).to_numpy()) for s in (a, b))
        out[known.to_numpy()] = by_road[i, j]
        return pl.Series(out, nan_to_null=True)

    return km


def commutes(project: Path, run: Path, work: Path) -> pl.DataFrame:
    """The share of the workers by the areas (SA4) they live and work in, on census day in 2021 and in the run."""
    area = dict(
        pl.read_parquet(project / "inputs/zones.parquet").select("zone_id", pl.col("sa2") // 1_000_000).iter_rows()
    )
    persons, homes = (made(run, name) for name in ("persons", "households"))
    persons = persons.drop("home_zone_id").join(homes.select("household_id", "home_zone_id"), on="household_id")
    persons = persons.filter(pl.col("workplace_zone_id") >= 0).select(
        home=pl.col("home_zone_id").replace_strict(area), work=pl.col("workplace_zone_id").replace_strict(area)
    )
    seen = jobs.commutes(work / "data/commutes-by-sa4-2021.csv").rename({"workers": "seen"})
    both = seen.join(persons.group_by("home", "work").agg(model=pl.len()), on=["home", "work"], how="left").fill_null(0)
    name = {code: area for area, code in jobs.AREAS.items()}
    both = both.with_columns(
        pl.col("home", "work").replace_strict(name), pl.col("seen", "model") / pl.col("seen", "model").sum()
    )
    return both.select(
        measure=pl.lit("commutes"), group=pl.format("{} > {}", "home", "work"), seen="seen", model="model"
    )


def compare(run: Path, work: Path) -> pl.DataFrame:
    project = run.resolve().parent.parent
    km = distances(project)
    seen = Side({n: pl.read_parquet(work / "base_year" / f"{n}.parquet") for n in TABLES}, km)
    ran = {n: made(run, n) for n in TABLES}
    model = Side(ran | {"households": ran["households"].with_columns(weight=pl.lit(1.0))}, km)
    measures = {
        "cars of a household": lambda s: s.share("households", "auto_ownership"),
        "works at home all week": lambda s: s.share("persons", "work_from_home"),
        "days a week at home": lambda s: s.share("persons", "telecommute_frequency"),
        "kind of day": lambda s: s.share("persons", "cdap_activity"),
        "tours a person a day": lambda s: s.rate("tours"),
        "trips a person a day": lambda s: s.rate("trips"),
        "tour mode": lambda s: s.share("tours", "tour_mode"),
        "trip mode": lambda s: s.share("trips", "trip_mode"),
        "middle distance of tours, km": lambda s: s.middle(),
        "hour a trip leaves": lambda s: s.share("trips", "depart"),
    }
    tables = []
    for name, count in measures.items():
        both = (
            count(seen)
            .rename({"n": "seen"})
            .join(count(model).rename({"n": "model"}), on="group", how="full", coalesce=True)
        )
        order = pl.col("group").cast(pl.Int64, strict=False)
        both = both.sort(order, "group").select(measure=pl.lit(name), group="group", seen="seen", model="model")
        tables.append(both.with_columns(pl.col("seen", "model").fill_null(0).cast(pl.Float64)))
    return pl.concat([*tables, commutes(project, run, work).with_columns(pl.col("seen", "model").cast(pl.Float64))])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("run", type=Path, help="the folder of a run of the project")
    parser.add_argument("--work", type=Path, default=HERE / "work", help="the folder that build.py worked in")
    args = parser.parse_args()
    table = compare(args.run, args.work)
    table.write_csv(args.run / "check.csv", float_precision=5)
    for (name,), rows in table.filter(pl.col("measure") != "commutes").group_by("measure", maintain_order=True):
        print(f"\n{name:32}{'survey':>8}{'model':>8}")
        for _, group, seen, model in rows.iter_rows():
            print(f"  {group:30}{seen:8.3f}{model:8.3f}")
    ways = table.filter(pl.col("measure") == "commutes")
    same = pl.min_horizontal("seen", "model").sum()
    print(f"\n{ways.select(same).item():.0%} of the workers go between the same two areas as on census day in 2021")


if __name__ == "__main__":
    main()
