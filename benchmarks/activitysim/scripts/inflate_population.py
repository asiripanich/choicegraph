"""Replicate the prototype_mtc synthetic population k times (new household/person ids,
same zones and attributes) so the 25-zone example can be run at larger scales."""

import os
import sys

import pandas as pd

src, dst, k = sys.argv[1], sys.argv[2], int(sys.argv[3])
os.makedirs(dst, exist_ok=True)
hh = pd.read_csv(f"{src}/households.csv")
pp = pd.read_csv(f"{src}/persons.csv")
step_h = int(hh.HHID.max()) + 1
step_p = int(pp.PERID.max()) + 1
H, P = [], []
for i in range(k):
    h = hh.copy()
    h["HHID"] += i * step_h
    H.append(h)
    p = pp.copy()
    p["household_id"] += i * step_h
    p["PERID"] += i * step_p
    P.append(p)
pd.concat(H).to_csv(f"{dst}/households.csv", index=False)
pd.concat(P).to_csv(f"{dst}/persons.csv", index=False)
for f in ["land_use.csv", "skims.omx"]:
    if not os.path.exists(f"{dst}/{f}"):
        os.symlink(os.path.abspath(f"{src}/{f}"), f"{dst}/{f}")
print(dst, len(H) and sum(map(len, H)), sum(map(len, P)))
