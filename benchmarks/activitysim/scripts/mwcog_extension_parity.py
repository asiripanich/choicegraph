"""Check the activitysim extension's MWCOG demo project against ActivitySim 1.6.0 runs.

    python benchmarks/activitysim/scripts/mwcog_extension_parity.py RUNS DATA SKIMS [SEEDS]

RUNS holds ActivitySim prototype_mwcog output folders ref0 .. ref<SEEDS-1> (default 5),
each run on the full sample with rng_base_seed N and the models list cut after
telecommute_frequency (plus write_tables). DATA is the example's data folder and
SKIMS a folder for the float32 skim store.

Compares the annotated columns and accessibility against ref0's tables, then the
shares of work from home, transit pass subsidy and ownership, auto ownership, free
parking and telecommute frequency over the seeds. Work zones and workplace logsums
come from each run's workplace_location checkpoint, so every model sees ActivitySim's
inputs.
"""

import sys
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.rng import RandomStreams

R, D, S = (str(Path(a).resolve()) for a in sys.argv[1:4])
SEEDS = int(sys.argv[4]) if len(sys.argv) > 4 else 5
MWCOG = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mwcog"
YEAR = 2018


def read(seed, table):
    return pl.read_csv(f"{R}/ref{seed}/final_{table}.csv", infer_schema_length=None)


def project(seed):
    cg = choicegraph.open(
        MWCOG,
        data_dir=D,
        skim_store=S,
        workplaces=f"{R}/ref{seed}/pipeline.parquetpipeline/persons/workplace_location.parquet",
    )
    cg.streams = RandomStreams(seed)
    return cg


def check(name, ours, theirs, key, cols, tol=1e-6):
    j = ours.join(theirs, on=key, suffix="_asim")
    bad = []
    for c in cols:
        a = j[c].cast(pl.Float64).to_numpy()
        b = j[c + "_asim"].cast(pl.Float64).to_numpy()
        ok = np.isclose(a, b, rtol=1e-4, atol=tol, equal_nan=True)
        if not ok.all():
            bad.append((c, int((~ok).sum()), j.filter(~pl.Series(ok)).select(key, c, c + "_asim").head(3).rows()))
    print(f"{name}: {len(j)} rows, {len(cols)} columns, mismatched: {len(bad)}")
    for b in bad:
        print("  ", b)


cg = project(0)
check(
    "land_use",
    cg.world.snapshot(YEAR).table("zones"),
    read(0, "land_use"),
    "zone_id",
    ["household_density", "employment_density", "density_index"],
)
cg.simulate()
acc = read(0, "accessibility")  # ActivitySim writes zone ids as TAZ numbers
check("accessibility", cg.view("zones", YEAR), acc, "zone_id", [c for c in acc.columns if c != "zone_id"], tol=1e-3)
hh = cg.view("households", YEAR)
check(
    "households",
    hh,
    read(0, "households"),
    "household_id",
    [
        "income_in_thousands",
        "income_segment",
        "num_workers",
        "num_non_workers",
        "num_drivers",
        "num_adults",
        "num_children",
        "num_young_children",
        "num_children_5_to_15",
        "num_children_6_to_12",
        "num_children_16_to_17",
        "num_college_age",
        "num_young_adults",
        "non_family",
        "family",
        "home_is_urban",
        "home_is_rural",
        "num_predrive_child",
        "num_nonworker_adults",
        "num_fullTime_workers",
        "num_partTime_workers",
        "retired_adults_only_hh",
        "hh_work_auto_savings_ratio",
    ],
)
per = cg.view("persons", YEAR)
wp = pl.read_parquet(f"{R}/ref0/pipeline.parquetpipeline/persons/workplace_location.parquet")
check(
    "persons",
    per,
    wp,
    "person_id",
    [
        "age_0_to_5",
        "age_6_to_12",
        "age_16_to_19",
        "age_16_p",
        "adult",
        "young",
        "old",
        "male",
        "female",
        "pemploy",
        "pstudent",
        "ptype",
        "has_non_worker",
        "has_retiree",
        "has_preschool_kid",
        "has_driving_kid",
        "has_school_kid",
        "has_full_time",
        "has_part_time",
        "has_university",
        "student_is_employed",
        "nonstudent_to_school",
        "is_student",
        "is_gradeschool",
        "is_highschool",
        "is_university",
        "school_segment",
        "is_worker",
        "PNUM",
        "income",
        "income_in_thousands",
        "income_segment",
        "is_fulltime_worker",
        "is_parttime_worker",
        "is_income_less25K",
        "is_income_25K_to_60K",
        "is_income_60K_to_120K",
        "is_income_greater60K",
        "is_income_greater120K",
        "is_non_worker_in_HH",
        "is_all_adults_full_time_workers",
        "is_pre_drive_child_in_HH",
        "has_young_children",
        "has_children_6_to_12",
        "hh_child",
        "distance_to_work",
        "workplace_in_cbd",
        "work_zone_area_type",
        "roundtrip_auto_time_to_work",
        "work_auto_savings",
        "work_auto_savings_ratio",
    ],
    tol=1e-3,
)

MODELS = [  # (table, column, our value -> ActivitySim's)
    ("persons", "work_from_home", [False, True]),
    ("persons", "transit_pass_subsidy", [False, True]),
    ("persons", "transit_pass_ownership", [False, True]),
    ("households", "auto_ownership", [0, 1, 2, 3, 4]),
    ("persons", "free_parking_at_work", [False, True]),
    ("persons", "telecommute_frequency", ["No_Telecommute", "1_day_week", "2_3_days_week", "4_days_week"]),
]


def shares(col, values, n):
    return np.array([(col == v).sum() for v in values]) / n


ours = {m[1]: [] for m in MODELS}
theirs = {m[1]: [] for m in MODELS}
for seed in range(SEEDS):
    cg = project(seed)
    cg.simulate()
    for table, column, values in MODELS:
        v = cg.view(table, YEAR)[column]
        a = read(seed, table)[column]
        if a.dtype in (pl.Int64,) and isinstance(values[0], bool):
            a = a == 1
        ours[column].append(shares(v, values, len(v)))
        theirs[column].append(shares(a, values, len(a)))
print(f"shares over {SEEDS} seeds: choicegraph mean, ActivitySim mean, difference in standard errors")
for table, column, values in MODELS:
    o, t = np.array(ours[column]), np.array(theirs[column])
    se = np.sqrt((o.var(0, ddof=1) + t.var(0, ddof=1)) / SEEDS + 1e-12)
    print(f" {column}")
    for i, v in enumerate(values):
        print(
            f"   {str(v):>15}  {o[:, i].mean():.4f}  {t[:, i].mean():.4f}  {(o[:, i].mean() - t[:, i].mean()) / se[i]:+.2f}"
        )
