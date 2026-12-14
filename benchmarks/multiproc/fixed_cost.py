"""Seconds a run spends whatever its size: python fixed_cost.py DATA HOUSEHOLDS [HOUSEHOLDS ...]

Each size runs twice: as a run does today, and with every step's spec already read and
compiled, as a worker that keeps its project open between blocks would."""

import sys
import time

from common import open_mtc

data = sys.argv[1]
open_mtc(data, households=100).simulate()  # Numba's kernels and the file cache
for n in map(int, sys.argv[2:]):
    for ready in (False, True):
        p = open_mtc(data, households=n, reasons="1%")
        if ready:
            for _ in p.models():
                pass
        t = time.perf_counter()
        p.simulate()
        print(
            f"{n} households, specs {'ready' if ready else 'read in the run'}: {time.perf_counter() - t:.1f} s",
            flush=True,
        )
