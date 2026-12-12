"""School location: school_location.yaml/.csv/coefficients. The spec has one coefficient column per
segment (university, highschool, gradeschool); the import turns them into a coefficient template
indexed by chooser.school_segment (3, 2, 1). Size terms: school selector. Mode logsum from
tour_mode_choice (nontour preprocessor), purpose univ for university students and school otherwise,
OUT_PERIOD 8 -> AM, IN_PERIOD 14 -> MD, duration 6.

Full 25-zone choice set (no sampling, correction row dropped); shadow pricing off as in the example.
annotate_persons_school.csv (skim_dict.lookup with fixed periods) is NumPy glue below.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import asim_state as st, check as chk
from asim_mtc.common import RUNS
from asim_mtc.models import _dutil as du, _location as loc

STEP = "school_location"
SEGMENTS = {3: "university", 2: "highschool", 1: "gradeschool"}  # school_segment -> size segment
OUT_HOUR, IN_HOUR = 8, 14


def build():
    du.build_mode_nontour()
    du.import_sample(
        "school_location.yaml",
        STEP,
        "persons",
        "school_segment",
        {"university": 3, "highschool": 2, "gradeschool": 1},
        SEGMENTS,
        "home_zone_id",
    )
    return du.import_location(
        "school_location.yaml",
        STEP,
        "persons",
        "school_segment",
        {"university": 3, "highschool": 2, "gradeschool": 1},
        SEGMENTS,
        "home_zone_id",
    )


def zones(env):
    return du.size_terms(env.lu, "school")


def choosers_for(persons, households, lu):
    pm = du.persons_merged(persons, households, lu).filter(
        pl.col("is_student") & pl.col("school_segment").is_in(list(SEGMENTS))
    )
    purpose = pl.when(pl.col("school_segment") == 3).then(pl.lit("univ")).otherwise(pl.lit("school"))
    return du.logsum_columns(pm, "home_zone_id", OUT_HOUR, IN_HOUR, purpose)


def annotate(persons, env):
    h = persons["home_zone_id"].to_numpy()
    s = persons["school_zone_id"].to_numpy()
    has = s >= 0
    sz = np.where(has, s, h)
    dist = np.asarray(env.skims.matrix("DIST", "MD"))
    sov = np.asarray(env.skims.matrix("SOV_TIME", "MD"))
    return persons.with_columns(
        distance_to_school=pl.Series(np.where(has, dist[h, sz], np.nan)),
        roundtrip_auto_time_to_school=pl.Series(np.where(has, sov[h, sz] + sov[sz, h], 0.0)),
    )


def run(state: dict, env) -> dict:
    ch = choosers_for(state["persons"], state["households"], env.lu)
    b = loc.bind(env, STEP, ch, zones(env), "persons", "person_id")
    choice, ls = loc.choose(b, env, STEP)
    res = pl.DataFrame({"person_id": ch["person_id"], "school_zone_id": choice, "school_location_logsum": ls})
    p = (
        state["persons"]
        .drop([c for c in res.columns[1:] if c in state["persons"].columns])
        .join(res, on="person_id", how="left")
    )
    state["persons"] = annotate(p.with_columns(pl.col("school_zone_id").fill_null(-1)), env)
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
        per = st.read(R, "persons", "compute_accessibility")
        hh = st.read(R, "households", "compute_accessibility")
        res = st.read(R, "persons", STEP)
        ch = choosers_for(per, hh, env.lu)
        b = loc.bind(env, STEP, ch, Z, "persons", "person_id")
        P = b.probabilities()
        got = ch.select("person_id").join(
            res.select("person_id", "school_zone_id", "school_location_logsum"), on="person_id", how="left"
        )
        act = got["school_zone_id"].to_numpy()
        orig = ch["home_zone_id"].to_numpy()
        zc, db, me, ma = loc.compare_location(P, b.alt_ids, act, orig, D, STEP)
        frames += [zc, db]
        mexp.append(me), mact.append(ma)
        for seg, name in SEGMENTS.items():
            m = (ch["school_segment"] == seg).to_numpy()
            frames.append(chk.compare(P[m], list(b.alt_ids), act[m], f"{STEP}:zone:{name}"))
        ids = ch["person_id"].to_numpy()
        if s == 0 or not np.array_equal(ids, ids0):
            ids0 = ids
            Q = loc.sample_probs(env, f"{STEP}_sample", ch, Z, "persons", "person_id")
            Ps = loc.sampled_expectation(b.utilities(), Q)
        frames += loc.sampled_rows(P, Ps, b.alt_ids, act, STEP)  # Monte Carlo over ActivitySim's sampling
        if s == 0:
            smp = st.read(loc.SAMPLES_RUN, "school_location_sample", STEP)
            extra = loc.sample_check(
                b, ch["person_id"].to_numpy(), smp, "person_id", got["school_location_logsum"].to_numpy()
            )
            ds = st.read(R, "school_destination_size", "initialize_households").sort("zone_id")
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
    print(check())
