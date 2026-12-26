"""Make the example's data from the public files, and estimate its models again.

    uv run --extra aequilibrae --with access-parser --with rdata --with fastexcel python examples/brisbane/build.py [--work FOLDER] [--estimate]

The first run downloads 420 MB into WORK/data and takes about 7 minutes. It makes, in this order: the zones, the network, the travel
times, the synthetic people, and the survey's tables. They go to `project/inputs/` and `survey/inputs/`, which git does not keep. The
survey of 2025 and 2026 is the base year: it goes to WORK/base_year, and no model is estimated on it.

`sources.csv` holds every file's address and checksum, and where our copy is of a file that its publisher will replace. When a file
is another one, the build stops and names it; `--copies` says where the right ones are (a folder or a web address), `--new FILE` takes
today's instead.

`--estimate` fits every model from its starting values in the order they need each other, in a copy of the project under WORK, and
says how far the result is from the values in `project/coefficients/`. About 6 minutes."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import jobs
import network
import numpy as np
import pandas as pd
import polars as pl
import population
import skims
import sources
import stops
import survey
import zones

HERE = Path(__file__).resolve().parent
SCHOOL_DAY = "20270203"  # the Wednesday whose timetable is used
# Which estimations may run side by side. The second round reads how easy each place is to reach, which the fit of `modes` says
ROUNDS = (
    (("long_term",),),  # alone, as the first to read the travel times packs them
    (("modes",), ("days", "times", "stops")),
    (("destinations", "work_times"), ("trips",)),
)


def outlines(rda: Path) -> gpd.GeoDataFrame:
    """Queensland's SA1s, out of the R data file they are published in."""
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
    return gpd.GeoDataFrame(table[table["state_name_2021"].astype(str) == "Queensland"], geometry="geometry", crs=7844)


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
    zone, area, outline = zones.make(
        outlines(files["areas"][0]), councils(files["survey"][0]), files["places"][0], files["residents"][0]
    )
    zone = jobs.make(zone, jobs.commutes(files["commutes"][0]), jobs.council(files["jobs"][0]))
    zone.write_parquet(project / "zones.parquet")
    outline.to_parquet(work / "network/outlines.parquet")
    say(f"{len(zone):,} zones")

    streets = network.segments(files["roads"][0])
    cut, nodes = network.pieces(streets)
    links = network.roads(streets, cut, nodes, zone)
    rides, halts = network.timetable(files["timetable"][0], SCHOOL_DAY)
    rides, walks = network.transit(cut, nodes, zone, rides, halts)
    tables = {"links": links, "transit_segments": rides, "walk_links": walks, "nodes": nodes}
    for name, table in tables.items():
        table.to_parquet(work / "network" / f"{name}.parquet")
    say(f"{len(links):,} road links and {rides['line'].nunique():,} transit lines")

    read = lambda name: pl.read_parquet(work / "network" / f"{name}.parquet")
    skims.make(zone, read("links"), read("transit_segments"), read("walk_links"), project / "skims.omx")
    say("travel times")

    alternatives = HERE / "project/packages/activitysim/models/non_mandatory_tour_frequency_alternatives.csv"
    made = survey.write(survey.pool(files["survey"][0].parent), area, alternatives)
    homes, people = population.make(zone, area, made["households"], made["persons"], population.ages(files["ages"][0]))
    homes.write_parquet(project / "households.parquet")
    people.write_parquet(project / "persons.parquet")
    say(f"a synthetic population of {len(people):,} people in {len(homes):,} households")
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
            for name, table in stops.tables(people, tours, part["trips"]).items():
                table.write_csv(project / f"{name}.csv")
        say(f"{len(homes):,} households, {len(people):,} people and {len(tours):,} tours in {folder}")


def same_file(old: str, new: str) -> None:
    """The file under another name, or a copy of it on another disk."""
    try:
        os.link(old, new)
    except OSError:
        shutil.copy2(old, new)


def estimate(work: Path, say) -> None:
    """Every estimation again from the starting values, and how far the result is from the project's, when it has one."""
    copy = work / "estimate"
    shutil.rmtree(copy, ignore_errors=True)
    leave = shutil.ignore_patterns("runs", "scenarios", "coefficients", "inputs", "skims")
    for name in ("project", "survey"):
        shutil.copytree(HERE / name, copy / name, ignore=leave)
        shutil.copytree(HERE / name / "inputs", copy / name / "inputs", copy_function=same_file)
    settings = copy / "project/project.yaml"
    text = re.sub(
        r"^coefficients:\n(  .*\n)+", "", settings.read_text(encoding="utf-8"), flags=re.M
    )  # the fitted values
    settings.write_text(text, encoding="utf-8")

    def fit(names: tuple[str, ...], *last: str) -> None:
        for name in names:
            command = [sys.executable, "-m", "choicegraph", "estimate", name, str(copy / "project"), *last]
            done = subprocess.run(command, capture_output=True, text=True)
            if done.returncode:
                raise SystemExit(f"{name}: {done.stdout[-2000:]}{done.stderr[-2000:]}")
            if not last:
                say(f"estimated {name}")

    for sides in ROUNDS:
        with ThreadPoolExecutor(len(sides)) as pool:
            list(pool.map(fit, sides))
        fit(sum(sides, ()), "--accept")
    far = []
    for path in sorted((copy / "project/coefficients").glob("*.csv")):
        if not (HERE / "project/coefficients" / path.name).exists():
            continue
        key = ["name", "index"]
        ours, new = (
            pl.read_csv(p, schema_overrides={"index": pl.String})
            for p in (HERE / "project/coefficients" / path.name, path)
        )
        both = ours.join(new, on=key, how="full", coalesce=True, nulls_equal=True, suffix="_new")
        off = both.select((pl.col("value") - pl.col("value_new")).abs().fill_null(float("inf")).max()).item()
        far.append((path.stem, len(both), off))
    print("\nThe largest difference from project/coefficients/, by model:")
    for name, n, off in far:
        print(f"  {name:32} {n:4} coefficients  {off:.2g}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--work", type=Path, default=HERE / "work", help="where downloads and what is made on the way go"
    )
    parser.add_argument("--copies", help="a folder or web address with copies of the files that publishers replace")
    parser.add_argument("--new", action="append", default=[], metavar="FILE", help="take this file as it is today")
    parser.add_argument("--estimate", action="store_true", help="estimate every model again as well")
    parser.add_argument("--only-estimate", action="store_true", help="the data are there: only estimate")
    args = parser.parse_args()
    began = time.time()
    say = lambda text: print(f"{time.time() - began:5.0f} s  {text}", flush=True)
    if not args.only_estimate:
        data(args.work, sources.get(args.work / "data", args.copies, tuple(args.new)), say)
    if args.estimate or args.only_estimate:
        estimate(args.work, say)


if __name__ == "__main__":
    main()
