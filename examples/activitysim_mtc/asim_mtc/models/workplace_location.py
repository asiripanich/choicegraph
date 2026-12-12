"""Workplace location: workplace_location.yaml/.csv/coefficients, size terms (workplace selector,
segment by income_segment), mode logsum from tour_mode_choice (nontour preprocessor, purpose work,
OUT_PERIOD 8 -> AM, IN_PERIOD 17 -> PM, duration 9).

Differences from ActivitySim, on purpose: full 25-zone choice set instead of a 30-draw sample
(so the sample-of-alternatives correction row is dropped), shadow pricing off as in the example
(size adjustment 1, utility adjustment 0). The person annotations after the choice
(annotate_persons_workplace.csv, annotate_households_workplace.csv) use skim_dict.lookup with fixed
periods, which the importer does not translate; they are written below as NumPy glue.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import asim_state as st, check as chk
from asim_mtc.common import RUNS, constants
from asim_mtc.models import _dutil as du, _location as loc

STEP = "workplace_location"
SEGMENTS = {1: "work_low", 2: "work_med", 3: "work_high", 4: "work_veryhigh"}
OUT_HOUR, IN_HOUR = 8, 17


def build():
    du.build_mode_nontour()
    du.import_sample(
        "workplace_location.yaml", STEP, "persons", "income_segment", {"coefficient": "all"}, SEGMENTS, "home_zone_id"
    )
    return du.import_location(
        "workplace_location.yaml", STEP, "persons", "income_segment", {"coefficient": "all"}, SEGMENTS, "home_zone_id"
    )


def zones(env):
    return du.size_terms(env.lu, "workplace")


def choosers_for(persons, households, lu):
    pm = du.persons_merged(persons, households, lu).filter(
        pl.col("is_worker") & pl.col("income_segment").is_in(list(SEGMENTS))
    )
    return du.logsum_columns(pm, "home_zone_id", OUT_HOUR, IN_HOUR, "work")


def annotate(persons, households, env):
    """annotate_persons_workplace.csv / annotate_households_workplace.csv (NumPy glue)."""
    sk = env.skims
    h = persons["home_zone_id"].to_numpy()
    w = persons["workplace_zone_id"].to_numpy()
    has = w >= 0
    wz = np.where(has, w, h)
    m = lambda name, per, o, d: np.asarray(sk.matrix(name, per))[o, d]
    tsf = float(constants().get("TRANSIT_SCALE_FACTOR", 100.0))
    area = env.lu["area_type"].to_numpy()
    cbd = float(constants()["setting:cbd_threshold"]) if "setting:cbd_threshold" in constants() else 2
    dist = np.where(has, m("DIST", "MD", h, wz), np.nan)
    auto = np.where(has, m("SOV_TIME", "MD", h, wz) + m("SOV_TIME", "MD", wz, h), 0)
    wt1, wt2 = 60 * m("DISTWALK", "MD", h, wz) / 3, 60 * m("DISTWALK", "MD", wz, h) / 3
    walk = np.where((wt1 > 0) & (wt2 > 0), wt1 + wt2, 999)
    i1, i2 = m("WLK_TRN_WLK_IVT", "MD", h, wz) / tsf, m("WLK_TRN_WLK_IVT", "MD", wz, h) / tsf
    two = lambda n: (m(n, "MD", h, wz) + m(n, "MD", wz, h)) / tsf
    trn = (
        i1
        + i2
        + two("WLK_TRN_WLK_IWAIT")
        + two("WLK_TRN_WLK_XWAIT")
        + two("WLK_TRN_WLK_WAUX")
        + two("WLK_TRN_WLK_WACC")
        + two("WLK_TRN_WLK_WEGR")
    )
    mn = np.where((i1 > 0) & (i2 > 0), np.minimum(trn, walk), walk)
    is_worker = persons["is_worker"].to_numpy()
    sav = np.where(is_worker, mn - auto, 0)
    persons = persons.with_columns(
        distance_to_work=pl.Series(dist),
        workplace_in_cbd=pl.Series(np.where(has, area[wz] < cbd, False)),
        work_zone_area_type=pl.Series(np.where(has, area[wz], np.nan)),
        roundtrip_auto_time_to_work=pl.Series(auto),
        work_auto_savings=pl.Series(sav),
        work_auto_savings_ratio=pl.Series(np.clip(sav / 120.0, -1.0, 1.0)),
    )
    hh = persons.group_by("household_id").agg(
        pl.col("work_auto_savings_ratio").sum().alias("hh_work_auto_savings_ratio")
    )
    households = (
        households.drop("hh_work_auto_savings_ratio", strict=False)
        .join(hh, on="household_id", how="left")
        .with_columns(pl.col("hh_work_auto_savings_ratio").fill_null(0.0))
    )
    return persons, households


def run(state: dict, env) -> dict:
    ch = choosers_for(state["persons"], state["households"], env.lu)
    b = loc.bind(env, STEP, ch, zones(env), "persons", "person_id")
    choice, ls = loc.choose(b, env, STEP)
    res = pl.DataFrame({"person_id": ch["person_id"], "workplace_zone_id": choice, "workplace_location_logsum": ls})
    p = (
        state["persons"]
        .drop([c for c in res.columns[1:] if c in state["persons"].columns])
        .join(res, on="person_id", how="left")
    )
    p = p.with_columns(pl.col("workplace_zone_id").fill_null(-1))
    state["persons"], state["households"] = annotate(p, state["households"], env)
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t = du.Timer()
    Z, D = zones(env), loc.dist_matrix(env)
    frames, extra, mexp, mact = [], {}, [], []
    ids0 = None
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        per = st.read(R, "persons", "school_location")
        hh = st.read(R, "households", "school_location")
        res = st.read(R, "persons", STEP)
        ch = choosers_for(per, hh, env.lu)
        b = loc.bind(env, STEP, ch, Z, "persons", "person_id")
        P = b.probabilities()
        got = ch.select("person_id").join(
            res.select("person_id", "workplace_zone_id", "workplace_location_logsum"), on="person_id", how="left"
        )
        act = got["workplace_zone_id"].to_numpy()
        orig = ch["home_zone_id"].to_numpy()
        zc, db, me, ma = loc.compare_location(P, b.alt_ids, act, orig, D, STEP)
        frames += [zc, db]
        mexp.append(me), mact.append(ma)
        for seg, name in SEGMENTS.items():
            m = (ch["income_segment"] == seg).to_numpy()
            frames.append(chk.compare(P[m], list(b.alt_ids), act[m], f"{STEP}:zone:{name}"))
        ids = ch["person_id"].to_numpy()
        if s == 0 or not np.array_equal(ids, ids0):
            ids0 = ids
            Q = loc.sample_probs(env, f"{STEP}_sample", ch, Z, "persons", "person_id")
            Ps = loc.sampled_expectation(b.utilities(), Q)
        frames += loc.sampled_rows(P, Ps, b.alt_ids, act, STEP)  # Monte Carlo over ActivitySim's sampling
        if s == 0:
            smp = st.read(loc.SAMPLES_RUN, "workplace_location_sample", STEP)
            pos = {int(i): k for k, i in enumerate(ch["person_id"].to_numpy())}
            sm = smp.filter(pl.col("person_id").is_in(list(pos)))
            r = np.array([pos[int(i)] for i in sm["person_id"].to_numpy()])
            extra0 = {
                "sample_prob_max_abs_diff": float(
                    np.abs(Q[r, sm["alt_dest"].to_numpy().astype(int)] - sm["prob"].to_numpy()).max()
                )
            }
            extra = (
                loc.sample_check(
                    b, ch["person_id"].to_numpy(), smp, "person_id", got["workplace_location_logsum"].to_numpy()
                )
                | extra0
            )
            # size terms vs ActivitySim's desired size table
            ds = st.read(R, "workplace_destination_size", "initialize_households").sort("zone_id")
            extra["size_term_max_abs_diff"] = float(
                max(np.abs(Z[f"size_{n}"].to_numpy() - ds[n].to_numpy()).max() for n in SEGMENTS.values())
            )
    extra.update(
        mean_dist_expected=round(float(np.mean(mexp)), 4),
        mean_dist_asim=round(float(np.mean(mact)), 4),
        check_seconds=t(),
    )
    return loc.write(loc.pooled_table(frames, extra), STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    with pl.Config(tbl_rows=200, tbl_cols=20, tbl_width_chars=200):
        print(check())
