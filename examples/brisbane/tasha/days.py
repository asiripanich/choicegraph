"""The survey's days as activities: what people did, where, for how long, what was before and after it, and what the home had to offer.

    uv run --extra aequilibrae --with access-parser==0.0.6 python examples/brisbane/tasha/days.py [--work FOLDER]

Run ../build.py and ../targets.py first. This writes, and git keeps none of it:

- `inputs/`: the shares that the day planner draws from: when something begins, how long it takes, and what it is joined to.
- `survey/inputs/`: the tables that `choicegraph estimate` fits the new models to.

A day is told as in ../survey.py, with one thing taken out. A stop to drop or pick up someone of one's own home is not something the
driver wanted to do: the household decides it when it shares its cars, so it is no activity here. The driver's way is as if they had
gone on without it, and a tour that was only that is left out.

The households that check.py compares a run with are left out from the start."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import openmatrix as omx
import polars as pl

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE / "packages/tasha")]
import household
import plan
import survey
import targets

NEAR = 5  # minutes: two people who leave or arrive this close to each other went together
ENOUGH = 100  # answers that a row of shares needs; with fewer, a wider group's shares are taken
# what a run may ask for, also where the survey has no answer
VALUES = {"purpose": plan.OWN, "day": plan.DAYS, "spell": plan.SPELLS, "goes": range(3), "comes": range(3), "early": range(len(plan.EARLY) + 1),
          "part": range(len(plan.PARTS) + 1)} | dict.fromkeys(["child", "already", "joined"], [False, True])  # fmt: skip
VEHICLES = {"CAR": household.CAR, "PARK_RIDE": household.STATION, "BIKE": household.BIKE}
TOUR = ["person_id", "tour"]


def pooled(work: Path) -> dict[str, pl.DataFrame]:
    """The survey's four files as one, kept as parquet in the work folder, because the files take a minute to read."""
    folder = work / "pooled"
    if not folder.exists():
        folder.mkdir()
        for name, table in survey.pool(work / "data").items():
            table.write_parquet(folder / f"{name}.parquet")
    return {name: pl.read_parquet(folder / f"{name}.parquet") for name in survey.TABLES}


def zone_of(work: Path) -> pl.DataFrame:
    """Which zone each of the survey's areas (SA1) is in, worked out as ../build.py does and kept in the work folder."""
    file = work / "areas.parquet"
    if not file.exists():
        import build
        import sources
        import zones

        files, _ = sources.get(work / "data", None)
        books = build.councils(files["survey"][0]), files["places"][0], files["residents"][0]
        zones.make(build.outlines(files["areas"][0]), *books)[1].write_parquet(file)
    return pl.read_parquet(file)


class Skims:
    """What the network says between two zones, given as columns of zone numbers. The first is 1. Empty where one is not known."""

    def __init__(self, path: Path):
        with omx.open_file(str(path)) as f:
            read = lambda name: np.asarray(f[name], np.float32)
            self.minutes = np.stack([read(f"CAR_TIME__{p}") for p in household.PERIODS])
            self.km, self.walk = read(next(m for m in f.list_matrices() if m.startswith("CAR_DIST"))), read("WALK_DIST")

    def between(self, matrix: np.ndarray, table: pl.DataFrame, a: str, b: str) -> pl.Series:
        """Of a matrix, or of one for each of the five parts of the day: then `leaves` says which."""
        i, j = positions(table[a]), positions(table[b])
        if matrix.ndim == 3:
            matrix, i = (
                matrix.reshape(-1, matrix.shape[2]),
                i + matrix.shape[1] * np.searchsorted(household.STARTS, table["leaves"].to_numpy(), side="right"),
            )
        found = matrix[i, j].astype(np.float64)
        return pl.Series(np.where(positions(table[a]) < 0, np.nan, np.where(j < 0, np.nan, found)), nan_to_null=True)


def positions(zones: pl.Series) -> np.ndarray:
    """The rows of the zones in the matrices, -1 for one that is not known."""
    return zones.fill_null(0).to_numpy().astype(np.int64) - 1


def read(raw: dict[str, pl.DataFrame], zone: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """The people and homes, their trips, the trips of tours from home, whose whole day is known, and who went together."""
    homes = survey.households(raw["households"], zone).drop_nulls("home_zone_id").filter(pl.col("weekday") <= 5)
    homes = homes.filter(~(pl.col("base_year") & targets.PARTS["test"]))
    people = survey.persons(raw["persons"]).join(homes.select("household_id"), on="household_id", how="semi")
    schoolchildren = people.filter(pl.col("age").is_between(5, 17)).select("household_id", pupils=True).unique()
    people = people.join(schoolchildren, on="household_id", how="left").with_columns(
        mother=(pl.col("sex") == 2) & (pl.col("age") >= 18) & pl.col("pupils").fill_null(False)
    )
    trips = survey.day_trips(raw, people, zone).join(ways(raw), on="TRIPID", how="left", maintain_order="left")
    trips = trips.with_columns(way=way(trips))
    days, legs, subs = survey.build_tours(trips, people)
    tours, _ = survey.assemble(legs, subs)
    # when the person left the workplace for good
    after = legs.filter(pl.col("n") >= pl.col("went")).group_by(TOUR).agg(last_out=pl.col("leave").first())
    legs = legs.filter(~pl.col("inside")).join(after, on=TOUR, how="left", maintain_order="left")
    same = tours.filter(pl.col("sub") == 0).select(*TOUR, "same")
    tours, party = survey.together(tours)
    lead = tours.filter(pl.col("tour_category") == "joint").select(
        joint=pl.col("person_id") * 1000 + pl.col("tour") * 10, why="tour_type",
        same=pl.col("same").str.replace(r" (true|false)$", ""),
    )  # fmt: skip
    # each member's own number of the tour they made together
    party = party.rename({"tour_id": "joint"}).join(lead, on="joint").join(same, on=["person_id", "same"])
    party = party.unique(TOUR).select(*TOUR, "joint", "why")
    known = days.filter("known").select("person_id", "household_id")
    whole = (
        known.group_by("household_id").len().join(homes, on="household_id").filter(pl.col("len") == pl.col("hhsize"))
    )
    return {"homes": homes, "people": people, "trips": trips, "legs": legs, "party": party, "known": known,
            "whole": whole.select("household_id")}  # fmt: skip


def ways(raw: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Of each trip, whether its person drove, and whether someone drove them."""
    modes = pl.concat_list([pl.col(f"MODE{i}").cast(pl.String) for i in range(1, 9)]).list.drop_nulls()
    has = lambda which: modes.list.set_intersection(list(which)).list.len() > 0
    return raw["trips"].select("TRIPID", drives=has(survey.DRIVER), rides=has(survey.PASSENGER))


def with_driver(trips: pl.DataFrame) -> pl.DataFrame:
    """The trips on which someone was driven by a member of their home, who left or arrived with them, and the driver's trip (`by`)."""
    rides = trips.filter(pl.col("rides") & ~pl.col("drives")).select("trip", "HHID", "person_id", "leave", "arrive")
    drivers = trips.filter("drives").select("HHID", by="trip", who="person_id", d_leave="leave", d_arrive="arrive")
    pairs = rides.join(drivers, on="HHID").filter(pl.col("who") != pl.col("person_id"))
    near = lambda c: (pl.col(c) - pl.col(f"d_{c}")).abs() <= NEAR
    return pairs.filter(near("leave") | near("arrive")).select("trip", "person_id", "by")


def way(trips: pl.DataFrame) -> pl.Series:
    """How each trip was made, in the words of the models: a car that the person drove, a lift from someone of the home, a ride with
    someone else, or as ../survey.py has it."""
    in_car = pl.col("trip_mode").is_in(plan.IN_CAR)
    by_home = pl.col("trip").is_in(with_driver(trips)["trip"].implode())
    words = pl.when(in_car & pl.col("drives")).then(pl.lit("CAR")).when(in_car & by_home).then(pl.lit("LIFT"))
    return trips.select(words.when(in_car).then(pl.lit("RIDE")).otherwise("trip_mode").alias("way")).to_series()


def in_the_car(trips: pl.DataFrame, legs: pl.DataFrame) -> pl.DataFrame:
    """Of each trip by car on a tour from home, how many of the driver's home were in it (`own`, 3 for more, and 0 where nobody of the
    home drove), and how many people in all: the place in plan.IN_CAR. `kind` is what the tour was for, `lift` where that was to take
    someone of the home. A small child who only comes along is not one of `own`: nothing in a day's plan says that it does."""
    comes_along = legs.filter(pl.col("main_purpose") == "escort").select("trip")
    along = with_driver(trips).join(comes_along, on="trip", how="anti")
    along = along.group_by(trip="by").agg(own=pl.col("person_id").n_unique().cast(pl.Int64) + 1)
    rows = legs.join(along, on="trip", how="left").with_columns(pl.col("own").fill_null(1).clip(1, 3))
    kind = (
        pl.when((pl.col("main_purpose") == "escort") & (pl.col("own").max().over(TOUR) > 1))
        .then(pl.lit("lift"))
        .otherwise("main_purpose")
    )
    rows = rows.with_columns(kind=kind.replace("business", "work")).filter(pl.col("way").is_in(["CAR", "RIDE"]))
    own = pl.when(pl.col("way") == "RIDE").then(0).otherwise("own")
    people = pl.col("trip_mode").replace_strict({m: i for i, m in enumerate(plan.IN_CAR)}, return_dtype=pl.Int64)
    return rows.select("HHID", "kind", own=own, people=pl.max_horizontal(people, own - 1))


def lifts(trips: pl.DataFrame) -> pl.DataFrame:
    """The escorting stops where someone of the home gets out or in: the trips that lead to them."""
    to = trips.filter(pl.col("purpose") == "escort").select(
        "trip", "HHID", "person_id", "leave", "arrive", goes=pl.col("arrive") + pl.col("stay")
    )
    other = trips.select("HHID", who="person_id", o_leave="leave", o_arrive="arrive")
    near = lambda a, b: (pl.col(a) - pl.col(b)).abs() <= NEAR
    pairs = to.join(other, on="HHID").filter(pl.col("who") != pl.col("person_id"))
    out = near("arrive", "o_arrive") & near("leave", "o_leave")
    return pairs.filter(out | near("goes", "o_leave").fill_null(False)).select("trip").unique()


def stops(legs: pl.DataFrame, lift: pl.DataFrame) -> pl.DataFrame:
    """The stops of every tour from home that are activities, in order: `begins`, `minutes`, `zone`, and whether it is what the tour
    is for (`main`). Work and school last from the first arrival to the last departure, whatever the tours from there."""
    df = legs.join(lift.with_columns(lift=True), on="trip", how="left", maintain_order="left")
    ends = pl.col("arrive") + pl.col("stay")
    df = df.with_columns(
        pl.col("lift").fill_null(False),
        place=pl.coalesce("came", "at"),
        ends=pl.when(pl.col("went").is_not_null() & (pl.col("n") == pl.col("came"))).then("last_out").otherwise(ends),
    )
    df = df.filter(~pl.col("to_home") & ~pl.col("lift") & pl.col("ends").is_not_null())
    bound = pl.col("main_purpose").is_in(["work", "business", "school"]) & (pl.col("n") == pl.col("place"))
    df = df.with_columns(bound=bound.fill_null(False), minutes=(pl.col("ends") - pl.col("arrive")).clip(0))
    longest = pl.col("minutes").rank("ordinal", descending=True).over(TOUR) == 1
    main = pl.when(pl.col("bound").any().over(TOUR)).then("bound").otherwise(longest)
    kind = pl.when("bound").then(pl.col("main_purpose").replace("business", "work")).otherwise("purpose")
    df = df.with_columns(main=main, purpose=kind)
    # on such a tour, a second visit to the main place, or work somewhere else, is a business call
    second = ~pl.col("bound") & pl.col("purpose").is_in(["work", "school"])
    df = df.with_columns(purpose=pl.when(second).then(pl.lit("business")).otherwise("purpose"))
    return df.select(
        *TOUR, "HHID", "trip", "n", "bound", "main", "purpose", "minutes", "vague",
        begins=pl.col("arrive") + plan.FOUR, zone="DEST_zone",
    ).sort(*TOUR, "n")  # fmt: skip


def planned(visits: pl.DataFrame, party: pl.DataFrame, homes: pl.DataFrame) -> pl.DataFrame:
    """The activities in the order in which TASHA plans them, each with what was in its tour already: the place before it
    (`previous`), the place after it (`next`), and to what it is joined (`where`). What several did together counts once, for the
    first of them."""
    df = visits.join(party, on=TOUR, how="left").filter(
        pl.col("joint").is_null() | (pl.col("joint") // 1000 == pl.col("person_id"))
    )
    joint = pl.col("joint").is_not_null()
    purpose = (
        pl.when(joint & pl.col("main"))
        .then("why")
        .when(joint & (pl.col("purpose") == "escort"))
        .then(pl.lit("othdiscr"))
    )
    df = df.with_columns(
        kind=pl.when("bound").then(pl.lit("bound")).when(joint).then(pl.lit("joint")).otherwise(pl.lit("own")),
        purpose=purpose.otherwise("purpose"),
    )
    turn = pl.col("purpose").replace_strict({p: i for i, p in enumerate(plan.OWN)}, default=0, return_dtype=pl.Int64)
    turn = pl.when("bound").then(-2).when(joint & pl.col("main")).then(-1).otherwise(turn)
    df = (
        df.with_columns(turn=turn)
        .sort("person_id", "turn", "begins", "n")
        .with_columns(turn=pl.int_range(pl.len()).over("person_id"))
    )
    there = df.select(*TOUR, o_n="n", o_turn="turn", o_zone="zone", o_bound="bound")
    pairs = df.select(*TOUR, "n", "turn").join(there, on=TOUR).filter(pl.col("o_turn") < pl.col("turn"))
    before, after = pl.col("o_n") < pl.col("n"), pl.col("o_n") > pl.col("n")
    found = pairs.sort("o_n").group_by(*TOUR, "n").agg(
        had_before=before.any(), had_after=after.any(),
        before=pl.col("o_zone").filter(before).last(), after=pl.col("o_zone").filter(after).first(),
        main_at=pl.col("o_n").filter("o_bound").first(),
    )  # fmt: skip
    df = df.join(found, on=[*TOUR, "n"], how="left", maintain_order="left").with_columns(
        pl.col("had_before", "had_after").fill_null(False)
    )
    where = (
        pl.when(pl.col("n") < pl.col("main_at"))
        .then(pl.lit("there"))
        .when(pl.col("n") > pl.col("main_at"))
        .then(pl.lit("back"))
    )
    where = (
        where.when("had_before")
        .then(pl.lit("after"))
        .when("had_after")
        .then(pl.lit("before"))
        .otherwise(pl.lit("alone"))
    )
    df = df.with_columns(where=where).join(
        homes.select(HHID="household_id", home="home_zone_id"), on="HHID", maintain_order="left"
    )
    out = ((pl.col("kind") == "own") & (pl.col("where") == "alone")).cast(pl.Int64)
    return df.with_columns(
        previous=pl.when("had_before").then("before").otherwise("home"),
        next=pl.when("had_after").then("after").otherwise("home"),
        already=out.cum_sum().over("person_id") - out > 0,
    ).drop("had_before", "had_after", "before", "after", "main_at")


def shares(rows: pl.DataFrame, levels: list[list[str]], bins: int, of: str = "band") -> pl.DataFrame:
    """The share of each band, by the `weight` of the answers, for every combination of the keys in the first of `levels`. One with fewer
    than ENOUGH answers has the shares of the next level, which has fewer keys. Where nobody answered, all bands are as likely."""
    keys, grid = levels[0], pl.DataFrame({of: range(bins)}, schema={of: pl.Int64})
    for k in keys:
        asked = pl.Series(k, list(VALUES.get(k, [])), dtype=rows.schema[k])
        grid = grid.join(pl.concat([rows[k].drop_nulls(), asked]).unique().to_frame(), how="cross")
    found = []
    for i, level in enumerate(levels):
        n = rows.group_by(*level, of).agg(n=pl.len(), w=pl.col("weight").sum())
        part = grid.join(n, on=[*level, of], how="left").with_columns(pl.col("n", "w").fill_null(0))
        grid = grid.with_columns(
            part.select(
                pl.col("n").sum().over(keys).alias(f"n{i}"), (pl.col("w") / pl.col("w").sum().over(keys)).alias(f"s{i}")
            )
        )
        found.append(i)
    share, answers = pl.lit(None, pl.Float64), pl.lit(None, pl.Int64)
    for i in found:
        good = share.is_null() & ((pl.col(f"n{i}") >= ENOUGH) | (i == found[-1]))
        share, answers = pl.when(good).then(f"s{i}").otherwise(share), pl.when(good).then(f"n{i}").otherwise(answers)
    return grid.select(*keys, of, share=share.fill_nan(1 / bins), answers=answers).sort(*keys, of)


def siblings(bound: pl.DataFrame) -> pl.DataFrame:
    """Of each child who goes to school and has an elder sibling who does, whether both go to the same zone (`same`), and what kind of
    school each goes to: `elder` is that of the one next to them in age."""
    first = (
        bound.filter((pl.col("purpose") == "school") & (pl.col("age") < 18))
        .drop_nulls("zone")
        .sort("begins")
        .unique("person_id", keep="first")
    )
    first = first.sort("HHID", "age", "person_id", descending=[False, True, False]).with_columns(
        elder=pl.col("school_segment").shift(1).over("HHID"), same=(pl.col("zone") == pl.col("zone").shift(1)).over("HHID").cast(pl.Int64)
    )  # fmt: skip
    return first.drop_nulls("elder").select("HHID", "weight", "elder", "school_segment", "same")


def beside_children(seen: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """The tours from home where there is a car, home after home: whether each leaves together with one of the home's children who go to
    school that day (`there`), and whether it is back together with one (`back`). `child`: it is a child's own, to school."""
    who = seen["people"].select("person_id", "age", "mother", pl.col("licence").fill_null(False))
    homes = seen["homes"].filter(pl.col("auto_ownership") > 0).select(HHID="household_id")
    tours = seen["legs"].sort("HHID", *TOUR, "n").group_by("HHID", *TOUR, maintain_order=True).agg(
        pl.col("main_purpose").first().replace("business", "work"), leaves=pl.col("leave").first(), returns=pl.col("arrive").last()
    )  # fmt: skip
    tours = tours.join(homes, on="HHID", how="semi").join(who, on="person_id", maintain_order="left")
    tours = tours.with_columns(child=(pl.col("main_purpose") == "school") & (pl.col("age") < 18))
    first = np.r_[np.flatnonzero(np.diff(tours["HHID"].to_numpy(), prepend=-1)), len(tours)]
    along = household.with_a_child(first, *(tours[c].to_numpy() for c in ("child", "leaves", "returns")))
    return tours.with_columns(there=pl.Series(along[:, 0]), back=pl.Series(along[:, 1]))


def school_runs(seen: dict[str, pl.DataFrame]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Of everyone who drives, goes to work, and has a child at home who goes to school that day: whether they leave for work together
    with a child (`there`), and are back from it together with one (`back`). `idle`: someone else at home drives, and has neither work
    nor school that day. `after`: 0 for the first of the parents, for the next 1 if one before them leaves with a child, 2 if none does.
    And the outings alone of those who drive and have the day free: whether they leave together with a child (1), are back together with
    one (2), or neither (0)."""
    tours = beside_children(seen)
    kids = tours.filter("child").select("HHID").unique()
    busy = tours.filter(pl.col("main_purpose").is_in(["work", "school"]))
    free = seen["known"].select("person_id", HHID="household_id").join(
        seen["people"].select("person_id", pl.col("licence").fill_null(False)).filter("licence"), on="person_id"
    )  # fmt: skip
    free = free.join(busy, on="person_id", how="anti")
    work = tours.filter(pl.col("licence") & (pl.col("main_purpose") == "work")).join(
        kids, on="HHID", how="semi", maintain_order="left"
    )
    work = work.group_by("HHID", "person_id", maintain_order=True).agg(
        pl.col("mother", "there").first(), pl.col("back").last()
    )
    idle = free.select("HHID", idle=pl.lit(1)).unique()
    work = work.sort("HHID", "mother", "person_id", descending=[False, True, False]).join(
        idle, on="HHID", how="left", maintain_order="left"
    )
    before = pl.col("there").cast(pl.Int64).cum_max().shift(1).over("HHID")
    work = work.with_columns(
        pl.col("idle").fill_null(0).cast(pl.Int64), pl.col("mother", "there", "back").cast(pl.Int64), after=pl.when(before == 1).then(1).when(before == 0).then(2).otherwise(0)
    )  # fmt: skip
    out = (
        tours.filter(pl.col("main_purpose") != "escort")
        .join(free, on="person_id", how="semi")
        .join(kids, on="HHID", how="semi")
    )
    out = out.join(seen["party"], on=TOUR, how="anti")
    run = pl.when("there").then(1).when("back").then(2).otherwise(0)
    return work, out.select("HHID", pl.col("mother").cast(pl.Int64), run=run.cast(pl.Int64))


def write_shares(acts: pl.DataFrame, seen: dict[str, pl.DataFrame], folder: Path) -> None:
    """The tables of `inputs/`. Work and school: when they begin, and when they end by when they began, in quarters of an hour. The
    activities of one person or of several: what they are joined to, when they begin when they are an outing of their own, and how
    long they take. How many are in a car, by what the tour is for and how many of the home are in it. Whether siblings go to the same
    school, and whether parents leave for work or an errand, and are back, together with a child. All are of the days that the survey gives a weight
    to: since July 2023, which leaves out the pandemic, when people went out at other hours and less for work."""
    people, homes = seen["people"], seen["homes"]
    recent = homes.drop_nulls("weight").select("weight", HHID="household_id")
    who = people.select("person_id", "age", "pemploy", "industry", "mother", "school_segment")
    acts = acts.join(recent, on="HHID").join(who, on="person_id", how="left")
    quarter = lambda of: ((of - plan.FOUR) // 15).clip(0, plan.QUARTERS - 1)
    acts = acts.with_columns(quarter=quarter(pl.col("begins")), end=quarter(pl.col("begins") + pl.col("minutes")))
    bound = acts.filter("bound").with_columns(kind="purpose").sort("person_id", "begins").with_columns(
        nth=pl.int_range(1, pl.len() + 1).over("person_id", "purpose"), many=pl.len().over("person_id", "purpose"),
        both=pl.col("purpose").n_unique().over("person_id") > 1,
    )  # fmt: skip
    runs, errands = (df.join(recent, on="HHID") for df in school_runs(seen))
    bound = bound.with_columns(spell=plan.spell(), early=plan.band("begins", plan.EARLY)).join(
        runs.select("person_id", "there", "back"), on="person_id", how="left", maintain_order="left"
    )
    bound = bound.with_columns(plan.with_child(pl.col("purpose") == "work"))
    day = bound.group_by("person_id").agg(
        day=pl.when((pl.col("purpose") == "work").any()).then(pl.lit("work")).otherwise(pl.lit("school"))
    )
    acts = acts.join(day, on="person_id", how="left").with_columns(pl.col("day").fill_null("none"))
    acts = acts.with_columns(
        child=pl.col("age") < 18, band=plan.band("minutes", plan.LENGTHS[1:-1]), part=plan.band("begins", plan.PARTS),
        joined=pl.col("where") != "alone", place=pl.col("where").replace_strict({w: i for i, w in enumerate(plan.WHERE)}),
    )  # fmt: skip
    own, joint = acts.filter(pl.col("kind") == "own"), acts.filter(pl.col("kind") == "joint")
    first = joint.filter("main")
    more = joint.group_by("joint").agg(pl.col("weight").first(), more=(pl.len() - 1).clip(0, 3))
    more = more.join(first.select("joint", "purpose"), on="joint")
    what = joint.filter(~pl.col("main")).join(first.select("joint", main_purpose="purpose"), on="joint")
    what = what.with_columns(
        which=pl.col("purpose").replace_strict({p: i for i, p in enumerate(plan.JOINT)}, default=0),
        front=(pl.col("where") == "before").cast(pl.Int64),
    )  # fmt: skip
    tables = {
        "bound_begins": shares(bound, [["spell", "goes"], ["spell"]], plan.QUARTERS, "quarter"),
        "bound_ends": shares(bound, [["spell", "early", "comes"], ["spell", "early"], ["spell"]], plan.QUARTERS, "end"),
        "school_run_there": shares(runs, [["idle", "mother", "after"], ["idle", "mother"]], 2, "there"),
        "school_run_back": shares(runs, [["idle", "mother", "there"], ["idle", "there"]], 2, "back"),
        "errand_run": shares(errands, [["mother"]], 3, "run"),
        "own_where": shares(own, [["purpose", "day", "already"], ["purpose", "day"], ["purpose"], []], len(plan.WHERE), "place"),
        "own_begins": shares(own.filter(~pl.col("joined")), [["purpose", "day", "child"], ["purpose", "day"], ["purpose"], []], plan.QUARTERS, "quarter"),
        "own_lasts": shares(own, [["purpose", "joined", "part"], ["purpose", "joined"], ["purpose"], []], len(plan.LENGTHS) - 1),
        "joint_begins": shares(first, [["purpose", "day"], ["purpose"], []], plan.QUARTERS, "quarter"),
        "joint_lasts": shares(joint, [["purpose", "part"], ["purpose"], []], len(plan.LENGTHS) - 1),
        "joint_more": shares(more, [["purpose"]], 4, "more"),
        "joint_what": shares(what, [["main_purpose"]], len(plan.JOINT), "which"),
        "joint_front": shares(what, [["main_purpose"]], 2, "front"),
        "siblings": shares(siblings(bound), [["elder", "school_segment"]], 2, "same"),
        "in_the_car": shares(in_the_car(seen["trips"], seen["legs"]).join(recent, on="HHID"), [["kind", "own"], ["own"]], len(plan.IN_CAR), "people"),
    }  # fmt: skip
    folder.mkdir(exist_ok=True)
    for name, table in tables.items():
        table.with_columns(pl.col("share").round(6)).write_csv(folder / f"{name}.csv")


def outings(visits: pl.DataFrame, seen: dict[str, pl.DataFrame]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The tours from home as the planner would make them, and their trips: from home to the first activity, and so on back home. What
    several made together is one tour, of the first of them. `takes` says what a tour takes from home."""
    legs = seen["legs"]
    ends = legs.group_by(TOUR).agg(
        leave=pl.col("leave").first(), back=pl.col("arrive").last(), last=pl.col("way").last()
    )
    stop = visits.select(
        *TOUR,
        "HHID",
        "n",
        "trip",
        "main",
        "purpose",
        "zone",
        "vague",
        "bound",
        go=pl.col("begins") + pl.col("minutes"),
        come="begins",
    )
    stop = stop.join(legs.select("trip", "way"), on="trip", how="left", maintain_order="left").join(ends, on=TOUR)
    stop = stop.join(
        seen["homes"].select(HHID="household_id", home="home_zone_id", cars="auto_ownership"),
        on="HHID",
        maintain_order="left",
    )
    first, final = pl.col("n") == pl.col("n").min().over(TOUR), pl.col("n") == pl.col("n").max().over(TOUR)
    lead = lambda c: pl.col(c).shift(1).over(TOUR)
    to = stop.with_columns(
        origin=pl.when(first).then("home").otherwise(lead("zone")), destination="zone",
        leaves=pl.when(first).then(pl.col("leave") + plan.FOUR).otherwise(lead("go")), arrives="come",
        rough=pl.col("vague") | lead("vague").fill_null(False),
    )  # fmt: skip
    home = stop.filter(final).with_columns(
        origin="zone",
        destination="home",
        leaves="go",
        arrives=pl.col("back") + plan.FOUR,
        rough="vague",
        way="last",
        n=pl.col("n") + 1000,
    )
    keep = [*TOUR, "HHID", "n", "origin", "destination", "leaves", "arrives", "rough", "way", "cars"]
    trips = pl.concat([to.select(keep), home.select(keep)]).sort(*TOUR, "n")
    trips = trips.with_columns(pl.col("rough") | pl.col("origin").is_null() | pl.col("destination").is_null())

    member = (pl.col("person_id") % 100 - 1).cast(pl.Int64)
    party = visits.select(TOUR).unique().join(seen["party"], on=TOUR, how="left")
    party = party.with_columns(
        tour_id=pl.coalesce("joint", pl.col("person_id") * 1000 + pl.col("tour") * 10), member=member
    )
    trips = trips.join(party, on=TOUR, how="left", maintain_order="left")
    kind = pl.when(pl.col("bound").any()).then(pl.lit("mandatory")).otherwise(pl.lit("non_mandatory"))
    tours = stop.group_by(*TOUR, "HHID").agg(
        pl.col("leave", "back").first() + plan.FOUR, kind=kind, tour_type=pl.col("purpose").filter("main").first(),
        destination=pl.col("zone").filter("main").first(), stops=pl.len(), vague=pl.col("vague").any(),
    )  # fmt: skip
    tours = tours.join(party, on=TOUR, how="left")
    has = lambda w: (pl.col("way") == w).any()
    used = trips.group_by("tour_id").agg(
        takes=pl.when(has("CAR")).then(pl.lit("CAR")).when(has("PARK_RIDE")).then(pl.lit("PARK_RIDE")).when(has("BIKE")).then(pl.lit("BIKE"))
        .when(pl.col("way").is_null().any()).then(None).otherwise(pl.lit("NOTHING")),
        driver=pl.col("member").filter(pl.col("way") == "CAR").first(),
        members=pl.col("member").unique(),
    )  # fmt: skip
    alone = pl.col("tour_id") == pl.col("person_id") * 1000 + pl.col("tour") * 10
    tours, trips = (
        tours.filter(alone).join(used, on="tour_id"),
        trips.filter(alone).join(used.select("tour_id", "takes"), on="tour_id"),
    )
    joint = pl.col("joint").is_not_null()
    tours = tours.with_columns(
        tour_type=pl.when(joint).then("why").otherwise("tour_type"),
        kind=pl.when(joint).then(pl.lit("joint")).otherwise("kind"),
    )
    trips = trips.with_columns(way=pl.when(joint & (pl.col("takes") == "CAR")).then(pl.lit("CAR")).otherwise("way"))
    return tours.sort("HHID", "leave", "tour_id"), trips.sort("HHID", "tour_id", "n")


def home_offers(
    tours: pl.DataFrame, trips: pl.DataFrame, seen: dict[str, pl.DataFrame], minutes: np.ndarray
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The tours and trips of the homes where everybody's day is known, with what the home had to offer: whether a car was there for the
    whole tour, by what the others did (`car_free`), and what a lift would have cost whom it cost least (`extra`, empty for none)."""
    whole = seen["whole"]["household_id"].implode()
    tours = tours.filter(pl.col("HHID").is_in(whole)).with_row_index("t")
    trips = (
        trips.filter(pl.col("HHID").is_in(whole))
        .drop("tour")
        .join(tours.select("tour_id", "t"), on="tour_id")
        .sort("t", "n")
    )
    homes = tours.select("HHID").unique(maintain_order=True).with_row_index("h")
    homes = homes.join(seen["homes"].rename({"household_id": "HHID"}), on="HHID", maintain_order="left")
    drives = seen["people"].filter(pl.col("licence").fill_null(False) & (pl.col("age") >= 16))
    drives = drives.group_by(HHID="household_id").agg(drives=pl.lit(2).pow(pl.col("person_id") % 100 - 1).sum())
    homes = homes.join(drives, on="HHID", how="left", maintain_order="left").with_columns(pl.col("drives").fill_null(0))
    at = tours.join(homes.select("HHID", "h"), on="HHID", maintain_order="left")
    first_tour = np.searchsorted(at["h"].to_numpy(), np.arange(len(homes) + 1))
    first_trip = np.searchsorted(trips["t"].to_numpy(), np.arange(len(tours) + 1))
    number = lambda t, c: t[c].to_numpy().astype(np.int64)
    who = (
        tours.select(pl.col("members").list.eval(pl.lit(2).pow(pl.element())).list.sum())
        .to_series()
        .to_numpy()
        .astype(np.int64)
    )
    way = tours["takes"].replace_strict(VEHICLES, default=household.NOTHING).to_numpy().astype(np.int64)
    leave, back = (tours[c].to_numpy().astype(np.float64) for c in ("leave", "back"))
    driver = tours["driver"].fill_null(-1).to_numpy().astype(np.int64)
    zone, cars, can = positions(homes["home_zone_id"]), number(homes, "auto_ownership"), number(homes, "drives")
    last = np.zeros(len(trips), bool)
    last[first_trip[1:] - 1] = True
    days = household.homes(
        zone, cars, can, first_tour, who, driver, way, leave, back, first_trip, positions(trips["origin"]), positions(trips["destination"]),
        *(trips[c].to_numpy().astype(np.float64) for c in ("leaves", "arrives")), np.where(last, household.HOME, 0), np.zeros(len(homes), np.int64),
    )  # fmt: skip
    study = (
        trips.join(tours.select("t", "tour_type"), on="t", maintain_order="left")["tour_type"]
        .is_in(plan.STUDY)
        .to_numpy()
    )
    dear = np.where(study, plan.DEAR[True], plan.DEAR[False])
    extra, _, special = household.offers(days, tuple(minutes), np.ones(len(trips), bool), dear)
    free = household.car_free(days)
    h = at["h"].to_numpy()
    tours = tours.with_columns(
        car_free=pl.Series(free), may_drive=pl.Series((can[h] & who) != 0) & pl.Series(cars[h] > 0)
    )
    trips = trips.with_columns(
        extra=pl.Series(np.where(np.isfinite(extra), extra, np.nan), nan_to_null=True), special=pl.Series(special)
    )
    return tours, trips


def write_answers(
    seen: dict[str, pl.DataFrame], acts: pl.DataFrame, visits: pl.DataFrame, skims: Skims, folder: Path
) -> None:
    """The tables of `survey/inputs/`, of the years that ../survey's models are estimated on. A choice that could not be told is empty."""
    folder.mkdir(parents=True, exist_ok=True)
    earlier = seen["homes"].filter(~pl.col("base_year")).select(HHID="household_id")
    tours, trips = home_offers(
        *(t.join(earlier, on="HHID", how="semi") for t in outings(visits, seen)), seen, skims.minutes
    )
    outside = trips.filter(pl.col("origin").is_null() | pl.col("destination").is_null()).select(
        "tour_id"
    )  # of the region
    tours, trips = (t.join(outside, on="tour_id", how="anti", maintain_order="left") for t in (tours, trips))
    way_there = trips.select(
        "tour_id", "rough", "leaves", minutes=skims.between(skims.minutes, trips, "origin", "destination"), km=skims.between(skims.km, trips, "origin", "destination"),
        foot=skims.between(skims.walk, trips, "origin", "destination"),
    )  # fmt: skip
    sums = way_there.group_by("tour_id").agg(
        car_minutes=pl.col("minutes").sum(), car_km=pl.col("km").sum(), foot_km=pl.col("foot").sum(), longest_foot_km=pl.col("foot").max(),
        rough=pl.col("rough").any(), homeward=pl.col("leaves").last(),
    )  # fmt: skip
    tours = tours.join(sums, on="tour_id", maintain_order="left")
    hour = lambda c: (pl.col(c) // 60).clip(5, 23).cast(pl.Int64)
    together = pl.col("kind") == "joint"
    tours.select(
        "tour_id", "person_id", tour_category="kind", tour_type="tour_type", destination="destination", start=hour("leave"), end=hour("homeward"),
        number_of_participants=pl.when(together).then(pl.col("members").list.len()).otherwise(1).cast(pl.Int64), stops=pl.col("stops").cast(pl.Int64),
        may_drive="may_drive", car_free="car_free", car_minutes="car_minutes", car_km="car_km", foot_km="foot_km", longest_foot_km="longest_foot_km",
        takes_seen=pl.when(~pl.col("rough")).then("takes"),
    ).write_parquet(folder / "tours.parquet")  # fmt: skip
    trips.select(
        trip_id=pl.col("tour_id") * 100 + pl.int_range(1, pl.len() + 1).over("tour_id"), tour_id="tour_id", person_id="person_id", origin="origin",
        destination="destination", leaves=pl.col("leaves").cast(pl.Float64), extra="extra", special="special",
        way_seen=pl.when(~pl.col("rough") & ~pl.col("way").is_in(["BIKE", "PARK_RIDE"])).then("way"),
    ).write_parquet(folder / "trips.parquet")  # fmt: skip

    placed = acts.filter(
        (pl.col("kind") != "bound")
        & pl.col("zone").is_not_null()
        & pl.col("previous").is_not_null()
        & pl.col("next").is_not_null()
    )
    placed = placed.join(earlier, on="HHID", how="semi").select(
        activity_id=pl.col("person_id") * 1000 + pl.col("turn"), person_id="person_id", activity_type="purpose", together=pl.col("kind") == "joint",
        where="where", begins=pl.col("begins").cast(pl.Float64), previous="previous", next="next", zone_seen=pl.when(~pl.col("vague")).then("zone"),
    )  # fmt: skip
    placed.write_parquet(folder / "activities.parquet")
    people = pl.read_parquet(HERE.parent / "survey/inputs/persons.parquet")
    people.join(counts(seen, acts), on="person_id", how="left", maintain_order="left").join(
        away(seen, visits, skims), on="person_id", how="left", maintain_order="left"
    ).with_columns(pl.col("away").fill_null(0.0), pl.col("outings_together").fill_null(0)).write_parquet(
        folder / "persons.parquet"
    )


def counts(seen: dict[str, pl.DataFrame], acts: pl.DataFrame) -> pl.DataFrame:
    """What each person whose day is known did by themselves: a row of own_activities_alternatives.csv. A walk or ride that comes back
    home without a stop is one of recreation. Whoever did more than the rows have counts for the nearest: two of a kind, four in all,
    and those that are planned last left out first."""
    rows = pl.read_csv(HERE / "packages/tasha/models/own_activities_alternatives.csv", comment_prefix="#")
    walks = (
        seen["legs"]
        .filter(pl.col("loop") & (pl.col("purpose") == "othdiscr"))
        .select("person_id", purpose=pl.lit("othdiscr"))
    )
    own = pl.concat([acts.filter(pl.col("kind") == "own").select("person_id", "purpose"), walks])
    turn = pl.col("purpose").replace_strict({p: i for i, p in enumerate(plan.OWN)}, return_dtype=pl.Int64)
    own = (
        own.with_columns(turn=turn)
        .sort("person_id", "turn")
        .filter(pl.int_range(pl.len()).over("person_id", "purpose") < 2)
    )
    own = own.group_by("person_id", maintain_order=True).head(4).group_by("person_id").agg(
        (pl.col("purpose") == p).sum().cast(pl.Int64).alias(p) for p in plan.OWN
    )  # fmt: skip
    all_known = (
        seen["known"]
        .select("person_id")
        .join(own, on="person_id", how="left")
        .with_columns(pl.col(plan.OWN).fill_null(0))
    )
    return all_known.join(rows.select(*plan.OWN, own_activities="alt"), on=plan.OWN, how="left").select(
        "person_id", "own_activities"
    )


def away(seen: dict[str, pl.DataFrame], visits: pl.DataFrame, skims: Skims) -> pl.DataFrame:
    """How many minutes between seven in the morning and nine at night work, school and what is done together take from each person's
    day, with the way there and back, and how many outings they made with others of the home."""
    party = seen["party"].select(*TOUR, joint=pl.lit(True))
    df = (
        visits.join(party, on=TOUR, how="left")
        .filter(pl.col("bound") | pl.col("joint").fill_null(False))
        .drop_nulls("zone")
    )
    df = df.join(seen["homes"].select(HHID="household_id", home="home_zone_id"), on="HHID", maintain_order="left")
    midday = skims.minutes[household.PERIODS.index("MD")]
    df = df.with_columns(
        there=skims.between(midday, df, "home", "zone"), back=skims.between(midday, df, "zone", "home")
    )
    spans = df.group_by(TOUR).agg(
        a=(pl.col("begins") - pl.col("there")).min(), b=(pl.col("begins") + pl.col("minutes") + pl.col("back")).max()
    )
    a, b = pl.col("a").clip(plan.DAY[0], plan.DAY[1]), pl.col("b").clip(plan.DAY[0], plan.DAY[1])
    together = party.group_by("person_id").agg(outings_together=pl.len().cast(pl.Int64))
    return spans.group_by("person_id").agg(away=(b - a).sum()).join(together, on="person_id", how="full", coalesce=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", type=Path, default=HERE.parent / "work", help="the folder that build.py worked in")
    work = parser.parse_args().work
    raw = pooled(work)
    seen = read(raw, zone_of(work))
    visits = stops(seen["legs"], lifts(seen["trips"]))
    acts = planned(visits, seen["party"], seen["homes"])
    write_shares(acts, seen, HERE / "inputs")
    write_answers(seen, acts, visits, Skims(HERE.parent / "project/inputs/skims.omx"), HERE / "survey/inputs")
