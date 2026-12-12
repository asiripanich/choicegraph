"""Trip mode choice: imported from the ActivitySim config, preprocessor included.

ActivitySim: trip_mode_choice.yaml + .csv + coefficients + template (by primary_purpose) + the
trips annotate preprocessor; nested logit (root / AUTO > DRIVEALONE, SHAREDRIDE2, SHAREDRIDE3 /
NONMOTORIZED / TRANSIT > WALKACCESS, DRIVEACCESS / RIDEHAIL), 21 modes. Same recipe as tour_mode:
nest scales are products down the tree, coefficients templated by segment, preprocessor -> derived.

Two preprocessor rows are data layer (`choosers`): parent_tour_mode (a lookup through a nullable
key, parent_tour_id, which DataContext relations cannot follow) and is_atwork_subtour (isnull).

The same spec, with the od block pointed at other columns, gives the two logsums of trip
destination (origin -> stop, stop -> tour leg destination): see variant().
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, TOUR_FLAGS, SPECS, RESULTS, RUNS
from asim_mtc.models import _trips

DATA_LAYER = {"parent_tour_mode", "is_atwork_subtour"}
FLAGS = dict(TOUR_FLAGS, **{"df[ORIGIN]": "orig", "df[DESTINATION]": "dest"})


def tours_cols() -> list[str]:
    return yaml_cfg("trip_mode_choice.yaml")["TOURS_MERGED_CHOOSER_COLUMNS"]


def build(out=SPECS, name="trip_mode", od=None, flags=None):
    y = yaml_cfg("trip_mode_choice.yaml")
    const = constants("trip_mode_choice.yaml")
    flags = flags or FLAGS
    derived, skipped_pre = imp.import_preprocessor(
        cfg(y["preprocessor"]["SPEC"] + ".csv"), constants=const, flags=flags, skip=DATA_LAYER
    )
    m = imp.import_spec(
        cfg(y["SPEC"]),
        imp.read_coefficients(cfg(y["COEFFICIENTS"])),
        model=name,
        unit="trips",
        constants=const,
        nests=y["NESTS"],
        template=imp.read_template(cfg(y["COEFFICIENT_TEMPLATE"])),
        segment="chooser.primary_purpose",
        derived=derived,
        flags=flags,
        od=od
        or {
            "orig": "chooser.origin",
            "dest": "chooser.destination",
            "period": "chooser.trip_period",
            "back_period": "chooser.trip_period",
        },
    )
    m.skipped = skipped_pre + m.skipped
    m.write(out)
    return m


def choosers(trips: pl.DataFrame, tours_m: pl.DataFrame, period_col="depart") -> pl.DataFrame:
    """trips merged with tours_merged's TOURS_MERGED_CHOOSER_COLUMNS, trip_period, and the two data-layer rows."""
    ch = _trips.trips_with_tours(trips, tours_m, tours_cols())
    par = tours_m.select(pl.col("tour_id").alias("parent_tour_id"), pl.col("tour_mode").alias("parent_tour_mode"))
    ch = ch.with_columns(pl.col("parent_tour_id").cast(pl.Int64)).join(par, on="parent_tour_id", how="left")
    ch = ch.with_columns(
        pl.col("parent_tour_mode").cast(pl.String).fill_null(""),
        is_atwork_subtour=pl.col("parent_tour_id").is_not_null(),
        primary_purpose=pl.col("primary_purpose").cast(pl.String),
        tour_mode=pl.col("tour_mode").cast(pl.String),
    )
    if period_col is not None:
        ch = ch.with_columns(trip_period=_trips.period(ch[period_col].to_numpy()))
    return ch


def run(state: dict, env) -> dict:
    """Micro: adds trip_mode and mode_choice_logsum to trips."""
    trips = state["trips"]
    tm = _trips.tours_merged(state["tours"], state["persons"], state["households"], env.lu)
    ch = choosers(trips, tm)
    b = env.model("trip_mode").bind(env.ctx({"trips": ch}, {"trips": "trip_id"}))
    res = pl.DataFrame(
        {
            "trip_id": ch["trip_id"],
            "trip_mode": b.choose(env.streams.step("trip_mode_choice")),
            "mode_choice_logsum": b.logsums(),
        }
    )
    state["trips"] = trips.drop([c for c in ("trip_mode", "mode_choice_logsum") if c in trips.columns]).join(
        res, on="trip_id", how="left"
    )
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    model = env.model("trip_mode")
    t0 = time.time()
    frames, bytm, bypp, worst, n = [], [], [], 0.0, 0
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        trips = st.read(R, "trips", "trip_scheduling")
        tours = st.read(R, "tours", "stop_frequency")
        persons = st.read(R, "persons", "stop_frequency")
        hh = st.read(R, "households", "stop_frequency")
        res = st.read(R, "trips", "trip_mode_choice").select(
            "trip_id", pl.col("trip_mode").cast(pl.String), "mode_choice_logsum"
        )
        ch = choosers(trips, _trips.tours_merged(tours, persons, hh, env.lu))
        b = model.bind(env.ctx({"trips": ch}, {"trips": "trip_id"}))
        P = b.probabilities()
        alts = list(b.alt_names)
        got = ch.select("trip_id").join(res, on="trip_id", how="left")
        d = np.abs(b.logsums() - got["mode_choice_logsum"].to_numpy())
        worst = max(worst, float(np.nanmax(d)))
        n += len(d)
        act = got["trip_mode"].to_numpy()
        frames.append(chk.compare(P, alts, act, "trip_mode"))
        for col, sink in (("tour_mode", bytm), ("primary_purpose", bypp)):
            v = ch[col].to_numpy()
            for seg in sorted(set(v)):
                m = v == seg
                sink.append(chk.compare(P[m], alts, act[m], f"trip_mode:{col}={seg}"))
    out = pl.concat([chk.pooled(frames), chk.pooled(bytm), chk.pooled(bypp)]).filter(
        pl.col("expected") + pl.col("asim") > 0
    )
    out = out.with_columns(
        pl.lit(worst).alias("max_logsum_diff"),
        pl.lit(n).alias("logsums_compared"),
        pl.lit(round(time.time() - t0, 1)).alias("seconds"),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_trip_mode_choice.csv")
    return out


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", len(m.skipped), "skipped", m.skipped)
    out = check()
    pl.Config.set_tbl_rows(60)
    print(
        out.group_by(pl.col("step").str.split("=").list.first(), maintain_order=True).agg(
            pl.len(), pl.col("z").abs().max(), (pl.col("z").abs() > 3).sum().alias("gt3")
        )
    )
    print(out.filter(pl.col("z").abs() > 3))
    print(
        "max logsum diff", out["max_logsum_diff"][0], "over", out["logsums_compared"][0], "seconds", out["seconds"][0]
    )
