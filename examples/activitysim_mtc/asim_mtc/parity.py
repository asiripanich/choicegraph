"""Full parity check: our chain against ActivitySim's, in micro and fractional mode.

python -m asim_mtc.parity [--seeds 10] [--parallel 3]

1. Runs our chain for seeds 1..N into runs/stm<k>/ (or $PORT_OURS_RUNS; skipped where a run
   is already there).
2. Chain level, micro: key metrics of our N runs against ActivitySim's runs in
   activitysim/runs/ind*/ (./run_activitysim.sh chain), see asim_mtc.compare.
3. Chain level, fractional: auto ownership, tour mode, trip mode and non-mandatory tour
   destination run on weighted segments built from each of our runs' inputs, against
   the same ActivitySim runs, see asim_mtc.fractional_parity.
4. Step level: a summary of results/check_<step>.csv, if `python -m asim_mtc.chain check`
   has been run.

Writes results/chain_parity.csv, results/fractional_parity.csv, results/fractional_stm1.csv
and results/step_parity.csv. With 10 seeds the runs take about 2 minutes on 3 cores.
"""

from __future__ import annotations
import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

from asim_mtc import compare, fractional, fractional_parity
from asim_mtc.common import HERE, RESULTS, RUNS

OURS = Path(os.environ.get("PORT_OURS_RUNS", HERE / "runs"))


def run_ours(seeds: int, parallel: int) -> list[Path]:
    dirs = [OURS / f"stm{k}" for k in range(1, seeds + 1)]
    todo = [d for d in dirs if not (d / "final_trips.parquet").exists()]

    def one(d: Path):
        k = d.name.removeprefix("stm")
        subprocess.run(
            [sys.executable, "-m", "asim_mtc.chain", "run", k, str(d)], check=True, stdout=subprocess.DEVNULL
        )
        print(f"ran {d.name}", flush=True)

    with ThreadPoolExecutor(parallel) as ex:
        list(ex.map(one, todo))
    return dirs


def asim_runs() -> list[Path]:
    dirs = sorted(d for d in RUNS.glob("ind*") if (d / "final_trips.csv").exists())
    if not dirs:
        raise SystemExit(f"no ActivitySim runs in {RUNS}/ind*: run ./run_activitysim.sh chain")
    return dirs


def step_summary() -> pl.DataFrame | None:
    """One row per checked model from results/check_*.csv. `max_abs_z` is over cells where either side
    counts at least 5 (a cell with 0 expected and 1 observed has a large z that means nothing);
    `rare_cells_z_over_3` counts the rest. trip_scheduling's `cond` rows are a diagnostic on a selected
    sample (see models/trip_scheduling.py) and are left out; its `sim` rows are the check."""
    frames = []
    for f in sorted(RESULTS.glob("check_*.csv")):
        df = pl.read_csv(f, infer_schema_length=10000)
        if "z" not in df.columns or "step" not in df.columns:
            continue
        frames.append(
            df.select(
                pl.col("step").cast(pl.Utf8),
                *(pl.col(c).cast(pl.Float64, strict=False) for c in ("expected", "asim", "z")),
            )
        )
    if not frames:
        return None
    df = pl.concat(frames).drop_nulls("z").filter(pl.col("z").is_finite())
    parts = pl.col("step").str.split(":")
    df = df.with_columns(model=parts.list.first(), part=parts.list.get(1, null_on_oob=True).fill_null(""))
    df = df.filter(~((pl.col("model") == "trip_scheduling") & pl.col("part").str.starts_with("cond")))
    big = (pl.col("expected") >= 5) | (pl.col("asim") >= 5)
    z = pl.col("z").abs()
    return (
        df.group_by("model")
        .agg(
            pl.len().alias("cells"),
            z.filter(big).max().fill_null(0.0).round(2).alias("max_abs_z"),
            (z.filter(big) > 2).sum().alias("cells_z_over_2"),
            (z.filter(big) > 3).sum().alias("cells_z_over_3"),
            (z.filter(~big) > 3).sum().alias("rare_cells_z_over_3"),
        )
        .sort("model")
        .rename({"model": "step"})
    )


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m asim_mtc.parity")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--parallel", type=int, default=3)
    a = ap.parse_args(argv)
    RESULTS.mkdir(parents=True, exist_ok=True)
    t = time.time()
    ours, asim = run_ours(a.seeds, a.parallel), asim_runs()
    print(f"our runs ready in {time.time() - t:.0f}s; {len(ours)} ours vs {len(asim)} ActivitySim")

    chain = compare.compare(compare.frame(ours, 0, "ours"), compare.frame(asim, 1, "asim"))
    chain.write_csv(RESULTS / "chain_parity.csv")

    fr = fractional_parity.frac_frame(ours)
    asim_fr = compare.frame(asim, 1, "asim").join(
        fr.select("section", "metric").unique(), on=["section", "metric"], how="semi"
    )
    frac = compare.compare(fr, asim_fr)
    frac.write_csv(RESULTS / "fractional_parity.csv")
    fractional.run(str(ours[0]), str(RESULTS / f"fractional_{ours[0].name}.csv"))

    with pl.Config(tbl_rows=100, tbl_width_chars=160, fmt_str_lengths=60):
        for label, res in (("micro", chain), ("fractional", frac)):
            print(f"\n{label}: {(res['verdict'] == 'pass').sum()} of {res.height} metrics pass")
            print(
                res.group_by("section", maintain_order=True).agg(
                    pl.len().alias("metrics"),
                    (pl.col("verdict") == "pass").sum().alias("pass"),
                    pl.col("z").abs().max().round(2).alias("max_abs_z"),
                )
            )
            diff = res.filter(pl.col("verdict") == "differs")
            if diff.height:
                print(diff.select("section", "metric", "ours_mean", "asim_mean", "asim_sd", "z"))
        steps = step_summary()
        if steps is not None:
            steps.write_csv(RESULTS / "step_parity.csv")
            print("\nstep level:")
            print(steps)


if __name__ == "__main__":
    main()
