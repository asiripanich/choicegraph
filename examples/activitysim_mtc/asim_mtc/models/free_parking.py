"""Free parking at work: free_parking.yaml/.csv/coefficients + preprocessor, imported whole.

The preprocessor's reindex(land_use.county_id, persons.workplace_zone_id) becomes a relation
'work' (zones keyed by the chooser's workplace_zone_id). Choosers: persons with a workplace.
Alternative 'free' (FREE_PARKING_ALT 0) -> free_parking_at_work True.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RUNS
from asim_mtc.models import _dutil as du, _location as loc

STEP = "free_parking"
FLAGS = {"reindex:land_use:persons.workplace_zone_id": "work"}


def build(out=SPECS):
    y = yaml_cfg("free_parking.yaml")
    const = constants("free_parking.yaml")
    derived, skipped = imp.import_preprocessor(cfg(y["preprocessor"]["SPEC"] + ".csv"), constants=const, flags=FLAGS)
    m = imp.import_spec(
        cfg(y["SPEC"]),
        imp.read_coefficients(cfg(y["COEFFICIENTS"])),
        model=STEP,
        unit="persons",
        constants=const,
        derived=derived,
        flags=FLAGS,
    )
    m.skipped = skipped + m.skipped
    m.write(out)
    return m


def choosers_for(persons, households, lu):
    return du.persons_merged(persons, households, lu).filter(pl.col("workplace_zone_id") > -1)


def bind(env, ch):
    return env.model(STEP).bind(
        env.ctx({"persons": ch}, {"persons": "person_id"}, {"work": ("zones", "workplace_zone_id")})
    )


def run(state: dict, env) -> dict:
    ch = choosers_for(state["persons"], state["households"], env.lu)
    b = bind(env, ch)
    res = pl.DataFrame(
        {"person_id": ch["person_id"], "free_parking_at_work": b.choose(env.streams.step(STEP)) == "free"}
    )
    p = state["persons"].drop("free_parking_at_work", strict=False).join(res, on="person_id", how="left")
    state["persons"] = p.with_columns(pl.col("free_parking_at_work").fill_null(False))
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    t = du.Timer()
    frames = []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        per = st.read(R, "persons", "auto_ownership_simulate")
        hh = st.read(R, "households", "auto_ownership_simulate")
        res = st.read(R, "persons", STEP)
        ch = choosers_for(per, hh, env.lu)
        b = bind(env, ch)
        P = b.probabilities()
        act = ch.select("person_id").join(res.select("person_id", "free_parking_at_work"), on="person_id", how="left")
        act = np.where(act["free_parking_at_work"].to_numpy(), "free", "pay")
        frames.append(chk.compare(P, list(b.alt_names), act, STEP))
        county = b.choosers.join(
            env.lu.select(pl.col("zone_id").alias("workplace_zone_id"), "county_id"), on="workplace_zone_id", how="left"
        )["county_id"].to_numpy()
        for c in sorted(set(county.tolist())):
            m = county == c
            frames.append(chk.compare(P[m], list(b.alt_names), act[m], f"{STEP}:work_county{c}"))
    return loc.write(loc.pooled_table(frames, {"check_seconds": t()}), STEP)


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
