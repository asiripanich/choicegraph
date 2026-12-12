"""Stop frequency: imported from the ActivitySim config, one MNL per primary purpose (10 segments).

ActivitySim: stop_frequency.yaml (SPEC_SEGMENTS by primary_purpose) + stop_frequency_<seg>.csv +
stop_frequency_coefficients_<seg>.csv + the tours annotate preprocessor. 16 alternatives
'<o>out_<i>in'. Then trip.initialize_from_tours builds the trips table.

The preprocessor rows that are row-wise import as `derived:`. Rows that aggregate over other rows
(household person counts, tours per person/household, `persons.query(...).groupby`) are computed
here in the data layer (`annotate`), because the IR evaluates one chooser row at a time.
"""
from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, TOUR_FLAGS, SPECS, RESULTS, RUNS
from asim_mtc.models import _trips

ALTS = list(_trips.STOP_ALTS)
# preprocessor targets computed in annotate() (aggregations over rows)
DATA_LAYER = {"primary_purpose", "_HH_PERSON_COUNT", "num_full", "num_part", "num_student", "num_age_0_4",
              "num_age_5_15", "num_adult", "num_school_tours", "num_shop_tours", "num_maint_tours",
              "num_eatout_tours", "num_social_tours", "num_atwork_subtours", "num_hh_shop_tours",
              "num_hh_maint_tours", "_tour_starts_in_peak"}
FLAGS = dict(TOUR_FLAGS, **{"reindex:accessibility:df.destination": "dest",
                            "reindex:land_use:df.destination": "dest"})


def segments():
    y = yaml_cfg("stop_frequency.yaml")
    return [(s["primary_purpose"], s["SPEC"], s["COEFFICIENTS"]) for s in y["SPEC_SEGMENTS"]]


def build(out=SPECS):
    y = yaml_cfg("stop_frequency.yaml")
    const = constants("stop_frequency.yaml")
    derived, skipped_pre = imp.import_preprocessor(cfg(y["preprocessor"]["SPEC"] + ".csv"), constants=const,
                                                   flags=FLAGS, skip=DATA_LAYER)
    models = {}
    for seg, spec, coef in segments():
        m = imp.import_spec(cfg(spec), imp.read_coefficients(cfg(coef)), model=f"stop_frequency_{seg}",
                            unit="tours", constants=const, derived=derived, flags=FLAGS,
                            od={"orig": "chooser.origin", "dest": "chooser.destination",
                                "period": "chooser.out_period"})
        m.skipped = skipped_pre + m.skipped
        m.write(out)
        models[seg] = m
    return models


def annotate(tours, persons, households, lu) -> pl.DataFrame:
    """tours_merged + the aggregation rows of stop_frequency_annotate_tours_preprocessor.csv."""
    t = _trips.tours_merged(tours, persons, households, lu)
    c = constants("stop_frequency.yaml")
    p = persons.select("household_id", "ptype", "pstudent", "age")
    hh = p.group_by("household_id").agg(
        num_full=(pl.col("ptype") == c["PEMPLOY_FULL"]).sum(),          # sic: ptype == PEMPLOY_FULL
        num_part=(pl.col("ptype") == c["PEMPLOY_PART"]).sum(),
        num_student=(pl.col("pstudent") != c["PSTUDENT_NOT"]).sum(),
        num_age_0_4=(pl.col("age") < 5).sum(),
        num_age_5_15=((pl.col("age") >= 5) & (pl.col("age") < 16)).sum(),
        num_adult=(pl.col("age") >= 16).sum())
    t = t.drop([x for x in hh.columns[1:] if x in t.columns]).join(hh, on="household_id", how="left")
    joint = pl.col("tour_category") == "joint"

    def per(mask, by="person_id", name="n", key="person_id"):
        cnt = t.filter(mask).group_by(by).agg(pl.len().alias(name)).rename({by: key})
        return cnt
    counts = {
        "num_school_tours": per(pl.col("primary_purpose") == c["SCHOOL_TOUR"], name="num_school_tours"),
        "num_shop_tours": per(~joint & (pl.col("tour_type") == c["SHOP_TOUR"]), name="num_shop_tours"),
        "num_maint_tours": per(~joint & (pl.col("tour_type") == c["MAINT_TOUR"]), name="num_maint_tours"),
        "num_eatout_tours": per(~joint & (pl.col("tour_type") == c["EATOUT_TOUR"]), name="num_eatout_tours"),
        "num_social_tours": per(~joint & (pl.col("tour_type") == c["SOCIAL_TOUR"]), name="num_social_tours"),
        # sic: ActivitySim counts by household_id but looks the count up by person_id
        "num_hh_shop_tours": per(pl.col("tour_type") == c["SHOP_TOUR"], "household_id", "num_hh_shop_tours"),
        "num_hh_maint_tours": per(pl.col("tour_type") == c["MAINT_TOUR"], "household_id", "num_hh_maint_tours"),
    }
    t = t.drop([x for x in counts if x in t.columns])
    for name, cnt in counts.items():
        t = t.join(cnt, on="person_id", how="left").with_columns(pl.col(name).fill_null(0))
    sub = c["num_atwork_subtours_map"]
    t = t.with_columns(
        num_atwork_subtours=pl.col("atwork_subtour_frequency").cast(pl.String).replace_strict(
            sub, default=0, return_dtype=pl.Int64).fill_null(0),
        _tour_starts_in_peak=pl.col("out_period").is_in(["AM", "PM"]))
    return t


def _models(env):
    return {seg: env.model(f"stop_frequency_{seg}") for seg, _, _ in segments()}


def run(state: dict, env) -> dict:
    """Micro: stop_frequency + primary_purpose on tours; creates the trips table."""
    tours = state["tours"]
    t = annotate(tours, state["persons"], state["households"], env.lu)
    stream = env.streams.step("stop_frequency")
    res = []
    for seg, model in _models(env).items():
        ch = t.filter(pl.col("primary_purpose") == seg)
        if ch.height == 0:
            continue
        b = model.bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))
        res.append(pl.DataFrame({"tour_id": ch["tour_id"], "stop_frequency": b.choose(stream)}))
    res = pl.concat(res).join(t.select("tour_id", "primary_purpose"), on="tour_id")
    tours = tours.drop([c for c in ("stop_frequency", "primary_purpose") if c in tours.columns]).join(
        res, on="tour_id", how="left")
    state["tours"] = tours
    state["trips"] = _trips.initialize_from_tours(tours)
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env
    env = env or Env.load()
    models = _models(env)
    t0 = time.time()
    overall, byseg = [], []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        tours = st.read(R, "tours", "atwork_subtour_mode_choice")
        per = st.read(R, "persons", "atwork_subtour_mode_choice")
        hh = st.read(R, "households", "atwork_subtour_mode_choice")
        res = st.read(R, "tours", "stop_frequency").select("tour_id", "stop_frequency", "primary_purpose")
        t = annotate(tours, per, hh, env.lu)
        Ps, acts = [], []
        for seg, model in models.items():
            ch = t.filter(pl.col("primary_purpose") == seg)
            b = model.bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))
            P = b.probabilities()
            got = ch.select("tour_id").join(res, on="tour_id", how="left")
            assert (got["primary_purpose"].cast(pl.String) == seg).all()
            act = got["stop_frequency"].cast(pl.String).to_numpy()
            byseg.append(chk.compare(P, ALTS, act, f"stop_frequency:{seg}"))
            Ps.append(P)
            acts.append(act)
        overall.append(chk.compare(np.vstack(Ps), ALTS, np.concatenate(acts), "stop_frequency"))
        # trips table: row count and ids from ActivitySim's own stop frequencies
        mine = _trips.initialize_from_tours(t.select("tour_id", "person_id", "household_id", "origin",
                                                     "destination").join(res, on="tour_id"))
        theirs = st.read(R, "trips", "stop_frequency")
        assert mine["trip_id"].to_list() == theirs.sort("trip_id")["trip_id"].to_list(), "trip ids differ"
    out = pl.concat([chk.pooled(overall), chk.pooled(byseg)]).filter(pl.col("expected") + pl.col("asim") > 0)
    out = out.with_columns(pl.lit(round(time.time() - t0, 1)).alias("seconds"))
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_stop_frequency.csv")
    return out


if __name__ == "__main__":
    ms = build()
    for seg, m in ms.items():
        print(seg, m.rows, "rows;", len(m.skipped), "skipped", [x[0] for x in m.skipped if x[0] not in DATA_LAYER])
    pl.Config.set_tbl_rows(200)
    print(check())
