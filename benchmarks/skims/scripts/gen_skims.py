"""Make synthetic STM-sized skims and write them as OMX the way the openmatrix
library writes by default (float64, zlib level 1 + shuffle, PyTables' own chunk
shape). Values are built to look like assignment output: distance-based times
with congestion by period and noise in every digit, transit missing for about a
third of pairs (stored as 0), stepped fares and integer transfers.

usage: gen_skims.py OUT.omx [ZONES] [PERIODS]
"""

import sys
import time

import numpy as np
import openmatrix as omx

out = sys.argv[1]
Z = int(sys.argv[2]) if len(sys.argv) > 2 else 5000
PERIODS = (sys.argv[3] if len(sys.argv) > 3 else "AM,IP,PM,EV,NT").split(",")
rng = np.random.default_rng(42)

# zones: dense centre, sparse outskirts (km)
r = rng.gamma(2.0, 8.0, Z)
th = rng.uniform(0, 2 * np.pi, Z)
x, y = r * np.cos(th), r * np.sin(th)
dist = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :]).astype(np.float32)
dist *= rng.uniform(1.15, 1.45, (Z, Z)).astype(np.float32)  # circuity
np.fill_diagonal(dist, rng.uniform(0.3, 1.5, Z).astype(np.float32))  # intrazonal
centre = np.exp(-r / 10.0).astype(np.float32)  # congestion exposure
pt_ok = (rng.random((Z, Z)) > 0.33) & (dist < 80)
np.fill_diagonal(pt_ok, False)
cong = {"AM": 1.6, "IP": 1.15, "PM": 1.55, "EV": 1.05, "NT": 1.0}


def noise(scale=0.05):
    return (1 + rng.normal(0, scale, (Z, Z))).astype(np.float32)


def measures(p):
    c = cong.get(p, 1.2)
    exposure = 1 + (c - 1) * (centre[:, None] + centre[None, :]) / 2
    car_time = dist / 50 * 60 * exposure * noise()
    yield "CAR_TIME", car_time
    yield "CAR_DIST", dist * noise(0.01)
    yield (
        "CAR_TOLL",
        np.where((centre[:, None] + centre[None, :]) > 0.9, np.round(dist * 0.12, 2), 0).astype(np.float32),
    )
    ivt = np.where(pt_ok, dist / 28 * 60 * noise(0.1), 0)
    yield "PT_IVT", ivt
    yield "PT_WAIT", np.where(pt_ok, rng.gamma(2, 4 * c, (Z, Z)), 0)
    yield "PT_ACC", np.where(pt_ok, rng.gamma(3, 2.5, (Z, Z)), 0)
    yield "PT_EGR", np.where(pt_ok, rng.gamma(3, 2.5, (Z, Z)), 0)
    yield "PT_FARE", np.where(pt_ok, np.select([dist < 10, dist < 20, dist < 35], [3.2, 4.0, 5.1], 6.6), 0)
    yield "PT_XFERS", np.where(pt_ok, np.minimum(dist // 15, 4), 0)
    yield "PT_GENCOST", np.where(pt_ok, ivt * 1.0 + 2 * c * 4 * 2 + 15, 0) * noise(0.02)
    yield "WALK_TIME", np.where(dist < 6, dist / 4.8 * 60 * noise(0.03), 0)
    yield "BIKE_TIME", np.where(dist < 25, dist / 16 * 60 * noise(0.03), 0)


t0 = time.time()
with omx.open_file(out, "w") as f:
    f.create_mapping("zone_number", np.arange(1001, 1001 + Z))  # real-looking zone ids, not 0..Z-1
    for p in PERIODS:
        for name, m in measures(p):
            f[f"{name}__{p}"] = np.asarray(m, dtype=np.float64)  # most tools write doubles
        print(p, f"{time.time() - t0:.0f}s", flush=True)
    n = len(f.list_matrices())
    print(
        "matrices",
        n,
        "zones",
        Z,
        "chunks",
        f[f"CAR_TIME__{PERIODS[0]}"].chunks,
        "compression",
        f[f"CAR_TIME__{PERIODS[0]}"].compression,
    )
