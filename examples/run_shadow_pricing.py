"""Shadow pricing: work destinations constrained to jobs, then a project run
under each appraisal treatment.

    python examples/run_shadow_pricing.py
"""

import tempfile
import time
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph import DataContext, Skims, compile_model, load_spec, run_destination, solve_shadow_prices
from choicegraph.fused import compile_fused
from run_fractional import mode, tours_from_segments
from toy_data import build_fractional_context

HERE = Path(__file__).parent
dest = compile_model(load_spec(HERE / "specs/work_destination_sp.yaml"), submodels={"tour_mode": mode})


def with_new_line(ctx, zone=105):
    """Project: car and PT in-vehicle times to and from one zone halved."""
    s = ctx.skims
    j = int(np.flatnonzero(s.zone_ids == zone)[0])
    mats = {}
    for (name, per), m in s._m.items():
        m = np.array(m, dtype=float)
        if name in ("car_time", "pt_ivt"):
            m[:, j] *= 0.5
            m[j, :] *= 0.5
        mats[(name, per)] = m
    return DataContext(ctx.tables, ctx.ids, ctx.relations, Skims(s.zone_ids, mats), ctx.zones)


if __name__ == "__main__":
    ctx = tours_from_segments(build_fractional_context())
    w = ctx.table("tours")["w"].to_numpy()

    t = time.perf_counter()
    base = run_destination(
        dest, ctx, weight="w", how="branch", save=Path(tempfile.gettempdir()) / "base_shadow_prices.parquet"
    )
    print(
        f"base: {base.shadow.iterations} iterations, max error {base.shadow.max_relative_error:.4%}, "
        f"{time.perf_counter() - t:.2f}s (NumPy)"
    )

    kernel = compile_fused(dest, mode)
    t = time.perf_counter()
    k = solve_shadow_prices(dest, ctx, "w", kernel=kernel, dtype=np.float32)
    print(
        f"kernel float32: {k.iterations} iterations, max error {k.max_relative_error:.4%}, "
        f"{time.perf_counter() - t:.2f}s incl. compile"
    )

    proj_ctx = with_new_line(ctx)
    print("\nproject run, zone 105 attractions and destination logsum gain per tour:")
    for treatment in ("solve", "freeze_prices", "freeze_locations"):
        proj = run_destination(dest, proj_ctx, weight="w", how="branch", base=base, treatment=treatment)
        att = proj.rows.filter(pl.col("dest_zone") == 105)["w"].sum()
        target = proj.shadow.report().filter(pl.col("zone") == 105)["target"].sum()
        line = f"  {treatment:17s} attractions {att:8.1f} (target {target:8.1f})"
        if treatment != "freeze_locations":
            for counted in (True, False):
                gain = proj.shadow.logsums(shadow=counted) - base.shadow.logsums(shadow=counted)
                line += f"  gain {'with' if counted else 'without'} sp {np.average(gain, weights=w):+.5f}"
        print(line)
