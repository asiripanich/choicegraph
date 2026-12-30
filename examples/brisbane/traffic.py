"""The traffic that the people of a run do not make: vans and trucks, and cars that come from outside the region or go there.

By period, zone to zone, in vehicles, as `other_traffic.omx`. A run adds them to its own cars, the same in every pass.

**Every number here is a stand-in**, as the region publishes no table of either. What each is:

- Vans and trucks: how many trips a job and a home bring, and how far they go, are those of Phoenix, which the US government gives to
  whoever has none of their own. When they drive is the San Francisco Bay Area's.
- From outside: the people of the towns around are real (the Bureau of Statistics' estimate). How often they come is taken to be how often
  the region's own people go to places as far away and as large, in the travel survey.

No traffic count went into them. Left out: who drives through the region without a stop, visitors, and the way to the airport of people who
live elsewhere. The empty way of a taxi to its next rider too."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import geopandas as gpd
import numpy as np
import openmatrix as omx
import polars as pl
import zones as z

from choicegraph.omx import write_omx

PERIODS = "EA", "AM", "MD", "PM", "EV"
# Trips a weekday that end at a home, and at a job of each kind: Quick Response Freight Manual II (US Federal Highway Administration, 2007), table
# 4.1, from a survey of Phoenix. Vans have four tires, trucks six or more, and semis a trailer
HOME = {"VANS": 0.251, "TRUCKS": 0.099, "SEMIS": 0.038}
JOB = {
    "land": {"VANS": 1.110, "TRUCKS": 0.289, "SEMIS": 0.174},  # farms, mines and building
    "goods": {"VANS": 0.938, "TRUCKS": 0.242, "SEMIS": 0.104},  # factories, transport and wholesale
    "shops": {"VANS": 0.888, "TRUCKS": 0.253, "SEMIS": 0.065},
    "offices": {"VANS": 0.437, "TRUCKS": 0.068, "SEMIS": 0.009},  # and all other services
}
INDUSTRY = {
    "land": ["agriculture", "mining", "construction"],
    "goods": ["manufacturing", "transport", "wholesale", "utilities"],
    "shops": ["retail", "accom"],
}
# How the trips get fewer with the minutes t between two places, exp(-c t): the same manual, as NCHRP Report 606 prints it
FALL = {"VANS": 0.08, "TRUCKS": 0.10, "SEMIS": 0.03}
# The share of a day's trips in each period: MTC's Travel Model One (nonres/TruckTimeOfDay.job: small, medium and large trucks, whose morning is
# from 6 to 10, so that a quarter of it goes to the middle of the day here)
WHEN = {
    "VANS": (0.0765, 0.1830, 0.4320, 0.2180, 0.0905),
    "TRUCKS": (0.0665, 0.2198, 0.4667, 0.1730, 0.0740),
    "SEMIS": (0.1430, 0.1740, 0.3895, 0.1750, 0.1185),
}
# Which part of all kilometres on the region's roads they drive. Phoenix's trips make more than twice as many as Australia has, so they are made
# fewer until this comes out. Trucks and semis: in Australia's large cities 4 to 5% from 2005 to 2010, and below 6% by 2020 (Lubulwa,
# Malarz and Wang, Australasian Transport Research Forum 2011). Vans: 70% of Sydney's commercial vehicles were light (Taylor, Maldonado and Ogden, 1994), so
# 70 for every 30. That is 13%, of the 22% that all light commercial vehicles drove in Australia in 2020 (Bureau of Statistics, Survey of Motor
# Vehicle Use), a part of which is people's own trips, in the travel survey
HEAVY = 0.055
OF_ALL_KM = {"VANS": HEAVY * 70 / 30, "HEAVY": HEAVY}
BY_CAR = "DRIVEALONE", "SHARED2", "SHARED3"
DRIVES = *BY_CAR, "PARK_RIDE"  # the tours whose person drives: on one by RIDE, somebody else does
AROUND = 200  # how far from the region's middle, in km in a straight line, a town can be to count
STEPS = np.array(
    [1, 2, 3.5, 5, 7.5, 10, 15, 20, 30, 40, 55, 75, 100, 140]
)  # km by road, for how often people go how far
LONGER, OUTSIDE_KMH = 1.25, 50  # than a straight line, and how fast, on the way to the region
DEEPER = (
    10  # how many km farther from a town than the region's nearest zone its people can come in, to meet a better road
)


def balanced(seed: np.ndarray, ends: np.ndarray, rounds: int = 200) -> np.ndarray:
    """`seed` times a number for each row and each column, so that as many trips start and end in each zone as `ends` says."""
    out, into = np.ones(len(ends)), np.ones(len(ends))
    for _ in range(rounds):
        out = np.divide(ends, seed @ into, out=np.zeros(len(ends)), where=ends > 0)
        before, into = into, np.divide(ends, out @ seed, out=np.zeros(len(ends)), where=ends > 0)
        if np.allclose(before, into, rtol=1e-6):
            break
    return out[:, None] * seed * into


def commercial(
    zones: pl.DataFrame, homes: np.ndarray, industry: pl.Series, minutes: np.ndarray
) -> dict[str, np.ndarray]:
    """Vans, trucks and semis a day from zone to zone. The jobs of every zone are of the kinds (`industry`) that the region's workers have, as
    nobody publishes the kinds of each suburb yet."""
    kind = industry.replace_strict({i: k for k, names in INDUSTRY.items() for i in names}, default="offices")
    share = dict(kind.value_counts(normalize=True).iter_rows())
    trips = {}
    for name in FALL:
        a_job = sum(share.get(k, 0) * rates[name] for k, rates in JOB.items())
        ends = zones["jobs"].to_numpy() * a_job + homes * HOME[name]
        trips[name] = balanced(np.exp(-FALL[name] * minutes), ends)
    return trips


def towns(areas: gpd.GeoDataFrame, zones: pl.DataFrame, book: Path) -> pl.DataFrame:
    """The suburbs and towns around the region with their people, and where these live. `areas`: the SA1s of both states."""
    sa1 = areas[["sa1_code_2021", "sa2_code_2021"]].astype(int).set_axis(["sa1", "sa2"], axis=1)
    middle = areas.geometry.representative_point().to_crs(z.METRES)
    sa1 = sa1.assign(x=middle.x, y=middle.y, people=sa1["sa1"].map(z.residents(book)).fillna(0))
    near = np.hypot(sa1["x"] - z.POST_OFFICE[0], sa1["y"] - z.POST_OFFICE[1]) < AROUND * 1000
    out = pl.from_pandas(sa1[near & (sa1["people"] > 0)]).filter(~pl.col("sa2").is_in(zones["sa2"].unique().to_list()))
    where = ((pl.col(c) * pl.col("people")).sum() / pl.col("people").sum() for c in ("x", "y"))
    return out.group_by("sa2").agg(*where, pl.col("people").sum()).sort("sa2")


def driven(zones: pl.DataFrame, survey: dict[str, pl.DataFrame], km: np.ndarray) -> pl.DataFrame:
    """The trips that somebody of the survey drives, `n` cars a day each when it stands for all of today's people, their `km` and the half hour
    they leave in. A passenger's trip is in the car of who drives them, and a joint tour is one row here."""
    asked = (
        survey["households"].filter(pl.col("weight") > 0).select("household_id", "weight")
    )  # the years whose homes have one
    who = survey["persons"].join(asked, on="household_id").select("person_id", "weight")
    each = who["weight"].sum() / zones["residents"].sum()  # how much weight stands for one of today's people
    cars = (
        survey["trips"]
        .filter(pl.col("trip_mode").is_in(BY_CAR), pl.col("origin") > 0, pl.col("destination") > 0)
        .join(survey["tours"].filter(pl.col("tour_mode").is_in(DRIVES)), on="tour_id", how="semi")
        .join(who, on="person_id")
    )
    far = km[cars["origin"].to_numpy() - 1, cars["destination"].to_numpy() - 1]
    return cars.select("depart", n=pl.col("weight") / each).with_columns(km=pl.Series(far))


def how_often(zones: pl.DataFrame, cars: pl.DataFrame, km: np.ndarray):
    """Car trips a day between two places, for each person in the one and each in the other, as a function of the kilometres: the
    survey's at each distance, and past the last one a straight line through the logs of those over 20 km. And the share of the long trips in
    each period."""
    people = zones["residents"].to_numpy().astype(float)
    far, n = cars["km"].to_numpy(), cars["n"].to_numpy()
    pairs = np.histogram(km, STEPS, weights=np.outer(people, people))[0]
    often = np.log(np.histogram(far, STEPS, weights=n)[0] / pairs)
    middle = np.log(np.sqrt(STEPS[1:] * STEPS[:-1]))
    slope, level = np.polyfit(middle[middle > np.log(20)], often[middle > np.log(20)], 1)

    def at(d: np.ndarray) -> np.ndarray:
        x = np.log(np.maximum(d, STEPS[0]))
        return np.exp(np.where(x > middle[-1], level + slope * x, np.interp(x, middle, often)))

    when = np.histogram(cars["depart"].to_numpy()[far > 30], [0, 12, 18, 30, 38, 48], weights=n[far > 30])[0]
    return at, when / when.sum()


def outside(zones: pl.DataFrame, around: pl.DataFrame, often, km: np.ndarray, minutes: np.ndarray) -> np.ndarray:
    """Cars a day between the region and the towns around it, both ways together, on the zones: a car from a town begins at the zone
    where the quickest way comes into the region. That zone is near the edge (`DEEPER`), as a straight line would beat every road to the end."""
    people, n = zones["residents"].to_numpy().astype(float), len(zones)
    x, y = zones["x"].to_numpy(), zones["y"].to_numpy()
    trips = np.zeros((n, n))
    for tx, ty, there in around.select("x", "y", "people").iter_rows():
        before = np.hypot(x - tx, y - ty) / 1000 * LONGER
        edge = np.flatnonzero(before <= before.min() + DEEPER)
        gate = edge[(before[edge, None] / OUTSIDE_KMH * 60 + minutes[edge]).argmin(axis=0)]
        to = np.arange(n)
        np.add.at(trips, (gate, to), often(before[gate] + km[gate, to]) * there * people)
    np.fill_diagonal(trips, 0)  # they only touch the region
    return trips + trips.T


def make(
    zones: pl.DataFrame,
    homes: np.ndarray,
    survey: dict[str, pl.DataFrame],
    areas: gpd.GeoDataFrame,
    book: Path,
    skims: Path,
    out: Path,
) -> None:
    """Write the file. `homes`: how many homes each zone has."""
    with omx.open_file(str(skims)) as f:
        km, minutes = (np.asarray(f[name], np.float64) for name in ("CAR_DIST", "CAR_TIME__MD"))
    cars = driven(zones, survey, km)
    often, when = how_often(zones, cars, km)
    around = towns(areas, zones, book)
    from_outside = outside(zones, around, often, km, minutes)
    day = commercial(zones, homes, survey["persons"].filter(pl.col("industry") != "none")["industry"], minutes)
    length = lambda trips: float((trips * km).sum())
    own = float((cars["n"] * cars["km"]).sum()) + length(from_outside)
    every = own / (1 - sum(OF_ALL_KM.values()))
    fewer = {"VANS": OF_ALL_KM["VANS"] * every / length(day["VANS"])}
    fewer |= dict.fromkeys(
        ("TRUCKS", "SEMIS"), OF_ALL_KM["HEAVY"] * every / (length(day["TRUCKS"]) + length(day["SEMIS"]))
    )
    day = {name: trips * fewer[name] for name, trips in day.items()}
    print(
        f"  the survey's cars drive {(cars['n'] * cars['km']).sum() / 1e6:.1f} million km a day in {cars['n'].sum():,.0f} trips"
    )
    print(f"  {around['people'].sum():,} people live in {len(around)} places around the region")
    for name, trips in {**day, "OUTSIDE": from_outside}.items():
        rate = f", {fewer[name]:.2f} times Phoenix's rate" if name in fewer else ""
        print(f"  {name:8}{trips.sum():10,.0f} trips a day, {length(trips) / 1e6:5.1f} million km{rate}", flush=True)

    def tables() -> Iterator[tuple[str, np.ndarray]]:
        for k, period in enumerate(PERIODS):
            yield f"OTHER_CARS__{period}", (from_outside * when[k] + day["VANS"] * WHEN["VANS"][k]).astype(np.float32)
            yield f"TRUCKS__{period}", (day["TRUCKS"] * WHEN["TRUCKS"][k]).astype(np.float32)
            yield f"SEMIS__{period}", (day["SEMIS"] * WHEN["SEMIS"][k]).astype(np.float32)

    write_omx(out, zones["zone_id"].to_numpy(), tables())
