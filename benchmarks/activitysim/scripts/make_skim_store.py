"""Convert ActivitySim's skims.omx to a choicegraph skim store (float32, one .npy per
matrix, memory-mapped on open). Skims without a period (DIST, DISTWALK, ...) are stored
once and serve every period. ActivitySim's transit names WLK_LOC_WLK_X and WLK_HVY_WLK_X
become WALK_LOC_X and WALK_HVY_X, the names the MTC-lite spec uses.

usage: make_skim_store.py SKIMS_OMX OUT_DIR"""

import sys

import h5py

from choicegraph import convert_omx

ALIASES = {"WLK_LOC_WLK_": "WALK_LOC_", "WLK_HVY_WLK_": "WALK_HVY_"}

src, out = sys.argv[1:3]
with h5py.File(src, "r") as f:
    names = list(f["data"].keys())
rename = {n: new + n[len(old) :] for n in names for old, new in ALIASES.items() if n.startswith(old)}
convert_omx(src, out, rename=rename, overwrite=True)
