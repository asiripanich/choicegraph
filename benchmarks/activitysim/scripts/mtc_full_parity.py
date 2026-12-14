"""The 10-seed parity check of the starter MTC project against ActivitySim, every model.

    python benchmarks/activitysim/scripts/mtc_full_parity.py run SEED OUT DATA SKIMS [--method eet]
    python benchmarks/activitysim/scripts/mtc_full_parity.py compare ASIM OURS [--json FILE]

`run` runs the starter project once on every household, with the given seed, and
writes each entity's table to OUT/runSEED (parquet), with the shadow pricing fit.
DATA is prototype_mtc's data folder, SKIMS a folder for the float32 skim store.
--method eet runs it with explicit error terms, to set beside ActivitySim's runs with
use_explicit_error_terms (asim_reference.py --eet).

`compare` reads ActivitySim's runs in ASIM/runK (from asim_reference.py on
prototype_mtc_extended, every model to trip_mode_choice, independent seeds) and ours
in OURS/runK, works out the same summaries from each run (shares, means and counts
per household, from every model's choices), and compares the means over the runs:
each cell's difference in standard errors of the difference of the means. With
independent runs about 6% of cells land over 2 se and 0.8% over 3 se by chance
(t with about 18 degrees of freedom).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl

ENTITIES = ("households", "persons", "tours", "trips", "vehicles", "tour_participants")


def run(seed: int, out: Path, data: str, skims: str, method: str | None = None) -> None:
    import choicegraph
    from choicegraph.core.project import Project, ProjectDecl

    mtc = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
    decl = replace(ProjectDecl.load(mtc), seed=seed)
    p = Project(replace(decl, method=method) if method else decl, data_dir=data, skim_store=skims)
    t = time.time()
    p.simulate()
    d = out / f"run{seed}"
    d.mkdir(parents=True, exist_ok=True)
    for ent in ENTITIES:
        p.view(ent, p.decl.base_year).write_parquet(d / f"{ent}.parquet")
    for (_, model), r in p.results.items():
        if r.shadow is not None:
            r.shadow.write_parquet(d / f"shadow_{model}.parquet")
    print(f"seed {seed}: {time.time() - t:.0f} s")


# ---- the same tables from both sides, with ActivitySim's column names --------------


def _none(c: str) -> pl.Expr:
    return pl.col(c).cast(pl.String).fill_null("none").replace({"": "none", "None": "none"})


def asim_tables(d: Path) -> dict[str, pl.DataFrame]:
    r = {t: pl.read_csv(d / f"final_{t}.csv", infer_schema_length=None) for t in ENTITIES[:5]}
    v = r["vehicles"]
    parts = v["vehicle_type"].str.split("_")
    r["vehicles"] = v.with_columns(
        body_type=parts.list.get(0), age=parts.list.get(1).cast(pl.Int64), fuel_type=parts.list.get(2)
    )
    r["tour_participants"] = pl.read_csv(d / "final_joint_tour_participants.csv")
    return r


def our_tables(d: Path) -> dict[str, pl.DataFrame]:
    r = {t: pl.read_parquet(d / f"{t}.parquet") for t in ENTITIES}
    r["households"] = r["households"].rename(
        {
            "escort_outbound": "school_escorting_outbound",
            "escort_inbound": "school_escorting_inbound",
            "escort_outbound_cond": "school_escorting_outbound_cond",
        }
    )
    r["tours"] = r["tours"].rename({"person": "person_id", "parent_tour": "parent_tour_id"})
    r["trips"] = r["trips"].rename({"tour": "tour_id", "person": "person_id"})
    r["vehicles"] = r["vehicles"].rename({"household": "household_id"})
    return r


# ---- summaries: each returns {label: value} for one run ----------------------------


def shares(df: pl.DataFrame, col: str, by: str | None = None, prefix: str = "") -> dict[str, float]:
    """The share of rows taking each value of col (within each value of by)."""
    df = df.with_columns(_none(col).alias("_v"), *([_none(by).alias("_b")] if by else []))
    g = ["_b", "_v"] if by else ["_v"]
    c = df.group_by(g).len()
    tot = c.group_by("_b").agg(pl.col("len").sum().alias("n")) if by else None
    out = {}
    for row in c.iter_rows(named=True):
        n = tot.filter(pl.col("_b") == row["_b"])["n"][0] if by else len(df)
        key = f"{prefix}{col}={row['_v']}" + (f" | {by}={row['_b']}" if by else "")
        out[key] = row["len"] / n
    return out


def per_household(df: pl.DataFrame, col: str, hh: int, prefix: str) -> dict[str, float]:
    """How many rows take each value of col, per household."""
    c = df.with_columns(_none(col).alias("_v")).group_by("_v").len()
    return {f"{prefix}{col}={v} per household": n / hh for v, n in c.iter_rows()}


def means(df: pl.DataFrame, cols: list[str], by: str | None = None, prefix: str = "") -> dict[str, float]:
    if by is None:
        return {f"{prefix}mean {c}": float(df[c].cast(pl.Float64).mean() or 0) for c in cols}
    g = df.with_columns(_none(by).alias("_b")).group_by("_b").agg(pl.col(c).cast(pl.Float64).mean() for c in cols)
    return {
        f"{prefix}mean {c} | {by}={b}": v
        for row in g.iter_rows(named=True)
        for c in cols
        if (b := row["_b"]) and (v := row[c]) is not None
    }


SUMMARIES: dict[str, Callable[[dict[str, pl.DataFrame]], dict[str, float]]] = {}


def summary(model: str):
    def deco(fn):
        SUMMARIES[model] = fn
        return fn

    return deco


@summary("school and workplace location")
def _location(t):
    p = t["persons"]
    st = p.filter(pl.col("school_zone_id") > 0)
    wk = p.filter(pl.col("workplace_zone_id") > 0)
    return {
        **shares(st, "school_zone_id", "school_segment"),
        **shares(wk, "workplace_zone_id"),
        **means(st, ["distance_to_school"], "school_segment"),
        **means(wk, ["distance_to_work"]),
        "share of persons with a school zone": len(st) / len(p),
        "share of persons with a work zone": len(wk) / len(p),
    }


@summary("auto ownership")
def _auto(t):
    return shares(t["households"], "auto_ownership")


@summary("vehicle type choice")
def _vehicles(t):
    v, hh = t["vehicles"], len(t["households"])
    return {
        "vehicles per household": len(v) / hh,
        **shares(v, "body_type"),
        **shares(v, "fuel_type"),
        **means(v, ["age"]),
    }


@summary("free parking")
def _parking(t):
    return shares(t["persons"].filter(pl.col("workplace_zone_id") > 0), "free_parking_at_work")


@summary("cdap")
def _cdap(t):
    return shares(t["persons"], "cdap_activity", "ptype")


@summary("mandatory tour frequency")
def _mtf(t):
    return shares(t["persons"].filter(pl.col("cdap_activity") == "M"), "mandatory_tour_frequency", "ptype")


def _tours(t, cat):
    return t["tours"].filter(pl.col("tour_category") == cat)


@summary("mandatory tour scheduling")
def _mts(t):
    return means(_tours(t, "mandatory"), ["start", "end", "duration"], "tour_type")


@summary("school escorting")
def _escort(t):
    h = t["households"]
    out = {}
    for c in ("school_escorting_outbound", "school_escorting_inbound", "school_escorting_outbound_cond"):
        v = h.with_columns(_none(c).alias(c))
        out[f"share of households escorting, {c}"] = v.filter(~pl.col(c).is_in(["none", "1"])).height / len(h)
    tours = t["tours"]
    out["escort tours (school escorting) per household"] = tours.filter(
        (pl.col("school_esc_outbound").cast(pl.String).fill_null("") != "")
        | (pl.col("school_esc_inbound").cast(pl.String).fill_null("") != "")
    ).height / len(h)
    return out


@summary("joint tour frequency, composition, participation")
def _joint(t):
    hh = len(t["households"])
    j = _tours(t, "joint")
    return {
        **per_household(j, "tour_type", hh, "joint "),
        **shares(j, "composition"),
        **means(j, ["number_of_participants"]),
        "joint tour participants per household": len(t["tour_participants"]) / hh,
    }


@summary("joint tour destination and scheduling")
def _jtd(t):
    return means(_tours(t, "joint"), ["start", "end", "duration"])


@summary("non-mandatory tour frequency")
def _nmtf(t):
    hh = len(t["households"])
    return per_household(_tours(t, "non_mandatory"), "tour_type", hh, "non-mandatory ")


@summary("non-mandatory tour scheduling")
def _nmts(t):
    return means(_tours(t, "non_mandatory"), ["start", "end", "duration"], "tour_type")


@summary("tour mode choice")
def _tmc(t):
    return shares(t["tours"].filter(pl.col("tour_category") != "atwork"), "tour_mode", "tour_category")


@summary("at-work subtours (frequency, destination, scheduling, mode)")
def _atwork(t):
    work = t["tours"].filter(pl.col("tour_type") == "work")
    a = _tours(t, "atwork")
    return {
        **shares(work, "atwork_subtour_frequency"),
        **means(a, ["start", "end", "duration"]),
        **shares(a, "tour_mode"),
    }


@summary("stop frequency")
def _stops(t):
    return shares(t["tours"], "stop_frequency", "tour_category")


@summary("trip purpose, destination, scheduling")
def _trips(t):
    tr, hh = t["trips"], len(t["households"])
    inter = tr.filter(pl.col("trip_num") < pl.col("trip_count"))  # stops: not the tour's last trip
    return {
        "trips per household": len(tr) / hh,
        **shares(inter, "purpose", "primary_purpose", "stop "),
        **means(tr, ["depart"], "primary_purpose"),
        "share of trips going out": float(tr["outbound"].cast(pl.Float64).mean() or 0),
    }


@summary("trip mode choice")
def _tripmode(t):
    return shares(t["trips"], "trip_mode")


# ---- compare ------------------------------------------------------------------------


def compare(asim: Path, ours: Path) -> dict:
    a_runs = sorted(p for p in asim.glob("run*") if (p / "final_trips.csv").exists())
    o_runs = sorted(p for p in ours.glob("run*") if (p / "trips.parquet").exists())
    a_t = [asim_tables(d) for d in a_runs]
    o_t = [our_tables(d) for d in o_runs]
    report = {"activitysim_runs": len(a_runs), "choicegraph_runs": len(o_runs), "models": {}}
    for model, fn in SUMMARIES.items():
        A = [fn(t) for t in a_t]
        O = [fn(t) for t in o_t]
        labels = sorted(set().union(*A, *O))
        a = np.array([[r.get(k, 0.0) for k in labels] for r in A])
        o = np.array([[r.get(k, 0.0) for k in labels] for r in O])
        se = np.sqrt(a.var(0, ddof=1) / len(a) + o.var(0, ddof=1) / len(o))
        diff = o.mean(0) - a.mean(0)
        z = np.where(se > 0, diff / np.where(se > 0, se, 1), np.where(np.abs(diff) > 1e-12, np.inf, 0.0))
        worst = int(np.argmax(np.abs(z)))
        report["models"][model] = {
            "cells": len(labels),
            "over_2_se": int((np.abs(z) > 2).sum()),
            "over_3_se": int((np.abs(z) > 3).sum()),
            "largest": {
                "cell": labels[worst],
                "se": round(float(z[worst]), 2),
                "activitysim": round(float(a.mean(0)[worst]), 4),
                "choicegraph": round(float(o.mean(0)[worst]), 4),
            },
            "over_3": [
                {
                    "cell": labels[i],
                    "se": round(float(z[i]), 2),
                    "activitysim": round(float(a.mean(0)[i]), 4),
                    "choicegraph": round(float(o.mean(0)[i]), 4),
                }
                for i in np.argsort(-np.abs(z))
                if abs(z[i]) > 3
            ],
        }
    return report


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = a.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("seed", type=int)
    r.add_argument("out", type=Path)
    r.add_argument("data")
    r.add_argument("skims")
    r.add_argument("--method", choices=["monte_carlo", "eet"])
    c = sub.add_parser("compare")
    c.add_argument("asim", type=Path)
    c.add_argument("ours", type=Path)
    c.add_argument("--json", type=Path)
    o = a.parse_args(argv)
    if o.cmd == "run":
        run(o.seed, o.out, o.data, o.skims, o.method)
        return
    rep = compare(o.asim, o.ours)
    for m, s in rep["models"].items():
        lg = s["largest"]
        print(
            f"{m}: {s['cells']} cells, {s['over_2_se']} over 2 se, {s['over_3_se']} over 3 se; "
            f"largest {lg['se']} se ({lg['cell']}: {lg['activitysim']} vs {lg['choicegraph']})"
        )
    if o.json:
        o.json.write_text(json.dumps(rep, indent=1) + "\n")


if __name__ == "__main__":
    sys.exit(main())
