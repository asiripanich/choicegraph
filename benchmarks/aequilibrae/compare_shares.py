"""Saved runs beside what was observed on the Bay Area's transit and in its travel surveys, for 2015, as Markdown tables.

    uv run --with openpyxl python benchmarks/aequilibrae/compare_shares.py CACHE_DIR RUN [RUN ...]

RUN is a run's folder. The first table has its trips by mode (outputs/activitysim/final_trips.parquet) beside the targets that MTC
calibrated Travel Model One to, made from the 2012 California Household Travel Survey and the operators' on-board surveys. The second,
for a run that put riders on the lines (`examples/mtc_region/build.py --transit`), has the boardings of a weekday by operator beside
the operators' own counts of 2015, as MTC gathered them to weigh its on-board surveys. Both files are downloaded from fixed commits
and checked. Those repositories state no licence, so nothing of them is copied into this one.
"""

import sys
from pathlib import Path

import polars as pl
from network import fetch

MTC = (
    "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities"
)
MTC_SHA256 = {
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
SMALL = "Smaller Operators"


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
    """Boardings a weekday by operator, as the operators count them: the first table headed Operator."""
    head = next(i for i, row in enumerate(rows) if row and row[0] == "Operator")
    found = {}
    for row in rows[head + 1 :]:
        if row[0] == "Total":
            return found
        found[row[0]] = float(row[1])
    raise SystemExit("MTC's boardings by operator have another layout than this script expects")


def shares(targets: dict[str, float], runs: dict[str, pl.DataFrame]) -> list[str]:
    """One row a kind of trip: its share of the day's trips in MTC's targets and in each run."""
    observed = {name: sum(targets[m] for m in theirs) for name, (theirs, _) in MODES.items()}
    if left := set(targets) - {m for theirs, _ in MODES.values() for m in theirs}:
        raise SystemExit(f"MTC's trip mode targets have modes this script doesn't know: {sorted(left)}")
    # a trip made together is a trip of everyone who takes part
    made = {
        run: dict(trips.group_by("trip_mode").agg(pl.col("number_of_participants").sum()).iter_rows())
        for run, trips in runs.items()
    }
    out = ["| | " + " | ".join(["Observed", *runs]) + " |", "| --- |" + " ---: |" * (1 + len(runs))]
    for name, (_, ours) in MODES.items():
        cells = [observed[name] / sum(observed.values())]
        cells += [sum(m.get(mode, 0) for mode in ours) / sum(m.values()) for m in made.values()]
        out.append(f"| {name} | " + " | ".join(f"{c:.1%}" for c in cells) + " |")
    return out


def riders(counted: dict[str, float], operators: pl.DataFrame, runs: dict[str, pl.DataFrame]) -> list[str]:
    """One row an operator (the smaller ones together): the thousand boardings counted and each run's over them."""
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
    out = ["| | Thousand boardings counted | " + " | ".join(runs) + " |", "| --- |" + " ---: |" * (1 + len(runs))]
    order = sorted(observed, key=lambda g: (g == SMALL, -observed[g]))
    for name in order:
        out.append(
            f"| {name} | {observed[name] / 1e3:,.0f} | "
            + " | ".join(f"{m.get(name, 0) / observed[name]:.2f}" for m in made.values())
            + " |"
        )
    whole = sum(observed.values())
    out.append(
        f"| **All** | {whole / 1e3:,.0f} | "
        + " | ".join(f"{sum(m.values()) / whole:.2f}" for m in made.values())
        + " |"
    )
    return out


def main(cache: Path, folders: list[Path]) -> None:
    files = fetch(cache, MTC, MTC_SHA256) | fetch(cache, SURVEYS, SURVEYS_SHA256)
    workbook, operators, surveys = files.values()
    trips = {
        f.name: pl.read_parquet(
            f / "outputs" / "activitysim" / "final_trips.parquet", columns=["trip_mode", "number_of_participants"]
        )
        for f in folders
    }
    print("### Trips by mode\n")
    print("\n".join(shares(trip_targets(read_sheet(workbook, "calibration")), trips)))
    lines = {
        f.name: pl.read_parquet(p) for f in folders if (p := f / "outputs" / "aequilibrae" / "transit.parquet").exists()
    }
    if lines:
        print("\n### Boardings by operator\n")
        counted = boardings_by_operator(read_sheet(surveys, "Summary"))
        print("\n".join(riders(counted, pl.read_csv(operators, null_values="NA"), lines)))


if __name__ == "__main__":
    main(Path(sys.argv[1]), [Path(a) for a in sys.argv[2:]])
