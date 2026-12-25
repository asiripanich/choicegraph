"""Build the shared, framework-neutral input bundle for one scale from an
ActivitySim run checkpointed at non_mandatory_tour_scheduling:

  tours.parquet       tours to run mode choice on (ids, purpose, category, origin,
                      destination, out/in time period, duration, party size)
  persons.parquet     age, value_of_time, free_parking_at_work, is_university
  households.parquet  auto_ownership, num_workers, hhsize, home_zone_id
  zones.parquet       zone attributes the model uses
  asim_probs.parquet  ActivitySim's probabilities, if a capture run is given

usage: export_inputs.py PIPELINE_DIR OUT_DIR [CAPTURE_RUN_DIR]"""

import os
import sys

import numpy as np
import pandas as pd

pipe, out = sys.argv[1], sys.argv[2]
cap = sys.argv[3] if len(sys.argv) > 3 else None
P = f"{pipe}/pipeline.parquetpipeline"
os.makedirs(out, exist_ok=True)
tours = pd.read_parquet(f"{P}/tours/non_mandatory_tour_scheduling.parquet")
persons = pd.read_parquet(f"{P}/persons/non_mandatory_tour_frequency.parquet")
hh = pd.read_parquet(f"{P}/households/joint_tour_frequency.parquet")
lu = pd.read_parquet(f"{P}/land_use/initialize_landuse.parquet")
# skim time periods from network_los.yaml: [0,3,5,9,14,18,24] -> EA EA AM MD PM EV, right-closed like
# ActivitySim (pd.cut default), so hour 5 is EA, 9 is AM, 14 is MD and 18 is PM
bins = [0, 3, 5, 9, 14, 18, 24]
labels = ["EA", "EA", "AM", "MD", "PM", "EV"]


def per(h):
    return pd.cut(h, bins=bins, right=True, labels=labels, ordered=False).astype(str)


t = tours[tours.tour_category != "atwork"][
    [
        "person_id",
        "household_id",
        "tour_type",
        "tour_category",
        "origin",
        "destination",
        "start",
        "end",
        "duration",
        "number_of_participants",
    ]
].copy()
# ActivitySim recodes the zones 1..Z to 0..Z-1; the export writes the original ids back,
# which is what the skims' own zone numbering (1..Z, make_skim_store.py) uses
t["origin"] = t["origin"].astype(np.int64) + 1
t["destination"] = t["destination"].astype(np.int64) + 1
t["out_period"] = per(t["start"]).values
t["in_period"] = per(t["end"]).values
t.index.name = "tour_id"
t.reset_index().to_parquet(f"{out}/tours.parquet", index=False)
p = persons.loc[persons.index.isin(t.person_id), ["age", "value_of_time", "free_parking_at_work", "is_university"]]
p.index.name = "person_id"
p.reset_index().to_parquet(f"{out}/persons.parquet", index=False)
h = hh.loc[hh.index.isin(t.household_id), ["auto_ownership", "num_workers", "hhsize", "home_zone_id"]].copy()
h["home_zone_id"] = h["home_zone_id"].astype(np.int64) + 1
h.index.name = "household_id"
h.reset_index().to_parquet(f"{out}/households.parquet", index=False)
z = lu[["TERMINAL", "TOPOLOGY", "density_index", "PRKCST", "OPRKCST", "area_type"]].copy()
z.index = z.index + 1
z.index.name = "zone_id"
z.reset_index().to_parquet(f"{out}/zones.parquet", index=False)
if cap:
    pr = pd.read_parquet(f"{cap}/asim_probs.parquet")
    pr.index.name = "tour_id"
    pr.loc[t.index].reset_index().to_parquet(f"{out}/asim_probs.parquet", index=False)
print(out, "tours", len(t), "persons", len(p), "households", len(h))
