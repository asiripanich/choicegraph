"""Mandatory tour frequency: mandatory_tour_frequency.yaml/.csv/coefficients, imported whole
(simple_simulate, 5 alternatives). Choosers: persons with cdap_activity 'M'.

Tour rows (process_mandatory_tours) and annotate_persons_mtf.csv are Polars glue: one tour per
count in mandatory_tour_frequency_alternatives.csv, work before school, except that for
work_and_school by a non-worker the school tour is tour_num 1; destination = workplace/school zone,
origin = home zone.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RUNS
from asim_mtc.models import _dutil as du, _location as loc

STEP = "mandatory_tour_frequency"
TYPES = ["work", "school"]


def build(out=SPECS):
    y = yaml_cfg("mandatory_tour_frequency.yaml")
    m = imp.import_spec(
        cfg(y["SPEC"]),
        imp.read_coefficients(cfg(y["COEFFICIENTS"])),
        model=STEP,
        unit="persons",
        constants=constants("mandatory_tour_frequency.yaml"),
    )
    m.write(out)
    return m


def alternatives() -> pl.DataFrame:
    return pl.read_csv(cfg("mandatory_tour_frequency_alternatives.csv"), comment_prefix="#")


def choosers_for(persons, households, lu):
    return du.persons_merged(persons, households, lu).filter(pl.col("cdap_activity") == "M")


def bind(env, ch):
    return env.model(STEP).bind(env.ctx({"persons": ch}, {"persons": "person_id"}))


def make_tours(persons: pl.DataFrame, choice: pl.DataFrame) -> pl.DataFrame:
    """choice: person_id, mandatory_tour_frequency -> tour rows (without tour_id)."""
    counts = choice.join(alternatives().rename({"alt": "mandatory_tour_frequency"}), on="mandatory_tour_frequency")
    t = du.create_tours(counts, "person_id", TYPES, "mandatory")
    p = persons.select("person_id", "household_id", "home_zone_id", "is_worker", "workplace_zone_id", "school_zone_id")
    t = t.join(choice, on="person_id").join(p, on="person_id", how="left")
    swap = (pl.col("mandatory_tour_frequency") == "work_and_school") & ~pl.col("is_worker")
    return t.with_columns(
        tour_num=pl.when(swap).then(3 - pl.col("tour_num")).otherwise(pl.col("tour_num")).cast(pl.Int8),
        destination=pl.when(pl.col("tour_type") == "work")
        .then(pl.col("workplace_zone_id"))
        .otherwise(pl.col("school_zone_id"))
        .cast(pl.Int64),
        origin=pl.col("home_zone_id").cast(pl.Int64),
    ).select(
        "person_id",
        "tour_type",
        "tour_type_count",
        "tour_type_num",
        "tour_num",
        "tour_count",
        "tour_category",
        "number_of_participants",
        "destination",
        "origin",
        "household_id",
    )


def annotate(persons, tours):
    """annotate_persons_mtf.csv"""
    cnt = tours.group_by("person_id").agg(
        num_mand=(pl.col("tour_category") == "mandatory").sum().cast(pl.Int8),
        num_work_tours=(pl.col("tour_type") == "work").sum().cast(pl.Int8),
    )
    p = persons.drop("num_mand", "num_work_tours", strict=False).join(cnt, on="person_id", how="left")
    ws = pl.col("mandatory_tour_frequency") == "work_and_school"
    return p.with_columns(
        pl.col("num_mand").fill_null(0),
        pl.col("num_work_tours").fill_null(0),
        work_and_school_and_worker=ws & pl.col("is_worker"),
        work_and_school_and_student=ws & pl.col("is_student"),
    )


def run(state: dict, env) -> dict:
    ch = choosers_for(state["persons"], state["households"], env.lu)
    b = bind(env, ch)
    choice = pl.DataFrame({"person_id": ch["person_id"], "mandatory_tour_frequency": b.choose(env.streams.step(STEP))})
    new = du.assign_tour_ids(state.get("tours"), make_tours(state["persons"], choice))
    state["tours"] = du.append_tours(state.get("tours"), new)
    p = state["persons"].drop("mandatory_tour_frequency", strict=False).join(choice, on="person_id", how="left")
    state["persons"] = annotate(p.with_columns(pl.col("mandatory_tour_frequency").fill_null("")), state["tours"])
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t = du.Timer()
    alts = alternatives()
    frames, tour_rows_diff = [], 0
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        per = st.read(R, "persons", "cdap_simulate")
        hh = st.read(R, "households", "cdap_simulate")
        res = st.read(R, "persons", STEP)
        ch = choosers_for(per, hh, env.lu)
        b = bind(env, ch)
        P = b.probabilities()
        names = list(b.alt_names)
        act = (
            ch.select("person_id")
            .join(res.select("person_id", pl.col(STEP).cast(pl.String)), on="person_id", how="left")[STEP]
            .to_numpy()
        )
        frames.append(chk.compare(P, names, act, STEP))
        for pt in range(1, 9):
            m = (ch["ptype"] == pt).to_numpy()
            if m.any():
                frames.append(chk.compare(P[m], names, act[m], f"{STEP}:ptype{pt}"))
        # tours by type: expected = sum P x count of the type in each alternative
        A = np.array([[alts.filter(pl.col("alt") == a)[ty][0] for ty in TYPES] for a in names], dtype=float)
        E = P @ A
        tours = st.read(R, "tours", STEP)
        for k, ty in enumerate(TYPES):
            var = (P @ A[:, k] ** 2 - E[:, k] ** 2).sum()
            frames.append(
                pl.DataFrame(
                    {
                        "step": f"{STEP}:tours",
                        "alt": ty,
                        "expected": round(float(E[:, k].sum()), 1),
                        "asim": int((tours["tour_type"].cast(pl.String) == ty).sum()),
                        "sd": round(float(np.sqrt(var)), 1),
                        "z": 0.0,
                    }
                )
            )
        # bookkeeping: our tour rows from ActivitySim's own choices = ActivitySim's tour rows
        mine = make_tours(
            res, ch.select("person_id").join(res.select("person_id", pl.col(STEP).cast(pl.String)), on="person_id")
        )
        key = ["person_id", "tour_type", "tour_type_num"]
        a = tours.with_columns(pl.col("tour_type").cast(pl.String), pl.col("tour_category").cast(pl.String))
        j = mine.join(a, on=key, how="full", suffix="_asim", coalesce=True)
        cols = [
            "tour_type_count",
            "tour_num",
            "tour_count",
            "tour_category",
            "number_of_participants",
            "destination",
            "origin",
            "household_id",
        ]
        bad = j.filter(
            pl.any_horizontal(
                *[pl.col(c).cast(pl.String).ne_missing(pl.col(c + "_asim").cast(pl.String)) for c in cols]
            )
        )
        tour_rows_diff += bad.height + abs(mine.height - a.height)
    out = loc.pooled_table(frames, {"tour_rows_differing": tour_rows_diff, "check_seconds": t()})
    return loc.write(out, STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
