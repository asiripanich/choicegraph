"""The zone accessibility steps alone: python zone_steps.py DATA [HOUSEHOLDS]"""

import sys
import time

from common import Sampler, footprint_mb, open_mtc

p = open_mtc(sys.argv[1], households=int(sys.argv[2]) if len(sys.argv) > 2 else 300, steps=3)
whole, sampler = p._run_step, Sampler()
sampler.start()


def run(pkg, step, year, mode):
    before, t = footprint_mb(), time.perf_counter()
    sampler.reset()
    out = whole(pkg, step, year, mode)
    if "accessib" in step.label:
        print(f"{step.label}: {time.perf_counter() - t:.1f} s, +{sampler.peak - before:.0f} MB", flush=True)
    return out


p._run_step = run
p.simulate()
