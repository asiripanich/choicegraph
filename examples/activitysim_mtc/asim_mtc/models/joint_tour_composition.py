"""Joint tour composition: adults / children / mixed party, one choice per joint tour.

ActivitySim: joint_tour_composition.yaml / .csv / _coefficients.csv,
joint_tour_composition_annotate_households_preprocessor.csv, abm/models/joint_tour_composition.py
(choosers = joint tours merged with their households).

Port: the utility spec is imported directly (including its rows on tour_type == 'eat' and
'disc', which never match prototype_mtc's tour types 'eatout' / 'othdiscr'; kept as
ActivitySim evaluates them). The preprocessor (person counts per household, time-window
overlaps of the mandatory schedule) is Python (joint_common), as in joint_tour_frequency.
run() adds tours.composition ('' for tours that are not joint).
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS
from asim_mtc.models import joint_common as jc
from asim_mtc.models.joint_tour_frequency import _log1p16

STEP = "joint_tour_composition"
ALTS = ["adults", "children", "mixed"]
TRACES = {2518598: RUNS / "trace_A_2518598" / "trace" / STEP, 304071: RUNS / "trace" / "trace" / STEP}


# ---------------------------------------------------------------- build
def build(out=SPECS):
    y = yaml_cfg("joint_tour_composition.yaml")
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    m = imp.import_spec(
        cfg(y["SPEC"]),
        coefs,
        model=STEP,
        unit="tours",
        constants=constants("joint_tour_composition.yaml"),
        header="joint tour composition (imported from joint_tour_composition.csv; "
        "preprocessor columns computed in asim_mtc/models/joint_tour_composition.py)",
    )
    m.write(out)
    return {"rows": m.rows, "skipped": m.skipped}


# ---------------------------------------------------------------- glue
def household_table(households, persons, tours) -> pl.DataFrame:
    """joint_tour_composition_annotate_households_preprocessor for households with joint tours.
    `tours` = the tours scheduled so far (only scheduled ones enter the time windows)."""
    c = constants("joint_tour_composition.yaml")
    h = households.filter(pl.col("num_hh_joint_tours") > 0)
    p = persons.filter(pl.col("household_id").is_in(h["household_id"].implode()))
    pt = pl.col("ptype")
    counts = {
        "_num_full": pt == c["PTYPE_FULL"],
        "_num_part": pt == c["PTYPE_PART"],
        "num_univ_max3": pt == c["PTYPE_UNIVERSITY"],
        "num_nonwork_max3": pt == c["PTYPE_NONWORK"],
        "num_preschool_max3": pt == c["PTYPE_PRESCHOOL"],
        "num_school_max3": pt == c["PTYPE_SCHOOL"],
        "num_driving_max3": pt == c["PTYPE_DRIVING"],
    }
    h = jc.ptype_counts(h, p, counts).with_columns(
        num_full_max3=pl.col("_num_full").clip(0, 3),
        num_part_max3=pl.col("_num_part").clip(0, 3),
        more_cars_than_workers=pl.col("auto_ownership") > (pl.col("_num_full") + pl.col("_num_part")),
        **{k: pl.col(k).clip(0, 3) for k in counts if not k.startswith("_")},
    )
    ov = jc.hh_overlaps(h, p, tours)
    h = h.join(ov, on="household_id", how="left")
    return h.with_columns(
        time_window_overlap_adult=pl.col("aa"),
        time_window_overlap_child=pl.col("cc"),
        time_window_overlap_adult_child=pl.col("ac"),
        log_time_window_overlap_adult=_log1p16(h["aa"]),
        log_time_window_overlap_child=_log1p16(h["cc"]),
        log_time_window_overlap_adult_child=_log1p16(h["ac"]),
    ).drop("aa", "cc", "ac")


def chooser_table(tours, households, persons) -> pl.DataFrame:
    jt = tours.filter(pl.col("tour_category") == "joint").select(
        "tour_id", "household_id", pl.col("tour_type").cast(pl.String)
    )
    h = household_table(households, persons, tours)
    return jt.join(h, on="household_id", how="left").sort("tour_id")


def bind(env, ch):
    return env.model(STEP).bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))


# ---------------------------------------------------------------- run
def run(state: dict, env) -> dict:
    """Micro: tours.composition for every joint tour ('' elsewhere)."""
    tours = state["tours"]
    ch = chooser_table(tours, state["households"], state["persons"])
    out = tours.drop([c for c in ("composition",) if c in tours.columns])
    if ch.height:
        res = pl.DataFrame(
            {"tour_id": ch["tour_id"], "composition": bind(env, ch).choose(env.streams.step(STEP)).astype(str)}
        )
        out = out.join(res, on="tour_id", how="left")
    else:
        out = out.with_columns(composition=pl.lit(None, pl.String))
    state["tours"] = out.with_columns(pl.col("composition").fill_null(""))
    return state


# ---------------------------------------------------------------- check
def inputs(R):
    """ActivitySim's own choosers: tours after joint_tour_frequency (joint tours + scheduled
    mandatory tours), households and persons at that checkpoint."""
    return (
        st.read(R, "tours", "joint_tour_frequency"),
        st.read(R, "households", "joint_tour_frequency"),
        st.read(R, "persons", "joint_tour_frequency"),
    )


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t0 = time.time()
    overall, by_purpose, by_hh = [], [], []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        tours, hh, per = inputs(R)
        ch = chooser_table(tours, hh, per)
        P = bind(env, ch).probabilities()
        act = st.read(R, "tours", STEP).select("tour_id", pl.col("composition").cast(pl.String))
        a = ch.select("tour_id").join(act, on="tour_id", how="left")["composition"].to_numpy()
        overall.append(chk.compare(P, ALTS, a, "jtc:all"))
        tt = ch["tour_type"].to_numpy()
        for t in np.unique(tt):
            m = tt == t
            by_purpose.append(chk.compare(P[m], ALTS, a[m], f"jtc:{t}"))
        kids = (ch["num_children"] > 0).to_numpy()
        by_hh.append(chk.compare(P[kids], ALTS, a[kids], "jtc:hh_with_children"))
    out = pl.concat([chk.pooled(overall), chk.pooled(by_purpose), chk.pooled(by_hh)]).filter(
        pl.col("expected") + pl.col("asim") > 0
    )
    tr = trace_check(env)
    out = out.with_columns(
        pl.lit(tr["max_abs_diff"]).alias("trace_max_abs_util_diff"),
        pl.lit(round(time.time() - t0, 1)).alias("check_seconds"),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / f"check_{STEP}.csv")
    return out


def trace_check(env) -> dict:
    tours, hh, per = inputs(RUNS / "seed0")
    rows = []
    for hid, folder in TRACES.items():
        f = next(iter(sorted(folder.glob("**/utilities-*.csv"))), None) if folder.exists() else None
        if f is None:
            continue
        ut = pl.read_csv(f)
        ch = chooser_table(tours.filter(pl.col("household_id") == hid), hh, per)
        U = bind(env, ch).utilities()
        # transposed trace: label column then one value column per chooser
        lab = ut[ut.columns[0]].to_list()
        for k, col in enumerate(ut.columns[1:]):
            vals = dict(zip(lab, ut[col].to_list()))
            tid = int(float(vals["tour_id"]))
            i = ch["tour_id"].to_list().index(tid)
            for j, alt in enumerate(ALTS):
                rows.append((hid, tid, alt, float(vals[alt]), float(U[i, j])))
    df = pl.DataFrame(
        rows, schema=["household_id", "tour_id", "alt", "asim_utility", "stm_utility"], orient="row"
    ).with_columns(
        abs_diff=pl.when(pl.col("stm_utility").is_infinite())
        .then(None)
        .otherwise((pl.col("asim_utility") - pl.col("stm_utility")).abs())
    )
    df.write_csv(RESULTS / f"check_{STEP}_trace.csv")
    return {
        "rows": df.height,
        "max_abs_diff": float(df["abs_diff"].max()) if df.height else float("nan"),
        "unavailable": df.filter(pl.col("abs_diff").is_null()).height,
    }


if __name__ == "__main__":
    print(build())
    print(check())
