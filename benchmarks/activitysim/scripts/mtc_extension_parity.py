"""Check the activitysim extension's starter MTC project against ActivitySim 1.6.0 runs.

    python benchmarks/activitysim/scripts/mtc_extension_parity.py RUNS DATA SKIMS

RUNS holds ActivitySim prototype_mtc output folders, one per run, from independent
seeds (ActivitySim's consecutive seeds give correlated runs; use k * 390451572 for run
k). Each needs final_land_use, final_accessibility, final_households and
final_persons, so the runs can stop after auto_ownership_simulate and write_tables.
DATA is the example's data folder and SKIMS a folder for the float32 skim store.

Compares, against the first run's final tables, every input column and annotation that does
not depend on a choice, and accessibility. Then, over the 10 seeds, the shares of
students and workers by zone (school and workplace location), mean distances to
school and work, and auto ownership shares (which now see choicegraph's own work
zones). A difference is reported in standard errors of the difference of the means.
"""

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.project import Project
from choicegraph.core.settings.project_decl import ProjectDecl

R, D, S = (str(Path(a).resolve()) for a in sys.argv[1:4])
RUNS = sorted(p for p in Path(R).iterdir() if (p / "final_persons.csv").exists())
SEEDS = range(len(RUNS))
MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
ap = pl.read_csv(RUNS[0] / "final_persons.csv", infer_schema_length=None)
ah = pl.read_csv(RUNS[0] / "final_households.csv", infer_schema_length=None)
al = pl.read_csv(RUNS[0] / "final_land_use.csv", infer_schema_length=None)
aa = pl.read_csv(RUNS[0] / "final_accessibility.csv", infer_schema_length=None).with_columns(
    pl.col("zone_id") + 1
)  # 0-based offsets in this file


def project(seed=0):
    """The starter project with another seed (model draws and the value of time draw)."""
    return Project(replace(ProjectDecl.load(MTC), seed=seed), options={"inputs_dir": D, "skims_dir": S})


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


def compare(title, ours, theirs, labels):
    o, t = np.array(ours), np.array(theirs)
    z = (o.mean(0) - t.mean(0)) / np.sqrt((o.var(0) + t.var(0)) / len(o) + 1e-12)
    print(
        f"{title}: largest |diff| {np.abs(z).max():.2f} se ({labels[int(np.abs(z).argmax())]}), "
        f"{int((np.abs(z) > 2).sum())} of {len(z)} over 2 se"
    )
    return z


cg = project()
check(
    "land_use",
    cg.world.snapshot().table("zones"),
    al,
    "zone_id",
    ["household_density", "employment_density", "density_index", "is_cbd"],
)
cg.simulate()
check("accessibility", cg.view("zones"), aa, "zone_id", [c for c in aa.columns if c != "zone_id"], tol=1e-3)
hcols = [
    "income_in_thousands",
    "income_segment",
    "num_non_workers",
    "num_drivers",
    "num_adults",
    "num_children",
    "num_young_children",
    "num_children_5_to_15",
    "num_children_16_to_17",
    "num_college_age",
    "num_young_adults",
    "non_family",
    "family",
    "home_is_urban",
    "home_is_rural",
]
check("households", cg.view("households"), ah, "household_id", hcols)
pcols = [
    "age_16_to_19",
    "age_16_p",
    "adult",
    "male",
    "female",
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
    "pstudent",
]
check("persons", cg.view("persons"), ap, "person_id", pcols, tol=1e-3)

zones = np.sort(al["zone_id"].to_numpy())
rows = {k: [] for k in ("work_c", "work_a", "school_c", "school_a", "dist_c", "dist_a", "cars_c", "cars_a")}
for seed in SEEDS:
    if seed:
        cg = project(seed)
        cg.simulate()
    per, hh = cg.view("persons"), cg.view("households")
    a = pl.read_csv(RUNS[seed] / "final_persons.csv", infer_schema_length=None)
    ah_s = pl.read_csv(RUNS[seed] / "final_households.csv", infer_schema_length=None)

    def by_zone(col, df):
        v = df[col].drop_nulls().to_numpy()
        v = v[v > 0]
        return np.array([(v == z).sum() for z in zones]) / max(len(v), 1)

    rows["work_c"].append(by_zone("workplace_zone_id", per))
    rows["work_a"].append(by_zone("workplace_zone_id", a))
    rows["school_c"].append(
        np.concatenate([by_zone("school_zone_id", per.filter(pl.col("school_segment") == s)) for s in (1, 2, 3)])
    )
    rows["school_a"].append(
        np.concatenate([by_zone("school_zone_id", a.filter(pl.col("school_segment") == s)) for s in (1, 2, 3)])
    )
    rows["dist_c"].append([per["distance_to_work"].mean(), per["distance_to_school"].mean()])
    rows["dist_a"].append(
        [
            a.filter(pl.col("workplace_zone_id") > 0)["distance_to_work"].mean(),
            a.filter(pl.col("school_zone_id") > 0)["distance_to_school"].mean(),
        ]
    )
    rows["cars_c"].append(np.bincount(hh["auto_ownership"].to_numpy(), minlength=5) / hh.height)
    rows["cars_a"].append(np.bincount(ah_s["auto_ownership"].to_numpy(), minlength=5) / ah_s.height)

print(f"over {len(SEEDS)} seeds of each:")
compare("workers by work zone", rows["work_c"], rows["work_a"], [f"zone {z}" for z in zones])
compare(
    "students by school zone and segment",
    rows["school_c"],
    rows["school_a"],
    [f"segment {s} zone {z}" for s in (1, 2, 3) for z in zones],
)
z = compare("mean distance to work, to school", rows["dist_c"], rows["dist_a"], ["work", "school"])
print(
    "   choicegraph", np.round(np.mean(rows["dist_c"], 0), 3), " activitysim", np.round(np.mean(rows["dist_a"], 0), 3)
)
z = compare("auto ownership shares", rows["cars_c"], rows["cars_a"], [f"{k} cars" for k in range(5)])
print(
    "   choicegraph",
    np.round(np.mean(rows["cars_c"], 0), 4),
    "\n   activitysim",
    np.round(np.mean(rows["cars_a"], 0), 4),
    "\n   diff/se    ",
    np.round(z, 2),
)
