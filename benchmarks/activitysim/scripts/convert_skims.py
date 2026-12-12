"""Convert the ActivitySim OMX skims to stmchoice's skim store (one .npy per
(name, period), memory-mapped on open). Period-less skims (DIST, DISTWALK, ...)
are written once under period 'ALL' and mapped to every period when opened.
usage: convert_skims.py SKIMS_OMX OUT_DIR"""

import sys, os, json, numpy as np, openmatrix as omx

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
f = omx.open_file(src, "r")
Z = f.shape()[0]
np.save(f"{out}/zone_ids.npy", np.arange(Z))  # ActivitySim recodes zones to 0..Z-1
index = []
for name in f.list_matrices():
    base, _, period = name.partition("__")
    period = period or "ALL"
    fn = f"{base}__{period}.npy"
    np.save(f"{out}/{fn}", np.ascontiguousarray(np.asarray(f[name]), dtype=np.float64))
    index.append({"name": base, "period": period, "file": fn})
f.close()
json.dump(index, open(f"{out}/index.json", "w"), indent=1)
print(len(index), "matrices", Z, "zones")
