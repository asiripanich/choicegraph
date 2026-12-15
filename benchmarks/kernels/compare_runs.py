"""Two saved runs side by side: do they make the same choices, and how long did each step take?

    python benchmarks/kernels/compare_runs.py BEFORE AFTER [--json OUT]

BEFORE and AFTER are folders written by `choicegraph run PROJECT --out FOLDER` with
`outputs: saved_run: true` or the default of the starter projects, which keep the choice
log. Every logged choice is matched by model, year and chooser. The script exits 1 when
any choice differs, so a kernel PR can use it as its parity check.

A step's seconds move by a tenth or more from one run to the next. Give several runs of
each side, separated by commas (BEFORE1,BEFORE2,BEFORE3), to compare medians: the choices
are then compared between the first run of each side.
"""

import argparse
import glob
import json
import sys

import polars as pl

KEY = ["model", "year", "key"]


def choices(folder: str) -> pl.DataFrame:
    files = glob.glob(f"{folder}/log/choices/**/*.parquet", recursive=True)
    if not files:
        raise SystemExit(f"{folder}: no choice log (log/choices); run with --out and a saved run")
    return pl.concat([pl.read_parquet(f) for f in files], how="diagonal_relaxed")


def steps(folders: list[str]) -> pl.DataFrame:
    """Each step's median seconds and memory over the runs, in the first run's order."""
    runs = [pl.read_csv(f"{folder}/steps.csv").with_row_index("order") for folder in folders]
    return (
        pl.concat(runs)
        .group_by("name")
        .agg(
            pl.col("order").first(),
            pl.col("seconds").median(),
            pl.col("rows").first(),
            pl.col("memory_gb").median(),
            pl.col("peak_gb").median(),
        )
        .sort("order")
        .drop("order")
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("--json")
    cli.add_argument("--least", type=float, default=0.5, help="list steps that take at least this many seconds")
    args = cli.parse_args()

    before, after = args.before.split(","), args.after.split(",")
    a, b = choices(before[0]), choices(after[0])
    both = a.join(b, on=KEY, how="full", suffix="_after")
    differ = both.filter(
        (pl.col("option") != pl.col("option_after")) | pl.col("option").is_null() | pl.col("option_after").is_null()
    )
    finite = pl.col("logsum").is_finite() & pl.col("logsum_after").is_finite()
    logsum = both.select((pl.col("logsum") - pl.col("logsum_after")).abs().filter(finite).max()).item()
    prob = both.select((pl.col("prob") - pl.col("prob_after")).abs().max()).item()
    print(f"choices: {a.height:,} before, {b.height:,} after, {differ.height:,} differ")
    if differ.height:
        print(differ.group_by("model").len().sort("len", descending=True))
    print(f"largest difference: logsum {logsum:.3g}, probability {prob:.3g}")

    table = steps(before).join(steps(after), on="name", how="full", suffix="_after", coalesce=True)
    shown = table.filter((pl.col("seconds") >= args.least) | (pl.col("seconds_after") >= args.least))
    print(f"\nmedian of {len(before)} and {len(after)} runs" if len(before) + len(after) > 2 else "")
    print(f"{'step':40s} {'before s':>9s} {'after s':>9s} {'rows':>9s} {'GB before':>9s} {'GB after':>9s}")
    for r in shown.iter_rows(named=True):
        gb = [f"{v:9.2f}" if v is not None else " " * 9 for v in (r["memory_gb"], r["memory_gb_after"])]
        secs = [f"{v:9.2f}" if v is not None else " " * 9 for v in (r["seconds"], r["seconds_after"])]
        print(f"{r['name']:40s} {secs[0]} {secs[1]} {r['rows'] or '':>9} {gb[0]} {gb[1]}")
    total = table.select(pl.col("seconds").sum(), pl.col("seconds_after").sum()).row(0)
    peak = table.select(pl.col("memory_gb").max(), pl.col("memory_gb_after").max()).row(0)
    print(f"{'all steps':40s} {total[0]:9.2f} {total[1]:9.2f} {'':>9s} {peak[0]:9.2f} {peak[1]:9.2f}")
    if args.json:
        out = {
            "runs": {"before": len(before), "after": len(after)},
            "choices": a.height,
            "differ": differ.height,
            "seconds": {"before": total[0], "after": total[1]},
            "memory_gb": {"before": peak[0], "after": peak[1]},
            "steps": table.to_dicts(),
        }
        with open(args.json, "w") as f:
            json.dump(out, f, indent=1)
    sys.exit(1 if differ.height or a.height != b.height else 0)
