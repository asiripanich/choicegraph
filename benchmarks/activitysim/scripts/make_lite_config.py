"""Derive the 'MTC-lite' tour mode choice benchmark model from the official
prototype_mtc tour mode choice: 7 alternatives (drive alone, shared 2, shared 3+,
walk, bike, walk-local-bus, walk-heavy-rail), 3 nests, same rows, same
coefficients and purpose-specific coefficient template. Writes an ActivitySim
config folder that overrides only the tour mode choice files."""

import csv
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
KEEP = ["DRIVEALONEFREE", "SHARED2FREE", "SHARED3FREE", "WALK", "BIKE", "WALK_LOC", "WALK_HVY"]
rows = list(csv.reader(open(f"{src}/tour_mode_choice.csv")))
hdr = rows[0]
alts = hdr[3:]
idx = [3 + alts.index(a) for a in KEEP]
out = [hdr[:3] + KEEP]
for r in rows[1:]:
    if r[0].startswith("#"):
        continue
    vals = [r[i] for i in idx]
    if any(v.strip() for v in vals):
        out.append(r[:3] + vals)
with open(f"{dst}/tour_mode_choice.csv", "w", newline="") as f:
    csv.writer(f).writerows(out)
# preprocessor: drop ridehail, tolled-auto and non-kept transit lines
DROP = re.compile(
    r"Taxi|TNC|density_measure|origin_density|dest_density\b|WaitTime|totalWait|"
    r"sovtoll|hov2toll|hov3toll|walk_commuter|walk_express|walk_lrf|walk_ferry|drive_"
)
pre = list(csv.reader(open(f"{src}/tour_mode_choice_annotate_choosers_preprocessor.csv")))
kept_pre = [pre[0]] + [r for r in pre[1:] if r and not r[0].startswith("#") and not DROP.search(",".join(r[1:]))]
with open(f"{dst}/tour_mode_choice_annotate_choosers_preprocessor.csv", "w", newline="") as f:
    csv.writer(f).writerows(kept_pre)
y = open(f"{src}/tour_mode_choice.yaml").read()
nests = """NESTS:
  name: root
  coefficient: coef_nest_root
  alternatives:
      - name: AUTO
        coefficient: coef_nest_AUTO
        alternatives:
          - DRIVEALONEFREE
          - SHARED2FREE
          - SHARED3FREE
      - name: NONMOTORIZED
        coefficient: coef_nest_NONMOTORIZED
        alternatives:
          - WALK
          - BIKE
      - name: TRANSIT
        coefficient: coef_nest_TRANSIT
        alternatives:
          - WALK_LOC
          - WALK_HVY

CONSTANTS:"""
y = re.sub(r"NESTS:.*?\nCONSTANTS:", nests, y, flags=re.S)
open(f"{dst}/tour_mode_choice.yaml", "w").write(y)
print(len(out) - 1, "spec rows;", len(kept_pre) - 1, "preprocessor rows")
