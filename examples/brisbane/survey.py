"""Queensland's household travel survey as the tables ActivitySim's models are fitted to.

    households, persons, tours, joint_tour_participants, trips

The survey is four Access files that people downloaded as they came out, so two of them share households. Here they are one: each
household is counted once, with the newest file's answers. A day's trips are then joined into tours, and each model's
choice is written as a column: the day pattern, how many tours, where, when and how.

What a tour is, in the order the rules apply:

1. A tour starts at home and ends at home. Someone whose recorded day does not start and end at home has no tours here and no day
   pattern, so their household is left out of the models that need one.
2. Its main place is work, else school, else the school that they drive a child of their home to or from, else where the person
   stayed longest.
3. Trips that leave the workplace and come back to it are a tour of their own, from work.
4. Household members who make the same trips at the same minutes, for something other than work or school, made one tour together.
5. A walk or ride that comes back home without a stop is a tour, and has no place, stops or mode.
6. Who drives and who is driven went by two modes: SHARED2 and SHARED3 take a car with the driver in it, and RIDE is a passenger's.
7. A tour with a child of the home in the car, on its way to school or home, is a school run. No tour together is one.
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

sys.path.append(str(Path(__file__).resolve().parent / "project/packages/activitysim"))
import school_runs

# newest first: a household that two files have is taken from the newest
FILES = (
    ("2023-26", "2023-26-pooled-seq-qts-erv1.0.accdb"),
    ("2021-24", "2021-24-pooled-seq-qts-erv1.1.accdb"),
    ("2020-21", "2020-21_seq_qts_erv1.0.accdb"),
    ("2017-20", "2017-20_pooled_seq_qts_erv1.2.accdb"),
)
TABLES = {
    "households": (
        "1_QTS_HOUSEHOLDS",
        "HHID HHSIZE BIKES HHVEH TRAVDATE TRAVMONTH TRAVYEAR TRAVDOW STRATA_LGA HOME_SA1_2021 HHWGT_25 DWELLTYPE",
    ),
    "persons": (
        "2_QTS_PERSONS",
        "HHID PERSID AGEGROUP SEX CARLICENCE WORKSTATUS INDUSTRY STUDYING STARTPLACE ANYSTOPS WFHDAY WFHWEEK",
    ),
    "stops": ("4_QTS_STOPS", "PERSID TRIPID STOPNO MODE VEHOCC DEST_GEOCODE"),
    "trips": (
        "5_QTS_TRIPS",
        "TRIPID HHID PERSID STARTIME ARRTIME ORIGPLACE ORIGSA1_2021 DESTPLACE DESTPURP DESTSA1_2021 CUMDIST "
        "MODE1 MODE2 MODE3 MODE4 MODE5 MODE6 MODE7 MODE8",
    ),
}
BASE_YEAR = 2025  # households from this year on are not estimated on
CHEAP_FARES = pl.date(2024, 8, 5)  # every fare in the region is 50 cents from this day
HOME, WORKPLACE = "My home", "My workplace"
# the survey's numbers of the councils that have a holiday of their own in closed_days.csv
COUNCILS = {"Brisbane": 4, "Ipswich": 5, "Logan": 6, "Redland": 7, "Gold Coast": 8}

WORKERS = {"workFullTime": 1, "workPartTime": 2}
PURPOSES = {
    "Work (my workplace)": "work",
    "Work (other work reason)": "business",
    "Education": "school",
    "Childcare or kindergarten": "school",
    "Pick up or drop off a passenger": "escort",
    "Transporting a passenger/s": "escort",
    "Just accompanying someone": "along",
    "Shopping": "shopping",
    "Personal business": "othmaint",
    "Pickup/deliver something (not work-related)": "othmaint",
    "Refuel my vehicle": "othmaint",
    "Eat/drink": "eatout",
    "Social Visit": "social",
}  # any other reason, recreation above all: othdiscr
TRANSIT = "Public bus", "Public Bus", "Train", "Ferry", "Light rail"
DRIVER = "Car driver", "Truck driver", "Motorcycle driver"
PASSENGER = "Car passenger", "Truck passenger", "Motorcycle passenger"
HAILED = "Taxi", "Uber / Other Ride Share", "Taxi or ride share e.g. Uber", "Taxi or Uber"
SCHOOL_BUS = "School bus (with route number)", "School bus (private/chartered)"
# a tour's mode is the first of these that one of its trips has
MODES = "PARK_RIDE KISS_RIDE WALK_TRANSIT SCHOOL_BUS RIDEHAIL SHARED3 SHARED2 DRIVEALONE BIKE WALK".split()
MANDATORY = "work", "school"
# the order in which a run makes a person's tours, and so numbers and schedules them
ORDER = ["work", "school", "escort", "shopping", "othmaint", "othdiscr", "eatout", "social", "eat", "business", "maint"]
JOINT_ORDER = ["shopping", "othmaint", "eatout", "social", "othdiscr"]
JOINT_NAMES = {"shopping": "Shop", "othmaint": "Main", "eatout": "Eat", "social": "Visit", "othdiscr": "Disc"}
STAY = 60  # minutes: a small child at a kindergarten this long goes there, and did not just ride along
# a pupil who follows the bell is at school by 7:45 to 9:15 and leaves at 14:30 to 15:45, in minutes of the day
STARTS, ENDS = (465, 555), (870, 945)
NEAR = 5  # minutes: two people of a home who leave or arrive this close to each other went together


def read_file(path: Path) -> dict[str, pl.DataFrame]:
    """The columns above of one Access file."""
    from access_parser import AccessParser

    book, out = AccessParser(str(path)), {}
    for name, (table, columns) in TABLES.items():
        data = book.parse_table(table)
        data = {c: data[c] for c in columns.split() if c in data}
        if name == "trips":  # the reader drops the point of a distance under 1 km: "88" is 0.88
            data["CUMDIST"] = [
                None if v is None else float(v) if "." in v else int(v) / 100 for v in map(_text, data["CUMDIST"])
            ]
        data |= {
            c: [None if v is None else int(float(v)) for v in data[c]] for c in data if c.endswith("_2021")
        }  # "31605154415."
        out[name] = pl.DataFrame(data, strict=False, infer_schema_length=None)
    return out


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def pool(folder: Path) -> dict[str, pl.DataFrame]:
    """The four files as one, each household once."""
    parts: dict[str, list[pl.DataFrame]] = {name: [] for name in TABLES}
    seen = pl.Series("HHID", [], dtype=pl.Int64)
    for label, file in FILES:
        data = read_file(folder / file)
        for name in ("households", "persons", "trips"):
            data[name] = data[name].with_columns(pl.col("HHID").cast(pl.Int64))
        new = data["households"].filter(~pl.col("HHID").is_in(seen.implode()))["HHID"]
        seen = pl.concat([seen, new])
        for name in ("households", "persons", "trips"):
            parts[name].append(
                data[name].filter(pl.col("HHID").is_in(new.implode())).with_columns(survey=pl.lit(label))
            )
        parts["stops"].append(data["stops"].join(parts["trips"][-1].select("TRIPID"), on="TRIPID", how="semi"))
    return {name: pl.concat(tables, how="diagonal_relaxed") for name, tables in parts.items()}


def person_id(of: str = "PERSID") -> pl.Expr:
    """141148/1001 is person 2 of household 141148: 14114802."""
    piece = pl.col(of).str.split("/")
    return piece.list.get(0).cast(pl.Int64) * 100 + piece.list.get(1).cast(pl.Int64) - 999


def school_days(homes: pl.DataFrame) -> pl.DataFrame:
    """The homes whose diary is of a day of work and of school: Monday to Friday, and not a day of closed_days.csv. The survey
    itself has no diary in the school holidays."""
    closed = pl.read_csv(Path(__file__).with_name("closed_days.csv"), comment_prefix="#", try_parse_dates=True)
    closed = closed.with_columns(
        council=pl.col("council").replace_strict(COUNCILS, default=None, return_dtype=pl.Int64)
    )
    everywhere = closed.filter(pl.col("council").is_null())["date"]
    local = closed.drop_nulls("council").select(day="date", council="council")
    open_days = homes.filter(pl.col("weekday") <= 5, ~pl.col("day").is_in(everywhere.implode()))
    return open_days.join(local, on=["day", "council"], how="anti", maintain_order="left").drop("council")


def households(raw: pl.DataFrame, zone: pl.DataFrame) -> pl.DataFrame:
    day = pl.date(pl.col("TRAVYEAR"), pl.col("TRAVMONTH"), pl.col("TRAVDATE"))
    # the newest file has answers to another question here, such as "family": the dwelling of those is not known
    kind = pl.col("DWELLTYPE").fill_null("")
    dwelling = pl.when(kind == "Separate house").then(pl.lit("house"))
    dwelling = dwelling.when(kind.str.starts_with("Semi-detached")).then(pl.lit("townhouse"))
    dwelling = dwelling.when(kind.str.starts_with("Unit, flat")).then(pl.lit("flat")).otherwise(pl.lit("unknown"))
    df = raw.with_columns(sa1=pl.col("HOME_SA1_2021").cast(pl.Int64), day=day).join(zone, on="sa1", how="left")
    return df.select(
        household_id="HHID",
        home_zone_id="zone_id",
        home_sa1="sa1",
        council=pl.col("STRATA_LGA").cast(pl.Int64),
        hhsize=pl.col("HHSIZE").cast(pl.Int64),
        auto_ownership=pl.col("HHVEH").cast(pl.Int64).clip(0, 4),
        bikes=pl.col("BIKES").cast(pl.Int64),
        dwelling=dwelling,
        survey="survey",
        day="day",
        weekday=pl.col("day").dt.weekday(),  # not TRAVDOW: 1 is Monday in the older surveys and Sunday in the newer
        cheap_fares=pl.col("day") >= CHEAP_FARES,
        after_covid=pl.col("survey") != "2017-20",
        base_year=pl.col("TRAVYEAR") >= BASE_YEAR,
        # how many households of 2025 it stands for, which only the newest file says
        weight=pl.col("HHWGT_25").cast(pl.Float64),
    ).sort("household_id")


def persons(raw: pl.DataFrame) -> pl.DataFrame:
    """Who they are, in ActivitySim's person types. The survey gives ages in groups of five years: `age` is the group's middle, and
    of 15 to 19 it is 16 for a pupil and 18 for others."""
    group, study = pl.col("AGEGROUP").cast(pl.Int64), pl.col("STUDYING")
    pupil, small = study.is_in(["primary", "secondary"]), group == 1
    work = pl.col("WORKSTATUS").replace_strict(WORKERS, default=3).cast(pl.Int64)
    age = pl.when(group == 4).then(pl.when(pupil).then(16).otherwise(18)).otherwise(group * 5 - 3)
    df = raw.with_columns(person_id=person_id(), age=age, pemploy=work, pupil=pupil.fill_null(False), small=small)
    tertiary = study.is_in(["tertiaryFullTime", "tertiaryPartTime"]).fill_null(False)
    child = pl.col("age") < 16
    ptype = (
        pl.when(small | (study == "childcare").fill_null(False))
        .then(8)
        .when(child | (pl.col("pupil") & (pl.col("age") < 16)))
        .then(7)
        .when(pl.col("pupil") & (pl.col("age") <= 18))
        .then(6)
        .when(pl.col("pemploy") == 1)
        .then(1)
        .when(study == "tertiaryFullTime")
        .then(3)
        .when(pl.col("pemploy") == 2)
        .then(2)
        .when(tertiary)
        .then(3)
        .when((pl.col("WORKSTATUS") == "retired").fill_null(False) | (pl.col("age") >= 65))
        .then(5)
        .otherwise(4)
    )
    segment = (
        pl.when(pl.col("ptype") == 8)
        .then(0)
        .when((pl.col("ptype") == 7) & (study == "secondary").fill_null(False))
        .then(2)
        .when(pl.col("ptype") == 7)
        .then(1)
        .when(pl.col("ptype") == 6)
        .then(2)
        .when((pl.col("ptype") == 3) | pl.col("tertiary"))
        .then(3)
    )
    asked = pl.col("survey") != "2017-20"  # working from home was first asked in 2020
    worker, days = pl.col("pemploy") < 3, pl.col("WFHWEEK").cast(pl.Int64)
    df = df.with_columns(ptype=ptype, tertiary=tertiary).with_columns(school_segment=segment)
    # of those who work at home some days: how many of five. Five or more: home is the workplace
    often = (
        pl.when(days == 0)
        .then(pl.lit("No_Telecommute"))
        .otherwise(pl.format("{}_day{}_week", days, pl.when(days > 1).then(pl.lit("s")).otherwise(pl.lit(""))))
    )
    return df.select(
        "person_id",
        household_id="HHID",
        PNUM=pl.col("person_id") % 100,
        age="age",
        sex=pl.when(pl.col("SEX") == "male").then(1).otherwise(2),
        licence=pl.col("CARLICENCE").cast(pl.Int64) == 1,
        pemploy="pemploy",
        ptype="ptype",
        school_segment="school_segment",
        industry=pl.col("INDUSTRY").fill_null("none"),
        work_from_home=pl.when(worker & asked).then(days >= 5),
        telecommute_frequency=pl.when(worker & asked & (days < 5)).then(often),
        home_office_today=pl.when(~worker).then(False).when(asked).then(pl.col("WFHDAY").cast(pl.Int64) == 1),
        went_out=pl.col("ANYSTOPS").cast(pl.Int64) == 1,
        began=pl.col("STARTPLACE"),
    ).sort("person_id")


def trip_modes(trips: pl.DataFrame, stops: pl.DataFrame) -> pl.DataFrame:
    """trip_mode of each trip: its legs in order say how transit was reached, and the car's fullest leg how many rode. And whether
    the person drove on it, or was driven."""
    legs = trips.select(
        "trip", legs=pl.concat_list([pl.col(f"MODE{i}").cast(pl.String) for i in range(1, 9)]).list.drop_nulls()
    )
    leg = legs.explode("legs").with_columns(
        n=pl.int_range(pl.len()).over("trip"), transit=pl.col("legs").is_in(TRANSIT)
    )
    leg = leg.with_columns(first=(pl.col("n").filter(pl.col("transit"))).min().over("trip"))
    leg = leg.with_columns(last=(pl.col("n").filter(pl.col("transit"))).max().over("trip"))
    ends = (pl.col("n") < pl.col("first")) | (pl.col("n") > pl.col("last"))
    has = lambda which: pl.col("legs").is_in(which).any()
    of = leg.group_by("trip").agg(
        transit=pl.col("transit").any(),
        parked=(ends & pl.col("legs").is_in(DRIVER)).any(),
        dropped=(ends & pl.col("legs").is_in(PASSENGER + HAILED)).any(),
        school_bus=has(SCHOOL_BUS),
        hailed=has(HAILED),
        driver=has(DRIVER),
        passenger=has(PASSENGER),
        bike=has(("Bicycle", "E-bike or E-scooter")),
        other=has(("Other method", "Charter/Courtesy/Other bus")),
        walk=has(("Walking", "Mobility scooter")),
    )
    riders = (
        stops.filter(pl.col("MODE").is_in(DRIVER + PASSENGER))
        .group_by("TRIPID")
        .agg(riders=pl.col("VEHOCC").cast(pl.Int64).max())
    )
    of = trips.select("trip", "TRIPID").join(of, on="trip", how="left").join(riders, on="TRIPID", how="left")
    many = pl.max_horizontal(pl.col("riders").fill_null(1), pl.when("passenger").then(2).otherwise(1))
    mode = (
        pl.when(pl.col("transit") & pl.col("parked"))
        .then(pl.lit("PARK_RIDE"))
        .when(pl.col("transit") & pl.col("dropped"))
        .then(pl.lit("KISS_RIDE"))
        .when("transit")
        .then(pl.lit("WALK_TRANSIT"))
        .when("school_bus")
        .then(pl.lit("SCHOOL_BUS"))
        .when("hailed")
        .then(pl.lit("RIDEHAIL"))
        .when(pl.col("driver") | pl.col("passenger"))
        .then(
            pl.when(many >= 3)
            .then(pl.lit("SHARED3"))
            .when(many == 2)
            .then(pl.lit("SHARED2"))
            .otherwise(pl.lit("DRIVEALONE"))
        )
        .when("other")
        .then(None)
        .when("bike")
        .then(pl.lit("BIKE"))
        .when("walk")
        .then(pl.lit("WALK"))
    )
    return of.select(
        "trip", trip_mode=mode, drove=pl.col("driver").fill_null(False), rode=pl.col("passenger").fill_null(False)
    )


def roughly_known(stops: pl.DataFrame) -> pl.DataFrame:
    """The trips that end somewhere in a suburb: nobody knew the address, so its middle was written. Not every file
    spells the words the same."""
    middle = pl.col("DEST_GEOCODE").str.to_lowercase() == "suburb centroid"
    last = stops.sort("PERSID", "STOPNO").group_by("TRIPID", maintain_order=True)
    return last.agg(vague=middle.last().fill_null(False))


def day_trips(raw: dict[str, pl.DataFrame], people: pl.DataFrame, zone: pl.DataFrame) -> pl.DataFrame:
    """Every trip in order, with what it is for, its zones, and how long the person stayed."""
    stops = raw["stops"]
    df = (
        raw["trips"]
        .with_columns(
            person_id=person_id(), leave=pl.col("STARTIME").cast(pl.Int64), arrive=pl.col("ARRTIME").cast(pl.Int64)
        )
        .sort("person_id", "leave", "TRIPID")
    )
    df = (
        df.with_row_index("trip")
        .join(roughly_known(stops), on="TRIPID", how="left", maintain_order="left")
        .with_columns(pl.col("vague").fill_null(False))
    )
    df = df.join(trip_modes(df, stops), on="trip", how="left", maintain_order="left")
    for end in ("ORIG", "DEST"):
        z = zone.select(pl.col("sa1").alias(f"{end}_sa1"), pl.col("zone_id").alias(f"{end}_zone"))
        df = df.with_columns(pl.col(f"{end}SA1_2021").cast(pl.Int64).alias(f"{end}_sa1")).join(
            z, on=f"{end}_sa1", how="left", maintain_order="left"
        )
    who = people.select("person_id", "ptype", "age", "pemploy", "school_segment")
    df = df.join(who, on="person_id", how="inner", maintain_order="left").with_columns(
        stay=pl.col("leave").shift(-1).over("person_id") - pl.col("arrive"),
        from_home=pl.col("ORIGPLACE") == HOME,
        to_home=pl.col("DESTPLACE") == HOME,
        purpose=pl.col("DESTPURP").replace_strict(PURPOSES, default="othdiscr"),
    )
    # a pupil or small child who is taken to a school and stays goes there
    at_school = pl.col("DESTPLACE").is_in(["Primary or secondary school", "Childcare or kindergarten"])
    stays = at_school & (pl.col("stay") >= STAY) & pl.col("ptype").is_in([6, 7, 8])
    df = df.with_columns(
        purpose=pl.when(stays & pl.col("purpose").is_in(["escort", "along"]))
        .then(pl.lit("school"))
        .otherwise("purpose")
    )
    # someone who goes along does what the household member beside them does, or takes them there
    beside = ["HHID", "DEST_sa1", "leave", "arrive"]
    lead = (
        df.filter(pl.col("purpose") != "along")
        .group_by(beside)
        .agg(beside=pl.col("purpose").sort_by("person_id").first())
    )
    df = df.join(lead, on=beside, how="left", maintain_order="left")
    along = (
        pl.when(pl.col("beside").is_in(["work", "school", "business"]))
        .then(pl.lit("escort"))
        .otherwise(pl.col("beside"))
    )
    alone = pl.when(pl.col("age") >= 18).then(pl.lit("escort")).otherwise(pl.lit("othdiscr"))
    worker, student = pl.col("pemploy") < 3, pl.col("school_segment").is_not_null()
    df = df.with_columns(
        purpose=pl.when(pl.col("purpose") == "along").then(pl.coalesce(along, alone)).otherwise("purpose")
    )
    return df.with_columns(
        purpose=pl.when(pl.col("purpose").is_in(["work", "business"]) & ~worker)
        .then(pl.lit("othmaint"))
        .when((pl.col("purpose") == "school") & ~student)
        .then(pl.lit("othmaint"))
        .otherwise("purpose")
    )


def lifts(trips: pl.DataFrame) -> pl.DataFrame:
    """The trips on which someone was driven by a member of their home: the one who drove, and who left and arrived the nearest to them
    (`driver`), and that trip of theirs (`by`)."""
    in_car = pl.col("trip_mode").is_in(["SHARED2", "SHARED3"])
    rides = trips.filter(in_car & pl.col("rode") & ~pl.col("drove")).select(
        "trip", "HHID", "person_id", "leave", "arrive"
    )
    drives = trips.filter("drove").select("HHID", by="trip", driver="person_id", d_leave="leave", d_arrive="arrive")
    pairs = rides.join(drives, on="HHID").filter(pl.col("driver") != pl.col("person_id"))
    apart = [(pl.col(c) - pl.col(f"d_{c}")).abs() for c in ("leave", "arrive")]
    pairs = pairs.filter(pl.min_horizontal(apart) <= NEAR).sort("trip", pl.sum_horizontal(apart), "by")
    return pairs.unique("trip", keep="first", maintain_order=True).select("trip", "driver", "by")


def school_lifts(trips: pl.DataFrame) -> pl.DataFrame:
    """The lifts of those under 18 on their way to school (`there`) and from it."""
    to_school = pl.col("purpose") == "school"
    of = trips.with_columns(there=to_school, back=to_school.shift(1).over("person_id").fill_null(False))
    of = of.filter((pl.col("age") < 18) & (pl.col("there") | pl.col("back"))).select("trip", "there")
    return lifts(trips).join(of, on="trip")


def build_tours(
    trips: pl.DataFrame, people: pl.DataFrame, lifted: pl.DataFrame | None = None
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """`days`, which persons' whole day is known, and the trips of the tours from home and of those from work. With `lifted`, what
    school_lifts found: a school that someone drives a child to or from is their tour's main place, after work and school of their own."""
    whole = trips.group_by("person_id").agg(whole=pl.col("from_home").first() & pl.col("to_home").last())
    days = people.select("person_id", "household_id", "went_out", "began").join(whole, on="person_id", how="left")
    # a small child was asked nothing: without a trip they stayed at home, when someone of the household began the day there
    child = pl.col("began").is_null() & (pl.col("began") == "home").any().over("household_id")
    stayed = (~pl.col("went_out") & (pl.col("began") == "home")).fill_null(False) | child
    days = days.with_columns(known=pl.coalesce("whole", stayed).fill_null(False))
    t = trips.join(days.filter("known").select("person_id"), on="person_id", how="semi", maintain_order="left")
    t = t.with_columns(tour=pl.col("from_home").cum_sum().over("person_id"))
    t = t.with_columns(
        n=pl.int_range(pl.len()).over("person_id", "tour"), trips=pl.len().over("person_id", "tour").cast(pl.Int64)
    )
    tour = ["person_id", "tour"]
    # the trips that end at a school where a child of the home gets out, and those that end where one gets in
    none = pl.Series(dtype=trips.schema["trip"])
    of = lambda way: none if lifted is None else lifted.filter(way)["by"]
    t = t.with_columns(
        drops=pl.col("trip").is_in(of(pl.col("there")).implode()),
        picks=pl.col("trip").is_in(of(~pl.col("there")).implode()).shift(-1).over(tour).fill_null(False),
    )
    # the main place: work, school, a child's school, then the longest stay
    rank = (
        pl.when(pl.col("to_home") & (pl.col("trips") > 1))
        .then(9)
        .when(pl.col("purpose").is_in(["work", "business"]))
        .then(pl.when(pl.col("ptype").is_in([3, 6, 7, 8])).then(2).otherwise(1))
        .when(pl.col("purpose") == "school")
        .then(pl.when(pl.col("ptype").is_in([3, 6, 7, 8])).then(1).otherwise(2))
        .when("drops")
        .then(3)
        .when("picks")
        .then(4)
        .otherwise(5)
    )
    # of several schools the last where a child gets out, or the first where one gets in
    first = pl.when("drops").then(pl.col("n").cast(pl.Int64)).when("picks").then(-pl.col("n").cast(pl.Int64))
    t = t.with_columns(rank=rank, first=first.otherwise("stay"))
    main = t.sort([*tour, "rank", "first", "n"], descending=[False, False, False, True, False], nulls_last=True)
    main = (
        main.group_by(tour, maintain_order=True)
        .agg(
            at="n",
            main_sa1=pl.col("DEST_sa1").first(),
            main_place=pl.col("DESTPLACE").first(),
            main_purpose=pl.when(pl.col("rank").first().is_in([3, 4]))
            .then(pl.lit("escort"))
            .otherwise(pl.col("purpose").first()),
            main_zone=pl.col("DEST_zone").first(),
            main_vague=pl.col("vague").first(),
            loop=(pl.col("trips") == 1).first(),
        )
        .with_columns(at=pl.col("at").list.first())
    )
    t = t.join(main, on=tour, how="left", maintain_order="left")
    # from the first arrival at the workplace to the last departure from it, trips are tours from work
    works = (pl.col("main_purpose") == "work") & (pl.col("main_place") == WORKPLACE)
    arrives = works & (pl.col("DESTPLACE") == WORKPLACE) & (pl.col("DEST_sa1") == pl.col("main_sa1"))
    departs = works & (pl.col("ORIGPLACE") == WORKPLACE) & (pl.col("ORIG_sa1") == pl.col("main_sa1"))
    t = t.with_columns(
        came=pl.col("n").filter(arrives).min().over(tour),
        went=pl.col("n").filter(departs).max().over(tour),
        departs=departs,
        arrives=arrives,
    )
    inside = ((pl.col("n") > pl.col("came")) & (pl.col("n") < pl.col("went"))).fill_null(False)
    t = t.with_columns(inside=inside)
    # the same main place may be reached twice: out ends at the first arrival, back starts at the last departure
    t = t.with_columns(outbound=pl.col("n") <= pl.coalesce("came", "at"))
    home_based = t.filter(~pl.col("inside")).with_columns(sub=pl.lit(0, pl.Int64))
    subs = t.filter("inside").with_columns(sub=pl.col("departs").cum_sum().over(tour).cast(pl.Int64))
    return days, home_based, subs


def half_hour(minutes: str) -> pl.Expr:
    """The half hour of the day of minutes counted from four in the morning, as the models count them: 8 is 4:00, 17 is 8:30, and 47,
    from 23:30, has the few that leave after midnight too."""
    return (8 + pl.col(minutes) // 30).clip(8, 47).cast(pl.Int64)


def first_mode(modes: str = "trip_mode") -> pl.Expr:
    """A tour's mode: the first of MODES among its trips. None if one of them is not known and none says more than walk."""
    place = pl.col(modes).replace_strict({m: i for i, m in enumerate(MODES)}, default=None, return_dtype=pl.Int64)
    lost = pl.col(modes).is_null().any()
    best = place.min()
    return (
        pl.when(lost)
        .then(None)
        .otherwise(best)
        .replace_strict(dict(enumerate(MODES)), default=None, return_dtype=pl.String)
    )


def assemble(home_based: pl.DataFrame, subs: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The tours, from home and from work, and their trips."""
    key = ["person_id", "tour", "sub"]
    longest = subs.filter(~((pl.col("DESTPLACE") == WORKPLACE) & (pl.col("DEST_sa1") == pl.col("main_sa1"))))
    longest = longest.sort([*key, "stay", "n"], descending=[False, False, False, True, False], nulls_last=True)
    longest = longest.group_by(key, maintain_order=True).first()
    longest = longest.select(
        *key, sub_at="n", sub_purpose="purpose", sub_zone="DEST_zone", sub_vague="vague", sub_sa1="DEST_sa1"
    )
    subs = (
        subs.drop("outbound")
        .join(longest, on=key, how="inner", maintain_order="left")
        .with_columns(outbound=pl.col("n") <= pl.col("sub_at"))
    )
    subs = subs.with_columns(
        tour_type=pl.when(pl.col("sub_purpose").is_in(["work", "business", "school"]))
        .then(pl.lit("business"))
        .when(pl.col("sub_purpose") == "eatout")
        .then(pl.lit("eat"))
        .otherwise(pl.lit("maint")),
        tour_category=pl.lit("atwork"),
        main_zone="sub_zone",
        main_vague="sub_vague",
        loop=pl.lit(False),
    )
    kind = pl.when(pl.col("main_purpose") == "business").then(pl.lit("work")).otherwise("main_purpose")
    home_based = home_based.with_columns(tour_type=kind).with_columns(
        tour_category=pl.when(pl.col("tour_type").is_in(MANDATORY))
        .then(pl.lit("mandatory"))
        .otherwise(pl.lit("non_mandatory"))
    )
    keep = [*key, "trip", "n", "HHID", "tour_type", "tour_category", "main_zone", "main_vague", "loop", "outbound", "leave", "arrive", "purpose",
            "to_home", "ORIG_zone", "DEST_zone", "DEST_sa1", "vague", "trip_mode", "drove", "drops", "picks", "CUMDIST"]  # fmt: skip
    legs = pl.concat([home_based.select(keep), subs.select(keep)]).sort("trip")
    tours = legs.group_by(key, maintain_order=True).agg(
        pl.col("HHID", "tour_type", "tour_category", "loop").first(),
        destination=pl.col("main_zone").first(), vague=pl.col("main_vague").first(),
        # a run's last trip home leaves in the half hour that the tour ends, so that is what `end` is, and not when it gets home
        start=half_hour("leave").first(), end=half_hour("leave").last(), left=pl.col("leave").first(), back=pl.col("arrive").last(),
        tour_mode=first_mode(), drove=pl.col("drove").any(), run=pl.any_horizontal("drops", "picks").any(), out=pl.col("outbound").sum().cast(pl.Int64) - 1, into=(~pl.col("outbound")).sum().cast(pl.Int64) - 1,
        same=pl.format("{}@{}-{}", "DEST_sa1", "leave", "arrive").str.join("|"),
    )  # fmt: skip
    odd = tours.filter((pl.col("into") < 0) & ~pl.col("loop"))  # a way back that isn't there: a handful
    return tours.join(odd, on=key, how="anti", maintain_order="left"), legs.join(
        odd, on=key, how="anti", maintain_order="left"
    )


def together(tours: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The tours household members made as one: joined into the first member's, and who was on each. They are those with the same
    places at the same minutes on every trip, by the same mode: a cyclist is not with who walks, nor one who drove alone with another.
    (Minutes that may differ by up to ten would add 1% more pairs, nearly half of them two people who each drove alone.) Who drives a
    child of the home to school does it alone, whoever sits beside them."""
    cycles, alone = pl.col("tour_mode").eq_missing("BIKE"), pl.col("tour_mode").eq_missing("DRIVEALONE")
    from_home = tours.filter((pl.col("sub") == 0) & ~pl.col("run")).with_columns(
        same=pl.format("{} {}", "same", cycles)
    )
    from_home = from_home.filter(alone.sum().over("HHID", "same") < 2)
    from_home = from_home.with_columns(party=pl.col("person_id").n_unique().over("HHID", "same"))
    group = from_home.filter(pl.col("party") > 1).with_columns(
        bound=pl.col("tour_type").is_in(MANDATORY).any().over("HHID", "same"),
        escorts=(pl.col("tour_type") == "escort").all().over("HHID", "same"),
    )
    group = group.filter(~pl.col("bound") & ~pl.col("escorts")).sort("HHID", "same", "person_id")
    # one is the outing's reason, the other the ride: take the first member's reason that is not escorting
    reason = pl.col("tour_type").filter(pl.col("tour_type") != "escort").first().over("HHID", "same")
    group = group.with_columns(
        tour_type=reason,
        drove=pl.col("drove").any().over("HHID", "same"),
        leader=pl.col("person_id").first().over("HHID", "same"),
        lead_tour=pl.col("tour").first().over("HHID", "same"),
    )
    lead = group.filter(pl.col("person_id") == pl.col("leader"))
    key = ["person_id", "tour", "sub"]
    lead = lead.with_columns(tour_category=pl.lit("joint")).select(tours.columns + ["party"])
    rest = tours.join(group.select(key), on=key, how="anti").with_columns(party=pl.lit(1, pl.UInt32))
    who = group.select("person_id", tour_id=pl.col("leader") * 1000 + pl.col("lead_tour") * 10)
    return pl.concat([rest, lead.with_columns(pl.col("party"))], how="vertical_relaxed"), who


def who_rides(tours: pl.DataFrame, people: pl.DataFrame) -> pl.DataFrame:
    """RIDE for the tours in a shared car that nobody on them drove, so that SHARED2 and SHARED3 are the driver's. Few drove without a
    licence, and a run has nobody do so: theirs is a ride too. On a tour together, anyone of the household may be the driver."""
    may = people.select(
        "person_id",
        may=pl.col("licence") & (pl.col("age") >= 16),
        one_may=pl.col("licence").any().over("household_id"),
    )
    tours = tours.join(may, on="person_id", how="left", maintain_order="left")
    drives = pl.col("drove") & pl.when(pl.col("tour_category") == "joint").then("one_may").otherwise("may")
    rides = pl.col("tour_mode").is_in(["SHARED2", "SHARED3"]) & ~drives
    mode = pl.when(rides).then(pl.lit("RIDE")).otherwise("tour_mode")
    return tours.with_columns(tour_mode=mode).drop("may", "one_may")


def number(tours: pl.DataFrame) -> pl.DataFrame:
    """The columns a run makes when it generates tours: ids, and the tour's number among those made with it. School runs count on from work
    and school, and what else one does alone from those and from what one leads for several."""
    order = (
        pl.when(pl.col("tour_category") == "joint")
        .then(pl.col("tour_type").replace_strict({t: i for i, t in enumerate(JOINT_ORDER)}, default=99))
        .otherwise(pl.col("tour_type").replace_strict({t: i for i, t in enumerate(ORDER)}, default=99))
    )
    tours = tours.with_columns(
        tour_id=pl.col("person_id") * 1000 + pl.col("tour") * 10 + pl.col("sub"),
        parent_tour_id=pl.when(pl.col("sub") > 0).then(pl.col("person_id") * 1000 + pl.col("tour") * 10),
        _order=order,
    )
    tours = tours.with_columns(
        _with=pl.when(pl.col("tour_category") == "joint")
        .then("HHID")
        .otherwise(pl.coalesce("parent_tour_id", "person_id"))
    )
    made = ["tour_category", "_with"]
    count = lambda *by: pl.len().over(*made, *by).cast(pl.Int64)
    nth = lambda *by: (
        pl.int_range(1, pl.len() + 1).over(*made, *by, order_by=["_order", "_other", "left", "tour_id"]).cast(pl.Int64)
    )
    tours = tours.with_columns(_other=~pl.col("run"))
    of = lambda category: (pl.col("tour_category") == category).sum().over("person_id").cast(pl.Int64)
    before = of("mandatory") + pl.when("run").then(0).otherwise(of("joint"))
    alone = pl.col("tour_category") == "non_mandatory"
    return tours.with_columns(
        tour_num=pl.when(alone).then(before).otherwise(0) + nth(),
        tour_count=pl.when(alone).then(of("mandatory") + of("joint")).otherwise(0) + count(),
        tour_type_num=nth("tour_type"),
        tour_type_count=count("tour_type"),
    )


def school_rides(
    lifted: pl.DataFrame, tours: pl.DataFrame, legs: pl.DataFrame, people: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The children who go to school and their two parents (school_runs.may_drive), and of each child, there and back, who drives them: in
    the words of school_ride_there and school_ride_back (`ride`), and on which tour (`driver_tour`). `ride` is empty where it is somebody
    else of the home, or a parent on a tour that a run doesn't make, such as one from work. `lifted`: what school_lifts found."""
    key = ["person_id", "tour", "sub"]
    kids, parents = school_runs.may_drive(people.select("person_id", "age", "licence", home="household_id"), tours)
    school = tours.filter((pl.col("tour_type") == "school") & (pl.col("tour_category") == "mandatory"))
    mine = legs.join(school.select(*key, "tour_id"), on=key).join(kids, on="person_id").with_columns(there="outbound")
    # the last trip there, and the first one back
    at_school = pl.when("there").then(pl.col("n").max()).otherwise(pl.col("n").min()).over(*key, "there")
    mine = mine.filter(pl.col("n") == at_school).select("person_id", "home", "run_rank", "tour_id", "there", "trip")
    drives = legs.join(tours.select(*key, driver_tour="tour_id", kind="tour_category"), on=key)
    drives = drives.select("driver_tour", "kind", by="trip", same_way="outbound")
    rides = mine.join(lifted.drop("there"), on="trip", how="left").join(drives, on="by", how="left")
    rides = rides.join(parents, on="home", how="left")
    is_driver = lambda parent: pl.col("driver") == pl.col(parent)
    parent = pl.when(is_driver("chauf1")).then(pl.lit("P1")).when(is_driver("chauf2")).then(pl.lit("P2"))
    on_way = (pl.col("kind") == "mandatory") & (pl.col("same_way") == pl.col("there"))
    how = pl.when(on_way).then(pl.lit("_WAY")).when(pl.col("kind") == "non_mandatory").then(pl.lit("_ONLY"))
    in_car = pl.when(pl.col("run_rank") <= school_runs.CHILDREN).then(pl.concat_str(parent, how))
    ride = pl.when(pl.col("driver").is_null()).then(pl.lit("NOBODY")).otherwise(in_car)
    return kids, parents, rides.select("person_id", "tour_id", "there", "driver_tour", ride=ride)


def with_a_run(rides: pl.DataFrame) -> pl.DataFrame:
    """The tours with a child in the car whom a parent drives, the child's own and the parent's: whether it is on the way out (`out_run`) and
    back (`back_run`), whether the tour is `only` for it, and how many children the parent drives (`kids`). A tour only for it that takes one
    child there and brings another one home is the way there."""
    given = rides.filter(pl.col("ride") != "NOBODY").with_columns(only=pl.col("ride").str.ends_with("_ONLY"))
    out, back = pl.col("there").any(), (~pl.col("there")).any()
    kids = lambda way: pl.col("person_id").filter(way).n_unique()
    parents = given.group_by(tour_id="driver_tour").agg(
        out_run=out, back_run=back & ~(out & pl.col("only").any()), only=pl.col("only").any(),
        kids=pl.max_horizontal(kids(pl.col("there")), kids(~pl.col("there"))).cast(pl.Int64),
    )  # fmt: skip
    own = given.group_by("tour_id").agg(out_run=out, back_run=back, only=pl.lit(False), kids=pl.lit(0, pl.Int64))
    return pl.concat([parents, own])


def ride_columns(
    people: pl.DataFrame, homes: pl.DataFrame, tours: pl.DataFrame, kids: pl.DataFrame, rides: pl.DataFrame
) -> pl.DataFrame:
    """What the models of the school runs choose and write of each person: the ride of a child, known where everybody's day is, and the
    half hours that a parent's runs take."""
    known = people.join(homes.filter("day_known"), on="household_id", how="semi")
    given = rides.join(known, on="person_id", how="semi").pivot("there", index="person_id", values="ride")
    given = given.select("person_id", ride_there="true", ride_back="false")
    work, only = (pl.col("tour_category") == "mandatory") & (pl.col("tour_num") == 1), pl.col("only")
    out, back = pl.col("out_run"), pl.col("back_run")
    hours = tours.filter(pl.col("kids") > 0).group_by("person_id").agg(
        drop_off=pl.col("start").filter(work & out).first(), pick_up=pl.col("end").filter(work & back).first(),
        run_out=pl.col("start").filter(only & out).min(), run_in=pl.col("end").filter(only & back).max(),
        way_kids=pl.col("kids").filter(work).first(),
    )  # fmt: skip
    people = people.join(kids.drop("home"), on="person_id", how="left").join(given, on="person_id", how="left")
    return people.join(hours, on="person_id", how="left")


def one_school(people: pl.DataFrame) -> pl.DataFrame:
    """How often a child of a home goes to the same school as the next older one, by the kind of school that each goes to: `elder` is
    that of the older one. The step `siblings` draws from it."""
    kids = people.filter(pl.col("age") < 18).drop_nulls("school_seen")
    kids = kids.sort("household_id", "age", "person_id", descending=[False, True, False])
    before = lambda of: pl.col(of).shift(1).over("household_id")
    kids = kids.with_columns(elder=before("school_segment"), same=pl.col("school_seen") == before("school_seen"))
    kinds = ["elder", "school_segment"]
    return kids.drop_nulls("elder").group_by(kinds).agg(share=pl.col("same").mean().round(5)).sort(kinds)


def bell(people: pl.DataFrame, tours: pl.DataFrame, trips: pl.DataFrame) -> pl.DataFrame:
    """Of the pupils who leave home (`there`) or school (`back`) in a `half_hour`, the `share` who would leave so many `half_hours`
    later, or earlier below 0, if their school day moved by so many `minutes`. By 30 minutes that is one for everybody who follows the
    bell, and by 15 only for those who leave late, or early, enough in theirs. Who is there long before school, or stays, does not follow
    the bell and leaves as before. The step `school_times` draws from it."""
    pupils = people.filter(pl.col("school_segment").is_in([1, 2])).select("person_id", "school_segment")
    school = tours.filter(pl.col("tour_category") == "mandatory", pl.col("tour_type") == "school", ~pl.col("around"))
    school = school.join(pupils, on="person_id").select("tour_id", "school_segment")
    legs = trips.join(school, on="tour_id").with_columns(leave=pl.col("depart") * 30 + pl.col("minute"))
    there_by = legs.filter("outbound").group_by("tour_id").agg(there_by=(pl.col("leave") + pl.col("minutes")).max())
    legs = legs.filter(pl.col("trip_num") == pl.when("outbound").then(1).otherwise("trip_count"))
    legs = legs.join(there_by, on="tour_id")
    follows = pl.when("outbound").then(pl.col("there_by").is_between(*STARTS))
    follows = follows.otherwise(pl.col("leave").is_between(*ENDS) & (pl.col("trip_count") == 1))
    way = pl.when("outbound").then(pl.lit("there")).otherwise(pl.lit("back"))
    legs = legs.select("school_segment", "minute", way=way, half_hour="depart", follows=follows)
    by = pl.DataFrame({"minutes": [by for by in range(-60, 61, 15) if by]})
    legs = legs.join(by, how="cross").with_columns(half_hours=(pl.col("minute") + pl.col("minutes")) // 30)
    keys = ["way", "school_segment", "half_hour", "minutes"]
    legs = legs.with_columns(of=pl.len().over(keys)).filter("follows", pl.col("half_hours") != 0)
    shares = legs.group_by(*keys, "half_hours").agg(share=(pl.len() / pl.col("of").first()).round(3))
    from_four = pl.col("half_hour") + pl.col("half_hours") >= 8  # when a day begins
    return shares.filter(from_four, pl.col("share") > 0).sort(*keys, "half_hours")


def choices(
    tours: pl.DataFrame,
    people: pl.DataFrame,
    homes: pl.DataFrame,
    party: pl.DataFrame,
    days: pl.DataFrame,
    alts: pl.DataFrame,
):
    """What each person and household chose, in the words of each model's alternatives. Empty: not known, or not an alternative."""
    n = lambda kind: (pl.col("tour_type") == kind).sum().cast(pl.Int64)
    mand = (
        tours.filter(pl.col("tour_category") == "mandatory")
        .group_by("person_id")
        .agg(work=n("work"), school=n("school"))
    )
    own = (
        tours.filter(
            (pl.col("tour_category") == "non_mandatory") & ~pl.col("only")
        )  # who only drives a child to school is home else
        .group_by("person_id")
        .agg(**{k: n(k) for k in ("escort", "shopping", "othmaint", "othdiscr", "eatout", "social")})
    )
    joint = party.group_by("person_id").agg(joint_tours=pl.len())
    df = people.join(days.select("person_id", "known"), on="person_id", how="left")
    for t in (mand, own, joint):
        df = df.join(t, on="person_id", how="left")
    counts = ["work", "school", "escort", "shopping", "othmaint", "othdiscr", "eatout", "social", "joint_tours"]
    df = df.with_columns(pl.col(counts).fill_null(0))
    free = ["escort", "shopping", "othmaint", "othdiscr", "eatout", "social"]
    # non-mandatory frequency's alternatives have up to two escort tours and one of each other kind; more are rare
    capped = [pl.col("escort").clip(0, 2), *(pl.col(c).clip(0, 1) for c in free[1:])]
    row = alts.with_row_index("non_mandatory_tour_frequency").select(
        pl.col("non_mandatory_tour_frequency").cast(pl.Int64), *free
    )
    m = (
        df.with_columns(capped)
        .select("person_id", *free)
        .join(row, on=free, how="left")
        .select("person_id", "non_mandatory_tour_frequency")
    )
    any_other = pl.sum_horizontal(*free, "joint_tours") > 0
    df = df.join(m, on="person_id", how="left").with_columns(
        cdap_activity=pl.when(~pl.col("known"))
        .then(None)
        .when(pl.col("work") + pl.col("school") > 0)
        .then(pl.lit("M"))
        .when(any_other)
        .then(pl.lit("N"))
        .otherwise(pl.lit("H")),
    )
    m = pl.concat_str(pl.col("work"), pl.lit("/"), pl.col("school"))
    names = {"1/0": "work1", "2/0": "work2", "0/1": "school1", "0/2": "school2", "1/1": "work_and_school"}
    df = df.with_columns(
        mandatory_tour_frequency=pl.when(pl.col("cdap_activity") == "M").then(m.replace_strict(names, default=None)),
        non_mandatory_tour_frequency=pl.when(pl.col("cdap_activity").is_in(["M", "N"])).then(
            "non_mandatory_tour_frequency"
        ),
    ).drop(*counts)
    led = (
        tours.filter(pl.col("tour_category") == "joint")
        .sort("HHID", "tour_num")
        .group_by("HHID", maintain_order=True)
        .agg("tour_type")
    )
    size = pl.col("tour_type").list.len()
    name = lambda i, f: (
        pl.col("tour_type")
        .list.get(i, null_on_oob=True)
        .replace_strict(JOINT_NAMES, default=None, return_dtype=pl.String)
        .map_elements(f, return_dtype=pl.String)
    )
    one, two = name(0, lambda s: s), pl.concat_str(name(0, lambda s: s[0]), name(1, lambda s: s[0]))
    led = led.select(
        household_id="HHID", made=pl.when(size == 1).then("1_" + one).when(size == 2).then("2_" + two), more=size > 2
    )
    all_known = df.group_by("household_id").agg(day_known=pl.col("known").all())
    homes = homes.join(led, on="household_id", how="left").join(all_known, on="household_id", how="left")
    homes = homes.with_columns(
        joint_tour_frequency=pl.when(~pl.col("day_known") | pl.col("more").fill_null(False))
        .then(None)
        .otherwise(pl.col("made").fill_null("0_tours"))
    ).drop("made", "more")
    return df, homes


def places(trips: pl.DataFrame, people: pl.DataFrame) -> pl.DataFrame:
    """Where each worker works and each pupil goes to school: the zone they went to that day."""

    def usual(which: pl.Expr, name: str) -> pl.DataFrame:
        rows = trips.filter(which & pl.col("DEST_zone").is_not_null()).sort("person_id", "vague", "leave")
        return rows.group_by("person_id", maintain_order=True).agg(
            pl.col("DEST_zone").first().alias(f"{name}_zone_id"), pl.col("vague").first().alias(f"{name}_vague")
        )

    work = usual(
        (pl.col("DESTPLACE") == WORKPLACE) & (pl.col("purpose") == "work") & (pl.col("pemploy") < 3), "workplace"
    )
    school = usual((pl.col("purpose") == "school") & pl.col("school_segment").is_not_null(), "school")
    people = people.join(work, on="person_id", how="left").join(school, on="person_id", how="left")
    seen = [
        pl.when(~pl.col(f"{name}_vague")).then(f"{name}_zone_id").alias(f"{name}_seen")
        for name in ("workplace", "school")
    ]
    return people.with_columns(seen).drop("workplace_vague", "school_vague")  # empty where only the suburb is known


def write(raw: dict[str, pl.DataFrame], zone: pl.DataFrame, alts: Path) -> dict[str, pl.DataFrame]:
    """All five tables, for the whole survey."""
    homes = households(raw["households"], zone).drop_nulls(
        "home_zone_id"
    )  # a few hundred live outside the eight councils
    homes = school_days(homes)
    people = persons(raw["persons"]).join(
        homes.select("household_id"), on="household_id", how="semi", maintain_order="left"
    )
    trips = day_trips(raw, people, zone)
    lifted = school_lifts(trips)
    children = trips.filter(pl.col("age") < 18).select("trip")
    driven = lifts(trips).join(children, on="trip").group_by(trip="by").agg(num_escortees=pl.len().cast(pl.Int64))
    days, home_based, subs = build_tours(trips, people, lifted)
    tours, legs = assemble(home_based, subs)
    tours, party = together(tours)
    tours = number(tours)
    people = places(trips, people)
    # one in 600 of those who drove alone that day answered that they have no licence: the day is believed
    drove = trips.filter(pl.col("trip_mode") == "DRIVEALONE")["person_id"].unique()
    people = people.with_columns(pl.col("licence").fill_null(False) | pl.col("person_id").is_in(drove.implode()))
    tours = who_rides(tours, people)
    kids, parents, rides = school_rides(lifted, tours, legs, people)
    tours = tours.join(with_a_run(rides), on="tour_id", how="left", maintain_order="left").with_columns(
        pl.col("out_run", "back_run", "only").fill_null(False), pl.col("kids").fill_null(0)
    )
    nmtf = pl.read_csv(alts, comment_prefix="#")
    people, homes = choices(tours, people, homes, party, days, nmtf)
    people = ride_columns(people, homes, tours, kids, rides)
    homes = homes.join(parents, left_on="household_id", right_on="home", how="left")
    workers = people.group_by("household_id").agg(num_workers=(pl.col("pemploy") < 3).sum().cast(pl.Int64))
    homes = homes.join(workers, on="household_id", how="left").sort("household_id")

    adult = people.select("person_id", grown=pl.col("age") >= 18)
    mix = party.join(adult, on="person_id").group_by("tour_id").agg(grown=pl.col("grown").sum(), all=pl.len())
    mix = mix.select(
        "tour_id",
        composition=pl.when(pl.col("grown") == pl.col("all"))
        .then(pl.lit("adults"))
        .when(pl.col("grown") == 0)
        .then(pl.lit("children"))
        .otherwise(pl.lit("mixed")),
    )
    below = (
        tours.filter(pl.col("sub") > 0)
        .group_by("parent_tour_id")
        .agg(pl.col("tour_type").sort())
        .with_columns(
            what=pl.col("tour_type")
            .list.join("+")
            .replace_strict(
                {
                    "eat": "eat",
                    "business": "business1",
                    "maint": "maint",
                    "business+business": "business2",
                    "business+eat": "eat_business",
                },
                default="other",
            )
        )
        .select(tour_id="parent_tour_id", what="what")
    )
    tours = tours.join(mix, on="tour_id", how="left").join(below, on="tour_id", how="left").sort("tour_id")
    placed = ~pl.col("loop") & pl.col("destination").is_not_null()
    # a home with fewer cars than drivers, where one person's day is not known: nobody can say if a car was left for the others
    drivers = people.group_by("household_id").agg(drivers=pl.col("licence").sum())
    short = (pl.col("auto_ownership") > 0) & (pl.col("auto_ownership") < pl.col("drivers"))
    unsure = homes.join(drivers, on="household_id").filter(short & ~pl.col("day_known"))["household_id"]
    unsure = pl.col("HHID").is_in(unsure.implode()) & (pl.col("tour_category") != "atwork")
    works = (pl.col("tour_type") == "work") & (pl.col("tour_category") == "mandatory")
    # a child's tour to school where nobody can say whether a parent drove
    child = pl.any_horizontal(pl.col("ride_there", "ride_back").is_null())
    child = people.filter((pl.col("age") < 18) & child)["person_id"].implode()
    open_ride = (pl.col("tour_type") == "school") & pl.col("person_id").is_in(child)
    # and one with a child in the car, whose driver said that nobody else was
    alone = (pl.col("kids") > 0) & ~pl.col("tour_mode").is_in(["SHARED2", "SHARED3", "PARK_RIDE"]).fill_null(False)
    told = placed & ~pl.col("vague") & ~unsure & ~open_ride & ~alone
    counted = placed & pl.col("tour_mode").is_not_null() & (pl.col("out") <= 3) & (pl.col("into") <= 3)
    run = lambda way: pl.when(way).then(pl.when("only").then(pl.lit("pure_escort")).otherwise(pl.lit("ride_share")))
    chosen = lambda way, stops: pl.when(way).then(0).otherwise(stops)  # those of a run are not
    tours = tours.select(
        "tour_id", "person_id", "parent_tour_id", "tour_category", pl.when("only").then(pl.lit("escort")).otherwise("tour_type").alias("tour_type"),
        "tour_num", "tour_count", "tour_type_num", "tour_type_count",
        destination=pl.when(placed).then("destination"),
        destination_seen=pl.when(placed & ~pl.col("vague")).then("destination"),   # not where only the suburb is known
        start="start", end="end", duration=pl.col("end") - pl.col("start"),
        tour_mode=pl.when(placed).then("tour_mode"),
        mode_seen=pl.when(told).then("tour_mode"),
        number_of_participants=pl.col("party").cast(pl.Int64), composition="composition",
        atwork_subtour_frequency=pl.when(works).then(pl.col("what").fill_null("no_subtours").replace("other", None)),
        stop_frequency=pl.when(counted).then(pl.format("{}out_{}in", "out", "into")),
        stops_seen=pl.when(counted).then(pl.format("{}out_{}in", chosen("out_run", "out"), chosen("back_run", "into"))),
        school_esc_outbound=run(pl.col("out_run")), school_esc_inbound=run(pl.col("back_run")), num_escortees="kids",
        school_escort_direction=pl.when("only").then(pl.when("out_run").then(pl.lit("outbound")).otherwise(pl.lit("inbound"))),
        around="loop", open_ride=open_ride,
    )  # fmt: skip
    ids = legs.with_columns(tour_id=pl.col("person_id") * 1000 + pl.col("tour") * 10 + pl.col("sub"))
    of_tour = tours.filter(~pl.col("around")).select(
        "tour_id", "school_esc_outbound", "school_esc_inbound", "open_ride"
    )
    ids = ids.join(of_tour, on="tour_id", maintain_order="left").join(driven, on="trip", how="left")
    ids = ids.sort("tour_id", "trip").with_columns(
        run=pl.when("outbound").then("school_esc_outbound").otherwise("school_esc_inbound").is_not_null()
    )  # fmt: skip
    half = ["tour_id", "outbound"]
    ids = ids.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over(half).cast(pl.Int64),
        trip_count=pl.len().over(half).cast(pl.Int64),
        k=pl.int_range(1, pl.len() + 1).over("tour_id"),
    )
    why = (
        pl.when((~pl.col("outbound")) & (pl.col("trip_num") == pl.col("trip_count")))
        .then(pl.when(pl.col("sub") > 0).then(pl.lit("work")).otherwise(pl.lit("home")))
        .when(pl.col("purpose") == "business")
        .then(pl.lit("work"))
        .otherwise("purpose")
    )
    vague = pl.col("vague") | pl.col("vague").shift(1).over("tour_id").fill_null(False)
    trips = ids.select(
        trip_id=pl.col("tour_id") * 100 + pl.col("k"), tour_id="tour_id", person_id="person_id", outbound="outbound", trip_num="trip_num",
        trip_count="trip_count", purpose=why, origin="ORIG_zone", destination="DEST_zone",
        destination_seen=pl.when(~pl.col("vague")).then("DEST_zone"), depart=half_hour("leave"), trip_mode="trip_mode",
        mode_seen=pl.when(~vague & ~pl.col("run") & ~pl.col("open_ride")).then("trip_mode"),
        minute=pl.col("leave") % 30, minutes=pl.col("arrive") - pl.col("leave"), km="CUMDIST", school_escort="run", num_escortees=pl.col("num_escortees").fill_null(0),
    )  # fmt: skip
    party = party.sort("tour_id", "person_id").with_columns(
        participant_num=pl.int_range(1, pl.len() + 1).over("tour_id").cast(pl.Int64)
    )
    party = party.with_columns(participant_id=pl.col("tour_id") * 100 + pl.col("participant_num"))
    return {
        "households": homes,
        "persons": people.sort("person_id"),
        "tours": tours.drop("open_ride"),
        "joint_tour_participants": party,
        "trips": trips,
    }
