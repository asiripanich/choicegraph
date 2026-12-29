"""The weekday traffic of 2015 that a model of the Bay Area's households leaves out: commercial vehicles and trucks,
and the cars and trucks that pass the region's 21 gateways. By zone pair and period, in vehicles, as one OMX file.

    python benchmarks/aequilibrae/other_traffic.py CACHE_DIR LAND_USE SKIMS.omx other_traffic.omx

LAND_USE is the example's land use (.parquet) and SKIMS.omx its skims (times to the gateways too). `examples/mtc/loop-region/build.py
--other-traffic` calls it and puts the file's matrices, NAME__PERIOD, on the roads (`trips:` of a road class).

The method and most numbers are those of MTC's Travel Model One, read in its scripts at a fixed commit of
github.com/BayAreaMetro/travel-model-one: model-files/scripts/nonres ("nonres/" below) and utilities/ix-ex ("ix-ex/").
That repository states no licence: the one file read here is downloaded and checked, never copied into this one.
A number marked NOT MTC'S is a published or assumed stand-in for one that MTC keeps on a file share that is not public.

Traffic counts are part of what goes in: the gateways' totals are counts, one crossing between two of them is worked out from a count
(CROSSING), and MTC adjusted its truck rates to counts. So counts at the region's edge can't judge the result, and those on roads
inside it judge the trucks less than the households' cars, in which there is no count.

Left out: the trips of air passengers to the airports, whose size we found no public figure for.
"""

import sys
from collections.abc import Iterator
from pathlib import Path

import h5py
import numpy as np
import polars as pl
from network import fetch

from choicegraph.omx import write_omx

COMMIT = "1b4bea5ae8dc967b99629ce6a2e0857aac575069"
SOURCE = f"https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/{COMMIT}/utilities/ix-ex"
SHA256 = {"totals_baseyears.csv": "87b5b4853808e9ca4d2c82bbf804676f066f63213fb25ba6d46516d92a004a31"}

ZONES, INSIDE = 1475, 1454  # zones 1..1454 are the region, 1455..1475 its gateways (ix-ex/Readme.md)
PERIODS = ["EA", "AM", "MD", "PM", "EV"]  # 3-6, 6-10, 10-15, 15-19, 19-3 (nonres/TruckTimeOfDay.job)
OUTSIDE = ["OUTSIDE_DA", "OUTSIDE_SR2", "OUTSIDE_SR3"]  # cars with 1, 2 and 3 or more people
JOBS = ["RETEMPN", "FPSEMPN", "HEREMPN", "OTHEMPN", "AGREMPN", "MWTEMPN"]

# Truck trips a day per job, by kind of job as in JOBS (nonres/TruckTripGeneration.job, NAICS coefficients).
VERY_SMALL = 0.4 * np.array([0.95409, 0.54333, 0.50769, 0.63558, 1.10181, 0.81576])
VERY_SMALL_PER_HOUSEHOLD = 0.4 * 0.26565
GARAGE = {  # trips made from a garage; productions by kind of job
    "TRUCK_SMALL": [0.02146, 0.02424, 0.01320, 0.04325, 0.05021, 0.01960],
    "TRUCK_MEDIUM": [0.00102, 0.00147, 0.00025, 0.00331, 0.00445, 0.00165],
    "TRUCK_LARGE": [0.00183, 0.00482, 0.00274, 0.00795, 0.01125, 0.00486],
}
LINKED = {"TRUCK_SMALL": 0.0324, "TRUCK_MEDIUM": 0.0039, "TRUCK_LARGE": 0.0073}  # the other trips, per job
GARAGE_ENDS = {"TRUCK_SMALL": 0.0234, "TRUCK_MEDIUM": 0.0046, "TRUCK_LARGE": 0.0136}  # garage attractions, per job

# NOT MTC'S: how fast truck trips fall with minutes t, exp(-c t). MTC's truckFF.dat and K-factors are not public, so
# these are the Quick Response Freight Manual's (FHWA 1996) as NCHRP Report 606 prints them: "Light = exp(-0.08 x
# congested travel time)", medium 0.10, heavy 0.03 (trb.org/publications/nchrp/nchrp_rpt_606.pdf). Light is taken for
# very small trucks, medium for small and medium, heavy for large. No K-factors.
DECAY = {"TRUCK_VERY_SMALL": 0.08, "TRUCK_SMALL": 0.10, "TRUCK_MEDIUM": 0.10, "TRUCK_LARGE": 0.03}

# Share of a day's trucks in each period (nonres/TruckTimeOfDay.job).
TRUCK_PERIODS = {
    "TRUCK_VERY_SMALL": [0.0235, 0.0000, 0.6080, 0.1980, 0.1705],
    "TRUCK_SMALL": [0.0765, 0.2440, 0.3710, 0.2180, 0.0905],
    "TRUCK_MEDIUM": [0.0665, 0.2930, 0.3935, 0.1730, 0.0740],
    "TRUCK_LARGE": [0.1430, 0.2320, 0.3315, 0.1750, 0.1185],
}
# Share of a gateway's vehicles that are trucks (nonres/IxTimeOfDay.job); the others are cars.
GATEWAY_TRUCKS = {"TRUCK_VERY_SMALL": 0.162, "TRUCK_SMALL": 0.028, "TRUCK_MEDIUM": 0.004, "TRUCK_LARGE": 0.006}
# Share of a day's outside cars in each period, on the way from home and on the way back (nonres/IxTimeOfDay.job).
FROM_HOME = np.array([0.15329, 0.26441, 0.25720, 0.21490, 0.11020])
TO_HOME = np.array([0.06440, 0.17540, 0.26950, 0.29824, 0.19246])

# Commuters across the region's edge, by county inside (San Francisco, San Mateo, Santa Clara, Alameda, Contra Costa,
# Solano, Napa, Sonoma, Marin): census ACS 2011-2015, "10 Neighbor" counties, in travel-model-one's
# utilities/calibration/workbook_templates/01_UsualWorkAndSchoolLocation_blank.xlsx, CountyFlows C36:K36 and L27:L35.
# MTC spreads its gateway traffic by census commute flows too (tm2py, internal_external.py); its table is not public.
LIVE_OUTSIDE = np.array([6798, 5923, 47606, 39054, 10530, 12311, 2754, 3096, 1237])
WORK_OUTSIDE = np.array([1219, 910, 6951, 4947, 5467, 10993, 797, 1781, 245])

# Vehicles a day, both ways, between gateways 1461 (SR 113) and 1462 (I-80), the one crossing MTC has (ix-ex/
# create_ix_2015.job). NOT MTC'S: its size, from what I-80 carries west of SR 113, 124,926 on a weekday of 2015
# (github.com/BayAreaMetro/pems-typical-weekday, stations 402269 and 402270): what the two gateways carry together
# beyond that never comes into the region, and each such vehicle is counted at both.
CROSSING = (1461, 1462)
I80_WEST_OF_113 = 63_244.5 + 61_681.5

# NOT MTC'S: outside cars by people in them, drive alone, 2, 3 or more. MTC's split is in a table that is not public.
# Tours a day by car in the 2012 California Household Travel Survey (travel-model-one,
# 11_TourModeChoice_blank.xlsx, calibration_simplemodes rows 6-8 for work and 111-113 for all), in people:
WORK_TOURS = np.array([1_396_632, 353_650, 179_604])
ALL_TOURS = np.array([2_764_245, 1_974_361, 1_653_288])
PEOPLE_PER_CAR = np.array([1, 2, 3.25])  # scripts/assign/HwyAssign.job


def balance(seed: np.ndarray, rows: np.ndarray, columns: np.ndarray, rounds: int = 500) -> np.ndarray:
    """`seed` scaled by row and by column until its sums are `rows` and `columns`; the rows are exact."""
    a, b = np.ones(len(rows)), np.ones(len(columns))
    for _ in range(rounds):
        a = np.divide(rows, seed @ b, out=np.zeros(len(rows)), where=rows > 0)
        before, b = b, np.divide(columns, a @ seed, out=np.zeros(len(columns)), where=columns > 0)
        if np.allclose(before, b, rtol=1e-9):
            break
    a = np.divide(rows, seed @ b, out=np.zeros(len(rows)), where=rows > 0)
    return a[:, None] * seed * b


def truck_ends(land_use: pl.DataFrame) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Trips a day that start and end in each zone by class: {class: (productions, attractions)}."""
    jobs = land_use.select(JOBS).to_numpy()
    total, households = land_use["TOTEMP"].to_numpy(), land_use["TOTHH"].to_numpy()
    very_small = jobs @ VERY_SMALL + households * VERY_SMALL_PER_HOUSEHOLD
    ends = {"TRUCK_VERY_SMALL": (very_small, very_small)}
    for name, rates in GARAGE.items():
        linked, garage, ends_at = LINKED[name] * total, jobs @ np.array(rates), GARAGE_ENDS[name] * total
        ends[name] = (linked + garage, linked + ends_at * garage.sum() / ends_at.sum())
    return ends


def county_shares(decay: float, gateways: np.ndarray, size: np.ndarray, minutes: np.ndarray, county: np.ndarray):
    """Where trips from each gateway end, by county: zones draw by `size`, falling with minutes from the gateway."""
    pull = size * np.exp(-decay * minutes)
    return (gateways / gateways.sum()) @ (pull / pull.sum(1, keepdims=True)) @ county


def outside_trips(land_use: pl.DataFrame, minutes: np.ndarray, totals: np.ndarray) -> np.ndarray:
    """Vehicles a day through the gateways, from the end where the traveller lives to the other (zones x zones).

    People who live outside go where the jobs are and people who live inside leave from where the households are, fewer
    the more minutes from the gateway. Each gateway keeps its total. Each county keeps its share of the census commuters,
    those who come into it and those who leave it, whichever gateway they take.
    """
    trips = np.zeros((ZONES, ZONES))
    between = [z - INSIDE - 1 for z in CROSSING]
    crossing = (totals[between].sum() - I80_WEST_OF_113) / 2
    i, j = (z - 1 for z in CROSSING)
    trips[i, j] = trips[j, i] = crossing / 2
    totals = totals.copy()
    totals[between] -= crossing

    county = np.eye(9)[land_use["COUNTY"].to_numpy() - 1]  # zones x counties
    ways = [
        (LIVE_OUTSIDE, land_use["TOTEMP"].to_numpy(), minutes[INSIDE:, :INSIDE]),
        (WORK_OUTSIDE, land_use["TOTHH"].to_numpy(), minutes[:INSIDE, INSIDE:].T),
    ]
    # NOT MTC'S: the fall with time that makes the census commuters by county most likely (no traffic count is used).
    decays = np.arange(0.001, 0.151, 0.001)
    fit = [sum(people @ np.log(county_shares(d, totals, size, t, county)) for people, size, t in ways) for d in decays]
    decay = decays[np.argmax(fit)]

    pulls = [size * np.exp(-decay * t) for _, size, t in ways]
    people = np.concatenate([LIVE_OUTSIDE, WORK_OUTSIDE])
    both = balance(np.hstack([pull @ county for pull in pulls]), totals, totals.sum() * people / people.sum())
    trips[INSIDE:, :INSIDE], from_inside = (
        by_county @ county.T * pull / (pull @ county @ county.T)
        for by_county, pull in zip(np.hsplit(both, 2), pulls, strict=True)
    )
    trips[:INSIDE, INSIDE:] = from_inside.T
    return trips


def outside_occupancy(cars: float) -> np.ndarray:
    """Shares of `cars` a day at the gateways with 1, 2 and 3 or more people: work tours for the census commuters,
    there and back, and all other tours for the rest."""
    work, other = WORK_TOURS / PEOPLE_PER_CAR, (ALL_TOURS - WORK_TOURS) / PEOPLE_PER_CAR
    commute = 2 * (LIVE_OUTSIDE.sum() + WORK_OUTSIDE.sum()) * work.sum() / WORK_TOURS.sum() / cars
    return commute * work / work.sum() + (1 - commute) * other / other.sum()


def tables(land_use: pl.DataFrame, minutes: np.ndarray, totals: np.ndarray) -> Iterator[tuple[str, np.ndarray]]:
    """(NAME__PERIOD, vehicles from zone to zone) for every class and period."""
    outside = outside_trips(land_use, minutes, totals)
    for name, (starts, ends) in truck_ends(land_use).items():
        day = GATEWAY_TRUCKS[name] * outside
        day[:INSIDE, :INSIDE] = balance(np.exp(-DECAY[name] * minutes[:INSIDE, :INSIDE]), starts, ends)
        day = (day + day.T) / 2  # half go out and half come back (nonres/TruckTimeOfDay.job)
        for period, share in zip(PERIODS, TRUCK_PERIODS[name], strict=True):
            yield f"{name}__{period}", (share * day).astype(np.float32)
    cars = (1 - sum(GATEWAY_TRUCKS.values())) * outside
    for name, share in zip(OUTSIDE, outside_occupancy(cars.sum()), strict=True):
        for period, there, back in zip(PERIODS, FROM_HOME, TO_HOME, strict=True):
            yield f"{name}__{period}", (share * (there * cars + back * cars.T) / 2).astype(np.float32)


def build(cache: Path, land_use: Path, skims: Path, out: Path) -> Path:
    """Write the tables to `out`, an OMX file with the zones of the skims."""
    files = fetch(cache, SOURCE, SHA256)
    zones = pl.read_parquet(land_use).sort("TAZ")
    totals = pl.read_csv(files["totals_baseyears.csv"]).sort("EXT_ZONE")["TOTAL_2015"].to_numpy().astype(float)
    if zones["TAZ"].to_list() != list(range(1, INSIDE + 1)):
        raise SystemExit(f"{land_use}: expected the region's zones 1 to {INSIDE}")
    with h5py.File(skims, "r") as f:
        # a third morning and two thirds midday time (nonres/TruckTripDistribution.job): a car's, where MTC has a truck's
        minutes = np.zeros((ZONES, ZONES))
        for period, weight in (("AM", 1 / 3), ("MD", 2 / 3)):
            minutes += weight * f["data"][f"SOV_TIME__{period}"][()]
    return write_omx(out, np.arange(1, ZONES + 1), tables(zones, minutes, totals))


if __name__ == "__main__":
    build(*(Path(a) for a in sys.argv[1:5]))
