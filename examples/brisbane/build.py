"""Make the example's data from the public files, and estimate its models again.

    uv run --extra aequilibrae --with access-parser --with rdata --with fastexcel python examples/brisbane/build.py [--work FOLDER] [--estimate] [--calibrate]

The first run downloads 430 MB into WORK/data and takes about 10 minutes. It makes, in this order: the zones, the network, the travel
times, the people of the region, and the survey's tables. They go to `project/inputs/` and `survey/inputs/`, which git does not keep. The
survey of 2025 and 2026 is the base year: it goes to WORK/base_year, and no model is estimated on it.

`sources.csv` holds every file's address and checksum. When a publisher has replaced a file, the build warns and goes on with the newest,
so the numbers differ a little from ours. `--copies` says where older files are that you kept: a folder or a web address.

`--estimate` fits every model from its starting values in the order they need each other, in a copy of the project under WORK, and
says how far the result is from the values in `project/coefficients/`. About 8 minutes. `--calibrate` does the same with the
calibrations and `calibrated/coefficients/`, from the values in `project/`. About 65 minutes."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import census
import geopandas as gpd
import jobs
import loaded_roads
import network
import numpy as np
import pandas as pd
import polars as pl
import population
import skims
import sources
import stop_purposes
import survey
import targets
import traffic
import traffic_lights
import yaml
import zones

from choicegraph.chat.shared_surveys import BRISBANE, MARK
from choicegraph.engine import load_coefficients

HERE = Path(__file__).resolve().parent
SCHOOL_DAY = "20270203"  # the Wednesday whose timetable is used, or a like one when a newer timetable does not have it
# Which estimations may run side by side. The last round reads how easy each place is to reach, which the fit of `modes` says
ROUNDS = (
    (("long_term",),),  # alone, as the first to read the travel times packs them
    (("modes",), ("days", "times", "stops")),
    (("destinations", "work_times"), ("trips", "rides")),
)
# The calibrations, each from what the one before it found, and on how many households. `day` and `hours` try many numbers on models
# that are slow to choose again, so they take fewer
LOOP_HOUSEHOLDS = 100_000  # the roads' times barely move with more
STAGES = {"homes": 100_000, "rides": 100_000, "day": 20_000, "hours": 20_000, "tours": 100_000, "trips": 100_000}


def outlines(rda: Path) -> gpd.GeoDataFrame:
    """The SA1s of Queensland and New South Wales, out of the R data file they are published in."""
    import rdata
    from shapely.geometry import MultiPolygon, Polygon

    shapes = lambda rows, _=None: [MultiPolygon([Polygon(p[0], p[1:]) for p in s]) if len(s) else None for s in rows]
    column = lambda v: pd.Series(list(v) if isinstance(v, list) else np.asarray(v))
    as_is = lambda x, _: x
    known = {**rdata.conversion.DEFAULT_CLASS_MAP, "sfc_MULTIPOLYGON": shapes, "sfc_GEOMETRY": shapes, "sfc": shapes, "XY": as_is,
             "MULTIPOLYGON": as_is, "sfg": as_is, "sf": lambda t, _: pd.DataFrame({k: column(v) for k, v in t.items()})}  # fmt: skip
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # classes of R that this file names and does not need
        table = next(iter(rdata.conversion.convert(rdata.parser.parse_file(rda), known).values()))
    near = table["state_name_2021"].astype(str).isin(["Queensland", "New South Wales"])
    return gpd.GeoDataFrame(table[near], geometry="geometry", crs=7844)


def councils(book: Path) -> pd.DataFrame:
    """The survey's own list of areas, which says each one's council."""
    from access_parser import AccessParser

    areas = AccessParser(str(book)).parse_table("R_ASGS_2021")
    return pd.DataFrame({k: areas[k] for k in ("Sa1_code21", "LGA")})


def data(work: Path, files: dict[str, list[Path]], say) -> None:
    """Everything the projects read."""
    project, answers, kept = HERE / "project/inputs", HERE / "survey/inputs", work / "base_year"
    for folder in (project, answers, kept, work / "network"):
        folder.mkdir(parents=True, exist_ok=True)
    areas = outlines(files["areas"][0])
    zone, area, outline = zones.make(areas, councils(files["survey"][0]), files["places"][0], files["residents"][0])
    zone = jobs.make(zone, jobs.commutes(files["commutes"][0]), jobs.council(files["jobs"][0]))
    zone.write_parquet(project / "zones.parquet")
    zone.select("zone_id", "suburb", primary=pl.lit(0), high=pl.lit(0)).write_csv(project / "school_times.csv")
    outline.to_parquet(work / "network/outlines.parquet")
    zones.to_map(outline, project / "zones.geojson")
    say(f"{len(zone):,} zones")

    streets = network.segments(files["roads"][0])
    cut, nodes = network.pieces(streets)
    links = network.roads(streets, cut, nodes, zone)
    lit = traffic_lights.points(files["lights"][0])
    links = traffic_lights.add(pl.from_pandas(links), pl.from_pandas(nodes), lit)
    day = network.school_day(files["timetable"][0], SCHOOL_DAY)
    rides, halts = network.timetable(files["timetable"][0], day)
    rides, walks = network.transit(cut, nodes, zone, rides, halts)
    tables = {"links": links, "transit_segments": rides, "walk_links": walks, "nodes": nodes}
    for name, table in tables.items():
        pl.DataFrame(table).write_parquet(
            (project if name in ("transit_segments", "walk_links") else work / "network") / f"{name}.parquet"
        )
    say(f"{len(links):,} road links and {rides['line'].nunique():,} transit lines on {day}")

    read = lambda name: pl.read_parquet(work / "network" / f"{name}.parquet")
    carry, part_of = loaded_roads.make(read("links"), read("nodes"), zone, outline)
    carry.write_parquet(project / "road_links.parquet")
    part_of.write_parquet(work / "network/part_of.parquet")
    bends = traffic_lights.turns(carry, read("links"), part_of, read("nodes"), lit)
    bends.write_parquet(project / "road_turns.parquet")
    say(f"{len(carry):,} links that the traffic of a run goes on, and {len(bends):,} turns at lights that take longer")
    ride, walk = (pl.read_parquet(project / f"{name}.parquet") for name in ("transit_segments", "walk_links"))
    skims.make(zone, carry, bends, ride, walk, project / "skims.omx")
    say("travel times")

    alternatives = HERE / "project/packages/activitysim/models/non_mandatory_tour_frequency_alternatives.csv"
    made = survey.write(survey.pool(files["survey"][0].parent), area, alternatives)
    asked = made["persons"].join(made["households"].filter(pl.col("weight") > 0), on="household_id")
    students = asked.select(pl.col("weight").filter(pl.col("ptype") == 3).sum() / pl.col("weight").sum()).item()
    counted = census.counts(files["census"], area)
    counted.write_parquet(work / "census.parquet")  # for targets.py and check.py
    known = census.now(zone, counted, census.ages(files["ages"][0]), students)
    homes, people = population.make(zone, area, made["households"], made["persons"], known)
    in_each = np.bincount(homes["home_zone_id"].to_numpy(), minlength=len(zone) + 1)[1:].astype(float)
    homes.write_parquet(project / "households.parquet")
    people.write_parquet(project / "persons.parquet")
    say(f"{len(people):,} people in {len(homes):,} households, which add up to the census of each zone")
    newest = made["households"].filter("base_year").select("household_id")
    for folder, how in ((answers, "anti"), (kept, "semi")):
        homes = made["households"].join(newest, on="household_id", how=how, maintain_order="left")
        people = made["persons"].join(homes, on="household_id", how="semi", maintain_order="left")
        tours = made["tours"].join(people, on="person_id", how="semi", maintain_order="left")
        part = {"households": homes, "persons": people, "tours": tours}
        for name in ("trips", "joint_tour_participants"):
            part[name] = made[name].join(tours, on="tour_id", how="semi", maintain_order="left")
        for name, table in part.items():
            table.write_parquet(folder / f"{name}.parquet")
        if folder == answers:
            mark_open(folder, list(part))
            shares = stop_purposes.tables(people, tours, part["trips"]) | {"siblings": survey.one_school(people)}
            shares["bell"] = survey.bell(people, tours, part["trips"])
            for name, table in shares.items():
                table.write_csv(project / f"{name}.csv")
            others = areas, files["residents"][0], project / "skims.omx", project / "other_traffic.omx"
            traffic.make(zone, in_each, part, *others)
        say(f"{len(homes):,} households, {len(people):,} people and {len(tours):,} tours in {folder}")


def mark_open(folder: Path, tables: list[str]) -> None:
    """Note beside the survey's tables that they may be passed on, so that an AI chat may see their records (choicegraph.chat.shared_surveys)."""
    sums = {f"{name}.parquet": hashlib.sha256((folder / f"{name}.parquet").read_bytes()).hexdigest() for name in tables}
    said = {"credit": BRISBANE.credit, "asks": BRISBANE.asks, "tables": sums}
    (folder / MARK).write_text(yaml.safe_dump(said, sort_keys=False, width=110), encoding="utf-8")


def same_file(old: str, new: str) -> None:
    """The file under another name, or a copy of it on another disk."""
    try:
        os.link(old, new)
    except OSError:
        shutil.copy2(old, new)


def copy_of(folders: tuple[str, ...], to: Path, start_over: str) -> None:
    """Our projects under another folder, where the one that is to `start_over` has none of the values found for it."""
    shutil.rmtree(to, ignore_errors=True)
    leave = shutil.ignore_patterns("runs", "scenarios", "inputs", "skims")
    for name in folders:
        shutil.copytree(HERE / name, to / name, ignore=leave)
        shutil.copytree(HERE / name / "inputs", to / name / "inputs", copy_function=same_file)
    shutil.rmtree(to / start_over / "coefficients", ignore_errors=True)
    settings = to / start_over / "project.yaml"
    text = re.sub(r"^coefficients:\n(  .*\n)+", "", settings.read_text(encoding="utf-8"), flags=re.M)
    settings.write_text(text, encoding="utf-8")


def choicegraph(*words: str) -> None:
    done = subprocess.run([sys.executable, "-m", "choicegraph", *words], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{' '.join(words)}: {done.stdout[-2000:]}{done.stderr[-2000:]}")


def values(path: Path) -> pl.DataFrame:
    """A coefficients file as name, index and value: the alternative is the last of the index, whichever way the file has it."""
    index = pl.concat_str("index", "alt", separator="/").str.strip_chars("/")
    return load_coefficients(path).select("name", index.alias("index"), "value")


def compared(ours: Path, new: Path) -> None:
    """How far our values are from those in the files of `new`, by model."""
    print(f"\nThe largest difference from {ours.relative_to(HERE)}/, by model:")
    for path in sorted(ours.glob("*.csv")):
        if not (new / path.name).exists():
            print(f"  {path.stem:32} not moved")
            continue
        both = values(path).join(values(new / path.name), on=["name", "index"], how="left", suffix="_new")
        off = both.select((pl.col("value") - pl.col("value_new")).abs().fill_null(float("inf")).max()).item()
        print(f"  {path.stem:32} {len(both):4} coefficients  {off:.2g}")


def estimate(work: Path, say) -> None:
    """Every estimation again from the starting values, and how far the result is from the project's, when it has one."""
    copy = work / "estimate"
    copy_of(("project", "survey"), copy, start_over="project")

    def fit(names: tuple[str, ...], *last: str) -> None:
        for name in names:
            choicegraph("estimate", name, str(copy / "project"), *last)
            if not last:
                say(f"estimated {name}")

    for sides in ROUNDS:
        with ThreadPoolExecutor(len(sides)) as pool:
            list(pool.map(fit, sides))
        fit(sum(sides, ()), "--accept")
    compared(HERE / "project/coefficients", copy / "project/packages/activitysim/models")  # accepted: over the start


def settle(project: Path) -> None:
    """Run the loop between the models and the roads, and have the calibrations read the times by car that it ends on."""
    choicegraph("run", str(project), "--name", "roads", "--sample", str(LOOP_HOUSEHOLDS))
    times = max((project / "runs/roads/state/skims").glob("iter_*"))
    settings = project / "project.yaml"
    text = settings.read_text(encoding="utf-8")
    text = re.sub(r"^(skims: \[.*?)\]", rf"\1, ../runs/roads/state/skims/{times.name}]", text, count=1, flags=re.M)
    settings.write_text(text, encoding="utf-8")


def calibrate(work: Path, say) -> None:
    """Every calibration again from the estimated values, one after another, and how far the result is from ours."""
    targets.write(work, HERE)
    copy = work / "calibrate"
    copy_of(("project", "calibrated"), copy, start_over="calibrated")
    settle(copy / "calibrated")
    say("the models' own cars make the times on the roads")
    for name, households in STAGES.items():
        choicegraph("calibrate", name, str(copy / "calibrated"), "--sample", str(households))
        choicegraph("calibrate", name, str(copy / "calibrated"), "--accept")
        say(f"calibrated {name}")
    compared(HERE / "calibrated/coefficients", copy / "calibrated/coefficients")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--work", type=Path, default=HERE / "work", help="where downloads and what is made on the way go"
    )
    parser.add_argument("--copies", help="a folder or web address with files that you kept, to look in first")
    parser.add_argument("--estimate", action="store_true", help="estimate every model again as well")
    parser.add_argument("--calibrate", action="store_true", help="calibrate the models again as well")
    parser.add_argument("--no-data", action="store_true", help="the data are there: leave them as they are")
    args = parser.parse_args()
    began = time.time()
    say = lambda text: print(f"{time.time() - began:5.0f} s  {text}", flush=True)
    others: list[str] = []
    if not args.no_data:
        files, others = sources.get(args.work / "data", args.copies)
        if others:
            print(sources.warning(others), flush=True)
        data(args.work, files, say)
    if args.estimate:
        estimate(args.work, say)
    if args.calibrate:
        calibrate(args.work, say)
    if others:
        print(f"\n{sources.warning(others)}")


if __name__ == "__main__":
    main()
