"""How a run compares with what is known of the region and nothing was calibrated to.

    uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/calibrated/runs/NAME [--work FOLDER]

- The survey: the third of the households of 2025 and 2026 that targets.py kept aside.
- The census of 2021: the areas that people live and work in, and how many cars the households of each suburb have.
- Translink's tickets of October 2025: how often people board a bus, train, tram or ferry on a weekday.
- The survey of all years together, for two things that no model was fitted to: who takes the car where a home has fewer of them than
  drivers, and how long people said that their car trips took, when the run put its own cars on the roads.

Prints both sides, and writes them to `check.csv` in the run's folder: one row for each `measure` and `group`, with its number as
`seen` and in the `model`. It only compares, and nothing here moves a model to fit."""

from __future__ import annotations

import argparse
import io
import zipfile
from collections.abc import Callable
from pathlib import Path

import census
import jobs
import numpy as np
import openmatrix as omx
import polars as pl
import targets
from skims import IN_AND_OUT, SLOWER

from choicegraph.extensions.activitysim.tour_cars import number_cars
from choicegraph.skimstore import SkimStore

HERE = Path(__file__).resolve().parent
TABLES = "households", "persons", "tours", "trips"
WEEKDAYS = 22  # in October 2025, less the King's Birthday
NOT_BUSES = {"Queensland Rail": "train", "Gold Coast Light Rail": "tram", "TfB Ferries": "ferry", "SeaLink": "ferry"}
WORKERS = pl.col("pemploy") <= 2  # who is asked whether they work at home
# the half hours that the skims' periods after the first begin with: 6:00, 9:00, 15:00 and 19:00
PERIODS = 12, 18, 30, 38
OWN_CAR = "DRIVEALONE", "SHARED2", "SHARED3", "PARK_RIDE"  # the modes of a tour that takes a car of the home
RIDES = {"NOBODY": "nobody of the home", "WAY": "a parent on the way", "ONLY": "a parent only for it"}


class Side:
    """The tables of one side, and its share or rate by group of anything. A household counts for its `weight`."""

    def __init__(self, tables: dict[str, pl.DataFrame], km):
        names = {"destination_id": "destination", "origin_id": "origin"}
        self.households, *others = (tables[name].rename(names, strict=False) for name in TABLES)
        p, t, r = (table.drop("weight", strict=False) for table in others)
        p = p.join(self.households.select("household_id", "home_zone_id", "weight"), on="household_id")
        drivers = p.group_by("household_id").agg(drivers=pl.col("licence").sum())
        self.households = self.households.join(drivers, on="household_id", how="left")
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

    def share(self, table: str, by: str, of: pl.Expr | bool = True) -> pl.DataFrame:
        rows = getattr(self, table).filter(pl.col(by).is_not_null() & of)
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

    def too_many_cars(self) -> pl.DataFrame:
        """The share of the homes with a car that have more of them out in some half hour than they own."""
        homes = self.households.filter(pl.col("auto_ownership") > 0)
        out = self.tours.filter(pl.col("tour_mode").is_in(OWN_CAR), pl.col("tour_category") != "atwork")
        out = out.select("person_id", "start", "end").join(
            self.persons.select("person_id", "household_id"), on="person_id"
        )
        out = out.join(homes, on="household_id").sort("household_id", "start", "end")
        columns = "household_id", "auto_ownership", "start", "end"
        lacks = out.filter(number_cars(*(out[c].to_numpy() for c in columns)) == 0)["household_id"]
        weight = pl.col("weight")
        found = weight.filter(pl.col("household_id").is_in(lacks.implode())).sum() / weight.sum()
        return homes.select(group=pl.lit("all"), n=found)

    def takes_the_car(self) -> pl.DataFrame:
        """Where a home has fewer cars than drivers: how many of its drivers' tours take one, of each kind."""
        short = self.households.filter(pl.col("auto_ownership") > 0, pl.col("auto_ownership") < pl.col("drivers"))
        drivers = self.persons.filter("licence").join(short, on="household_id", how="semi").select("person_id")
        tours = self.tours.filter(pl.col("tour_mode").is_not_null(), pl.col("tour_category") != "atwork")
        tours = tours.join(drivers, on="person_id", how="semi")
        took = pl.col("weight").filter(pl.col("tour_mode").is_in(OWN_CAR)).sum()
        return tours.group_by(group="kind").agg(n=took / pl.col("weight").sum())

    def drives_a_child(self, way: str) -> pl.DataFrame:
        """Who drives the children who go to school: `ride_there`, or `ride_back`."""
        ride = pl.col(way).cast(pl.String).str.replace(r"^P\d_", "").replace_strict(RIDES)
        people = self.persons.filter(pl.col(way).is_not_null()).group_by(group=ride).agg(n=pl.col("weight").sum())
        return people.with_columns(pl.col("n") / pl.col("n").sum())

    def driver_on_the_road(self) -> pl.DataFrame:
        """Of the trips by car that children make as passengers, the share in whose half hour someone of the home drives."""
        homes = self.persons.select("person_id", "household_id", "age")
        drives = pl.col("tour_mode").is_in(OWN_CAR)
        tours = self.tours.join(homes, on="person_id").select(
            "tour_id", "household_id", "age", "tour_type", drives=drives
        )
        trips = self.trips.with_columns(pl.col("trip_mode", "purpose").cast(pl.String))
        trips = trips.filter(pl.col("trip_mode").is_in(OWN_CAR[:3])).select("tour_id", "depart", "purpose", "weight")
        trips = trips.join(tours, on="tour_id")
        school = (pl.col("tour_type") == "school") & pl.col("purpose").is_in(["school", "home"])
        where = pl.when(school).then(pl.lit("to and from school")).otherwise(pl.lit("elsewhere"))
        rides = trips.filter(pl.col("age") < 18, ~pl.col("drives")).with_columns(group=where)
        at_wheel = trips.filter("drives").select("household_id", "depart", driver=True).unique()
        rides = rides.join(at_wheel, on=["household_id", "depart"], how="left")
        return rides.group_by("group").agg(n=pl.col("weight").filter("driver").sum() / pl.col("weight").sum())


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


def boardings(project: Path, trips: pl.DataFrame, weight: float) -> pl.DataFrame:
    """How often people board a line on the trips of a run, by the four parts of a weekday that the tickets tell apart. Each of a trip's
    `people` has a ticket. Who parks boards at the `station` of the tour."""
    trips = trips.rename({"destination_id": "destination", "origin_id": "origin"}, strict=False)
    mode = pl.col("trip_mode").cast(pl.String)
    trips = trips.filter(mode.is_in(["WALK_TRANSIT", "PARK_RIDE", "KISS_RIDE"]))
    out, parks = pl.col("outbound"), mode == "PARK_RIDE"
    trips = trips.with_columns(
        origin=pl.when(parks & out).then("station").otherwise("origin"),
        destination=pl.when(parks & ~out).then("station").otherwise("destination"),
        way=pl.when(mode != "KISS_RIDE").then(pl.lit("TRANSIT")).when(out).then(pl.lit("PARK_OUT")).otherwise(pl.lit("PARK_BACK")),
    )  # fmt: skip
    zone = pl.read_parquet(project / "inputs/zones.parquet")["zone_id"].to_numpy()
    at = [np.searchsorted(zone, trips[c].to_numpy()) for c in ("origin", "destination")]
    leave, way = trips["depart"].to_numpy(), trips["way"].to_numpy()  # in half hours: 17 is 8:30
    period = np.array(["EA", "AM", "MD", "PM", "EV"])[np.searchsorted(PERIODS, leave, side="right")]
    boards = np.zeros(len(trips))  # by the trip's people together
    with omx.open_file(str(project / "inputs/skims.omx")) as f:
        for w, p in {*zip(way.tolist(), period.tolist(), strict=True)}:
            here = (way == w) & (period == p)
            boards[here] = np.asarray(f[f"{w}_BOARDS__{p}"])[at[0][here], at[1][here]]
    boards *= trips["people"].to_numpy()
    parts = {
        "to 8:30": leave < 17,
        "8:30 to 15:00": (leave >= 17) & (leave < 30),
        "15:00 to 19:00": (leave >= 30) & (leave < 38),
        "from 19:00": leave >= 38,
    }
    return pl.DataFrame({"group": list(parts), "model": [weight * float(boards @ part) for part in parts.values()]})


def tickets(book: Path) -> pl.DataFrame:
    """The boardings of a weekday that were paid for, by the part of the day and by the kind of line."""
    with zipfile.ZipFile(book) as z:
        table = z.read(next(n for n in z.namelist() if n.endswith(".csv")))
    rows = pl.read_csv(io.BytesIO(table), infer_schema=False, truncate_ragged_lines=True, ignore_errors=True)
    parts = {"12:00am": "to 8:30", "8:30am": "8:30 to 15:00", "3:00pm": "15:00 to 19:00", "7:00pm": "from 19:00"}
    group = pl.col("time").str.extract(r"Weekday \((.*?)-").replace_strict(parts, default=None)
    kind = pl.col("operator").replace_strict(NOT_BUSES, default="bus")
    rows = rows.select(group=group, kind=kind, seen=pl.col("quantity").cast(pl.Float64, strict=False) / WEEKDAYS)
    return rows.drop_nulls("group").group_by("group", "kind").agg(pl.col("seen").sum())


def riders(run: Path, paid: pl.DataFrame) -> pl.DataFrame:
    """The boardings by the kind of line, as the run put its riders on them (for everybody, also in a run of a sample). Nothing for a run that did not."""
    file = run / "outputs/aequilibrae/transit.parquet"
    if not file.exists():
        return pl.DataFrame(schema={"measure": pl.String, "group": pl.String, "seen": pl.Float64, "model": pl.Float64})
    ran = pl.read_parquet(file).group_by(kind="type").agg(model=pl.col("boardings").sum())
    both = paid.group_by("kind").agg(pl.col("seen").sum()).join(ran, on="kind").sort("seen", descending=True)
    return both.select(measure=pl.lit("boardings by kind of line"), group="kind", seen="seen", model="model")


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


def cars(project: Path, run: Path, work: Path) -> pl.DataFrame:
    """How many of each suburb's households have no car, one, and so on up to four or more, in the census of 2021 and in the run."""
    zones = pl.read_parquet(project / "inputs/zones.parquet").select("zone_id", "sa2")
    counted = (
        pl.read_parquet(work / "census.parquet")
        .join(zones, on="zone_id")
        .group_by("sa2")
        .agg(pl.col(census.CARS).sum())
    )
    seen = counted.unpivot(index="sa2", variable_name="cars", value_name="seen")
    ran = made(run, "households").rename({"home_zone_id": "zone_id"}).join(zones, on="zone_id")
    ran = ran.group_by("sa2", cars=pl.format("cars_{}", pl.col("auto_ownership").clip(0, 4))).agg(model=pl.len())
    both = seen.join(ran, on=["sa2", "cars"], how="left").fill_null(0).sort("sa2", "cars")
    enough = pl.min_horizontal(pl.col("seen", "model").sum().over("sa2")) >= 100
    return both.filter(enough).select(
        measure=pl.lit("cars by suburb"), group=pl.format("{} {}", "sa2", "cars"), seen="seen", model="model"
    )


def car_times(project: Path, run: Path) -> pl.DataFrame:
    """The mean minutes of the survey's car trips as people said them and on the roads as the run left them, by how far they went and by
    the part of the day. And how many times as long they took as they would at night, with hardly anybody else on the roads. Nothing for a run whose cars were not on the roads."""
    passes = sorted((run / "state/skims").glob("iter_*"))
    if not passes:
        return pl.DataFrame(schema={"measure": pl.String, "group": pl.String, "seen": pl.Float64, "model": pl.Float64})
    trips = pl.read_parquet(HERE / "survey/inputs/trips.parquet").filter(
        pl.col("mode_seen").is_in(["DRIVEALONE", "SHARED2", "SHARED3"]),
        pl.col("origin") != pl.col("destination"),
        pl.col("destination_seen").is_not_null(),
        pl.col("minutes") > 0,
    )
    zone = pl.read_parquet(project / "inputs/zones.parquet")["zone_id"].to_numpy()
    at = tuple(np.searchsorted(zone, trips[c].to_numpy()) for c in ("origin", "destination"))
    period = np.searchsorted(PERIODS, trips["depart"].to_numpy(), side="right")
    roads, model = SkimStore.open(passes[-1]), np.zeros(len(trips))
    with omx.open_file(str(project / "inputs/skims.omx")) as f:
        km, empty = np.asarray(f["CAR_DIST"])[at], np.asarray(f["CAR_TIME__EA"])[at]
    for k, p in enumerate(SLOWER):
        model[period == k] = np.asarray(roads.matrix("CAR_TIME", p))[at][period == k]
    far = np.array(["under 2 km", "2 to 5 km", "5 to 10 km", "10 to 20 km", "20 to 40 km", "over 40 km"])
    table = pl.DataFrame({"seen": trips["minutes"].cast(pl.Float64), "model": model + IN_AND_OUT, "empty": empty})
    table = table.with_columns(
        far=pl.Series(np.searchsorted([2, 5, 10, 20, 40], km)),
        part=pl.Series(np.array(list(SLOWER))[period]),
        k=pl.Series(period),
    )
    minutes = [pl.col("seen").mean(), pl.col("model").mean()]
    times = [(pl.col(c).sum() - IN_AND_OUT * pl.len()) / pl.col("empty").sum() for c in ("seen", "model")]
    by_km = table.group_by("far").agg(*minutes).sort("far")
    return pl.concat(
        [
            by_km.select(measure=pl.lit("minutes of a car trip"), group=pl.Series(far[by_km["far"].to_numpy()]), seen="seen", model="model"),
            table.group_by("k", group="part").agg(*times).sort("k")
            .select(measure=pl.lit("times as long as at night"), group="group", seen="seen", model="model"),
        ]
    )  # fmt: skip


def compare(run: Path, work: Path) -> pl.DataFrame:
    project = HERE / "project"
    km = distances(project)
    one_each = lambda tables: tables | {"households": tables["households"].with_columns(weight=pl.lit(1.0))}
    seen = Side({n: pl.read_parquet(HERE / "survey/test" / f"{n}.parquet") for n in TABLES}, km)
    folders = HERE / "survey/inputs", work / "base_year"
    years = Side(one_each({n: pl.concat(pl.read_parquet(f / f"{n}.parquet") for f in folders) for n in TABLES}), km)
    ran = {n: made(run, n) for n in TABLES}
    model = Side(one_each(ran), km)
    measures = {
        "cars of a household": lambda s: s.share("households", "auto_ownership"),
        "cars where nobody has a licence": lambda s: s.share("households", "auto_ownership", pl.col("drivers") == 0),
        "homes with more cars out than they own": lambda s: s.too_many_cars(),
        "works at home all week": lambda s: s.share("persons", "work_from_home", WORKERS),
        "days a week at home": lambda s: s.share("persons", "telecommute_frequency"),
        "kind of day": lambda s: s.share("persons", "cdap_activity"),
        "tours a person a day": lambda s: s.rate("tours"),
        "trips a person a day": lambda s: s.rate("trips"),
        "tour mode": lambda s: s.share("tours", "tour_mode"),
        "trip mode": lambda s: s.share("trips", "trip_mode"),
        "middle distance of tours, km": lambda s: s.middle(),
        "half hour a trip leaves": lambda s: s.share("trips", "depart"),
        "children's rides while someone of the home drives": lambda s: s.driver_on_the_road(),
    }
    if "ride_there" in ran["persons"].columns:
        measures["who drives a child to school"] = lambda s: s.drives_a_child("ride_there")
        measures["who drives a child home from school"] = lambda s: s.drives_a_child("ride_back")
    tables = []
    shared = "takes a car, where a home has too few"  # in all years together: under 300 homes of the third are such
    for name, count in {**measures, shared: Side.takes_the_car}.items():
        both = (
            count(years if name == shared else seen)
            .rename({"n": "seen"})
            .join(count(model).rename({"n": "model"}), on="group", how="full", coalesce=True)
        )
        order = pl.col("group").cast(pl.Int64, strict=False)
        both = both.sort(order, "group").select(measure=pl.lit(name), group="group", seen="seen", model="model")
        tables.append(both.with_columns(pl.col("seen", "model").fill_null(0).cast(pl.Float64)))
    everyone = pl.scan_parquet(project / "inputs/households.parquet").select(pl.len()).collect().item()
    paid, weight = tickets(work / "data/tickets-2025-10.zip"), everyone / len(ran["households"])
    together = ran["tours"].select("tour_id", "station", people=pl.col("number_of_participants").fill_null(1))
    trips = ran["trips"].join(together, on="tour_id")
    by_part = paid.group_by("group").agg(pl.col("seen").sum())
    by_part = boardings(project, trips, weight).join(by_part, on="group", maintain_order="left")
    tables.append(by_part.select(measure=pl.lit("boardings a weekday"), group="group", seen="seen", model="model"))
    tables += [riders(run, paid), car_times(project, run)]
    tables += [f(project, run, work).with_columns(pl.col("seen", "model").cast(pl.Float64)) for f in (commutes, cars)]
    return pl.concat(tables)


def apart(one: pl.DataFrame, other: pl.DataFrame) -> float:
    """How much of `one` would have to be somewhere else for its shares to be those of `other`; over groups, by their size."""
    keys = [c for c in one.columns if c not in ("count", "share")]
    text = lambda t: t.with_columns(pl.col(keys).cast(pl.String).str.to_lowercase())
    both = (
        text(one)
        .join(text(other), on=keys, how="full", coalesce=True, suffix="_other")
        .with_columns(pl.col("count", "share", "share_other").fill_null(0))
    )
    groups = [k for k in (keys if "lo" in keys else keys[:-1]) if k not in ("lo", "hi")]
    size = pl.col("count").sum()
    off = (pl.col("share") - pl.col("share_other")).abs().sum() / 2
    if not groups:
        return both.select(off).item()
    by = both.group_by(groups).agg(off=off, size=size).filter(pl.col("size") > 0)
    return by.select((pl.col("off") * pl.col("size")).sum() / pl.col("size").sum()).item()


def gaps(run: Path, alike: Callable[[pl.DataFrame], pl.DataFrame] = lambda table: table) -> pl.DataFrame:
    """For every summary of shares that the run has, how far apart the run and the third kept aside are, and that third and the
    rest of the survey: two samples of the same people are never the same, so no model can be expected to come nearer than that.
    `alike` changes each table before."""
    test, rest = (targets.counted(HERE / "survey", part) for part in ("test", "calibrate"))
    rows = []
    for name, table in test.items():
        file = run / "outputs/activitysim/summaries" / f"{name}.csv"
        if "share" in table.columns and file.exists():
            seen, others, model = (alike(t) for t in (table, rest[name], pl.read_csv(file)))
            rows.append((name, apart(seen, others), apart(seen, model)))
    return pl.DataFrame(rows, schema=["summary", "survey", "model"], orient="row")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("run", type=Path, help="the folder of a run of the project")
    parser.add_argument("--work", type=Path, default=HERE / "work", help="the folder that build.py worked in")
    args = parser.parse_args()
    table = compare(args.run, args.work)
    table.write_csv(args.run / "check.csv", float_precision=5)
    for (name,), rows in table.filter(~pl.col("measure").is_in(["commutes", "cars by suburb"])).group_by(
        "measure", maintain_order=True
    ):
        side = "tickets" if name.startswith("boardings") else "survey"
        print(f"\n{name:32}{side:>10}{'model':>10}" if len(name) < 32 else f"\n{name}\n{side:>42}{'model':>10}")
        for _, group, seen, model in rows.iter_rows():
            print(
                f"  {group:30}{seen:10,.3f}{model:10,.3f}"
                if seen < 1000
                else f"  {group:30}{seen:10,.0f}{model:10,.0f}"
            )
    far = gaps(args.run)
    far.write_csv(args.run / "gaps.csv", float_precision=5)
    print(f"\n{'how far from the third kept aside':36}{'rest of the survey':>20}{'model':>10}")
    for name, seen, model in far.iter_rows():
        print(f"  {name:34}{seen:20.1%}{model:10.1%}")
    ways = table.filter(pl.col("measure") == "commutes")
    same = pl.min_horizontal("seen", "model").sum()
    print(f"\n{ways.select(same).item():.0%} of the workers go between the same two areas as on census day in 2021")
    own = table.filter(pl.col("measure") == "cars by suburb")
    own = own.with_columns(cars=pl.col("group").str.slice(-1), suburb=pl.col("group").str.head(9), homes="seen")
    own = own.with_columns(pl.col("seen", "model") / pl.col("seen", "model").sum().over("suburb"))
    off = own.group_by("suburb").agg((pl.col("seen") - pl.col("model")).abs().sum() / 2, pl.col("homes").sum())
    far = off.select((pl.col("seen") * pl.col("homes")).sum() / pl.col("homes").sum()).item()
    print(
        f"\ncars of a household, over {len(off)} suburbs: {far:.1%} of a suburb's households have another number in the census"
    )
    print(f"{'':32}{'census':>10}{'model':>10}{'in step':>10}")
    size = pl.col("homes").sum().over("suburb")
    for (n,), rows in own.with_columns(size=size).group_by("cars", maintain_order=True):
        shares = ((pl.col(c) * pl.col("size")).sum() / pl.col("size").sum() for c in ("seen", "model"))
        with_it = rows.select(*shares, r=pl.corr("seen", "model")).row(0)
        print(f"  {n + (' or more' if n == '4' else ''):30}{with_it[0]:10.1%}{with_it[1]:10.1%}{with_it[2]:10.2f}")


if __name__ == "__main__":
    main()
