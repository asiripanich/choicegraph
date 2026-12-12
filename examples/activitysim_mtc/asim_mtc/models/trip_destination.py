"""Trip (intermediate stop) destination: full 25-zone choice set with two-leg mode choice logsums.

ActivitySim: trip_destination.yaml, trip_destination_sample.csv (sample spec, SAMPLE_SIZE 30),
trip_destination.csv (simulate spec, columns are primary-purpose segments), coefficients,
annotate preprocessor, size terms ('trip' rows of destination_choice_size_terms.csv), and
trip_mode_choice.yaml for two logsums per candidate stop: origin -> stop (od) and
stop -> tour leg destination (dp), both at the tour start (outbound) / end (inbound) period.

Port:
* Full choice set (all 25 zones, no sampling): ActivitySim samples 30 draws with replacement and
  adds log(pick_count / prob); with the full set that correction term is dropped, and the model is
  the logit that sampling approximates.
  Unlike the tour destination steps, here the difference is large (trips under a mile: 73.6 %
  full set vs 69.3 % in ActivitySim), so the chain run reproduces ActivitySim's sample
  (SAMPLING = True, sampled_choice_probabilities below).
* The availability rows of the sample spec (walk/bike tours: both legs within 3 / 8 miles) are kept:
  in ActivitySim those zones are never sampled, so they can never be chosen.
* Segment columns become a coefficient template indexed by chooser.primary_purpose.
* Size term (hand-written): log(1 + size) with size = the trip purpose's land-use combination;
  zero size -> unavailable.
* dp_skims (stop -> tour leg destination) is the `dp` namespace (od block `primary`).
* The two logsums are sub-models: trip_mode_od / trip_mode_dp are the trip mode spec with the od block
  pointed at (origin -> dest_taz) and (dest_taz -> tour_leg_dest); `logsum_inputs` writes each
  candidate zone into the sub-model's dest_taz column.
"""

from __future__ import annotations

import csv
import tempfile
import time
from pathlib import Path

import numpy as np
import polars as pl

from asim_mtc import importer as imp, asim_state as st, check as chk
from asim_mtc.common import cfg, yaml_cfg, constants, SPECS, RESULTS, RUNS
from asim_mtc.models import _trips, trip_mode_choice as tmc, trip_purpose as tp

SEGMENTS = ["work", "univ", "school", "escort", "shopping", "eatout", "othmaint", "social", "othdiscr", "atwork"]
DROP = {
    "util_size_term",
    "util_no_attractions",
    "util_stop_zone_CDB_are_type",
    "util_sample_of_alternatives_correction_factor",
}
NAMES = {"od_logsum": "logsum.trip_mode_od", "dp_logsum": "logsum.trip_mode_dp"}
MAX_ITERATIONS = yaml_cfg("trip_purpose_and_destination.yaml").get("MAX_ITERATIONS", 5)
DIST_BINS = [0.0, 1.0, 2.0, 3.0, 5.0, 10.0, 1e9]


# ---------------------------------------------------------------- spec
def _segmented_to_interaction(src: Path, coefs: dict) -> tuple[Path, dict]:
    """Segment columns -> one Coefficient column + a template for rows whose coefficient varies."""
    rows = list(csv.reader(open(src)))
    head = [h.strip() for h in rows[0]]
    segs = [h for h in head if h in SEGMENTS]
    out = [["Label", "Description", "Expression", "Coefficient"]]
    template = {}
    for i, r in enumerate(rows[1:]):
        if not r or r[0].strip().startswith("#"):
            continue
        d = dict(zip(head, r))
        label = (d.get("Label") or "").strip() or f"row{i}"
        cells = {s: (d.get(s) or "").strip() for s in segs}
        vals = set(cells.values())
        if vals == {""}:
            continue
        if len(vals) == 1:
            v = vals.pop()
            coef = "-999" if coefs.get(v, 0) <= -999 or v in ("-999", "-999.0") else v
        else:
            coef = f"c_{label}"
            template[coef] = {s: (float(c) if c and _isnum(c) else (c or 0.0)) for s, c in cells.items()}
        out.append([label, d.get("Description", ""), d["Expression"], coef])
    tmp = Path(tempfile.mkdtemp()) / src.name
    with open(tmp, "w", newline="") as f:
        csv.writer(f).writerows(out)
    return tmp, template


def _isnum(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def size_purposes() -> dict:
    sz = pl.read_csv(cfg("destination_choice_size_terms.csv"), comment_prefix="#")
    sz = sz.filter(pl.col("model_selector") == "trip")
    cols = [c for c in sz.columns if c not in ("model_selector", "segment")]
    return {r["segment"]: {c: float(r[c]) for c in cols if r[c]} for r in sz.iter_rows(named=True)}


def zones_with_sizes(lu: pl.DataFrame) -> pl.DataFrame:
    """land use + one size column per trip purpose (tsize_<purpose>)."""
    return lu.with_columns(
        **{f"tsize_{p}": sum(pl.col(c) * v for c, v in terms.items()) for p, terms in size_purposes().items()}
    )


def build(out=SPECS):
    y = yaml_cfg("trip_destination.yaml")
    const = constants("trip_destination.yaml")
    coefs = imp.read_coefficients(cfg(y["COEFFICIENTS"]))
    spec, template = _segmented_to_interaction(cfg(y["SPEC"]), coefs)
    # SKIM_NS has no dp_skims (stop -> primary destination): map it to dp for this import
    imp.SKIM_NS.setdefault("dp_skims", "dp")
    m = imp.import_spec(
        spec,
        coefs,
        model="trip_destination",
        unit="trips",
        constants=const,
        names=NAMES,
        template=template,
        segment="chooser.primary_purpose",
        alternatives_from="zones",
        drop_rows=DROP,
        od={"orig": "chooser.origin", "primary": "chooser.tour_leg_dest", "period": "chooser.trip_period"},
    )
    sample, s_template = _segmented_to_interaction(cfg(y["SAMPLE_SPEC"]), coefs)
    ms = imp.import_spec(
        sample,
        coefs,
        model="trip_destination_sample",
        unit="trips",
        constants=const,
        names=NAMES,
        template=s_template,
        segment="chooser.primary_purpose",
        alternatives_from="zones",
        drop_rows=DROP,
        od={"orig": "chooser.origin", "primary": "chooser.tour_leg_dest", "period": "chooser.trip_period"},
    )
    # hand-written: size term by trip purpose (ActivitySim: size_terms.get(dest_taz, purpose))
    sizes = list(size_purposes())
    expr = "0"
    for p in reversed(sizes):
        expr = f"where(chooser.purpose == '{p}', dest.tsize_{p}, {expr})"
    yml = m.yaml
    yml["filter"] = "chooser.trip_num < chooser.trip_count"
    yml["derived"] = {"size_term": expr}
    yml["utilities"]["alt"] = yml["utilities"]["alt"] + "\n+ log(1 + size_term)"
    conds = [yml.get("availability", {}).get("alt"), ms.yaml.get("availability", {}).get("alt"), "size_term > 0"]
    yml["availability"] = {"alt": " and ".join(f"({c})" for c in conds if c)}
    yml["logsum_inputs"] = {"trip_mode_od": {"dest_taz": "alt.zone_id"}, "trip_mode_dp": {"dest_taz": "alt.zone_id"}}
    m.skipped += [(s[0], s[1], "sample spec: " + s[2]) for s in ms.skipped]
    m.write(out)
    # the sample model itself (ActivitySim's importance-sampling distribution; used by check to emulate
    # SAMPLE_SIZE draws with replacement + log(pick_count / prob) correction)
    sy = ms.yaml
    sy["filter"] = yml["filter"]
    sy["derived"] = {"size_term": expr}
    sy["utilities"]["alt"] = sy["utilities"]["alt"] + "\n+ log(1 + size_term)"
    sconds = [sy.get("availability", {}).get("alt"), "size_term > 0"]
    sy["availability"] = {"alt": " and ".join(f"({c})" for c in sconds if c)}
    sy["od"] = {"orig": "chooser.origin", "primary": "chooser.tour_leg_dest", "period": "chooser.trip_period"}
    ms.write(out)
    # the two logsum sub-models: trip mode choice with the od block on each leg
    tmc.build(
        out,
        name="trip_mode_od",
        od={
            "orig": "chooser.origin",
            "dest": "chooser.dest_taz",
            "period": "chooser.trip_period",
            "back_period": "chooser.trip_period",
        },
    )
    # ActivitySim's dp leg still reads df[orig_col_name] = the trip origin for the ride-hail wait times
    dp_flags = dict(tmc.FLAGS, **{"df[orig_col_name]": "torig", "reindex:land_use:torig": "torig"})
    tmc.build(
        out,
        name="trip_mode_dp",
        flags=dp_flags,
        od={
            "orig": "chooser.dest_taz",
            "dest": "chooser.tour_leg_dest",
            "period": "chooser.trip_period",
            "back_period": "chooser.trip_period",
        },
    )
    return m


def compiled(env):
    """Destination model with its two logsum sub-models; rows without any mode keep logsum -inf."""
    if "trip_destination" not in env._models:
        from choicegraph import compile_model, load_spec

        subs = {}
        for name in ("trip_mode_od", "trip_mode_dp"):
            sub = env.model(name)
            sub.allow_stranded = True  # no mode available on a leg: logsum -inf -> zone unavailable
            subs[name] = sub
        m = compile_model(load_spec(SPECS / "trip_destination.yaml"), submodels=subs)
        m.allow_stranded = True  # no zone available: a failed trip (handled by run)
        env._models["trip_destination"] = m
    return env._models["trip_destination"]


def choosers(trips: pl.DataFrame, tours: pl.DataFrame, tours_m: pl.DataFrame) -> pl.DataFrame:
    """Trips + the trip mode chooser columns + the destination preprocessor's columns."""
    ch = tmc.choosers(trips, tours_m, period_col=None)
    t = tours.select(
        "tour_id",
        pl.col("start").alias("_s"),
        pl.col("end").alias("_e"),
        pl.col("origin").alias("_to"),
        pl.col("destination").alias("_td"),
        pl.col("tour_category").cast(pl.String).alias("_cat"),
    )
    ch = ch.join(t, on="tour_id", how="left")
    return ch.with_columns(
        trip_period=_trips.period(np.where(ch["outbound"].to_numpy(), ch["_s"].to_numpy(), ch["_e"].to_numpy())),
        tour_leg_dest=pl.when(pl.col("outbound")).then(pl.col("_td")).otherwise(pl.col("_to")),
        is_joint=pl.col("_cat") == "joint",
        tour_mode_is_walk=pl.col("tour_mode") == "WALK",
        tour_mode_is_bike=pl.col("tour_mode") == "BIKE",
        purpose=pl.col("purpose").cast(pl.String),
        dest_taz=pl.col("origin"),  # placeholder, replaced per candidate zone
    ).drop("_s", "_e", "_to", "_td", "_cat")


CHUNK = int(
    __import__("os").environ.get("TD_CHUNK", 200)
)  # trips per bind: the logsum sub-models see CHUNK x 25 rows (dense design tensor)


def evaluate(model, env, ch, chunk=CHUNK):
    """(ids, alt_ids, P, logsums) in chunks of choosers."""
    ids, P, L = [], [], []
    alt_ids = None
    for i in range(0, ch.height, chunk):
        b = model.bind(context(env, ch.slice(i, chunk)), apply_filter=False)
        ids.append(b.ids)
        P.append(b.probabilities())
        with np.errstate(divide="ignore", invalid="ignore"):
            L.append(b.logsums())
        alt_ids = np.asarray(b.alt_ids)
    return np.concatenate(ids), alt_ids, np.vstack(P), np.concatenate(L)


def context(env, ch):
    return env.ctx(
        {"trips": ch, "zones": zones_with_sizes(env.lu)}, {"trips": "trip_id"}, {"torig": ("zones", "origin")}
    )


# ---------------------------------------------------------------- micro simulation
SAMPLING = True  # chain default: reproduce ActivitySim's sampled choice set


def sampled_choice_probabilities(P, q, u):
    """One ActivitySim-style sample per chooser: draw u.shape[1] zones with replacement from the
    sample model q (inverse CDF on keyed uniforms u), then a logit over the drawn zones with
    utility log P + min(log(pick_count / q), 60). Returns the choice probabilities given that sample.
    This is the `sample: {model, size}` extension proposed in this example's README, written as glue."""
    n, J = P.shape
    ok = (q.sum(1) > 0) & (P.sum(1) > 0)
    qq = np.where(ok[:, None], q, 1.0 / J)
    qq = qq / qq.sum(1, keepdims=True)
    cq = np.cumsum(qq, axis=1)
    picks = (u[:, :, None] > cq[:, None, :]).sum(axis=2).clip(max=J - 1)  # (n, draws) zone index
    c = np.zeros((n, J))
    np.add.at(c, (np.repeat(np.arange(n), u.shape[1]), picks.ravel()), 1)
    with np.errstate(divide="ignore"):
        V = np.where(
            c > 0, np.log(np.maximum(P, 1e-300)) + np.minimum(np.log(np.maximum(c, 1)) - np.log(qq), 60.0), -np.inf
        )
    V = V - V.max(1, keepdims=True)
    e = np.exp(V)
    return np.where(ok[:, None], e / e.sum(1, keepdims=True), 0.0)


def run(state: dict, env) -> dict:
    """Micro: destinations of intermediate trips, in ascending trip_num order (origin of the next trip =
    the chosen stop). Trips with no available zone fail; like trip_purpose_and_destination, the trips of
    tours with a failed trip get a new purpose and destination (up to MAX_ITERATIONS, new random
    streams each time); trips still failed after that are dropped and their legs renumbered."""
    model = compiled(env)
    tm = _trips.tours_merged(state["tours"], state["persons"], state["households"], env.lu)
    trips = state["trips"].with_columns(failed=pl.lit(False), destination_logsum=pl.lit(None, pl.Float64))
    todo = trips
    for it in range(MAX_ITERATIONS):
        sfx = "" if it == 0 else f"_retry{it}"
        if it > 0:  # new purposes for the failed tours' trips
            todo = tp.run(dict(state, trips=todo.with_columns(failed=pl.lit(False))), _Streams(env, sfx))["trips"]
        done = _locate(todo, state["tours"], tm, env, model, env.streams.step("trip_destination" + sfx))
        trips = pl.concat(
            [trips.filter(~pl.col("trip_id").is_in(done["trip_id"].implode())), done.select(trips.columns)],
            how="vertical_relaxed",
        ).sort("trip_id")
        bad = done.filter(pl.col("failed"))["tour_id"].unique()
        if bad.len() == 0:
            break
        todo = trips.filter(pl.col("tour_id").is_in(bad.implode()))
    state["trips"] = cleanup_failed(trips)
    return state


class _Streams:
    """env stand-in whose random streams carry a suffix (retry iterations)."""

    def __init__(self, env, suffix):
        self._env, self._suffix = env, suffix

    def __getattr__(self, k):
        return getattr(self._env, k)

    @property
    def streams(self):
        env, sfx = self._env, self._suffix

        class S:
            def step(self, name):
                return env.streams.step(name + sfx)

        return S()


def _locate(trips, tours, tm, env, model, stream):
    trips = trips.with_columns(failed=pl.lit(False))
    inter = trips.filter(pl.col("trip_num") < pl.col("trip_count"))
    if inter.height == 0:
        return trips
    for n in range(int(inter["trip_num"].min()), int(inter["trip_num"].max()) + 1):
        nth = trips.filter((pl.col("trip_num") == n) & (pl.col("trip_num") < pl.col("trip_count")))
        if nth.height == 0:
            continue
        chn = choosers(nth, tours, tm)
        ids, alt_ids, P, L = evaluate(model, env, chn)
        if SAMPLING:  # ActivitySim's importance sampling of zones (see README)
            q = env.model("trip_destination_sample").bind(context(env, chn), apply_filter=False).probabilities()
            P = sampled_choice_probabilities(P, q, stream.uniform(ids, min(SAMPLE_SIZE, P.shape[1])))
        ok = P.sum(axis=1) > 0
        u = stream.uniform(ids, 1 + min(SAMPLE_SIZE, P.shape[1]))[:, -1]
        cum = np.cumsum(P, axis=1)
        idx = np.argmax(cum > (u * np.where(ok, cum[:, -1], 1.0))[:, None], axis=1)
        dest = np.where(ok, alt_ids[idx], -1)
        res = pl.DataFrame({"trip_id": ids, "_d": dest, "_ls": np.where(ok, L, np.nan)})
        # the next trip of the leg starts at the chosen stop (or where this trip started, if it failed)
        nxt = res.join(nth.select("trip_id", "origin"), on="trip_id").select(
            (pl.col("trip_id") + 1).alias("trip_id"),
            pl.when(pl.col("_d") >= 0).then(pl.col("_d")).otherwise(pl.col("origin")).alias("_o"),
        )
        trips = (
            trips.join(res, on="trip_id", how="left")
            .with_columns(
                destination=pl.coalesce(pl.col("_d"), pl.col("destination")),
                destination_logsum=pl.when(pl.col("_d").is_not_null())
                .then(pl.col("_ls"))
                .otherwise(pl.col("destination_logsum")),
                failed=pl.col("failed") | (pl.col("_d") == -1).fill_null(False),
            )
            .drop("_d", "_ls")
        )
        trips = (
            trips.join(nxt, on="trip_id", how="left")
            .with_columns(origin=pl.coalesce(pl.col("_o"), pl.col("origin")))
            .drop("_o")
        )
    return trips


def cleanup_failed(trips: pl.DataFrame) -> pl.DataFrame:
    """ActivitySim cleanup_failed_trips: drop failed trips, renumber trip_num / trip_count in each leg."""
    if not trips["failed"].any():
        return trips.drop("failed")
    t = trips.filter(~pl.col("failed")).sort("trip_id")
    t = t.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over("tour_id", "outbound"),
        trip_count=pl.len().over("tour_id", "outbound"),
    )
    return t.drop("failed")


# ---------------------------------------------------------------- check
def _bins(d):
    return np.digitize(d, DIST_BINS[1:-1], right=False)


SAMPLE_SIZE = yaml_cfg("trip_destination.yaml").get("SAMPLE_SIZE", 30)


def sampled_probabilities(P, q, n_draws=SAMPLE_SIZE, reps=400, seed=12345):
    """Expected choice probabilities under ActivitySim's sampling of alternatives: n_draws draws with
    replacement from the sample model q, then a logit over the sampled zones with utility
    U + min(log(pick_count / q), 60), where U = log P of the full-set model (up to a constant).
    Like ActivitySim's interaction_sample, the number of draws is capped at the number of alternatives
    (25 zones -> 25 draws, not SAMPLE_SIZE = 30). Monte Carlo average over `reps` samples per chooser."""
    n_draws = min(n_draws, P.shape[1])
    rng = np.random.default_rng(seed)
    ok = (q.sum(1) > 0) & (P.sum(1) > 0)
    qq = np.where(ok[:, None], q, 1.0 / q.shape[1])
    qq = qq / qq.sum(1, keepdims=True)
    U = np.log(np.maximum(P, 1e-300))
    out = np.zeros_like(P)
    with np.errstate(divide="ignore"):
        lq = np.log(qq)
    for _ in range(reps):
        c = rng.multinomial(n_draws, qq)
        V = np.where(c > 0, U + np.minimum(np.log(np.maximum(c, 1)) - lq, 60.0), -np.inf)
        V = V - V.max(1, keepdims=True)
        e = np.exp(V)
        out += e / e.sum(1, keepdims=True)
    return np.where(ok[:, None], out / reps, 0.0)


def _compare_all(tag, P, lab, zones, o, act, act_b, B, pp, D):
    Pb = np.stack([(P * (B == k)).sum(1) for k in range(len(lab))], 1)
    intra = zones[None, :] == o[:, None]
    Pi = np.stack([(P * intra).sum(1), (P * ~intra).sum(1)], 1)
    fr = {
        "dist": chk.compare(Pb, lab, act_b, f"{tag}:dist"),
        "intrazonal": chk.compare(
            Pi, ["intrazonal", "other"], np.where(act == o, "intrazonal", "other"), f"{tag}:intrazonal"
        ),
        "zone": chk.compare(P, [int(z) for z in zones], act, f"{tag}:zone"),
        "purpose": [chk.compare(Pb[pp == seg], lab, act_b[pp == seg], f"{tag}:dist:{seg}") for seg in sorted(set(pp))],
    }
    return fr, float((P * D).sum())


def check(n_seeds=10, env=None):
    """Two expectations against ActivitySim's chosen stops (its own choosers and origins):
    `trip_destination` = the port's full-set logit; `trip_destination_sampled` = the same utilities
    with ActivitySim's 30-draw importance sampling emulated (sample model trip_destination_sample)."""
    from asim_mtc.env import Env

    env = env or Env.load()
    model = compiled(env)
    smodel = env.model("trip_destination_sample")
    t0 = time.time()
    lab = [f"[{DIST_BINS[i]:g},{DIST_BINS[i + 1]:g})" for i in range(len(DIST_BINS) - 1)]
    lab[-1] = f">={DIST_BINS[-2]:g}"
    acc = {"trip_destination": [], "trip_destination_sampled": []}
    dist = {k: 0.0 for k in acc}
    dist_a, n_tot = 0.0, 0
    zones = env.lu["zone_id"].to_numpy()
    DIST = np.asarray(env.skims.matrix("DIST", "AM"))
    for s in range(n_seeds):
        R = RUNS / f"seed{s}"
        res = st.read(R, "trips", "trip_destination")
        trips = res.filter(pl.col("trip_num") < pl.col("trip_count"))  # ActivitySim's own origins
        tours = st.read(R, "tours", "stop_frequency")
        tm = _trips.tours_merged(
            tours, st.read(R, "persons", "stop_frequency"), st.read(R, "households", "stop_frequency"), env.lu
        )
        ch = choosers(trips, tours, tm)
        ids, alt_ids, P, _ = evaluate(model, env, ch)
        assert (ids == ch["trip_id"].to_numpy()).all() and (alt_ids == zones).all()
        sb = smodel.bind(context(env, ch), apply_filter=False)
        assert (np.asarray(sb.ids) == ids).all()
        Ps = sampled_probabilities(P, sb.probabilities(), seed=s)
        o = ch["origin"].to_numpy()
        act = ch["destination"].to_numpy()
        D = DIST[o][:, zones]
        B = _bins(D)
        act_b = np.asarray(lab)[_bins(DIST[o, act])]
        pp = ch["primary_purpose"].to_numpy()
        for tag, PP in (("trip_destination", P), ("trip_destination_sampled", Ps)):
            fr, d = _compare_all(tag, PP, lab, zones, o, act, act_b, B, pp, D)
            acc[tag].append(fr)
            dist[tag] += d
        dist_a += float(DIST[o, act].sum())
        n_tot += len(o)
    parts = []
    for tag, frs in acc.items():
        for k in ("dist", "intrazonal", "zone"):
            parts.append(
                chk.pooled([f[k] for f in frs]).with_columns(pl.lit(round(dist[tag] / n_tot, 4)).alias("mean_dist_stm"))
            )
        parts.append(
            chk.pooled([x for f in frs for x in f["purpose"]]).with_columns(
                pl.lit(round(dist[tag] / n_tot, 4)).alias("mean_dist_stm")
            )
        )
    out = pl.concat(parts, how="vertical_relaxed")
    out = out.filter(pl.col("expected") + pl.col("asim") > 0).with_columns(
        pl.lit(round(dist_a / n_tot, 4)).alias("mean_dist_asim"),
        pl.lit(n_tot).alias("n_trips"),
        pl.lit(round(time.time() - t0, 1)).alias("seconds"),
    )
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / "check_trip_destination.csv")
    return out


if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", len(m.skipped), "skipped:")
    for x in m.skipped:
        print("  ", x)
    import sys

    out = check(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
    pl.Config.set_tbl_rows(80)
    print(
        out.group_by(pl.col("step").str.split(":").list.slice(0, 2).list.join(":"), maintain_order=True).agg(
            pl.len(), pl.col("z").abs().max(), (pl.col("z").abs() > 3).sum().alias("gt3")
        )
    )
    print(
        out.filter(~pl.col("step").str.contains("zone|dist:")).select(
            "step", "alt", "expected", "asim", "z", "share_stm", "share_asim"
        )
    )
    print(
        out.group_by(pl.col("step").str.split(":").first(), maintain_order=True).agg(
            pl.col("mean_dist_stm").first(), pl.col("mean_dist_asim").first()
        )
    )
    print("seconds", out["seconds"][0], "trips", out["n_trips"][0])
