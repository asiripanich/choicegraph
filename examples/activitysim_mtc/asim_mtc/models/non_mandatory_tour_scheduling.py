"""Non-mandatory tour scheduling.

ActivitySim: non_mandatory_tour_scheduling.yaml, tour_scheduling_nonmandatory.csv (+ coefficients),
non_mandatory_tour_scheduling_annotate_tours_preprocessor.csv, vectorize_tour_scheduling (unsegmented,
no logsums).

Spec imported directly (every row, including the tt.* rows). Added: availability `tt.fits`.
Persons' windows hold their mandatory and joint tours; rounds of tour_num, `end_previous` from the
person's previous non-mandatory tour (ActivitySim restarts the chain at this step).
Preprocessor hand-written in Polars (2 columns: destination_in_cbd, num_person_joint_tours),
because it uses reindex over land_use and a group-by count over joint_tour_participants.
"""

import numpy as np
import polars as pl
from asim_mtc import asim_state as st
from asim_mtc.common import RUNS
from asim_mtc.models import _scheduling as S

STEP = "non_mandatory_tour_scheduling"
MODELS = {None: "non_mandatory_tour_scheduling"}


def build():
    return {
        STEP: S.import_scheduling(
            "tour_scheduling_nonmandatory.csv",
            "tour_scheduling_nonmandatory_coefficients.csv",
            STEP,
            "non_mandatory_tour_scheduling.yaml",
        )
    }


def _choosers(tours, persons, households, jtp, env):
    nm = tours.filter(pl.col("tour_category") == "non_mandatory")
    ch = S.tour_choosers(nm, persons, households, env.lu)
    ch = ch.with_columns(
        destination_in_cbd=pl.Series(
            (S.zone_attr(env.lu, "area_type", ch["destination"].to_numpy()) < 2).astype(np.int64)
        )
    )
    return ch.join(S.person_joint_tour_counts(jtp), on="person_id", how="left").with_columns(
        pl.col("num_person_joint_tours").fill_null(0)
    )


def _schedule(ch, tt, alts, choose):
    return S.schedule_rounds(
        ch,
        id_col="tour_id",
        rounds="tour_num",
        owner="person_id",
        previous_by="person_id",
        timetable=tt,
        alts=alts,
        choose=choose,
    )


def run(state: dict, env) -> dict:
    """Adds tdd, start, end, duration to non-mandatory tours."""
    tours, jtp = state["tours"], state.get("joint_tour_participants")
    alts = S.tdd_alts()
    ch = _choosers(tours, state["persons"], state["households"], jtp, env)
    tt = S.person_timetable(state["persons"], tours, jtp, alts, categories=("mandatory", "joint"))
    choose = S.make_choose(env, MODELS, alts, step=STEP)
    state["tours"] = S.attach_tdd(tours, _schedule(ch, tt, alts, choose), alts)
    return state


def check(n_seeds=10, env=None, trace_dirs=("trace_B1", "trace_B2", "trace_B3")):
    from asim_mtc.env import Env

    env = env or Env.load()
    alts = S.tdd_alts()
    frames, util_rows = [], []
    win_ok = win_n = rebuilt_ok = 0
    with S.Timer() as clock:
        for s in range(n_seeds):
            R = RUNS / f"seed{s}"
            cp = "non_mandatory_tour_destination"
            tours = st.read(R, "tours", cp)
            per = st.read(R, "persons", cp)
            hh = st.read(R, "households", cp)
            jtp = st.read(R, "joint_tour_participants", cp)
            res = st.read(R, "tours", STEP)
            actual = S.actual_tdd(res)
            ch = _choosers(tours, per, hh, jtp, env)
            tt = S.asim_windows(R, cp, alts)
            mine = S.person_timetable(per, tours, jtp, alts, categories=("mandatory", "joint"))
            rebuilt_ok += int((mine.windows[mine.rows(tt.owners)] == tt.windows).all(axis=1).sum())
            rec = []
            choose = S.make_choose(env, MODELS, alts, step=STEP, record=rec, fixed=actual)
            _schedule(ch, tt, alts, choose)
            ok, n = S.windows_match(tt, R, STEP)
            win_ok, win_n = win_ok + ok, win_n + n
            frames.append(S.distributions(rec, actual, "tour_type", alts, STEP))
            if s == 0:
                for d in trace_dirs:
                    util_rows += S.utility_check(rec, RUNS / d / "trace", STEP)
    extra = {
        "windows_rows_equal": f"{win_ok}/{win_n}",
        "windows_rebuilt_from_tours_equal": f"{rebuilt_ok}/{win_n}",
        "max_util_diff_trace": max([r["max_abs_util_diff"] for r in util_rows], default=float("nan")),
        "trace_tours": len(util_rows),
        "check_seconds": round(clock.s, 1),
    }
    return S.finish(frames, STEP, extra), util_rows


if __name__ == "__main__":
    for k, m in build().items():
        print(k, m.rows, "rows;", len(m.skipped), "skipped", m.skipped)
