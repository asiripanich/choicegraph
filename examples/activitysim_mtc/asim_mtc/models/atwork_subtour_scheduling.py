"""At-work subtour scheduling.

ActivitySim: tour_scheduling_atwork.yaml, tour_scheduling_atwork.csv (+ coefficients),
tour_scheduling_atwork_preprocessor.csv, vectorize_subtour_scheduling.

Spec imported directly (every row, CONSTANTS time_cap). Added: availability `tt.fits`.
The timetable has one row per parent work tour, with every period outside the parent's span
marked busy (Timetable.mask_outside, ActivitySim's subtour mask); rounds of tour_num, previous
choice keyed by parent tour. Preprocessor hand-written (2 columns): fixed-period skims
SOV_TIME at MD, out and back.
"""

import numpy as np
import polars as pl
from asim_mtc import asim_state as st
from asim_mtc.common import RUNS
from asim_mtc.models import _scheduling as S
from choicegraph.timetable import Timetable

STEP = "atwork_subtour_scheduling"
MODELS = {None: "atwork_subtour_scheduling"}


def build():
    return {
        STEP: S.import_scheduling(
            "tour_scheduling_atwork.csv", "tour_scheduling_atwork_coefficients.csv", STEP, "tour_scheduling_atwork.yaml"
        )
    }


def _choosers(tours, persons, households, env):
    sub = tours.filter(pl.col("tour_category") == "atwork")
    ch = S.tour_choosers(sub, persons, households, env.lu)
    o, d = ch["origin"].to_numpy(), ch["destination"].to_numpy()
    return ch.with_columns(
        sovtimemd=pl.Series(S.sov_md(env, o, d)),  # tour_scheduling_atwork_preprocessor
        sovtimemd_t=pl.Series(S.sov_md(env, d, o)),
        parent_tour_id=pl.col("parent_tour_id").cast(pl.Int64),
    )


def _parent_timetable(tours, ch, alts):
    parents = np.unique(ch["parent_tour_id"].to_numpy())
    p = tours.filter(pl.col("tour_id").is_in(parents.tolist())).select("tour_id", pl.col("tdd").cast(pl.Int64))
    tt = Timetable.from_alternatives(alts, parents)
    tt.mask_outside(p["tour_id"].to_numpy(), tt.alt_positions(p["tdd"].to_numpy()))
    return tt


def _schedule(ch, tt, alts, choose):
    return S.schedule_rounds(
        ch,
        id_col="tour_id",
        rounds="tour_num",
        owner="parent_tour_id",
        previous_by="parent_tour_id",
        timetable=tt,
        alts=alts,
        choose=choose,
    )


def run(state: dict, env) -> dict:
    """Adds tdd, start, end, duration to at-work subtours (inside their parent work tour)."""
    tours = state["tours"]
    if tours.filter(pl.col("tour_category") == "atwork").height == 0:
        return state
    alts = S.tdd_alts()
    ch = _choosers(tours, state["persons"], state["households"], env)
    tt = _parent_timetable(tours, ch, alts)
    choose = S.make_choose(env, MODELS, alts, owner="parent_tour_id", step=STEP)
    state["tours"] = S.attach_tdd(tours, _schedule(ch, tt, alts, choose), alts)
    return state


def check(n_seeds=10, env=None, trace_dirs=("trace_B1", "trace_B2", "trace_B3")):
    from asim_mtc.env import Env

    env = env or Env.load()
    alts = S.tdd_alts()
    frames, util_rows = [], []
    inside = n_sub = 0
    with S.Timer() as clock:
        for s in range(n_seeds):
            R = RUNS / f"seed{s}"
            cp = "atwork_subtour_destination"
            tours = st.read(R, "tours", cp)
            per = st.read(R, "persons", cp)
            hh = st.read(R, "households", cp)
            res = st.read(R, "tours", STEP)
            actual = S.actual_tdd(res)
            ch = _choosers(tours, per, hh, env)
            tt = _parent_timetable(tours, ch, alts)
            rec = []
            choose = S.make_choose(env, MODELS, alts, owner="parent_tour_id", step=STEP, record=rec, fixed=actual)
            _schedule(ch, tt, alts, choose)
            for sub, P, *_ in rec:  # every ActivitySim choice is available to us
                a = np.array([actual[t] for t in sub["tour_id"].to_list()])
                inside += int((P[np.arange(len(a)), a] > 0).sum())
                n_sub += len(a)
            frames.append(S.distributions(rec, actual, "tour_type", alts, STEP))
            if s == 0:
                for d in trace_dirs:
                    util_rows += S.utility_check(rec, RUNS / d / "trace", STEP)
    extra = {
        "asim_choice_available": f"{inside}/{n_sub}",
        "max_util_diff_trace": max([r["max_abs_util_diff"] for r in util_rows], default=float("nan")),
        "trace_tours": len(util_rows),
        "check_seconds": round(clock.s, 1),
    }
    return S.finish(frames, STEP, extra), util_rows


if __name__ == "__main__":
    for k, m in build().items():
        print(k, m.rows, "rows;", len(m.skipped), "skipped", m.skipped)
