"""Shared parts of the four tour scheduling steps.

ActivitySim: tour_scheduling_*.csv (interaction specs over the 190 start-end
alternatives of tour_departure_and_duration_alternatives.csv), vectorize_tour_scheduling.py,
core/timetable.py.

choicegraph side:
* the alternatives table `tdd_alts` (tdd, start, end, duration, out_period, in_period and the
  representative logsum durations), used with `alternatives_from: tdd_alts` and `alt.start` etc.;
* timetable features `tt.fits`, `tt.adjacent_before`, ... (choicegraph.timetable),
  with availability `tt.fits` added to every spec;
* `schedule_rounds` for the round-by-round order and `<col>_previous`;
* mandatory: `logsum.tour_mode` with `logsum_inputs` (tour mode evaluated per
  (out_period, in_period, representative duration) of the alternative).
"""

from __future__ import annotations

import time

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, choosers
from asim_mtc.common import cfg, constants, SPECS, RESULTS
from asim_mtc.inputs import period_of_hour
from choicegraph import compile_model, load_spec
from choicegraph.timetable import Timetable

ALTS = "tdd_alts"
CHUNK = 400
NAMES = {"start": "alt.start", "end": "alt.end", "duration": "alt.duration", "mode_choice_logsum": "logsum.tour_mode"}
TDD_COLS = ["tdd", "start", "end", "duration"]


# ---------------------------------------------------------------- alternatives
def tdd_alts() -> pl.DataFrame:
    """The 190 start-end alternatives, with skim periods and representative logsum durations.

    ActivitySim computes mode-choice logsums once per (out_period, in_period) using the
    representative start of the out period and end of the in period
    (tour_departure_and_duration_segments.csv, by tour purpose); duration enters tour mode
    choice through the daily parking cost.
    """
    a = (
        pl.read_csv(cfg("tour_departure_and_duration_alternatives.csv"))
        .with_row_index("tdd")
        .with_columns(pl.col("tdd").cast(pl.Int64))
    )
    a = a.with_columns(
        duration=pl.col("end") - pl.col("start"),
        out_period=pl.Series(period_of_hour(a["start"].to_numpy())),
        in_period=pl.Series(period_of_hour(a["end"].to_numpy())),
    )
    seg = pl.read_csv(cfg("tour_departure_and_duration_segments.csv"), comment_prefix="#")
    for purpose in ("work", "school", "univ"):
        s = seg.filter(pl.col("tour_purpose") == purpose)
        rs = dict(zip(s["time_period"], s["start"]))
        re = dict(zip(s["time_period"], s["end"]))
        a = a.with_columns(
            (pl.col("in_period").replace_strict(re) - pl.col("out_period").replace_strict(rs)).alias(
                f"ls_duration_{purpose}"
            )
        )
    return a


# ---------------------------------------------------------------- specs
def import_scheduling(spec_csv, coef_csv, model, model_yaml, logsum_purpose=None, out=SPECS):
    const = constants(model_yaml)
    coefs = imp.read_coefficients(cfg(coef_csv))
    m = imp.import_spec(
        cfg(spec_csv),
        coefs,
        model=model,
        unit="tours",
        constants=const,
        names=NAMES,
        alternatives_from=ALTS,
        alt_name="tdd",
        header=f"imported from ActivitySim {spec_csv}",
    )
    m.yaml["availability"] = {
        "tdd": " and ".join(["tt.fits"] + [f"({c})" for c in [m.yaml.get("availability", {}).get("tdd")] if c])
    }
    if logsum_purpose:
        m.yaml["logsum_inputs"] = {
            "tour_mode": {
                "out_period": "alt.out_period",
                "in_period": "alt.in_period",
                "duration": f"alt.ls_duration_{logsum_purpose}",
            }
        }
    m.write(out)
    return m


def compiled(env, name):
    """Compile a scheduling spec (with tour mode as its logsum sub-model when it uses one)."""
    key = f"_sched_{name}"
    if key not in env._models:
        spec = load_spec(SPECS / f"{name}.yaml")
        subs = {"tour_mode": env.model("tour_mode")} if spec.logsum_inputs else {}
        env._models[key] = compile_model(spec, submodels=subs)
    return env._models[key]


# ---------------------------------------------------------------- choosers
def tour_choosers(tours, persons, households, lu):
    """tours + persons_merged (persons, households, home-zone land use), as ActivitySim merges them;
    tour_purpose as in mode choice (school tours of university students are 'univ')."""
    t = tours.drop([c for c in TDD_COLS if c in tours.columns])
    t = t.with_columns(start=pl.lit(5), end=pl.lit(5))  # placeholders for tours_for_mode
    t = choosers.tours_for_mode(t, persons, households, lu)
    return t.drop(["start", "end", "out_period", "in_period"])


def zone_attr(lu, col, zones):
    return lu[col].to_numpy()[np.asarray(zones).astype(np.int64)]


def sov_md(env, orig, dest):
    """SOV_TIME in the MD period, orig -> dest (ActivitySim preprocessors use free-flow MD time)."""
    sk = env.skims
    o, d = np.asarray(orig).astype(np.int64), np.asarray(dest).astype(np.int64)
    return np.asarray(sk.matrix("SOV_TIME", "MD"))[sk.positions(o), sk.positions(d)]


def person_joint_tour_counts(jtp: pl.DataFrame | None) -> pl.DataFrame:
    if jtp is None or jtp.height == 0:
        return pl.DataFrame(
            {"person_id": [], "num_person_joint_tours": []},
            schema={"person_id": pl.Int64, "num_person_joint_tours": pl.Int64},
        )
    return jtp.group_by("person_id").agg(num_person_joint_tours=pl.len().cast(pl.Int64))


# ---------------------------------------------------------------- timetables
def person_timetable(
    persons: pl.DataFrame,
    tours: pl.DataFrame,
    jtp: pl.DataFrame | None,
    alts,
    categories=("mandatory", "joint", "non_mandatory"),
) -> Timetable:
    """Persons' windows rebuilt from tours scheduled so far (joint tours on every participant)."""
    tt = Timetable.from_alternatives(alts, persons["person_id"].to_numpy())
    if "tdd" not in tours.columns:  # nothing scheduled yet
        return tt
    done = tours.filter(pl.col("tour_category").is_in(list(categories)) & pl.col("tdd").is_not_null())
    own = done.filter(pl.col("tour_category") != "joint").select("person_id", pl.col("tdd").cast(pl.Int64))
    if jtp is not None and "joint" in categories:
        j = done.filter(pl.col("tour_category") == "joint").select("tour_id", pl.col("tdd").cast(pl.Int64))
        own = pl.concat([own, jtp.join(j, on="tour_id").select("person_id", "tdd")])
    if own.height:
        rows = tt.rows(own["person_id"].to_numpy())
        np.bitwise_or.at(tt.windows, rows, tt.fp[tt.alt_positions(own["tdd"].cast(pl.Int64).to_numpy())])
    return tt


def asim_windows(R, checkpoint, alts) -> Timetable:
    w = st.read(R, "person_windows", checkpoint)
    tt = Timetable.from_alternatives(alts, w["person_id"].to_numpy())
    tt.windows[:] = w.select([str(p) for p in tt.periods]).to_numpy().astype(np.int8)
    return tt


# ---------------------------------------------------------------- choosing
def make_choose(env, models_by_segment, alts, segment_col=None, owner="person_id", step="", record=None, fixed=None):
    """choose(df, tt) for schedule_rounds. With `record`, probabilities are kept per chooser and
    `fixed` (tour_id -> tdd) is returned instead of a draw: the check replays ActivitySim's choices."""
    stream = env.streams.step(step)

    def choose(df, tt):
        out = np.empty(df.height, dtype=np.int64)
        segs = df[segment_col].to_numpy() if segment_col else np.full(df.height, None)
        for seg, name in models_by_segment.items():
            idx = np.flatnonzero(segs == seg) if segment_col else np.arange(df.height)
            for lo in range(0, len(idx), CHUNK):
                part = idx[lo : lo + CHUNK]
                sub = df[part]
                ctx = env.ctx({"tours": sub, ALTS: alts}, {"tours": "tour_id", ALTS: "tdd"})
                ctx.timetables = {"tt": (tt, owner)}
                b = compiled(env, name).bind(ctx, sub)
                if record is not None:
                    P = b.probabilities()
                    from choicegraph.spec import Ref

                    ls = b._cache.get((Ref("logsum", "tour_mode"), True))
                    record.append((sub, P, b.utilities(), name, ls))
                    out[part] = tt.alt_positions(np.array([fixed[t] for t in sub["tour_id"].to_list()]))
                else:
                    out[part] = tt.alt_positions(b.choose(stream))
        return out

    return choose


def attach_tdd(tours: pl.DataFrame, chosen: pl.DataFrame, alts: pl.DataFrame) -> pl.DataFrame:
    """Write tdd, start, end, duration on the scheduled tours (chain contract)."""
    res = chosen.select("tour_id", pl.col("alt_id").alias("tdd")).join(alts.select(TDD_COLS), on="tdd", how="left")
    res = res.with_columns([pl.col(c).cast(pl.Int64) for c in TDD_COLS])
    keep = tours.drop([c for c in TDD_COLS if c in tours.columns])
    out = keep.join(res, on="tour_id", how="left")
    if all(c in tours.columns for c in TDD_COLS):  # keep earlier steps' values
        old = tours.select("tour_id", *[pl.col(c).cast(pl.Int64).alias(c + "_old") for c in TDD_COLS])
        out = (
            out.join(old, on="tour_id", how="left")
            .with_columns([pl.coalesce(c, c + "_old").alias(c) for c in TDD_COLS])
            .drop([c + "_old" for c in TDD_COLS])
        )
    return out.select(tours.columns + [c for c in TDD_COLS if c not in tours.columns])


# ---------------------------------------------------------------- check
def actual_tdd(res: pl.DataFrame) -> dict:
    r = res.filter(pl.col("tdd").is_not_null())
    return dict(zip(r["tour_id"].to_list(), r["tdd"].cast(pl.Int64).to_list()))


def distributions(records, actual: dict, by: str, alts: pl.DataFrame, label: str) -> pl.DataFrame:
    """Expected vs ActivitySim counts of start hour, end hour and duration, per value of `by` and
    overall: unrounded sums of p, p(1-p) and observed counts (pooled over seeds by `finish`)."""
    sub = pl.concat([r[0].select("tour_id", by) for r in records])
    P = np.vstack([r[1] for r in records])
    act = np.array([actual[t] for t in sub["tour_id"].to_list()])
    rows = []
    groups = [("all", np.ones(sub.height, dtype=bool))]
    groups += [(str(g), (sub[by] == g).to_numpy()) for g in sorted(set(sub[by].to_list()))]
    for gname, m in groups:
        for dim in ("start", "end", "duration"):
            vals = alts[dim].to_numpy()
            for v in np.unique(vals):
                p = P[m][:, vals == v].sum(1)
                rows.append(
                    (
                        f"{label}:{gname}:{dim}",
                        int(v),
                        float(p.sum()),
                        float((p * (1 - p)).sum()),
                        int((vals[act[m]] == v).sum()),
                    )
                )
    return pl.DataFrame(rows, schema=["step", "alt", "expected", "var", "asim"], orient="row")


def utility_check(records, trace_dir, label):
    """Strongest check: ActivitySim's traced utilities (available alternatives) vs ours."""
    import glob
    import pandas as pd

    rows = []
    for f in sorted(
        glob.glob(f"{trace_dir}/**/interaction_sample_simulate/interaction_utilities-*.csv", recursive=True)
    ):
        if label not in f:
            continue
        alt_f = f.replace("interaction_utilities", "alternatives")
        u = pd.read_csv(f)
        a = pd.read_csv(alt_f)
        for tid in u.tour_id.unique():
            ua = u[u.tour_id == tid].utility.to_numpy()
            tdds = a[a.tour_id == tid].tdd.to_numpy()
            ls_asim = a[a.tour_id == tid].mode_choice_logsum.to_numpy() if "mode_choice_logsum" in a else None
            for sub, P, U, name, LS in records:
                ids = sub["tour_id"].to_numpy()
                if tid in ids:
                    i = int(np.flatnonzero(ids == tid)[0])
                    mine = U[i, tdds]
                    ls_diff = (
                        float(np.max(np.abs(LS[i, tdds] - ls_asim))) if ls_asim is not None and LS is not None else None
                    )
                    rows.append(
                        dict(
                            trace=f.split("/trace/")[-1].split("/interaction_sample")[0],
                            tour_id=int(tid),
                            model=name,
                            n_alts_asim=len(tdds),
                            n_avail_mine=int(np.isfinite(U[i]).sum()),
                            max_abs_util_diff=float(np.max(np.abs(mine - ua))),
                            max_abs_logsum_diff=ls_diff,
                        )
                    )
    return rows


def windows_match(tt: Timetable, R, checkpoint) -> tuple[int, int]:
    """Rows of our timetable equal to ActivitySim's person_windows after the step."""
    w = st.read(R, "person_windows", checkpoint)
    theirs = w.select([str(p) for p in tt.periods]).to_numpy()
    mine = tt.windows[tt.rows(w["person_id"].to_numpy())]
    return int((mine == theirs).all(axis=1).sum()), w.height


def finish(frames, step, extra=None):
    """Pool seeds: z = (asim - expected) / sqrt(sum p(1-p)); shares within each step:group:dim."""
    out = (
        pl.concat(frames)
        .group_by("step", "alt", maintain_order=True)
        .agg(pl.col("expected").sum(), pl.col("asim").sum(), pl.col("var").sum())
    )
    out = (
        out.filter(pl.col("expected") + pl.col("asim") > 0)
        .with_columns(sd=pl.col("var").sqrt())
        .with_columns(
            z=((pl.col("asim") - pl.col("expected")) / pl.col("sd")).round(2),
            share_stm=(pl.col("expected") / pl.col("expected").sum().over("step")).round(4),
            share_asim=(pl.col("asim") / pl.col("asim").sum().over("step")).round(4),
            expected=pl.col("expected").round(2),
            sd=pl.col("sd").round(3),
        )
        .drop("var")
    )
    if extra:
        out = out.with_columns([pl.lit(v).alias(k) for k, v in extra.items()])
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / f"check_{step}.csv")
    return out


class Timer:
    def __enter__(self):
        self.t = time.time()
        return self

    def __exit__(self, *a):
        self.s = time.time() - self.t
