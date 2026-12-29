"""Transport projects and policies to try on the region: one scenario each, for a project that build.py made.

    uv run python examples/mtc/loop-region/policies.py WORK           # writes WORK/project/scenarios and WORK/policies
    uv run choicegraph run WORK/project --name base
    uv run choicegraph run WORK/project --scenario downtown_charge
    uv run python examples/mtc/loop-region/check_policies.py WORK     # what moved, and whether it is what we expected

Build the project with `--calibrated --shadow-pricing --other-traffic --transit`. The scenarios change what a planner would
change: a cost, a fare, the network's files, the land use, or who lives and works where. POLICIES.md says what each one is for.
Where a policy touches the demand and the network both (a toll is paid by the models' drivers and by the assignment's), the
scenario changes both. Money is in the model's own year-2000 cents.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import h5py
import numpy as np
import polars as pl
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "benchmarks" / "aequilibrae"))
import network

from choicegraph.omx import write_omx

JOBS = ["TOTEMP", "RETEMPN", "FPSEMPN", "HEREMPN", "OTHEMPN", "AGREMPN", "MWTEMPN"]
DOWNTOWN = (pl.col("COUNTY") == 1) & (pl.col("area_type") == 0)  # San Francisco's regional core: 23 zones, 333,000 jobs
CHARGE, CHARGED = 500.0, ("AM", "MD", "PM")  # cents for each drive into downtown, and when
CAR_TOLLS = ("SOV", "SOVTOLL", "HOV2", "HOV2TOLL", "HOV3", "HOV3TOLL")
BRIDGES = pl.col("TOLLCLASS").is_between(1, 8)  # the state's seven toll bridges and the Golden Gate Bridge
EAST_SPAN = [(2783, 6972), (6973, 2784)]  # the Bay Bridge between Yerba Buena Island and Oakland, by its nodes
US_101 = (4_138_000, 4_178_000)  # metres north (UTM 10): San Jose to the San Francisco line
GEARY = {"21_38RIN": "GEARY_IN", "21_38ROUT": "GEARY_OUT"}  # Muni's 38R bus, which the rail line takes the place of
GEARY_MINUTES = 14.0  # end to end, for the 6.9 miles that the bus takes about half an hour for
SHARE = 0.10  # of the workers who lose their jobs in a recession, and of the homes that growth adds
SEED = 7


def scenarios(work: Path) -> dict[str, dict]:
    """Each scenario's file, and the inputs that it names made in WORK/policies."""
    data, out = work / "data", work / "policies"
    out.mkdir(parents=True, exist_ok=True)
    land_use = pl.read_parquet(data / "land_use.parquet")
    households = pl.read_parquet(data / "households.parquet")
    persons = pl.read_parquet(data / "persons.parquet")
    segments = pl.read_parquet(work / "transit_segments.parquet")
    roads = network.read_dbf(work / "cache" / "freeflow_links.dbf")
    nodes = network.read_dbf(work / "cache" / "freeflow_nodes.dbf")

    def save(table: pl.DataFrame, name: str) -> dict[str, str]:
        table.write_parquet(out / f"{name}.parquet")
        return {"file": str(out / f"{name}.parquet")}

    tolls = roads.with_columns(
        pl.when(BRIDGES).then(pl.col(c) * 2).otherwise(pl.col(c))
        for c in roads.columns
        if c.startswith("TOLL") and "_" in c
    )
    downtown = land_use.filter(DOWNTOWN)["TAZ"].to_numpy()
    charge = out / "downtown_charge.omx"
    write_charge(data / "skims.omx", charge, downtown)
    skims = ["skims.omx", "other_traffic.omx"]
    fewer_jobs, laid_off = recession(households, persons)
    homes, people, zones = growth(households, persons, land_use, region_scale(work))
    free, charged = {"*_FAR": 0}, [*skims, str(charge)]
    rail = save(geary(segments), "geary_rail_segments")
    return {
        "same_again": {"description": "nothing changes: what a run moves by itself"},
        # prices
        "dearer_fuel": {
            "description": "driving costs half as much again: 27.4 cents a mile instead of 18.29",
            "constants": {"costPerMile": 27.435},
        },
        "double_tolls": {
            "description": "the tolls of the eight bridges doubled, for the models and for the drivers' paths",
            "skims": {"times": {"*_BTOLL": 2}},
            "inputs": {"links": save(network.links_table(tolls), "double_tolls_links")},
        },
        "downtown_charge": {
            "description": "every car that enters downtown San Francisco between 6 am and 7 pm pays 500 cents",
            "skims": charged,
        },
        # transit
        "free_transit": {"description": "every transit fare is 0", "skims": {"times": free}},
        "bart_twice": {
            "description": "BART runs twice as often, all day",
            "inputs": {"transit_segments": save(bart_twice(segments), "bart_twice_segments")},
            # those who drive to a station wait half as long too: their skims are not made in the loop
            "skims": {"times": {"DRV_HVY_WLK_IWAIT|WLK_HVY_DRV_IWAIT": 0.5}},
        },
        "geary_rail": {
            "description": "a rail line under Geary, every 5 minutes in 14 minutes, in place of the 38R bus",
            "inputs": {"transit_segments": rail},
        },
        # roads
        "bay_bridge_closed": {
            "description": "no cars on the Bay Bridge between Oakland and Yerba Buena Island, all day, both ways; the buses still cross",
            "inputs": {"links": save(close_span(network.links_table(roads)), "bay_bridge_closed_links")},
        },
        "wider_101": {
            "description": "a lane more each way on US 101 between San Francisco and San Jose",
            "inputs": {"links": save(network.links_table(widen(roads, nodes)), "wider_101_links")},
        },
        # land use
        "downtown_jobs_up": {
            "description": "a quarter more jobs in downtown San Francisco",
            "inputs": {"zones": save(jobs(land_use, 1.25, DOWNTOWN), "downtown_jobs_up_land_use")},
        },
        "downtown_jobs_down": {
            "description": "a quarter fewer jobs in downtown San Francisco",
            "inputs": {"zones": save(jobs(land_use, 0.75, DOWNTOWN), "downtown_jobs_down_land_use")},
        },
        "jobs_up_everywhere": {
            "description": "a fifth more jobs in every zone, and nobody new to fill them",
            "inputs": {"zones": save(jobs(land_use, 1.2, pl.lit(True)), "jobs_up_everywhere_land_use")},
        },
        "recession": {
            "description": "a tenth of the workers lose their jobs, and every zone a tenth of its jobs",
            "inputs": {
                "zones": save(jobs(land_use, 1 - SHARE, pl.lit(True)), "recession_land_use"),
                "households": save(fewer_jobs, "recession_households"),
                "persons": save(laid_off, "recession_persons"),
            },
        },
        "homes_near_transit": {
            "description": "a tenth more households, all in the zones of the city centres, and a tenth more jobs everywhere",
            "inputs": {
                "zones": save(zones, "homes_near_transit_land_use"),
                "households": save(homes, "homes_near_transit_households"),
                "persons": save(people, "homes_near_transit_persons"),
            },
        },
        # how people live
        "telework": {
            "description": "fewer full-time workers travel to work on a day",
            "coefficients": {"cdap": {"coef_full_time_worker_asc[M]": 0.35}},
        },
        # all together, and far beyond what anyone would do
        "whole_package": {
            "description": "the downtown charge, free transit and the Geary line together",
            "skims": [*charged, {"times": free}],
            "inputs": {"transit_segments": rail},
        },
        "fuel_times_25": {
            "description": "driving costs 4.57 dollars a mile: far outside what the models were made for",
            "constants": {"costPerMile": 457.25},
        },
    }


def region_scale(work: Path) -> float:
    """How many households of the region each household of the project stands for."""
    project = yaml.safe_load((work / "project" / "project.yaml").read_text(encoding="utf-8"))
    return float(project["steps"]["aequilibrae.assign"]["with"]["scale"])


def write_charge(skims: Path, out: Path, inside: np.ndarray) -> None:
    """The bridge toll skims with CHARGE more on every drive from outside the zones `inside` to one of them. The models already read
    these for what a car pays on its way, and split them among the people in it. It depends on where a trip ends and not on its
    path, so the roads' own costs stay: a car that only passes through does not pay."""
    with h5py.File(skims) as f:
        n = f["data"]["DIST"].shape[0]
        at = np.zeros(n, bool)
        at[inside - 1] = True  # zones 1 to 1,475 in order
        names = [f"{c}_BTOLL__{p}" for c in CAR_TOLLS for p in CHARGED]
        tables = (
            (m, f["data"][m][:] + np.where(~at[:, None] & at[None, :], CHARGE, 0).astype("float32")) for m in names
        )
        write_omx(out, np.arange(1, n + 1), tables)


def bart_twice(segments: pl.DataFrame) -> pl.DataFrame:
    headways = [c for c in segments.columns if c.startswith("headway_")]
    return segments.with_columns(
        pl.when(pl.col("type") == "heavy_rail").then(pl.col(c) / 2).otherwise(pl.col(c)) for c in headways
    )


def geary(segments: pl.DataFrame) -> pl.DataFrame:
    """The 38R's own stops, as a light rail line on tracks of its own."""
    bus = segments.filter(pl.col("line").is_in(list(GEARY)))
    if bus["line"].n_unique() != len(GEARY):
        raise SystemExit(f"transit_segments.parquet lacks a line of {', '.join(GEARY)}")
    minutes = pl.col("minutes") * GEARY_MINUTES / pl.col("minutes").sum().over("line")
    every = {"EA": 10.0, "AM": 5.0, "MD": 5.0, "PM": 5.0, "EV": 10.0}
    line = bus.with_columns(
        pl.col("line").replace_strict(GEARY),
        minutes.alias("minutes"),
        pl.lit("light_rail").alias("type"),
        pl.lit(110, segments.schema["mode"]).alias("mode"),  # Muni Metro's
        pl.lit(None, segments.schema["road_link"]).alias("road_link"),
        pl.lit(0.0).alias("delay"),
        *(pl.lit(v).alias(f"headway_{p}") for p, v in every.items()),
    )
    return pl.concat([segments.filter(~pl.col("line").is_in(list(GEARY))), line]).with_columns(
        pl.int_range(1, pl.len() + 1, dtype=segments.schema["segment_id"]).alias("segment_id")
    )


def close_span(links: pl.DataFrame) -> pl.DataFrame:
    here = pl.any_horizontal((pl.col("from_node") == a) & (pl.col("to_node") == b) for a, b in EAST_SPAN)
    if links.filter(here).height != len(EAST_SPAN):
        raise SystemExit("the roads lack a link of the Bay Bridge's east span")
    return links.with_columns(pl.col(c) | here for c in links.columns if c.startswith("closed_"))


def widen(roads: pl.DataFrame, nodes: pl.DataFrame) -> pl.DataFrame:
    """One lane more on US 101's general lanes, north of San Jose and south of San Francisco."""
    north = roads.select(pl.col("A").replace_strict(nodes["N"], nodes["Y"])).to_series()
    freeway = pl.col("FT").is_in([1.0, 2.0]) & (pl.col("USE") == 1)
    here = (pl.col("ROUTENUM") == 101) & freeway & north.is_between(*US_101)
    return roads.with_columns(pl.when(here).then(pl.col("LANES") + 1).otherwise(pl.col("LANES")).alias("LANES"))


def jobs(land_use: pl.DataFrame, times: float, where: pl.Expr) -> pl.DataFrame:
    """`times` the jobs of every kind in the zones `where`. All jobs stay the sum of the kinds, as far as they were."""
    return land_use.with_columns(
        pl.when(where).then((pl.col(c) * times).round().cast(land_use.schema[c])).otherwise(pl.col(c)).alias(c)
        for c in JOBS
    )


def recession(households: pl.DataFrame, persons: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """SHARE of the full-time and part-time workers without a job: not employed, and non-workers. The households are the same."""
    luck = np.random.default_rng(SEED).random(persons.height)
    lost = persons.select((pl.col("ptype") <= 2) & (pl.Series(luck) < SHARE)).to_series()
    people = persons.with_columns(
        pl.when(lost).then(3).otherwise(pl.col("pemploy")).cast(persons.schema["pemploy"]).alias("pemploy"),
        pl.when(lost).then(4).otherwise(pl.col("ptype")).cast(persons.schema["ptype"]).alias("ptype"),
    )
    fewer = persons.filter(lost).group_by(pl.col("household_id").alias("HHID")).agg(pl.len().alias("lost"))
    homes = households.join(fewer, on="HHID", how="left", maintain_order="left")
    left = (pl.col("workers") - pl.col("lost").fill_null(0)).clip(0).cast(households.schema["workers"])
    return homes.with_columns(left.alias("workers")).drop("lost"), people


def growth(
    households: pl.DataFrame, persons: pl.DataFrame, land_use: pl.DataFrame, scale: float
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """SHARE more households, copies of the region's own at random, homes in the zones of city centres in proportion to those
    there now. The land use counts them, each for `scale` households, and has SHARE more jobs and places at schools."""
    luck = np.random.default_rng(SEED)
    n = round(households.height * SHARE)
    centres = land_use.filter(pl.col("area_type") <= 1, pl.col("TOTHH") > 0)
    weight = centres["TOTHH"].to_numpy() / centres["TOTHH"].sum()
    last_home, last_person = households["HHID"].max(), persons["PERID"].max()
    new = households[np.sort(luck.choice(households.height, n, replace=False))].with_columns(
        pl.Series("TAZ", luck.choice(centres["TAZ"].to_numpy(), n, p=weight)).cast(households.schema["TAZ"]),
        (pl.int_range(1, n + 1) + last_home).cast(households.schema["HHID"]).alias("new_id"),
    )
    people = (
        persons.join(
            new.select(pl.col("HHID").alias("household_id"), "new_id"), on="household_id", maintain_order="left"
        )
        .with_columns(
            pl.col("new_id").alias("household_id"),
            (pl.int_range(1, pl.len() + 1) + last_person).cast(persons.schema["PERID"]).alias("PERID"),
        )
        .drop("new_id")
    )
    new = new.with_columns(pl.col("new_id").alias("HHID")).drop("new_id")
    lived = people.join(new.select("HHID", "TAZ"), left_on="household_id", right_on="HHID")
    more = (
        new.group_by("TAZ")
        .agg(pl.len().alias("homes"))
        .join(
            lived.group_by("TAZ").agg(pl.len().alias("people"), pl.col("age").is_between(5, 19).sum().alias("young")),
            on="TAZ",
        )
    )
    zones = jobs(land_use, 1 + SHARE, pl.lit(True)).join(more, on="TAZ", how="left", maintain_order="left")
    for column, extra in {"TOTHH": "homes", "TOTPOP": "people", "AGE0519": "young"}.items():
        added = (pl.col(extra).fill_null(0) * scale).round().cast(land_use.schema[column])
        zones = zones.with_columns((pl.col(column) + added).alias(column))
    schools = ("HSENROLL", "COLLFTE", "COLLPTE")
    zones = zones.with_columns(pl.col(c) * (1 + SHARE) for c in schools).drop("homes", "people", "young")
    return pl.concat([households, new]), pl.concat([persons, people]), zones


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("work", type=Path, help="the folder that build.py built in")
    work = cli.parse_args().work.resolve()
    folder = work / "project" / "scenarios"
    if not (work / "project" / "project.yaml").exists():
        raise SystemExit(f"{work / 'project'}: no project there; build it with examples/mtc/loop-region/build.py")
    folder.mkdir(exist_ok=True)
    made = scenarios(work)
    for name, changes in made.items():
        text = yaml.safe_dump(changes, sort_keys=False, width=120)
        (folder / f"{name}.yaml").write_text(
            f"# made by examples/mtc/loop-region/policies.py\n{text}", encoding="utf-8"
        )
    print(f"{len(made)} scenarios in {folder}: {', '.join(made)}")


if __name__ == "__main__":
    main()
