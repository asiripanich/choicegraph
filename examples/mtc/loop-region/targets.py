"""Give a project the targets its models are calibrated to: MTC's for 2015, scaled to one of its runs.

    choicegraph run WORK/project --name before
    uv run --with openpyxl python examples/mtc/loop-region/targets.py WORK/project before --cache WORK/cache
    choicegraph calibrate places WORK/project

The project is one that build.py made with --calibrated. This writes a CSV file for each target, and names it in the project's
summaries.yaml, so that every run after it is set beside them. The targets are those that the Metropolitan Transportation
Commission calibrated Travel Model One to: the American Community Survey of 2011 to 2015 for where people work, the 2012
California Household Travel Survey for the way to school and the modes, and the operators' on-board surveys for transit.
They are in workbooks of its repository, which states no licence, so they are downloaded from a fixed commit and checked, and
never copied into this one.

A run is read for its totals, since the constants that are calibrated decide how tours are made and not how many there are:

- the census gives the pattern of the commutes, and the run how many workers live and work in each part of the region;
- transit riders are counted, so their number stays as it is, and the other modes share the rest of the run's tours in the
  survey's proportions. That is MTC's own rule.

A run with the loop is read for its roads and transit too: the times it settled on join the project's skims, for the
calibrations, which run no loop, to choose by. (The loop itself starts from empty roads, whatever they are.) So run this on a
run of the whole loop first, and again on the run that `places` made, before `tours`.
"""

import argparse
import itertools
import math
import sys
from pathlib import Path

import polars as pl
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "benchmarks" / "aequilibrae"))
from compare_shares import MTC, read_sheet, workers_by_county
from network import fetch

SHA256 = {
    "calibration/workbook_templates/01_UsualWorkAndSchoolLocation_blank.xlsx": "e6494eb03a5ef7c424ce93c12e814a270f0b733a137efb1f8c5cc3ded6d64509",
    "calibration/workbook_templates/11_TourModeChoice_blank.xlsx": "1cab55ad290885ed6b255f996b6520ddc4189b9b04f2b0d4371ec4b5d7b52884",
    "calibration/workbook_templates/15_TripModeChoice_blank.xlsx": "687865b28b452c0b3fb2fdf32ca909cb0d3f57ec552e4f0e5e8824bf486bab17",
}
AREAS = ("san_francisco", "san_mateo", "santa_clara", "east_bay", "east_bay", *["north_bay"] * 4)  # of counties 1 to 9
# MTC's names, and those of calibrated/entities.yaml
PURPOSES = {
    "Work": "work",
    "University": "university",
    "School": "school",
    "Individual Maintenance": "maintenance",
    "Individual Discretionary": "discretionary",
    "Individual At-Work": "at work",
    "Joint": "joint",
}
CARS = ("none", "fewer than workers", "enough")
BY_CARS = ("work", "maintenance", "discretionary")  # for the other purposes the survey has few of the first two
RIDE_HAIL, TRANSIT = ("Taxi", "TNC-Single", "TNC-Shared"), ("Walk-Transit", "Drive-Transit")
MODES = {
    "Drive Alone": "drive alone",
    "SR2": "shared ride, 2",
    "SR3+": "shared ride, 3 or more",
    "Walk": "walk",
    "Bike": "bike",
    "Walk-Transit": "walk to transit",
    "Drive-Transit": "drive to transit",
    **dict.fromkeys(RIDE_HAIL, "ride hail"),
}
KINDS = {
    "Local": "local bus",
    **dict.fromkeys(("LRT-Walk", "LRT-Drive", "Ferry-Walk", "Ferry-Drive"), "light rail and ferry"),
    "Express Bus": "express bus",
    "Heavy Rail": "BART",
    "Commuter Rail": "commuter rail",
}
ALONE = ("work", "school", "university")  # the purposes whose riders are told apart by the kind of transit
CALIBRATED_TOURS = ("SR2", "SR3+", "Walk-Transit")  # the modes of the tours whose trips are calibrated
CALIBRATED_TRIPS = ("work", "school", "maintenance", "discretionary")  # and their purposes

Table = dict[tuple[str, ...], float]


def blocks(rows: list[tuple], last: str) -> dict[str, list[tuple]]:
    """The tables of a sheet, one under another, each from the name of its purpose down to its row `last`."""
    found = {}
    for i, row in enumerate(rows):
        if row and row[0] in PURPOSES:
            found[PURPOSES[row[0]]] = list(itertools.takewhile(lambda r: r[0] != last, rows[i:]))
    if not set(found) >= set(PURPOSES.values()) - {"joint"}:  # the table of the kinds of transit leaves these out
        raise SystemExit("MTC's targets have another layout than this script expects")
    return found


def group(purpose: str, cars: str) -> tuple[str, str]:
    return purpose, cars if purpose in BY_CARS else "any"


def mode(purpose: str, name: str) -> str:
    """Our name of one of MTC's modes, of a tour or a trip. The riders in a car to school are taken together: most are with a
    parent, whose choice it is."""
    return "shared ride" if purpose == "school" and name in ("SR2", "SR3+") else MODES.get(name, "transit")


def add(table: Table, key: tuple[str, ...], value: object) -> None:
    table[key] = table.get(key, 0.0) + float(value or 0)  # type: ignore[arg-type]


def tours_by_mode(rows: list[tuple]) -> Table:
    """Tours a day by purpose, cars and mode."""
    out: Table = {}
    for purpose, table in blocks(rows, "Total").items():
        for row in table:
            if row[0] in MODES:
                for cars, tours in zip(CARS, row[1:4]):
                    add(out, (*group(purpose, cars), mode(purpose, row[0])), tours)
    return out


def tours_by_kind(rows: list[tuple]) -> Table:
    """Transit tours a day by the riders' purpose and the kind of transit."""
    out: Table = {}
    for purpose, table in blocks(rows, "Total").items():
        for row in table:
            if row[0] in KINDS:
                add(
                    out, (purpose if purpose in ALONE else "other", KINDS[row[0]]), sum(float(v or 0) for v in row[1:4])
                )
    return out


def surveyed(rows: list[tuple]) -> Table:
    """Tours in the household survey, by purpose and cars: how much its shares can say."""
    out: Table = {}
    for i, row in enumerate(rows):
        title = str(row[1] or "") if len(row) > 1 else ""
        name, found, _ = title.partition(" Tours By Tour Mode")
        if found:  # this sheet has two tables of joint tours, and at-work ones without "Individual"
            purpose = PURPOSES.get(name) or ("joint" if name.startswith("Joint") else PURPOSES[f"Individual {name}"])
            total = next(r for r in rows[i:] if r[1] == "Total")
            for cars, tours in zip(CARS, total[2:5]):
                add(out, group(purpose, cars), tours)
    return out


def trips_by_mode(rows: list[tuple]) -> Table:
    """Trips a day by the tour's purpose and mode, and the trip's mode."""
    out: Table = {}
    for purpose, table in blocks(rows, "All Trip Modes").items():
        if purpose not in CALIBRATED_TRIPS:
            continue
        head = next(i for i, row in enumerate(table) if row[0] == "Trip Mode")
        for row in table[head + 1 :]:
            for tour in CALIBRATED_TOURS:
                trips = row[table[head].index(tour)]
                add(out, (purpose, mode(purpose, tour), mode(purpose, row[0])), trips)
    return out


def balanced(pattern: Table, run: Table) -> Table:
    """The pattern of the commutes, with as many workers from each area and to each as in the run."""
    out = dict(pattern)
    for _ in range(100):
        for side in (0, 1):
            wanted, have = {}, {}
            for table, sums in ((run, wanted), (out, have)):
                for key, n in table.items():
                    sums[key[side]] = sums.get(key[side], 0.0) + n
            out = {key: n * wanted[key[side]] / have[key[side]] for key, n in out.items()}
    return out


def mode_shares(observed: Table, samples: Table, run: Table) -> list[tuple]:
    """The targets of the tour modes: riders as counted, and the other modes in proportion for the rest of the run's tours,
    each with the tolerance that the survey's size allows (95 times in 100) and a tighter one for transit."""
    transit = [MODES[m] for m in TRANSIT]
    out = []
    for key, tours in run.items():
        purpose = key[0]
        mine = {way: n for (*of, way), n in observed.items() if tuple(of) == key}
        riders = sum(mine.get(m, 0.0) for m in transit)
        others = sum(mine.values()) - riders
        if riders > 0.9 * tours:
            raise SystemExit(
                f"{key}: {riders:,.0f} transit tours were counted and the run has {tours:,.0f} tours in all"
            )
        for way, n in mine.items():
            if way in transit:
                share = n / tours
                tolerance = max(0.005, 0.05 * share)
            else:
                share = n / others * (1 - riders / tours)
                of = samples[key]
                tolerance = min(0.15, max(0.01, 1.96 * math.sqrt(max(share, 1 / of) * (1 - share) / of)))
                if purpose == "joint":  # the survey tells them by the people in one car, and so has none on foot
                    tolerance = 0.05
            # 0 is no target where no car is at hand, nor for the ways that the survey can't see
            if n or (purpose != "joint" and way not in ("drive alone", "drive to transit")):
                counted_riders = way in transit  # by the operators, so the survey's size says nothing of them
                out.append((*key, way, share, round(tolerance, 4), None if counted_riders else int(samples[key])))
    return out


def shares(table: Table) -> list[tuple]:
    """Each value's share of its group, of the rows with the same key but its last part; none for a value that no one has."""
    of: Table = {}
    for key, n in table.items():
        add(of, key[:-1], n)
    return [(*key, n / of[key[:-1]]) for key, n in table.items() if n]


def counted(run: Path, name: str, scale: float) -> pl.DataFrame:
    """A summary of the run, its counts scaled to every household."""
    file = run / "outputs" / "activitysim" / "summaries" / f"{name}.csv"
    if not file.exists():
        raise SystemExit(f"no {file}: is the project made with build.py --calibrated, and the run finished?")
    return pl.read_csv(file).with_columns(pl.col("count") * scale)


def read_settled_times(project: Path, run: Path) -> None:
    """Lay the newest skims of the run's loop, if it had one, over the project's, in place of another run's."""
    versions = sorted((run / "state" / "skims").glob("iter_*"))
    if versions:
        file = project / "project.yaml"
        top = yaml.safe_load(file.read_text(encoding="utf-8"))
        own = [s for s in top.get("skims", ["skims.omx"]) if not Path(s).name.startswith("iter_")]
        top["skims"] = [*own, versions[-1].resolve().as_posix()]
        file.write_text(yaml.safe_dump(top, sort_keys=False), encoding="utf-8")
        print(f"the calibrations read the road and transit times that {run.name} settled on")


def main(project: Path, run: Path, cache: Path) -> None:
    books = fetch(cache, MTC, SHA256)
    places, tours, trips = books.values()
    scale = float(
        yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))["steps"]["aequilibrae.assign"]["with"][
            "scale"
        ]
    )

    census: Table = {}
    for (home, work), workers in workers_by_county(read_sheet(places, "CountyFlows")).items():
        add(census, (AREAS[home - 1], AREAS[work - 1]), workers)
    commuters = counted(run, "commutes", scale).select("home_area", "work_area", "count")
    lengths = {row[0]: row for row in read_sheet(places, "CHTS AvgTripLen")}
    if lengths["District"][2:4] != ("Univ", "Schl"):
        raise SystemExit("MTC's trip lengths have another layout than this script expects")
    made: Table = {}
    for purpose, cars, n in counted(run, "tour_modes", scale).select("mtc_purpose", "mtc_cars", "count").iter_rows():
        add(made, (purpose, cars), n)
    observed = tours_by_mode(read_sheet(tours, "calibration_simplemodes"))
    samples = surveyed(read_sheet(tours, "targets"))

    acs, chts = "American Community Survey 2011-2015", "California Household Travel Survey 2012"
    boards = f"{chts} and the operators' on-board surveys, as MTC joined them"
    written = {
        "commutes": (["home_area", "work_area", "target"], shares(balanced(census, {(h, w): n for h, w, n in commuters.iter_rows()})), 0.01, acs),
        "distance_to_school": (["studies_at", "target"], [("university", lengths["Total"][2]), ("school", lengths["Total"][3])], 0.3, chts),
        "tour_modes": (["mtc_purpose", "mtc_cars", "mtc_mode", "target", "tolerance", "n"], mode_shares(observed, samples, made), 0.01, boards),
        "kinds_of_transit": (["mtc_riders", "mtc_transit", "target"], shares(tours_by_kind(read_sheet(tours, "calibration_trnsubmodes"))), 0.02, boards),
        "trip_modes": (["mtc_purpose", "mtc_tour_mode", "mtc_mode", "target"], shares(trips_by_mode(read_sheet(trips, "calibration"))), 0.02, boards),
    }  # fmt: skip
    models = project / "packages" / "activitysim" / "models"
    (models / "targets").mkdir(exist_ok=True)
    named = {}
    for name, (columns, rows, tolerance, source) in written.items():
        table = pl.DataFrame(rows, schema=columns, orient="row")
        # rounded down, so that the shares of a group never add to more than 1
        table.with_columns(((pl.col("target") * 1e5).floor() / 1e5).round(5)).write_csv(
            models / "targets" / f"{name}.csv"
        )
        named[name] = {"file": f"targets/{name}.csv", "tolerance": tolerance, "source": source}
    declared = yaml.safe_load((models / "summaries.yaml").read_text(encoding="utf-8"))
    (models / "summaries.yaml").write_text(
        yaml.safe_dump(declared | {"targets": named}, sort_keys=False, width=120), encoding="utf-8"
    )
    print(f"{sum(len(rows) for _, rows, *_ in written.values())} targets in {models / 'targets'}, scaled to {run.name}")
    read_settled_times(project, run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path, help="a project of build.py --calibrated")
    parser.add_argument("run", help="the run whose totals the targets are scaled to: its name, or its folder")
    parser.add_argument("--cache", type=Path, required=True, help="where the downloads go and stay")
    args = parser.parse_args()
    main(args.project, args.project / "runs" / args.run, args.cache)
