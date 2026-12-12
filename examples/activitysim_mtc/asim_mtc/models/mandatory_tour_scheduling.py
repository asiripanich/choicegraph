"""Mandatory tour scheduling.

ActivitySim: mandatory_tour_scheduling.yaml, tour_scheduling_work.csv / tour_scheduling_school.csv
(+ coefficients), interaction spec over 190 tdd alternatives, segmented work / school / univ
(univ uses the school spec with univ mode-choice logsums), LOGSUM_SETTINGS tour_mode_choice.yaml.

Imported directly (no hand edits): every row, including the timetable rows (tt.* features) and
`mode_choice_logsum` (logsum.tour_mode with logsum_inputs). Added: availability `tt.fits`.
Order: rounds of tour_num, `end_previous` from the person's previous tour (schedule_rounds).
"""

import polars as pl
from asim_mtc import asim_state as st
from asim_mtc.common import RUNS
from asim_mtc.models import _scheduling as S

STEP = "mandatory_tour_scheduling"
MODELS = {
    "work": "mandatory_tour_scheduling_work",
    "school": "mandatory_tour_scheduling_school",
    "univ": "mandatory_tour_scheduling_school",
}
SOURCES = {
    "mandatory_tour_scheduling_work": ("tour_scheduling_work.csv", "tour_scheduling_work_coefficients.csv", "work"),
    "mandatory_tour_scheduling_school": (
        "tour_scheduling_school.csv",
        "tour_scheduling_school_coefficients.csv",
        "school",
    ),
}


def build():
    out = {}
    for name, (spec, coef, purpose) in SOURCES.items():
        out[name] = S.import_scheduling(spec, coef, name, "mandatory_tour_scheduling.yaml", logsum_purpose=purpose)
    return out


def _choosers(tours, persons, households, lu):
    m = tours.filter(pl.col("tour_category") == "mandatory")
    return S.tour_choosers(m, persons, households, lu)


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
    """Adds tdd, start, end, duration to mandatory tours."""
    alts = S.tdd_alts()
    ch = _choosers(state["tours"], state["persons"], state["households"], env.lu)
    tt = S.person_timetable(state["persons"], state["tours"].filter(pl.lit(False)), None, alts)
    choose = S.make_choose(env, MODELS, alts, segment_col="tour_purpose", step=STEP)
    chosen = _schedule(ch, tt, alts, choose)
    state["tours"] = S.attach_tdd(state["tours"], chosen, alts)
    return state


def check(n_seeds=10, env=None, trace_dirs=("trace", "trace_B2")):
    from asim_mtc.env import Env

    env = env or Env.load()
    alts = S.tdd_alts()
    frames, extra, util_rows = [], {}, []
    win_ok = win_n = 0
    with S.Timer() as clock:
        for s in range(n_seeds):
            R = RUNS / f"seed{s}"
            tours = st.read(R, "tours", "mandatory_tour_frequency")
            per = st.read(R, "persons", "mandatory_tour_frequency")
            hh = st.read(R, "households", "mandatory_tour_frequency")
            res = st.read(R, "tours", STEP)
            actual = S.actual_tdd(res)
            ch = _choosers(tours, per, hh, env.lu)
            tt = S.asim_windows(R, "mandatory_tour_frequency", alts)
            rec = []
            choose = S.make_choose(env, MODELS, alts, segment_col="tour_purpose", step=STEP, record=rec, fixed=actual)
            _schedule(ch, tt, alts, choose)
            ok, n = S.windows_match(tt, R, STEP)
            win_ok, win_n = win_ok + ok, win_n + n
            frames.append(S.distributions(rec, actual, "tour_purpose", alts, STEP))
            if s == 0:
                for d in trace_dirs:
                    util_rows += S.utility_check(rec, RUNS / d / "trace", STEP)
    extra["windows_rows_equal"] = f"{win_ok}/{win_n}"
    extra["max_util_diff_trace"] = max([r["max_abs_util_diff"] for r in util_rows], default=float("nan"))
    lsd = [r["max_abs_logsum_diff"] for r in util_rows if r["max_abs_logsum_diff"] is not None]
    extra["max_logsum_diff_trace"] = max(lsd, default=float("nan"))
    extra["trace_tours"] = len(util_rows)
    extra["check_seconds"] = round(clock.s, 1)
    out = S.finish(frames, STEP, extra)
    return out, util_rows


if __name__ == "__main__":
    for k, m in build().items():
        print(k, m.rows, "rows;", len(m.skipped), "skipped", m.skipped)
