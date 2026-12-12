"""Trip purpose: ActivitySim's probability lookup table, written as an MNL with log-share utilities.

ActivitySim: trip_purpose.yaml + trip_purpose_probs.csv (rows keyed by primary_purpose, outbound,
person_type and a depart range [start, end] on the tour start hour) + a 3-row annotate preprocessor.
Last trips are not chosen: the last outbound trip gets the primary purpose, the last inbound trip
'home' ('work' for at-work subtours). Intermediate trips draw a purpose from the matching row.

Mapping onto choicegraph (no framework change): one alternative per purpose with utility
    log(max(p.share[<purpose>, primary_purpose, outbound, ptype, start], 1e-300))
The probability table becomes the coefficients file: parameter `share` indexed by
purpose | primary_purpose | outbound | ptype | start hour. Depart ranges are expanded to one row per
hour where a segment is split by time, and written as '*' (any hour) where it is not. An MNL over
log-shares returns the (row-normalised) shares exactly; zero shares get exp(-690.8) ~ 0.
"""

from __future__ import annotations

import time

import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS
from asim_mtc.models import _trips  # noqa: F401  (kept: imported for its side effects)

KEYS = ["primary_purpose", "outbound", "person_type", "depart_range_start", "depart_range_end"]
FLOOR = 1e-300


def _probs() -> pl.DataFrame:
    return pl.read_csv(cfg(yaml_cfg("trip_purpose.yaml")["PROBS_SPEC"]), comment_prefix="#", infer_schema=False)


def purposes() -> list[str]:
    return [c for c in _probs().columns if c not in KEYS]


def build(out=SPECS):
    probs = _probs()
    alts = purposes()
    const = constants("trip_purpose.yaml")
    rows = []
    for r in probs.iter_rows(named=True):
        lo, hi = int(r["depart_range_start"]), int(r["depart_range_end"])
        hours = ["*"] if (lo, hi) == (5, 23) else [str(h) for h in range(lo, hi + 1)]
        ptype = str(const[r["person_type"]])
        for a in alts:
            for h in hours:
                rows.append(
                    ("share", "|".join([a, r["primary_purpose"], r["outbound"].title(), ptype, h]), float(r[a]))
                )
    coefs = pl.DataFrame(rows, schema=["name", "index", "value"], orient="row")
    # the 3-row annotate preprocessor (ptype, person_type, start) imports as derived: with relations
    derived, skipped = imp.import_preprocessor(
        cfg(yaml_cfg("trip_purpose.yaml")["preprocessor"]["SPEC"] + ".csv"),
        constants=const,
        flags={"reindex:persons:df.person_id": "person", "reindex:tours:df.tour_id": "tour"},
    )
    derived = {k: v for k, v in derived.items() if k == "ptype"}
    derived["start"] = "tour.start"  # reindex_i(tours.start, df.tour_id); reindex_i is not in the importer
    y = {
        "model": "trip_purpose",
        "type": "mnl",
        "unit": "trips",
        "coefficients": "trip_purpose.csv",
        "filter": "chooser.trip_num < chooser.trip_count",
        "derived": derived,
        "alternatives": alts,
        "sets": {"purposes": alts},
        "utilities": {
            "for a in purposes": f"log(max(p.share[a, chooser.primary_purpose, chooser.outbound, ptype, start], {FLOOR}))"
        },
    }
    m = imp.Imported(y, coefs, skipped)
    m.rows = probs.height
    m.write(out)
    return m


def _tours(tours):
    """start hour as an integer key (ActivitySim's tables carry it as float)."""
    return tours.with_columns(pl.col("start").cast(pl.Int64))


def relations():
    return {"person": ("persons", "person_id"), "tour": ("tours", "tour_id")}


def last_trip_purpose(trips: pl.DataFrame) -> pl.Expr:
    """Purpose of the last trip of each leg (not a choice)."""
    return (
        pl.when(pl.col("outbound"))
        .then(pl.col("primary_purpose"))
        .when(pl.col("primary_purpose") == "atwork")
        .then(pl.lit("work"))
        .otherwise(pl.lit("home"))
    )


def run(state: dict, env) -> dict:
    trips, tours, persons = state["trips"], state["tours"], state["persons"]
    model = env.model("trip_purpose")
    ctx = env.ctx(
        {"trips": trips, "tours": _tours(tours), "persons": persons},
        {"trips": "trip_id", "tours": "tour_id", "persons": "person_id"},
        relations(),
    )
    b = model.bind(ctx)  # filter keeps intermediate trips
    chosen = pl.DataFrame({"trip_id": b.ids, "_p": b.choose(env.streams.step("trip_purpose"))})
    trips = trips.drop([c for c in ("purpose",) if c in trips.columns]).join(chosen, on="trip_id", how="left")
    state["trips"] = trips.with_columns(
        purpose=pl.when(pl.col("trip_num") == pl.col("trip_count"))
        .then(last_trip_purpose(trips))
        .otherwise(pl.col("_p"))
    ).drop("_p")
    return state


def check(n_seeds=10, env=None):
    from asim_mtc.env import Env

    env = env or Env.load()
    model = env.model("trip_purpose")
    t0 = time.time()
    overall, byseg, last_ok = [], [], True
    alts = purposes()
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        trips = st.read(R, "trips", "stop_frequency").with_columns(pl.col("primary_purpose").cast(pl.String))
        tours = st.read(R, "tours", "stop_frequency")
        persons = st.read(R, "persons", "stop_frequency")
        res = st.read(R, "trips", "trip_purpose").select("trip_id", pl.col("purpose").cast(pl.String))
        ctx = env.ctx(
            {"trips": trips, "tours": _tours(tours), "persons": persons},
            {"trips": "trip_id", "tours": "tour_id", "persons": "person_id"},
            relations(),
        )
        b = model.bind(ctx)
        P = b.probabilities()
        got = pl.DataFrame({"trip_id": b.ids}).join(res, on="trip_id", how="left")
        act = got["purpose"].to_numpy()
        overall.append(chk.compare(P, alts, act, "trip_purpose"))
        pp = b.choosers["primary_purpose"].to_numpy()
        for seg in sorted(set(pp)):
            m = pp == seg
            byseg.append(chk.compare(P[m], alts, act[m], f"trip_purpose:{seg}"))
        last = (
            trips.filter(pl.col("trip_num") == pl.col("trip_count"))
            .with_columns(mine=last_trip_purpose(trips))
            .join(res, on="trip_id")
        )
        last_ok &= bool((last["mine"] == last["purpose"]).all())
    out = pl.concat([chk.pooled(overall), chk.pooled(byseg)]).filter(pl.col("expected") + pl.col("asim") > 0)
    out = out.with_columns(
        pl.lit(last_ok).alias("last_trips_identical"), pl.lit(round(time.time() - t0, 1)).alias("seconds")
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_trip_purpose.csv")
    return out


if __name__ == "__main__":
    m = build()
    print(m.coefficients.height, "share rows;", m.skipped)
    out = check()
    print(out.group_by("step", maintain_order=True).agg(pl.len(), pl.col("z").abs().max(), pl.col("asim").sum()))
    print(out.filter(pl.col("z").abs() > 2.5))
    print("last trips identical:", out["last_trips_identical"][0], "seconds", out["seconds"][0])
