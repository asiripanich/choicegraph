"""Trip scheduling (depart hour): ActivitySim's probability lookup table, written as an MNL with
log-probability utilities, plus the sequential leg logic and failure handling as glue.

ActivitySim: trip_scheduling.yaml (DEPART_ALT_BASE 5, MAX_ITERATIONS 100, FAILFIX choose_most_initial,
logic_version unset = 1) + trip_scheduling_probs.csv (rows keyed by primary_purpose, outbound,
tour_hour, trip_num; one column per hour 5..23).

Model (no framework change): one alternative per hour h = 5..23,
    utility       log(max(p.prob[h, primary_purpose, outbound, tour_hour, trip_num], 1e-300))
    availability  chooser.earliest <= h <= chooser.latest
with the row-normalised probabilities as the coefficients file. The MNL returns the clipped probabilities
renormalised (ActivitySim's first trip in a leg); exp(logsum) is the unclipped mass, so for the other
trips P(h) = mass * P_mnl(h) and P(fail) = 1 - mass (ActivitySim's 'fail' column). Rows with mass < 1e-250
(no available hour with a non-zero probability) fail.

Glue (as ActivitySim's trip_scheduling.py): set_tour_hour (tour start/end, atwork subtour bounds),
fixed departs (first outbound trip = tour start, last inbound trip = tour end, atwork trips = tour hour),
outbound trips in trip_num order (next trip's earliest = this depart), update_tour_earliest logic 1
(inbound earliest = max outbound depart of the (person, tour) *in the current chunk*, NaN if none: a
retried inbound-only cohort then fails until the last iteration while any outbound trip is retried
alongside it - replicated), inbound trips backwards (previous trip's latest = this depart), failed
cohorts (leg-mates of failed trips) retried up to MAX_ITERATIONS, and FAILFIX choose_most_initial on the
last iteration (failed trip departs at its earliest / latest).
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, SPECS, RESULTS, RUNS
from asim_mtc.models import _trips

Y = yaml_cfg("trip_scheduling.yaml")
BASE = int(Y.get("DEPART_ALT_BASE", 5))
MAX_ITERATIONS = int(Y.get("MAX_ITERATIONS", 1))
FAILFIX = Y.get("FAILFIX", "choose_most_initial")
KEYS = ["primary_purpose", "outbound", "tour_hour", "trip_num"]
FLOOR = 1e-300
FAIL_MASS = 1e-250
NO_EARLIEST = 99  # stands for ActivitySim's NaN earliest: no hour is available


def _probs() -> pl.DataFrame:
    return pl.read_csv(cfg(Y["PROBS_SPEC"]), comment_prefix="#", infer_schema=False)


def hours() -> list[int]:
    return [BASE + i for i, c in enumerate(c for c in _probs().columns if c not in KEYS)]


HOURS = hours()


def build(out=SPECS):
    from asim_mtc import importer as imp

    probs = _probs()
    cols = [c for c in probs.columns if c not in KEYS]
    hrs = hours()
    rows = [("prob", "*|*|*|*|*", 0.0)]  # keys absent from the table: no probability -> fail
    for r in probs.iter_rows(named=True):
        p = np.array([float(r[c]) for c in cols])
        if p.sum() <= 0:
            continue
        p = p / p.sum()  # ActivitySim normalises each row before clipping
        key = [r["primary_purpose"], r["outbound"].title(), str(int(r["tour_hour"])), str(int(r["trip_num"]))]
        rows += [("prob", "|".join([str(h)] + key), float(v)) for h, v in zip(hrs, p) if v > 0]
    coefs = pl.DataFrame(rows, schema=["name", "index", "value"], orient="row")
    y = {
        "model": "trip_scheduling",
        "type": "mnl",
        "unit": "trips",
        "coefficients": "trip_scheduling.csv",
        "alternatives": hrs,
        "sets": {"hours": hrs},
        "utilities": {
            "for a in hours": "log(max(p.prob[a, chooser.primary_purpose, chooser.outbound, "
            f"chooser.tour_hour, chooser.trip_num], {FLOOR}))"
        },
        "availability": {"for a in hours": "chooser.earliest <= a and a <= chooser.latest"},
    }
    m = imp.Imported(y, coefs, [])
    m.rows = probs.height
    m.write(out)
    return m


def compiled(env):
    m = env.model("trip_scheduling")
    m.allow_stranded = True  # no available hour: the trip fails
    return m


# ---------------------------------------------------------------- glue
def tour_bounds(tours: pl.DataFrame) -> pl.DataFrame:
    """tour_id, start, end, sub_first_start, sub_last_end (ActivitySim set_tour_hour)."""
    t = tours.select(
        "tour_id",
        pl.col("start").cast(pl.Int64),
        pl.col("end").cast(pl.Int64),
        pl.col("primary_purpose").cast(pl.String),
        "tour_num",
        "tour_count",
        "parent_tour_id",
    )
    sub = t.filter(pl.col("primary_purpose") == "atwork").with_columns(pl.col("parent_tour_id").cast(pl.Int64))
    first = (
        sub.filter(pl.col("tour_num") == 1)
        .group_by("parent_tour_id")
        .agg(pl.col("start").last().alias("sub_first_start"))
    )
    last = (
        sub.filter(pl.col("tour_num") == pl.col("tour_count"))
        .group_by("parent_tour_id")
        .agg(pl.col("end").last().alias("sub_last_end"))
    )
    return (
        t.select("tour_id", "start", "end")
        .join(first.rename({"parent_tour_id": "tour_id"}), on="tour_id", how="left")
        .join(last.rename({"parent_tour_id": "tour_id"}), on="tour_id", how="left")
    )


class _Leg:
    """numpy view of the trips being scheduled."""

    def __init__(self, trips: pl.DataFrame, tours: pl.DataFrame):
        t = trips.select(
            "trip_id",
            "tour_id",
            "person_id",
            "outbound",
            "trip_num",
            "trip_count",
            pl.col("primary_purpose").cast(pl.String),
        ).sort("trip_id")
        t = t.join(tour_bounds(tours), on="tour_id", how="left")
        self.df = t
        self.id = t["trip_id"].to_numpy()
        self.tour = t["tour_id"].to_numpy()
        self.person = t["person_id"].to_numpy()
        self.ob = t["outbound"].to_numpy().astype(bool)
        self.num = t["trip_num"].to_numpy().astype(int)
        self.count = t["trip_count"].to_numpy().astype(int)
        self.pp = t["primary_purpose"].to_numpy()
        start, end = t["start"].to_numpy(), t["end"].to_numpy()
        self.tour_hour = np.where(self.ob, start, end).astype(int)
        sfs = t["sub_first_start"].fill_null(-1).to_numpy()
        sle = t["sub_last_end"].fill_null(-1).to_numpy()
        self.earliest0 = np.where(~self.ob & (sle >= 0), sle, start).astype(float)
        self.latest0 = np.where(self.ob & (sfs >= 0), sfs, end).astype(float)
        self.fixed = np.where(self.ob, self.num == 1, self.num == self.count) | (self.pp == "atwork")
        self.pos = {int(i): k for k, i in enumerate(self.id)}


def _choose(model, env, leg, idx, earliest, latest, first, stream):
    """Depart choices for leg rows idx (nan = failed)."""
    e = np.where(np.isnan(earliest[idx]), NO_EARLIEST, earliest[idx]).astype(int)
    ch = pl.DataFrame(
        {
            "trip_id": leg.id[idx],
            "primary_purpose": leg.pp[idx],
            "outbound": leg.ob[idx],
            "tour_hour": leg.tour_hour[idx],
            "trip_num": leg.num[idx],
            "earliest": e,
            "latest": latest[idx].astype(int),
        }
    )
    P, mass = probabilities(model, env, ch, first)
    u = stream.uniform(leg.id[idx])[:, 0]
    cum = np.cumsum(P, axis=1)
    pick = np.argmax(cum > u[:, None], axis=1)
    ok = cum[:, -1] > u
    return np.where(ok, np.asarray(HOURS)[pick], np.nan).astype(float)


def probabilities(model, env, ch: pl.DataFrame, first: bool):
    """(P over hours incl. the fail mass left out, mass): ActivitySim's clipped probs; the first trip of a
    leg is renormalised."""
    b = model.bind(env.ctx({"trips": ch}, {"trips": "trip_id"}), apply_filter=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        Pm = np.nan_to_num(b.probabilities())
        mass = np.exp(b.logsums())
    mass = np.where(np.isfinite(mass), mass, 0.0)
    good = mass >= FAIL_MASS
    P = np.where(good[:, None], Pm if first else Pm * mass[:, None], 0.0)
    return P, mass


def _schedule_leg(model, env, leg, rows, outbound, earliest, latest, depart, last_iter, sfx, coerced=None):
    rows = rows[leg.ob[rows] == outbound]
    if rows.size == 0:
        return
    fx = rows[leg.fixed[rows]]
    depart[fx] = leg.tour_hour[fx]
    todo = rows[~leg.fixed[rows]]
    if todo.size == 0:
        return
    nums = leg.num[todo]
    first = True
    for i in range(nums.min(), nums.max() + 1):
        nth = todo[nums == i] if outbound else todo[leg.num[todo] == leg.count[todo] - i]
        if nth.size == 0:
            first = False
            continue
        stream = env.streams.step(f"trip_scheduling{sfx}.{'out' if outbound else 'in'}.{i}")
        c = _choose(model, env, leg, nth, earliest, latest, first, stream)
        adj = earliest if outbound else latest
        if last_iter and FAILFIX == "choose_most_initial":
            if coerced is not None:
                coerced[nth[np.isnan(c)]] = True
            c = np.where(np.isnan(c), adj[nth], c)
        depart[nth] = c
        # the next trip in scheduling order: outbound trip_num + 1 / inbound trip_num - 1
        has_next = (leg.num[nth] < leg.count[nth]) if outbound else (leg.num[nth] > 1)
        src = nth[has_next]
        nxt = np.array([leg.pos[int(t)] for t in leg.id[src] + (1 if outbound else -1)], dtype=int)
        adj[nxt] = np.where(np.isnan(c[has_next]), adj[src], c[has_next])
        first = False


def schedule(trips: pl.DataFrame, tours: pl.DataFrame, env, model=None, sfx="", max_iterations=MAX_ITERATIONS):
    """trip_id -> depart (and the number of iterations used)."""
    model = model or compiled(env)
    leg = _Leg(trips, tours)
    n = leg.id.size
    depart = np.full(n, np.nan)
    coerced = np.zeros(n, dtype=bool)
    chunk = np.arange(n)
    it = 0
    while it < max_iterations and chunk.size:
        it += 1
        last = it == max_iterations
        earliest, latest = leg.earliest0.copy(), leg.latest0.copy()
        d = np.full(n, np.nan)
        s = f"{sfx}.i{it}"
        if leg.ob[chunk].any():
            _schedule_leg(model, env, leg, chunk, True, earliest, latest, d, last, s, coerced)
            # update_tour_earliest, logic 1: inbound earliest = max outbound depart of the person-tour in
            # this chunk (NaN when the chunk holds none of that tour's outbound trips)
            ob = chunk[leg.ob[chunk] & ~np.isnan(d[chunk])]
            mx = {}
            for k in ob:
                key = (leg.person[k], leg.tour[k])
                mx[key] = max(mx.get(key, -np.inf), d[k])
            ib = chunk[~leg.ob[chunk]]
            earliest[ib] = [mx.get((leg.person[k], leg.tour[k]), np.nan) for k in ib]
        _schedule_leg(model, env, leg, chunk, False, earliest, latest, d, last, s, coerced)
        depart[chunk] = d[chunk]
        failed = chunk[np.isnan(d[chunk])]
        if failed.size == 0 or last:
            break
        bad_ob = set(leg.tour[failed[leg.ob[failed]]])
        bad_ib = set(leg.tour[failed[~leg.ob[failed]]])
        keep = np.array(
            [(leg.ob[k] and leg.tour[k] in bad_ob) or (not leg.ob[k] and leg.tour[k] in bad_ib) for k in chunk]
        )
        chunk = chunk[keep]
        depart[chunk] = np.nan
    return pl.DataFrame({"trip_id": leg.id, "depart": depart, "coerced": coerced}), it


def run(state: dict, env) -> dict:
    """Adds depart (float hour, as ActivitySim). With choose_most_initial nothing is dropped."""
    res, _ = schedule(state["trips"], state["tours"], env)
    res = res.drop("coerced")
    trips = state["trips"].drop([c for c in ("depart",) if c in state["trips"].columns])
    state["trips"] = trips.join(res, on="trip_id", how="left")
    return state


# ---------------------------------------------------------------- check
PERIOD_LABELS = ["EA", "AM", "MD", "PM", "EV"]


def _period(h):
    return np.asarray(_trips.period(np.asarray(h, dtype=float)))


def conditional(env, trips, tours, res, model):
    """Per scheduled trip, the clipped-and-renormalised probabilities given ActivitySim's own neighbouring
    departs (outbound: earliest = previous trip's depart; inbound: latest = next trip's depart, earliest =
    max outbound depart). Returns (ids, P, actual depart, outbound flag, usable mask)."""
    leg = _Leg(trips, tours)
    dep = res.select("trip_id", "depart").join(pl.DataFrame({"trip_id": leg.id}), on="trip_id", how="right")
    dep = dep.sort("trip_id")["depart"].to_numpy().astype(float)
    earliest, latest = leg.earliest0.copy(), leg.latest0.copy()
    prev = np.array([leg.pos.get(int(t) - 1, -1) for t in leg.id])
    nxt = np.array([leg.pos.get(int(t) + 1, -1) for t in leg.id])
    sched = ~leg.fixed
    o = sched & leg.ob
    earliest[o] = dep[prev[o]]
    mx = (
        pl.DataFrame({"tour_id": leg.tour, "ob": leg.ob, "d": dep})
        .filter(pl.col("ob"))
        .group_by("tour_id")
        .agg(pl.col("d").max())
    )
    mxd = dict(zip(mx["tour_id"].to_list(), mx["d"].to_list()))
    i = sched & ~leg.ob
    earliest[i] = [mxd.get(int(t), np.nan) for t in leg.tour[i]]
    latest[i] = dep[nxt[i]]
    idx = np.where(sched)[0]
    out_first = np.where(leg.ob, leg.num == 2, leg.num == leg.count - 1)
    e = np.where(np.isnan(earliest[idx]), NO_EARLIEST, earliest[idx]).astype(int)
    ch = pl.DataFrame(
        {
            "trip_id": leg.id[idx],
            "primary_purpose": leg.pp[idx],
            "outbound": leg.ob[idx],
            "tour_hour": leg.tour_hour[idx],
            "trip_num": leg.num[idx],
            "earliest": e,
            "latest": latest[idx].astype(int),
        }
    )
    P, mass = probabilities(model, env, ch, True)
    hrs = np.asarray(hours())
    act = dep[idx]
    pa = P[np.arange(idx.size), np.clip(np.searchsorted(hrs, act), 0, hrs.size - 1)]
    usable = (mass >= FAIL_MASS) & (pa > 0)
    return leg.id[idx], P, act, leg.ob[idx], usable, out_first[idx]


def check(n_seeds=10, reps=20, env=None):
    """(1) cond: expected depart hour / period of each scheduled trip given ActivitySim's neighbouring departs
    (renormalised clipped probabilities; trips whose ActivitySim depart has zero probability under that
    conditioning - FAILFIX coercions - are left out and counted). (2) sim: `reps` replications of the port's
    full scheduling (sequence, retries, FAILFIX) on ActivitySim's trips; expected = mean count, sd from the
    per-trip replication frequencies. (3) fixed departs identical."""
    from asim_mtc.env import Env

    env = env or Env.load()
    model = compiled(env)
    t0 = time.time()
    hrs = hours()
    cond, cond_p, sim, sim_p = [], [], [], []
    n_fixed = n_fixed_ok = n_coerced = n_sched = 0
    iters, coerced = [], []
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        trips = st.read(R, "trips", "trip_destination")
        tours = st.read(R, "tours", "stop_frequency")
        res = st.read(R, "trips", "trip_scheduling").select("trip_id", "depart", "outbound")
        # (1) conditional
        ids, P, act, ob, ok, _ = conditional(env, trips, tours, res, model)
        n_sched += ids.size
        n_coerced += int((~ok).sum())
        Pp = np.stack([P[:, [k for k, h in enumerate(hrs) if _period([h])[0] == p]].sum(1) for p in PERIOD_LABELS], 1)
        for leg_name, m in (("outbound", ob & ok), ("inbound", ~ob & ok)):
            cond.append(chk.compare(P[m], hrs, act[m], f"trip_scheduling:cond:{leg_name}"))
            cond_p.append(chk.compare(Pp[m], PERIOD_LABELS, _period(act[m]), f"trip_scheduling:cond_period:{leg_name}"))
        # (2) simulation of the whole procedure
        leg = _Leg(trips, tours)
        a = res.join(pl.DataFrame({"trip_id": leg.id}), on="trip_id", how="right").sort("trip_id")["depart"].to_numpy()
        H = np.zeros((leg.id.size, len(hrs)))
        for r in range(reps):
            d, it = schedule(trips, tours, env, model, sfx=f".rep{r}")
            iters.append(it)
            coerced.append(int(d["coerced"].sum()))
            dd = d.sort("trip_id")["depart"].to_numpy()
            H[np.arange(dd.size), np.searchsorted(hrs, dd)] += 1
        H /= reps
        Hp = np.stack([H[:, [k for k, h in enumerate(hrs) if _period([h])[0] == p]].sum(1) for p in PERIOD_LABELS], 1)
        for leg_name, m in (("outbound", leg.ob & ~leg.fixed), ("inbound", ~leg.ob & ~leg.fixed)):
            sim.append(chk.compare(H[m], hrs, a[m], f"trip_scheduling:sim:{leg_name}"))
            sim_p.append(chk.compare(Hp[m], PERIOD_LABELS, _period(a[m]), f"trip_scheduling:sim_period:{leg_name}"))
        sim_p.append(chk.compare(Hp, PERIOD_LABELS, _period(a), "trip_scheduling:sim_period:all_trips"))
        n_fixed += int(leg.fixed.sum())
        n_fixed_ok += int((a[leg.fixed] == leg.tour_hour[leg.fixed]).sum())
    # replication frequencies: sum p(1-p) underestimates by (R-1)/R, and the mean has its own 1/R variance
    infl = np.sqrt((reps + 1) / max(reps - 1, 1))
    simt = (
        pl.concat([chk.pooled(sim), chk.pooled(sim_p)])
        .with_columns(pl.col("sd") * infl)
        .with_columns(
            z=pl.when(pl.col("sd") > 0)
            .then((pl.col("asim") - pl.col("expected")) / pl.col("sd"))
            .otherwise(0.0)
            .round(2)
        )
    )
    out = pl.concat([chk.pooled(cond), chk.pooled(cond_p), simt])
    out = out.filter(pl.col("expected") + pl.col("asim") > 0).with_columns(
        pl.lit(n_sched).alias("n_scheduled"),
        pl.lit(n_coerced).alias("n_cond_excluded"),
        pl.lit(n_fixed).alias("n_fixed"),
        pl.lit(n_fixed_ok).alias("n_fixed_identical"),
        pl.lit(reps).alias("reps"),
        pl.lit(float(np.mean(iters))).alias("mean_iterations"),
        pl.lit(float(np.mean(coerced)) * n_seeds).alias("stm_coerced_per_run_x_seeds"),
        pl.lit(round(time.time() - t0, 1)).alias("seconds"),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_trip_scheduling.csv")
    return out


if __name__ == "__main__":
    import sys

    m = build()
    print(m.coefficients.height, "prob rows")
    out = check(*(int(x) for x in sys.argv[1:3]))
    pl.Config.set_tbl_rows(80)
    print(
        out.group_by("step", maintain_order=True).agg(
            pl.len(), pl.col("z").abs().max(), (pl.col("z").abs() > 3).sum().alias("gt3"), pl.col("asim").sum()
        )
    )
    print(out.filter(pl.col("step").str.contains("period")).select("step", "alt", "expected", "asim", "z"))
    print(
        out.select(
            "n_scheduled",
            "n_cond_excluded",
            "n_fixed",
            "n_fixed_identical",
            "reps",
            "mean_iterations",
            "stm_coerced_per_run_x_seeds",
            "seconds",
        ).head(1)
    )
