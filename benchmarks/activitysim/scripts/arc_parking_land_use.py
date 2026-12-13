"""prototype_arc's land use with parking, so its parking_location step has choosers.

    python arc_parking_land_use.py ARC_DATA OUT_DATA

The example's land use has no parking (PARKTOT and PARKING_ZONE are 0 everywhere), so
the step, which the example leaves switched off, would find no trips. This writes a
copy where zones 126 to 134 are the CBD (areatype 1) with parking, and zones 114 and 135
are parking zones outside it, with seeded made-up spaces, rates and free shares. The
other files are linked from ARC_DATA."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
for f in src.iterdir():
    if f.name != "land_use.csv" and not (out / f.name).exists():
        (out / f.name).symlink_to(f.resolve())
land = pd.read_csv(src / "land_use.csv")
rng = np.random.default_rng(1)
cbd = land.zone_id.between(126, 134)
parking = cbd | land.zone_id.isin([114, 135])
n = int(parking.sum())
land.loc[cbd, "areatype"] = 1
land.loc[parking, "PARKTOT"] = rng.integers(100, 1000, n)
land.loc[parking, "PARKLNG"] = rng.integers(0, 500, n)
land.loc[parking, "PROPFREE"] = rng.choice([0.0, 0.1, 0.5, 0.8, 1.0], n)
land.loc[parking, "PARKRATE"] = rng.uniform(0.5, 3.0, n).round(2)
land.loc[parking, "PARKING_ZONE"] = 1
land.to_csv(out / "land_use.csv", index=False)
print(f"{n} parking zones, {int(cbd.sum())} in the CBD")
