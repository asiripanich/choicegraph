"""Inputs for the ActivitySim prototype_mtc port: land use, households, persons, skims.

Reads ActivitySim's own example data and applies the same import steps
(renames, zero-based zones) and the annotations from annotate_landuse.csv,
annotate_persons.csv, annotate_households.csv and annotate_persons_after_hh.csv,
written as Polars expressions. Accessibility (accessibility.csv) is computed here
too: it is a zone-level calculation, not a choice.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph import Skims

from asim_mtc.common import EXAMPLE, HERE

PERIODS = ["EA", "AM", "MD", "PM", "EV"]

# settings.yaml
MEDIAN_VOT = {1: 6.01, 2: 8.81, 3: 10.44, 4: 12.86}
VOT_MU, VOT_SIGMA, VOT_MIN, VOT_MAX = 0.684, 0.85, 1.0, 50.0
URBAN, CBD, RURAL = 4, 2, 6


def period_of_hour(hour) -> pl.Expr | np.ndarray:
    """network_los.yaml breaks [0,3,5,9,14,18,24]; ActivitySim bins are right-closed, so hour 5 is EA and hour 9 is AM."""
    bins = np.array([3, 5, 9, 14, 18])
    labels = np.array(["EA", "EA", "AM", "MD", "PM", "EV"])
    return labels[np.searchsorted(bins, np.asarray(hour), side="left")]


# ---------------------------------------------------------------- skims
def load_skims(cache: Path | None = None) -> Skims:
    """OMX -> choicegraph Skims. Period-less skims are mapped to every period."""
    cache = cache or Path(os.environ.get("PORT_SKIM_CACHE", HERE / ".cache" / "skims"))
    if not (cache / "index.json").exists():
        import openmatrix as omx  # only needed once, to build the cache

        cache.mkdir(parents=True, exist_ok=True)
        f = omx.open_file(str(EXAMPLE / "data" / "skims.omx"), "r")
        index = []
        for name in f.list_matrices():
            base, _, period = name.partition("__")
            fn = f"{base}__{period or 'ALL'}.npy"
            np.save(cache / fn, np.ascontiguousarray(np.asarray(f[name]), dtype=np.float64))
            index.append([base, period or "ALL", fn])
        Z = int(f.shape()[0])
        f.close()
        json.dump({"zones": Z, "index": index}, open(cache / "index.json", "w"))
    meta = json.load(open(cache / "index.json"))
    mats = {}
    for base, period, fn in meta["index"]:
        m = np.load(cache / fn, mmap_mode="r")
        for p in PERIODS if period == "ALL" else [period]:
            mats[(base, p)] = m
    return Skims(np.arange(meta["zones"]), mats)


# ---------------------------------------------------------------- land use
def load_land_use(skims: Skims) -> pl.DataFrame:
    lu = pl.read_csv(EXAMPLE / "data" / "land_use.csv").rename({"TAZ": "taz", "COUNTY": "county_id"})
    lu = lu.sort("taz").with_columns(zone_id=pl.int_range(pl.len()).cast(pl.Int64))
    hh_d = pl.col("TOTHH") / (pl.col("RESACRE") + pl.col("CIACRE"))
    emp_d = pl.col("TOTEMP") / (pl.col("RESACRE") + pl.col("CIACRE"))
    lu = lu.with_columns(household_density=hh_d, employment_density=emp_d).with_columns(
        density_index=(pl.col("household_density") * pl.col("employment_density"))
        / (pl.col("household_density") + pl.col("employment_density")).clip(lower_bound=1),
        is_cbd=pl.col("area_type") == 1,
    )
    return lu.with_columns(**accessibility(lu, skims))


def accessibility(lu: pl.DataFrame, skims: Skims) -> dict:
    """accessibility.csv: log(1 + exponential decay sum of employment), per origin zone."""
    m = lambda name, per: np.asarray(skims.matrix(name, per))
    ret, tot = lu["RETEMPN"].to_numpy().astype(float), lu["TOTEMP"].to_numpy().astype(float)
    out = {}

    def put(prefix, decay):
        out[f"{prefix}Retail"] = np.log1p(decay @ ret)  # ActivitySim takes log(1 + sum)
        out[f"{prefix}Total"] = np.log1p(decay @ tot)

    put("auPk", np.exp(-0.05 * (m("SOVTOLL_TIME", "AM") + m("SOVTOLL_TIME", "PM").T)))
    put("auOp", np.exp(-0.05 * (m("SOVTOLL_TIME", "MD") + m("SOVTOLL_TIME", "MD").T)))

    def trn(per):
        ovt = sum(m(f"WLK_TRN_WLK_{x}", per) for x in ("IWAIT", "XWAIT", "WACC", "WAUX", "WEGR"))
        return (m("WLK_TRN_WLK_IVT", per) + 2.0 * ovt) / 100.0

    for prefix, a, b in (("trPk", "AM", "PM"), ("trOp", "MD", "MD")):
        od, do = trn(a), trn(b).T
        ok = (od > 0) & (do > 0)
        put(prefix, ok * np.exp(np.clip(od + do, 0, None) * -0.05))
    nm = m("DISTWALK", "MD") + m("DISTWALK", "MD").T
    put("nm", (nm <= 3.0) * np.exp(-1.0 * nm))
    return {k: pl.Series(k, v) for k, v in out.items()}


# ---------------------------------------------------------------- persons, households
def other_than(hh: pl.Expr, flag: pl.Expr) -> pl.Expr:
    """True if someone else in the household has flag (annotate_persons other_than)."""
    f = flag.cast(pl.Int32)
    return (f.sum().over(hh) - f) > 0


def load_population(lu: pl.DataFrame, rng: np.random.Generator) -> tuple[pl.DataFrame, pl.DataFrame]:
    taz_to_zone = dict(zip(lu["taz"].to_list(), lu["zone_id"].to_list()))
    hh = (
        pl.read_csv(EXAMPLE / "data" / "households.csv")
        .rename(
            {
                "HHID": "household_id",
                "PERSONS": "hhsize",
                "workers": "num_workers",
                "VEHICL": "auto_ownership_input",
                "TAZ": "home_taz",
            }
        )
        .select("household_id", "home_taz", "income", "hhsize", "HHT", "auto_ownership_input", "num_workers")
    )
    hh = hh.with_columns(home_zone_id=pl.col("home_taz").replace_strict(taz_to_zone)).sort("household_id")
    p = (
        pl.read_csv(EXAMPLE / "data" / "persons.csv")
        .rename({"PERID": "person_id"})
        .select("person_id", "household_id", "age", "PNUM", "sex", "pemploy", "pstudent", "ptype")
        .sort("person_id")
    )

    # annotate_persons.csv
    hid, ptype, pemploy, age = pl.col("household_id"), pl.col("ptype"), pl.col("pemploy"), pl.col("age")
    p = p.with_columns(
        age_16_to_19=age.is_between(16, 19),
        age_16_p=age >= 16,
        adult=age >= 18,
        male=pl.col("sex") == 1,
        female=pl.col("sex") == 2,
        has_non_worker=other_than(hid, ptype == 4),
        has_retiree=other_than(hid, ptype == 5),
        has_preschool_kid=other_than(hid, ptype == 8),
        has_driving_kid=other_than(hid, ptype == 6),
        has_school_kid=other_than(hid, ptype == 7),
        has_full_time=other_than(hid, pemploy == 1),
        has_part_time=other_than(hid, pemploy == 2),
        has_university=other_than(hid, ptype == 3),
        student_is_employed=ptype.is_in([3, 6]) & pemploy.is_in([1, 2]),
        nonstudent_to_school=ptype.is_in([1, 2, 4, 5]) & pl.col("pstudent").is_in([1, 2]),
    )
    ps = pl.col("pstudent")
    ps = pl.when(ptype == 3).then(2).otherwise(ps)
    ps = pl.when(ptype == 1).then(3).otherwise(ps)
    ps = pl.when(ptype.is_in([6, 7])).then(1).otherwise(ps)
    p = p.with_columns(pstudent=ps).with_columns(is_student=pl.col("pstudent").is_in([1, 2]))
    p = p.with_columns(
        is_student=pl.when(age > 5).then(pl.col("is_student")).otherwise(True),
        pstudent=pl.when(age > 5).then(pl.col("pstudent")).otherwise(1),
    )
    p = p.with_columns(
        is_gradeschool=(pl.col("pstudent") == 1) & (age <= 14),
        is_highschool=(pl.col("pstudent") == 1) & (age > 14),
        is_university=pl.col("pstudent") == 2,
        is_worker=pemploy.is_in([1, 2]),
    )
    p = p.with_columns(
        school_segment=pl.when(pl.col("is_university"))
        .then(3)
        .when(pl.col("is_highschool"))
        .then(2)
        .when(pl.col("is_gradeschool"))
        .then(1)
        .otherwise(0)
        .cast(pl.Int8)
    )
    p = p.join(hh.select("household_id", "home_zone_id"), on="household_id", how="left")

    # annotate_households.csv
    counts = p.group_by("household_id").agg(
        num_drivers=(age >= 16).sum(),
        num_adults=pl.col("adult").sum(),
        num_children=(~pl.col("adult")).sum(),
        num_young_children=(age <= 5).sum(),
        num_children_5_to_15=age.is_between(5, 15).sum(),
        num_children_16_to_17=age.is_between(16, 17).sum(),
        num_college_age=age.is_between(18, 24).sum(),
        num_young_adults=age.is_between(25, 34).sum(),
    )
    hh = hh.join(counts, on="household_id", how="left").with_columns(pl.col(c).fill_null(0) for c in counts.columns[1:])
    inc_k = (pl.col("income") / 1000).clip(lower_bound=0)
    hh = hh.with_columns(income_in_thousands=inc_k).with_columns(
        income_segment=pl.when(inc_k <= 30).then(1).when(inc_k <= 60).then(2).when(inc_k <= 100).then(3).otherwise(4),
        num_non_workers=pl.col("hhsize") - pl.col("num_workers"),
        non_family=pl.col("HHT").is_in([4, 5, 6, 7]),
        family=pl.col("HHT").is_in([1, 2, 3]),
    )
    at = dict(zip(lu["zone_id"].to_list(), lu["area_type"].to_list()))
    hh = hh.with_columns(home_area_type=pl.col("home_zone_id").replace_strict(at)).with_columns(
        home_is_urban=pl.col("home_area_type") < URBAN, home_is_rural=pl.col("home_area_type") > RURAL
    )
    # value of time: lognormal draw around the income segment median (a random input, as in ActivitySim)
    med = hh["income_segment"].replace_strict(MEDIAN_VOT).to_numpy()
    vot = np.clip(rng.lognormal(np.log(med * VOT_MU), VOT_SIGMA), VOT_MIN, VOT_MAX)
    hh = hh.with_columns(median_value_of_time=pl.Series(med), hh_value_of_time=pl.Series(vot))
    # annotate_persons_after_hh.csv
    p = (
        p.join(hh.select("household_id", "hh_value_of_time"), on="household_id", how="left")
        .with_columns(
            value_of_time=pl.when(age >= 18)
            .then(pl.col("hh_value_of_time"))
            .otherwise(pl.col("hh_value_of_time") * 0.667)
        )
        .drop("hh_value_of_time")
    )
    return hh, p
