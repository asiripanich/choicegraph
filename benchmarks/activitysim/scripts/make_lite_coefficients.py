"""Write the coefficients file (name, index, value, a column per alternative) for the
MTC-lite model, using ActivitySim's own resolver so every value is exactly what
ActivitySim uses for each tour purpose. Only coefficients go here; ActivitySim's
CONSTANTS (multipliers, thresholds) are written as numbers in the stmchoice spec,
just as they sit in ActivitySim's yaml.
usage (ActivitySim env): make_lite_coefficients.py LITE_CFG FULL_CFG OUT_CSV"""

import csv
import sys

import yaml
from activitysim.core import workflow

lite, full, out = sys.argv[1:4]
st = workflow.State.make_default(working_dir=".", configs_dir=(lite, full), data_dir="/tmp", output_dir="/tmp")
ms = yaml.safe_load(open(f"{lite}/tour_mode_choice.yaml"))
purposes = ["eatout", "escort", "othdiscr", "othmaint", "school", "shopping", "social", "univ", "work"]
C = {p: st.filesystem.get_segment_coefficients(ms, p) for p in purposes}
alts = ["SHARED2FREE", "SHARED3FREE", "WALK", "BIKE", "WALK_LOC", "WALK_HVY"]
rows = {}  # (name, index) -> {"value" or alternative: number}


def by_purpose(new, old, column="value", prefix=""):
    vals = [C[p][old] for p in purposes]
    if len(set(vals)) == 1:  # same for every purpose: one wildcard row
        rows.setdefault((new, f"{prefix}*"), {})[column] = vals[0]
    else:
        for p, v in zip(purposes, vals):
            rows.setdefault((new, f"{prefix}{p}"), {})[column] = v


def fixed(new, old, index=""):
    vals = {C[p][old] for p in purposes}
    assert len(vals) == 1, old
    rows[new, index] = {"value": vals.pop()}


by_purpose("ivt", "coef_ivt")
by_purpose("age1619_da", "coef_age1619_da_multiplier")
by_purpose("hhsize1_sr", "coef_hhsize1_sr_multiplier")
by_purpose("hhsize2_sr", "coef_hhsize2_sr_multiplier")
by_purpose("age16p_sr", "coef_age16p_sr_multiplier")
by_purpose("age010_trn", "coef_age010_trn_multiplier")
by_purpose("cbd_asc", "walk_transit_CBD_ASC")
by_purpose("mode_asc", "local_bus_ASC", "WALK_LOC")
by_purpose("mode_asc", "heavy_rail_ASC", "WALK_HVY")
stems = {
    "SHARED2FREE": "sr2",
    "SHARED3FREE": "sr3p",
    "WALK": "walk",
    "BIKE": "bike",
    "WALK_LOC": "walk_transit",
    "WALK_HVY": "walk_transit",
}
autos = {"none": "no_auto", "deficient": "auto_deficient", "sufficient": "auto_sufficient"}
for alt, stem in stems.items():
    for a, suffix in autos.items():
        by_purpose("asc", f"{stem}_ASC_{suffix}", alt, f"{a}/")
        by_purpose("joint_asc", f"joint_{stem}_ASC_{suffix}", alt, f"{a}/")
for n in ["walk", "bike", "trn"]:
    fixed(f"topology_{n}", f"coef_topology_{n}_multiplier")
fixed("mu", "coef_nest_AUTO", "auto")
fixed("mu", "coef_nest_NONMOTORIZED", "nonmotorized")
fixed("mu", "coef_nest_TRANSIT", "transit")
rows["key_ivt_adj", ""] = {  # only heavy rail has a key-mode IVT discount
    "WALK_LOC": 0.0,
    "WALK_HVY": float(ms["CONSTANTS"]["ivt_hvy_multiplier"]) - 1,
}
with open(out, "w", newline="") as f:
    w = csv.DictWriter(f, ["name", "index", "value", *alts], restval="")
    w.writeheader()
    w.writerows({"name": name, "index": index, **cells} for (name, index), cells in rows.items())
print(len(rows), "rows")
