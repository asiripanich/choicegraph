"""At-work subtour mode choice: tour_mode_choice.yaml/.csv imported whole with
asim_mtc.models.tour_mode.build(atwork=True) (model atwork_mode): _HAVE_PARENT_TOURS True, so
_parent_tour_mode = parent.tour_mode through the relation 'parent' (tours.parent_tour_id -> tour_id),
purpose 'atwork' for every subtour (as ActivitySim passes tour_purpose='atwork'), origin = workplace zone.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import asim_state as st, check as chk, choosers
from asim_mtc.common import RUNS
from asim_mtc.models import tour_mode, _dutil as du, _location as loc

STEP = "atwork_subtour_mode_choice"
MODEL = "atwork_mode"


def build():
    return tour_mode.build(atwork=True)


def choosers_for(tours, persons, households, lu):
    sub = tours.filter(pl.col("tour_category").cast(pl.String) == "atwork")
    ch = choosers.tours_for_mode(sub.drop("tour_mode", "mode_choice_logsum", strict=False), persons, households, lu)
    return ch.with_columns(tour_purpose=pl.lit("atwork"), origin=pl.col("workplace_zone_id").cast(pl.Int64),
                           destination=pl.col("destination").cast(pl.Int64),
                           parent_tour_id=pl.col("parent_tour_id").cast(pl.Int64))


def bind(env, ch, tours):
    parents = tours.filter(pl.col("tour_type").cast(pl.String) == "work").select(
        pl.col("tour_id").cast(pl.Int64), pl.col("tour_mode").cast(pl.String))
    ctx = env.ctx({"tours": ch, "parent_tours": parents}, {"tours": "tour_id", "parent_tours": "tour_id"},
                  relations={"parent": ("parent_tours", "parent_tour_id")})
    return env.model(MODEL).bind(ctx)


def run(state: dict, env) -> dict:
    tours = state["tours"]
    ch = choosers_for(tours, state["persons"], state["households"], env.lu)
    if ch.height == 0:
        return state
    b = bind(env, ch, tours)
    res = pl.DataFrame({"tour_id": ch["tour_id"], "_mode": b.choose(env.streams.step(STEP)), "_ls": b.logsums()})
    t = tours.join(res, on="tour_id", how="left").with_columns(
        tour_mode=pl.coalesce(pl.col("_mode"), pl.col("tour_mode").cast(pl.String)),
        mode_choice_logsum=pl.coalesce(pl.col("_ls"), pl.col("mode_choice_logsum")))
    state["tours"] = t.drop("_mode", "_ls")
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env
    env = env or Env.load()
    t = du.Timer()
    frames, bytype, worst, mean_d = [], [], 0.0, []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        tin = st.read(R, "tours", "atwork_subtour_scheduling")
        per = st.read(R, "persons", "atwork_subtour_scheduling")
        hh = st.read(R, "households", "atwork_subtour_scheduling")
        res = st.read(R, "tours", STEP)
        ch = choosers_for(tin, per, hh, env.lu)
        b = bind(env, ch, tin)
        P = b.probabilities()
        alts = list(b.alt_names)
        got = ch.select("tour_id").join(res.select("tour_id", pl.col("tour_mode").cast(pl.String),
                                                   "mode_choice_logsum"), on="tour_id", how="left")
        d = np.abs(b.logsums() - got["mode_choice_logsum"].to_numpy())
        worst = max(worst, float(d.max()))
        mean_d.append(float(d.mean()))
        act = got["tour_mode"].to_numpy()
        frames.append(chk.compare(P, alts, act, STEP))
        for ty in sorted(set(ch["tour_type"].cast(pl.String).to_list())):
            m = (ch["tour_type"].cast(pl.String) == ty).to_numpy()
            bytype.append(chk.compare(P[m], alts, act[m], f"{STEP}:{ty}"))
    extra = {"max_logsum_diff": worst, "mean_logsum_diff": float(np.mean(mean_d)), "check_seconds": t()}
    return loc.write(loc.pooled_table(frames + bytype, extra), STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
