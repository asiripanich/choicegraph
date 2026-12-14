"""NumPy reference path vs compiled Numba kernel for destination x mode.

Same specs, same weighted segments, growing zone counts. Reports warm run
time, peak memory (tracemalloc) and the largest matrix-cell difference.
The NumPy path is skipped where its memory would not fit this machine.
"""

import os
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np

from choicegraph import compile_model, load_spec, od_matrices
from choicegraph.engine import BRANCH_ID
from choicegraph.fused import compile_fused
from run_fractional import KEYS, dest, mode, tours_from_segments
from toy_data import build_fractional_context

HERE = Path(__file__).parent
NUMPY_MAX_ZONES = int(os.environ.get("NUMPY_MAX_ZONES", 150))


def numpy_path(ctx, dest=dest, mode=mode):
    tours = dest.bind(ctx).branch(weight="w", into="dest_zone")
    totals = mode.bind(ctx.with_table("tours", tours, id_column=BRANCH_ID)).aggregate(weight="w", by=KEYS)
    return od_matrices(totals, ctx.skims.zone_ids, orig="home_zone", dest="dest_zone")


def measure(fn, ctx):
    t0 = time.perf_counter()
    out = fn(ctx)
    elapsed = time.perf_counter() - t0
    tracemalloc.start()
    fn(ctx)
    peak = tracemalloc.get_traced_memory()[1] / 2**20
    tracemalloc.stop()
    return out, elapsed, peak


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "wtp":  # the 7-mode WTP model instead of the 4-mode one
        args = args[1:]
        mode = compile_model(load_spec(HERE / "specs/tour_mode_wtp.yaml"))
        dest = compile_model(dest.spec, submodels={"tour_mode": mode})
        print("model: specs/tour_mode_wtp.yaml (7 modes, WTP space, Box-Cox)")
    fused = compile_fused(dest, mode)
    sizes = [int(z) for z in args] or [8, 50, 100, 150, 400, 1000]
    fused.run(tours_from_segments(build_fractional_context()), "w")  # JIT warm-up
    print(
        f"{'zones':>6} {'rows':>8} | {'numpy s':>8} {'numpy MB':>9} | {'numba s':>8} {'numba MB':>9} | "
        f"{'speed-up':>8} {'max diff':>9}"
    )
    for Z in sizes:
        ctx = tours_from_segments(build_fractional_context(zones=Z))
        rows = ctx.table("tours").height
        M, t_nb, m_nb = measure(lambda c: fused.run(c, "w"), ctx)
        if Z <= NUMPY_MAX_ZONES:
            R, t_np, m_np = measure(lambda c: numpy_path(c, dest, mode), ctx)
            diff = max(np.abs(M[k] - R.get(k, 0.0)).max() for k in M)
            print(
                f"{Z:>6} {rows:>8,} | {t_np:>8.3f} {m_np:>9.0f} | {t_nb:>8.3f} {m_nb:>9.0f} | "
                f"{t_np / t_nb:>7.0f}x {diff:>9.1e}"
            )
        else:
            print(f"{Z:>6} {rows:>8,} | {'skipped':>8} {'':>9} | {t_nb:>8.3f} {m_nb:>9.0f} |")
