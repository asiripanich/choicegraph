"""Check vehicle type choice in the starter MTC project against ActivitySim 1.6.0.

    python benchmarks/activitysim/scripts/mtc_vehicle_parity.py RUNS DATA SKIMS

RUNS holds prototype_mtc_extended output folders, one per run, from independent seeds
(k * 390451572 for run k), each with final_vehicles.csv; the runs can stop after
vehicle_type_choice and write_tables (models initialize_landuse ... auto_ownership_simulate,
vehicle_type_choice). prototype_mtc_extended runs on prototype_mtc's data, so DATA is
that data folder and SKIMS a folder for the float32 skim store.

Over as many seeds of each as there are runs, compares the shares of vehicles by body
type, fuel type and age band, for first vehicles and for later ones (which see the
vehicles chosen before them), and the mean age and operating cost. A difference is
reported in standard errors of the difference of the means.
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
RUNS = sorted(p for p in Path(R).iterdir() if (p / "final_vehicles.csv").exists())
MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
BODY = ["Car", "Van", "SUV", "Pickup", "Motorcycle"]
FUEL = ["Gas", "Diesel", "Hybrid", "PEV", "BEV"]
AGES = [(1, 5), (6, 10), (11, 15), (16, 20)]


def shares(v: pl.DataFrame) -> np.ndarray:
    n = max(v.height, 1)
    body = [(v["body_type"] == b).sum() / n for b in BODY]
    fuel = [(v["fuel_type"] == f).sum() / n for f in FUEL]
    age = [v["age"].is_between(a, b).sum() / n for a, b in AGES]
    return np.array(body + fuel + age, dtype=float)


LABELS = BODY + FUEL + [f"age {a}-{b}" for a, b in AGES]


def summary(v: pl.DataFrame) -> np.ndarray:
    first, later = v.filter(pl.col("vehicle_num") == 1), v.filter(pl.col("vehicle_num") > 1)
    return np.concatenate([shares(first), shares(later), [v["age"].mean(), v["auto_operating_cost"].mean()]])


ALL = [f"first {x}" for x in LABELS] + [f"later {x}" for x in LABELS] + ["mean age", "mean operating cost"]


def activitysim(run: Path) -> pl.DataFrame:
    v = pl.read_csv(run / "final_vehicles.csv")
    parts = v["vehicle_type"].str.split("_")
    return v.with_columns(
        body_type=parts.list.get(0), age=parts.list.get(1).cast(pl.Int64), fuel_type=parts.list.get(2)
    )


ours, theirs = [], []
for seed, run in enumerate(RUNS):
    cg = Project(replace(ProjectDecl.load(MTC), seed=seed), options={"inputs_dir": D, "skims_dir": S})
    cg.simulate()
    ours.append(summary(cg.view("vehicles")))
    theirs.append(summary(activitysim(run)))
o, t = np.array(ours), np.array(theirs)
z = (o.mean(0) - t.mean(0)) / np.sqrt((o.var(0) + t.var(0)) / len(o) + 1e-12)
print(
    f"over {len(RUNS)} seeds of each: largest |diff| {np.abs(z).max():.2f} se ({ALL[int(np.abs(z).argmax())]}), "
    f"{int((np.abs(z) > 2).sum())} of {len(z)} over 2 se"
)
for name, a, b, d in zip(ALL, o.mean(0), t.mean(0), z):
    print(f"   {name:<28} choicegraph {a:8.4f}  activitysim {b:8.4f}  diff/se {d:6.2f}")
