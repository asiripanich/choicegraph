"""Check the activitysim extension's starter MTC project against ActivitySim 1.6.0 runs.

    python benchmarks/activitysim/scripts/mtc_extension_parity.py RUNS DATA SKIMS

RUNS holds ActivitySim prototype_mtc output folders seed0 .. seed9 (run with
`activitysim run -c configs -d data -o RUNS/seedN` and rng_base_seed N), DATA is the
example's data folder and SKIMS a folder for the float32 skim store.

Compares every annotated column and accessibility against seed0's final tables, and
auto ownership shares over the 10 seeds. Work zones come from ActivitySim's seed0 run,
so auto ownership sees the same inputs.
"""
import sys
from pathlib import Path

import numpy as np
import polars as pl

import choicegraph
from choicegraph.rng import RandomStreams

R, D, S = (str(Path(a).resolve()) for a in sys.argv[1:4])
MTC = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
ap=pl.read_csv(f"{R}/seed0/final_persons.csv", infer_schema_length=None); ah=pl.read_csv(f"{R}/seed0/final_households.csv", infer_schema_length=None)
al=pl.read_csv(f"{R}/seed0/final_land_use.csv", infer_schema_length=None); aa=pl.read_csv(f"{R}/seed0/final_accessibility.csv", infer_schema_length=None).with_columns(pl.col("zone_id")+1)  # 0-based offsets in this file
def project(seed=0):
    cg=choicegraph.open(MTC, data_dir=D, skim_store=S)
    w=ap.filter(pl.col("workplace_zone_id")>0)
    cg.world.link("work_zone", w["person_id"].to_list(), w["workplace_zone_id"].to_list(), 2025)
    cg.streams=RandomStreams(seed)
    return cg
def check(name, ours, theirs, key, cols, tol=1e-6):
    j=ours.join(theirs, on=key, suffix="_asim")
    bad=[]
    for c in cols:
        a=j[c].cast(pl.Float64).to_numpy(); b=j[c+"_asim"].cast(pl.Float64).to_numpy()
        ok=np.isclose(a,b,rtol=1e-4,atol=tol,equal_nan=True)
        if not ok.all(): bad.append((c,int((~ok).sum()), j.filter(~pl.Series(ok)).select(key,c,c+"_asim").head(3).rows()))
    print(f"{name}: {len(j)} rows, {len(cols)} columns, mismatched: {len(bad)}")
    for b in bad: print("  ",b)
cg=project()
snap=cg.world.snapshot(2025)
check("land_use", snap.table("zones"), al, "zone_id", ["household_density","employment_density","density_index","is_cbd"])
cg.simulate()
z=cg.view("zones",2025)
check("accessibility", z, aa, "zone_id", [c for c in aa.columns if c!="zone_id"], tol=1e-3)
hh=cg.view("households",2025); per=cg.view("persons",2025)
hcols=["income_in_thousands","income_segment","num_non_workers","num_drivers","num_adults","num_children","num_young_children","num_children_5_to_15","num_children_16_to_17","num_college_age","num_young_adults","non_family","family","home_is_urban","home_is_rural","hh_work_auto_savings_ratio"]
check("households", hh, ah, "household_id", hcols)
pcols=["age_16_to_19","age_16_p","adult","male","female","has_non_worker","has_retiree","has_preschool_kid","has_driving_kid","has_school_kid","has_full_time","has_part_time","has_university","student_is_employed","nonstudent_to_school","is_student","is_gradeschool","is_highschool","is_university","school_segment","is_worker","distance_to_work","workplace_in_cbd","work_zone_area_type","roundtrip_auto_time_to_work","work_auto_savings","work_auto_savings_ratio","pstudent"]
check("persons", per, ap, "person_id", pcols, tol=1e-3)
# auto ownership shares across seeds
def shares(s): return (s.value_counts().with_columns(pl.col("count")/len(s)))
ours=[]; theirs=[]
for seed in range(10):
    cg=project(seed); cg.simulate()
    v=cg.view("households",2025)["auto_ownership"].str.replace("cars","").cast(pl.Int64)
    ours.append(np.bincount(v.to_numpy(),minlength=5)/len(v))
    a=pl.read_csv(f"{R}/seed{seed}/final_households.csv", infer_schema_length=None)["auto_ownership"].to_numpy()
    theirs.append(np.bincount(a,minlength=5)/len(a))
o=np.array(ours); t=np.array(theirs)
print("auto ownership share by cars 0..4 (mean over 10 seeds, sd)")
print(" choicegraph ", np.round(o.mean(0),4), np.round(o.std(0),4))
print(" activitysim ", np.round(t.mean(0),4), np.round(t.std(0),4))
print(" diff/sd     ", np.round((o.mean(0)-t.mean(0))/np.sqrt((o.var(0)+t.var(0))/10+1e-12),2))
