"""Saved runs beside what was observed on the Bay Area's transit and in its travel surveys, for 2015, as Markdown tables.

    uv run --with openpyxl python benchmarks/aequilibrae/compare_shares.py CACHE_DIR RUN [RUN ...] [--charts OUT_DIR]

RUN is a run's folder. `--charts` also draws each table, as OUT_DIR/trips-by-mode.svg, transit-trips.svg, boardings.svg and
commuters.svg, with a bar for each run. The first table has the trips by mode (outputs/activitysim/final_trips.parquet) beside the
targets that MTC calibrated Travel Model One to, made from the 2012 California Household Travel Survey and the operators' on-board
surveys. The last has where people work beside the American Community Survey of 2011 to 2015, from MTC's workbook. For a run that
put riders on the lines (`examples/mtc/loop-region/build.py --transit`) there are two more: the transit trips of a weekday beside the
on-board surveys, and the boardings by operator beside the operators' own counts of 2015, as MTC gathered them to weigh its surveys.
The run's boardings leave out the riders who drive to a station, whom it doesn't put on the lines yet; the transit trips have them
in a row of their own. The files are downloaded from fixed commits and checked. Those repositories state no licence, so nothing of
them is copied into this one.
"""

import argparse
import itertools
from pathlib import Path

import polars as pl
import yaml
from count_charts import bars
from network import fetch

MTC = (
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities"
)
MTC_SHA256 = {
    "calibration/workbook_templates/01_UsualWorkAndSchoolLocation_blank.xlsx": "e6494eb03a5ef7c424ce93c12e814a270f0b733a137efb1f8c5cc3ded6d64509",
    "calibration/workbook_templates/15_TripModeChoice_blank.xlsx": "687865b28b452c0b3fb2fdf32ca909cb0d3f57ec552e4f0e5e8824bf486bab17",
    "prepare-validation-data/TransitMode_OperatorGroups.csv": "3a6ca1af96341e5f2b8c309a9b56f10e3d435e183d21d4e6e0627549b982f722",
}
SURVEYS = "https://raw.githubusercontent.com/BayAreaMetro/onboard-surveys/6189d0fc5b02425258e1bf013d70b45c78dc0cb0"
SURVEYS_SHA256 = {
    "secondary-expansion/validation/OBS_Summaries_June21_2021.xlsx": "2491f65c0d9f9bcae137a19b0a49a3fc075727d1ef1c8c25173d345f3bd8b130"
}
# A kind of trip: the rows of MTC's table, and the trip modes of the models
MODES = {
    "Drive alone": (["Drive Alone"], ["DRIVEALONEFREE", "DRIVEALONEPAY"]),
    "Shared ride, 2": (["SR2"], ["SHARED2FREE", "SHARED2PAY"]),
    "Shared ride, 3 or more": (["SR3+"], ["SHARED3FREE", "SHARED3PAY"]),
    "Walk": (["Walk"], ["WALK"]),
    "Bike": (["Bike"], ["BIKE"]),
    "Local bus": (["Walk-Local", "Drive-Local"], ["WALK_LOC", "DRIVE_LOC"]),
    "Light rail and ferry": (["Walk-LRT", "Drive-LRT", "Walk-Ferry", "Drive-Ferry"], ["WALK_LRF", "DRIVE_LRF"]),
    "Express bus": (["Walk-Express", "Drive-Express"], ["WALK_EXP", "DRIVE_EXP"]),
    "BART": (["Walk-HeavyR", "Drive-HeavyR"], ["WALK_HVY", "DRIVE_HVY"]),
    "Commuter rail": (["Walk-CommR", "Drive-CommR"], ["WALK_COM", "DRIVE_COM"]),
    "Taxi and ride hail": (["Taxi", "TNC-Single", "TNC-Shared"], ["TAXI", "TNC_SINGLE", "TNC_SHARED"]),
}
# A kind of transit that a rider walks to: MTC's codes in the table of its on-board surveys, and the trip mode of the models
WALK_TO = {
    "Local bus": ({"LB"}, "WALK_LOC"),
    "Light rail and ferry": ({"LR", "FR"}, "WALK_LRF"),
    "Express bus": ({"EB"}, "WALK_EXP"),
    "BART": ({"HR"}, "WALK_HVY"),
    "Commuter rail": ({"CR"}, "WALK_COM"),
}
DRIVE_TO = "By car to a station"
SMALL = "Smaller Operators"
# MTC's numbers of the counties, by where people live and work, in either direction; a pair belongs to the first row that has it
SAN_FRANCISCO, SAN_MATEO, SANTA_CLARA, EAST_BAY, NORTH = {1}, {2}, {3}, {4, 5}, {6, 7, 8, 9}
COMMUTES = {
    "San Francisco and San Mateo or Santa Clara": (SAN_FRANCISCO, SAN_MATEO | SANTA_CLARA),
    "San Mateo and Santa Clara": (SAN_MATEO, SANTA_CLARA),
    "Alameda and Contra Costa": ({4}, {5}),
    "East Bay and San Francisco": (EAST_BAY, SAN_FRANCISCO),
    "East Bay and San Mateo": (EAST_BAY, SAN_MATEO),
    "East Bay and Santa Clara": (EAST_BAY, SANTA_CLARA),
    "North Bay and San Francisco": (NORTH, SAN_FRANCISCO),
    "North Bay and the rest": (NORTH, SAN_MATEO | SANTA_CLARA | EAST_BAY),
    "Between North Bay counties": (NORTH, NORTH),
}


def read_sheet(path: Path, sheet: str) -> list[tuple]:
    """A sheet's rows, as the values that Excel saved."""
    import openpyxl  # only here, so that the tables can be tested without it

    return list(openpyxl.load_workbook(path, data_only=True, read_only=True)[sheet].iter_rows(values_only=True))


def trip_targets(rows: list[tuple]) -> dict[str, float]:
    """Trips a day by trip mode, for all purposes and tour modes: the sheet has a table a purpose, each under its name."""
    title = next(i for i, row in enumerate(rows) if row and row[0] == "All Purposes")
    head = next(i for i, row in enumerate(rows) if i > title and row[0] == "Trip Mode")
    column = rows[head].index("All Tour Modes")
    found = {}
    for row in rows[head + 1 :]:
        if row[0] == "All Trip Modes":
            return found
        found[row[0]] = float(row[column] or 0)
    raise SystemExit("MTC's trip mode targets have another layout than this script expects")


def boardings_by_operator(rows: list[tuple]) -> dict[str, float]:
    """Boardings a weekday by operator, as the operators count them: the first table headed Operator, and under its total
    those of the operators that had no survey."""
    filled = [[cell for cell in row if cell is not None] for row in rows]  # the sheet's first column is empty
    head = next((i for i, row in enumerate(filled) if row[:1] == ["Operator"]), len(filled))
    found = {name: float(boardings) for name, boardings, *_ in itertools.takewhile(len, filled[head + 1 :])}
    if found.pop("Total", None) is None:
        raise SystemExit("MTC's boardings by operator have another layout than this script expects")
    return found


def shares(targets: dict[str, float], runs: dict[str, pl.DataFrame]) -> dict[str, list[float]]:
    """For each kind of trip, its share of the day's trips in MTC's targets and in each run."""
    observed = {name: sum(targets[m] for m in theirs) for name, (theirs, _) in MODES.items()}
    if left := set(targets) - {m for theirs, _ in MODES.values() for m in theirs}:
        raise SystemExit(f"MTC's trip mode targets have modes this script doesn't know: {sorted(left)}")
    # a trip made together is a trip of everyone who takes part
    made = {
        run: dict(trips.group_by("trip_mode").agg(pl.col("number_of_participants").sum()).iter_rows())
        for run, trips in runs.items()
    }
    return {
        name: [observed[name] / sum(observed.values())]
        + [sum(m.get(mode, 0) for mode in ours) / sum(m.values()) for m in made.values()]
        for name, (_, ours) in MODES.items()
    }


def surveyed_riders(rows: list[tuple]) -> tuple[dict[str, float], float]:
    """Transit trips a weekday in the on-board surveys: of those who walk to it by kind, and of all who go by car to a station.
    Then the boardings a trip of those who walk. The sheet has a table a kind, a row for each number of boardings."""
    found, boarded, kind = dict.fromkeys([*WALK_TO, DRIVE_TO], 0.0), 0.0, None
    for _, code, boardings, walk, _, parked, _, dropped, *_ in rows:
        kind = next((name for name, (codes, _) in WALK_TO.items() if code in codes), None if code else kind)
        if kind and isinstance(boardings, int):
            found[kind] += walk
            found[DRIVE_TO] += parked + dropped
            boarded += boardings * walk
    if not all(found.values()):
        raise SystemExit("MTC's transit trips by boardings have another layout than this script expects")
    return found, boarded / sum(found[kind] for kind in WALK_TO)


def transit_trips(trips: pl.DataFrame, scale: float) -> dict[str, float]:
    """The same trips in a run, `scale` for each of its own."""
    made = dict(trips.group_by("trip_mode").agg(pl.col("number_of_participants").sum() * scale).iter_rows())
    walked = {name: made.get(mode, 0) for name, (_, mode) in WALK_TO.items()}
    return walked | {DRIVE_TO: sum(n for mode, n in made.items() if mode.startswith("DRIVE_"))}


def scale_of(run: Path) -> float:
    """How many of the region's trips one of the run's stands for, as the run put them on the transit lines."""
    steps = yaml.safe_load((run / "config" / "project.yaml").read_text(encoding="utf-8"))["steps"]
    return steps["aequilibrae.transit_assign"]["with"]["scale"]


def riders(counted: dict[str, float], operators: pl.DataFrame, runs: dict[str, pl.DataFrame]) -> dict[str, list[float]]:
    """For each operator (the smaller ones together), the boardings counted and those of each run."""
    group = dict(operators.select("operator_in_consolidated_database", "operator_group").iter_rows())
    of_mode = dict(operators.select("mode_code", "operator_group").iter_rows())
    observed: dict[str, float] = {}
    for operator, boardings in counted.items():
        observed[group.get(operator, SMALL)] = observed.get(group.get(operator, SMALL), 0) + boardings
    # a line's name starts with MTC's number for its operator and kind (transit.py)
    code = pl.col("line").str.extract(r"^(\d+)_").cast(pl.Int64)
    made = {}
    for run, lines in runs.items():
        by_group = (
            lines.with_columns(group=code.replace_strict(of_mode)).group_by("group").agg(pl.col("boardings").sum())
        )
        made[run] = dict(by_group.iter_rows())
    order = sorted(observed, key=lambda g: (g == SMALL, -observed[g]))
    out = {name: [observed[name], *(m.get(name, 0) for m in made.values())] for name in order}
    return out | {"**All**": [sum(observed.values()), *(sum(m.values()) for m in made.values())]}


def workers_by_county(rows: list[tuple]) -> dict[tuple[int, int], float]:
    """Workers by the county they live in and the one they work in, for the region's nine counties: the sheet has a table a survey."""
    title = next(i for i, row in enumerate(rows) if str(row[0]).startswith("ACS 2011-2015"))
    head = next(i for i, row in enumerate(rows) if i > title and row[1] == "Residence")
    if [str(c)[:2] for c in rows[head][2:11]] != [f"{c:02d}" for c in range(1, 10)]:
        raise SystemExit("MTC's workers by county have another layout than this script expects")
    return {(h, w): float(rows[head + h][1 + w]) for h in range(1, 10) for w in range(1, 10)}


def commutes(
    observed: dict[tuple[int, int], float], runs: dict[str, dict[tuple[int, int], float]]
) -> dict[str, list[float]]:
    """For each pair of places, the share of the region's workers who live in one and work in the other, observed and in each run."""

    def kind(pair: tuple[int, int]) -> str:
        home, work = pair
        if home == work:
            return "Home and work in one county"
        return next(n for n, (a, b) in COMMUTES.items() if home in a and work in b or home in b and work in a)

    return {
        name: [
            sum(n for pair, n in w.items() if kind(pair) == name) / sum(w.values()) for w in (observed, *runs.values())
        ]
        for name in ("Home and work in one county", *COMMUTES)
    }


def workers(run: Path) -> dict[tuple[int, int], float]:
    """A run's workers by the counties of their home and usual workplace."""
    made = run / "outputs" / "activitysim"
    county = pl.read_parquet(made / "final_land_use.parquet", columns=["zone_id", "county_id"])
    people = pl.scan_parquet(made / "final_persons.parquet").filter(pl.col("workplace_zone_id") > 0)
    for place in ("home", "workplace"):
        named = county.lazy().rename({"zone_id": f"{place}_zone_id", "county_id": place})
        people = people.join(named, on=f"{place}_zone_id", how="left")
    return {(h, w): n for h, w, n in people.group_by("home", "workplace").len().collect().iter_rows()}


def table(title: str, columns: list[str], rows: dict[str, list[str]]) -> None:
    print(f"\n### {title}\n\n| | " + " | ".join(columns) + " |\n| --- |" + " ---: |" * len(columns))
    print("\n".join(f"| {name} | " + " | ".join(cells) + " |" for name, cells in rows.items()))


def main(cache: Path, folders: list[Path], charts: Path | None = None) -> None:
    files = fetch(cache, MTC, MTC_SHA256) | fetch(cache, SURVEYS, SURVEYS_SHA256)
    places, workbook, operators, surveys = files.values()
    trips = {
        f.name: pl.read_parquet(
            f / "outputs" / "activitysim" / "final_trips.parquet", columns=["trip_mode", "number_of_participants"]
        )
        for f in folders
    }
    names, percent = [f.name for f in folders], lambda rows: {n: [f"{v:.1%}" for v in r] for n, r in rows.items()}
    modes = shares(trip_targets(read_sheet(workbook, "calibration")), trips)
    table("Trips by mode", ["Observed", *names], percent(modes))
    lines = {
        f.name: pl.read_parquet(p) for f in folders if (p := f / "outputs" / "aequilibrae" / "transit.parquet").exists()
    }
    if lines:
        counted = boardings_by_operator(read_sheet(surveys, "Summary"))
        boarded = riders(counted, pl.read_csv(operators, null_values="NA"), lines)
        cells = {n: [f"{seen / 1e3:,.0f}", *(f"{m / seen:.2f}" for m in made)] for n, (seen, *made) in boarded.items()}
        table(
            "Boardings by operator, in the runs without riders who go by car to a station",
            ["Thousand counted", *lines],
            cells,
        )
        surveyed, each = surveyed_riders(read_sheet(workbook, "OBS_Transfers"))
        made = {f.name: transit_trips(trips[f.name], scale_of(f)) for f in folders if f.name in lines}
        by_kind = {kind: [seen, *(m[kind] for m in made.values())] for kind, seen in surveyed.items()}
        cells = {n: [f"{seen / 1e3:,.0f}", *(f"{m / seen:.2f}" for m in ms)] for n, (seen, *ms) in by_kind.items()}
        table("Transit trips, by what a rider walks to", ["Thousand surveyed", *lines], cells)
        ours = [lines[name]["boardings"].sum() / sum(m[kind] for kind in WALK_TO) for name, m in made.items()]
        table(
            "Boardings a trip",
            ["Surveyed", *lines],
            {"Riders who walk to transit": [f"{v:.2f}" for v in (each, *ours)]},
        )
    commuters = commutes(workers_by_county(read_sheet(places, "CountyFlows")), {f.name: workers(f) for f in folders})
    table("Where people live and work", ["Observed", *names], percent(commuters))
    if charts:
        charts.mkdir(parents=True, exist_ok=True)
        share = lambda v: f"{v:.1%}"
        (charts / "trips-by-mode.svg").write_text(
            bars("Share of a weekday's trips", names, modes, share), encoding="utf-8"
        )
        between = {
            n: r for n, r in commuters.items() if n in COMMUTES
        }  # most work in their own county, which would hide the rest
        title = "Share of the region's workers who live in one place and work in the other"
        (charts / "commuters.svg").write_text(bars(title, names, between, share), encoding="utf-8")
        if lines:
            by_operator = {n: r for n, r in boarded.items() if not n.startswith("**")}
            said = lambda v: f"{v / 1e3:,.0f}"
            title = "Thousand boardings a weekday; the model's are of riders who walk to transit"
            (charts / "boardings.svg").write_text(bars(title, list(lines), by_operator, said), encoding="utf-8")
            title = "Thousand transit trips a weekday, by what a rider walks to"
            (charts / "transit-trips.svg").write_text(bars(title, list(lines), by_kind, said), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cache", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--charts", type=Path, metavar="OUT_DIR", help="also draw the tables, as SVG files")
    args = parser.parse_args()
    main(args.cache, args.runs, args.charts)
