"""Chain-level parity: key metrics from our runs against ActivitySim's own seed-to-seed band.

python -m asim_mtc.compare OUT_CSV --ours DIR [DIR ...] --asim DIR [DIR ...]

Each DIR holds final_{households,persons,tours,trips}.csv (ActivitySim) or .parquet (ours).
For every metric we take the mean over our runs and over ActivitySim's runs and call it
 - "pass"   when the difference is not statistically significant (|z| < 3, z from the two
            sets of seed means), or when it is inside the practical tolerance below;
 - "differs" otherwise.
Tolerances (chosen to sit well inside what a calibration would accept, see PARITY.md):
 - shares: 1.0 percentage point absolute
 - rates and means (tours per person, distances, durations): 2 % relative
"""

from __future__ import annotations
import argparse
from pathlib import Path

import numpy as np
import polars as pl

from asim_mtc.common import EXAMPLE
from asim_mtc.inputs import period_of_hour

SHARE_TOL = 0.01
REL_TOL = 0.02
PTYPES = {
    1: "full-time worker",
    2: "part-time worker",
    3: "university student",
    4: "non-worker",
    5: "retired",
    6: "driving-age student",
    7: "school child",
    8: "preschool child",
}
PERIODS = ["EA", "AM", "MD", "PM", "EV"]


def _dist():
    import openmatrix as omx

    with omx.open_file(str(EXAMPLE / "data" / "skims.omx")) as f:
        return np.asarray(f["DIST"])


DIST = None


def _read(d: Path, name: str) -> pl.DataFrame:
    p = d / f"final_{name}.parquet"
    if p.exists():
        return pl.read_parquet(p)
    return pl.read_csv(d / f"final_{name}.csv", infer_schema_length=200000)


def _shares(s: pl.Series, cats=None) -> dict:
    vc = s.value_counts()
    tot = vc["count"].sum()
    out = {str(k): v / tot for k, v in zip(vc[s.name], vc["count"])}
    if cats is not None:
        out = {str(c): out.get(str(c), 0.0) for c in cats}
    return out


def _period(h: pl.Series) -> pl.Series:
    return pl.Series("period", period_of_hour(h.to_numpy()))


def metrics(d: Path, zone_base: int) -> list[tuple[str, str, str, float]]:
    """Return rows (section, metric, kind, value); kind is 'share' or 'rate'."""
    global DIST
    if DIST is None:
        DIST = _dist()
    hh, p, t, tr = (_read(d, k) for k in ("households", "persons", "tours", "trips"))
    rows = []

    def add(sec, name, kind, v):
        rows.append((sec, name, kind, float(v)))

    def dist(o, dz):
        return DIST[o.to_numpy() - zone_base, dz.to_numpy() - zone_base]

    # 1 auto ownership
    for k, v in _shares(hh["auto_ownership"].clip(0, 4), range(5)).items():
        add("auto ownership", f"households with {k}{'+' if k == '4' else ''} cars", "share", v)
    # 2 CDAP
    for k, v in _shares(p["cdap_activity"], "MNH").items():
        add("daily pattern (CDAP)", f"all persons {k}", "share", v)
    for code, label in PTYPES.items():
        sub = p.filter(pl.col("ptype") == code)["cdap_activity"]
        for k, v in _shares(sub, "MNH").items():
            add("daily pattern (CDAP)", f"{label} {k}", "share", v)
    # 3 long-term locations
    w = p.filter(pl.col("workplace_zone_id") >= zone_base)
    s = p.filter(pl.col("school_zone_id") >= zone_base)
    add(
        "work and school location",
        "workers with a usual workplace",
        "share",
        w.height / p.filter(pl.col("ptype").is_in([1, 2])).height,
    )
    add(
        "work and school location",
        "mean home-work distance (miles)",
        "rate",
        dist(w["home_zone_id"], w["workplace_zone_id"]).mean(),
    )
    add(
        "work and school location",
        "home-work intrazonal",
        "share",
        (w["home_zone_id"] == w["workplace_zone_id"]).mean(),
    )
    add(
        "work and school location",
        "mean home-school distance (miles)",
        "rate",
        dist(s["home_zone_id"], s["school_zone_id"]).mean(),
    )
    add(
        "work and school location", "home-school intrazonal", "share", (s["home_zone_id"] == s["school_zone_id"]).mean()
    )
    add(
        "work and school location",
        "workers with free parking",
        "share",
        w["free_parking_at_work"].cast(pl.Float64).mean(),
    )
    # 4 tour generation
    n = p.height
    add("tour generation", "tours per person", "rate", t.height / n)
    for cat in ("mandatory", "non_mandatory", "joint", "atwork"):
        add("tour generation", f"{cat} tours per person", "rate", (t["tour_category"] == cat).sum() / n)
    for tt in sorted(set(t["tour_type"].to_list())):
        add("tour generation", f"{tt} tours per person", "rate", (t["tour_type"] == tt).sum() / n)
    j = t.filter(pl.col("tour_category") == "joint")
    for k, v in _shares(j["composition"], ["adults", "children", "mixed"]).items():
        add("tour generation", f"joint tour party {k}", "share", v)
    add("tour generation", "people per joint tour", "rate", j["number_of_participants"].mean())
    # 5 tour destinations
    for cat in ("mandatory", "non_mandatory", "joint", "atwork"):
        x = t.filter(pl.col("tour_category") == cat)
        add("tour destination", f"mean {cat} tour distance (miles)", "rate", dist(x["origin"], x["destination"]).mean())
    # 6 tour time of day
    for k, v in _shares(_period(t["start"]), PERIODS).items():
        add("tour time of day", f"tours starting {k}", "share", v)
    for cat in ("mandatory", "non_mandatory", "joint", "atwork"):
        add(
            "tour time of day",
            f"mean {cat} tour duration (hours)",
            "rate",
            t.filter(pl.col("tour_category") == cat)["duration"].mean(),
        )
    # 7 tour mode
    modes = sorted(set(t["tour_mode"].to_list()))
    for k, v in _shares(t["tour_mode"], modes).items():
        add("tour mode", f"all tours {k}", "share", v)
    for cat in ("mandatory", "non_mandatory", "joint", "atwork"):
        for k, v in _shares(t.filter(pl.col("tour_category") == cat)["tour_mode"], modes).items():
            add("tour mode", f"{cat} {k}", "share", v)
    # 8 stops and trips
    add("stops and trips", "trips per tour", "rate", tr.height / t.height)
    tc = tr.group_by("tour_id").len()
    add("stops and trips", "tours with at least one stop", "share", (tc["len"] > 2).sum() / t.height)
    for k, v in _shares(tr["purpose"]).items():
        add("stops and trips", f"trip purpose {k}", "share", v)
    # 9 trip destination and timing
    add(
        "trip destination and timing",
        "mean trip distance (miles)",
        "rate",
        dist(tr["origin"], tr["destination"]).mean(),
    )
    inter = tr.filter(pl.col("trip_num") < pl.col("trip_count"))  # trips that end at a stop
    add(
        "trip destination and timing",
        "mean distance to a stop (miles)",
        "rate",
        dist(inter["origin"], inter["destination"]).mean(),
    )
    for k, v in _shares(_period(tr["depart"]), PERIODS).items():
        add("trip destination and timing", f"trips departing {k}", "share", v)
    # 10 trip mode
    tmodes = sorted(set(tr["trip_mode"].to_list()))
    for k, v in _shares(tr["trip_mode"], tmodes).items():
        add("trip mode", f"all trips {k}", "share", v)
    return rows


def frame(dirs, zone_base, label) -> pl.DataFrame:
    out = []
    for i, d in enumerate(dirs):
        out.append(
            pl.DataFrame(
                metrics(Path(d), zone_base), schema=["section", "metric", "kind", "value"], orient="row"
            ).with_columns(run=pl.lit(i), source=pl.lit(label))
        )
    return pl.concat(out)


def compare(ours: pl.DataFrame, asim: pl.DataFrame) -> pl.DataFrame:
    def summ(df, tag):
        return df.group_by("section", "metric", "kind").agg(
            pl.col("value").mean().alias(f"{tag}_mean"),
            pl.col("value").std().alias(f"{tag}_sd"),
            pl.len().alias(f"{tag}_n"),
        )

    o, a = summ(ours, "ours"), summ(asim, "asim")
    m = o.join(a, on=["section", "metric", "kind"], how="full", coalesce=True).fill_null(0.0)
    m = m.with_columns(diff=pl.col("ours_mean") - pl.col("asim_mean"))
    se = (
        (pl.col("ours_sd") ** 2 / pl.col("ours_n").clip(1)) + (pl.col("asim_sd") ** 2 / pl.col("asim_n").clip(1))
    ).sqrt()
    tol = pl.when(pl.col("kind") == "share").then(SHARE_TOL).otherwise(REL_TOL * pl.col("asim_mean").abs())
    m = m.with_columns(z=pl.when(se > 0).then(pl.col("diff") / se).otherwise(0.0), tolerance=tol)
    m = m.with_columns(within_tol=pl.col("diff").abs() <= pl.col("tolerance"), not_significant=pl.col("z").abs() < 3)
    m = m.with_columns(
        verdict=pl.when(pl.col("not_significant") | pl.col("within_tol"))
        .then(pl.lit("pass"))
        .otherwise(pl.lit("differs"))
    )
    order = {s: i for i, s in enumerate(dict.fromkeys(asim["section"].to_list()))}
    return (
        m.with_columns(order=pl.col("section").replace_strict(order, default=99)).sort("order", "metric").drop("order")
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--ours", nargs="+", required=True)
    ap.add_argument("--asim", nargs="+", required=True)
    ap.add_argument("--ours-zone-base", type=int, default=0)
    a = ap.parse_args()
    res = compare(frame(a.ours, a.ours_zone_base, "ours"), frame(a.asim, 1, "asim"))
    res.write_csv(a.out)
    with pl.Config(tbl_rows=400, tbl_width_chars=200, fmt_str_lengths=60):
        print(
            res.filter(pl.col("verdict") == "differs").select(
                "section", "metric", "ours_mean", "asim_mean", "asim_sd", "z"
            )
        )
        print(
            res.group_by("section").agg(
                pl.len().alias("metrics"),
                (pl.col("verdict") == "pass").sum().alias("pass"),
                pl.col("z").abs().max().alias("max_abs_z"),
            )
        )
