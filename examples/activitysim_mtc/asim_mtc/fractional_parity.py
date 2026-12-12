"""Fractional runs (coarse STM-style segments) on each micro run's inputs, against the ActivitySim band.

python -m asim_mtc.fractional_parity OUT_CSV --ours DIR ... --asim DIR ...
Uses the same metric names and the same pass rule as asim_mtc.compare."""

from __future__ import annotations
import argparse
import polars as pl
from asim_mtc import compare, fractional

MAP = {  # fractional step/by -> compare metric prefix
    ("auto_ownership", "all"): (
        "auto ownership",
        lambda a: f"households with {a[-1]}{'+' if a[-1] == '4' else ''} cars",
    ),
    ("tour_mode (coarse)", "mandatory"): ("tour mode", lambda a: f"mandatory {a}"),
    ("tour_mode (coarse)", "non_mandatory"): ("tour mode", lambda a: f"non_mandatory {a}"),
    ("tour_mode (coarse)", "joint"): ("tour mode", lambda a: f"joint {a}"),
    ("trip_mode (coarse)", "all"): ("trip mode", lambda a: f"all trips {a}"),
}


def frac_frame(dirs) -> pl.DataFrame:
    out = []
    for i, d in enumerate(dirs):
        res, _ = fractional.run(d)
        for r in res.iter_rows(named=True):
            key = (r["step"], r["by"])
            if key in MAP:
                sec, name = MAP[key]
                out.append((sec, name(r["alternative"]), "share", r["segments"], i))
            elif r["step"] == "non_mandatory_tour_destination (coarse)" and r["by"].startswith("mean distance"):
                out.append(("tour destination", "mean non_mandatory tour distance (miles)", "rate", r["segments"], i))
    return pl.DataFrame(out, schema=["section", "metric", "kind", "value", "run"], orient="row").with_columns(
        source=pl.lit("fractional")
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--ours", nargs="+", required=True)
    ap.add_argument("--asim", nargs="+", required=True)
    a = ap.parse_args()
    fr = frac_frame(a.ours)
    asim = compare.frame(a.asim, 1, "asim")
    asim = asim.join(fr.select("section", "metric").unique(), on=["section", "metric"], how="semi")
    res = compare.compare(fr, asim)
    res.write_csv(a.out)
    with pl.Config(tbl_rows=100, tbl_width_chars=200, fmt_str_lengths=50):
        print(res.select("section", "metric", "ours_mean", "asim_mean", "asim_sd", "z", "verdict"))
