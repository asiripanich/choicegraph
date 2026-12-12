"""Location / destination choice machinery shared by five destination steps.

ActivitySim (location_choice.py, tour_destination.py): sample 30 alternatives with a simple
spec, compute tour mode logsums for the sample, then choose among the sample with a
sample-of-alternatives correction. Here: the full 25-zone choice set, no sampling, the mode
logsum per candidate zone from the imported tour mode spec as a logsum sub-model.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.spec import Ref
from asim_mtc import check as chk
from asim_mtc.common import RESULTS, RUNS
from asim_mtc.models import _dutil as du

SAMPLES_RUN = RUNS / "D_samples"  # seed 0 re-run with want_dest_choice_sample_tables: True (same choices)
DIST_BINS = [0, 1, 2, 3, 5, 7.5, 10, 15, 20, 30, 1e9]


def bind(env, model_name, ch, zones, unit, id_col):
    model = du.compiled(env, model_name, du.MODE_NONTOUR)
    ctx = env.ctx({unit: ch, "tours": ch, "zones": zones}, {unit: id_col, "tours": id_col})
    return model.bind(ctx)


def mode_logsums(b) -> np.ndarray:
    return b._resolve(Ref("logsum", du.MODE_NONTOUR), True)


def choose(b, env, step):
    """Monte Carlo draw (keyed by chooser id) + full-set destination logsum."""
    return b.choose(env.streams.step(step)).astype(np.int64), b.logsums()


def dist_matrix(env):
    return np.asarray(env.skims.matrix("DIST", "MD"))


def dist_bins(d):
    return np.digitize(d, DIST_BINS[1:-1], right=False)


def compare_location(P, zone_ids, actual, orig, D, label):
    """zone counts and distance-band counts: expected (sum of P) vs ActivitySim."""
    zc = chk.compare(P, list(zone_ids), actual, f"{label}:zone")
    Dn = D[orig]  # n x J distance from each chooser's origin
    band = dist_bins(Dn)
    nb = len(DIST_BINS) - 1
    Pb = np.zeros((len(P), nb))
    for k in range(nb):
        Pb[:, k] = (P * (band == k)).sum(1)
    act_band = dist_bins(D[orig, actual])
    labels = [f"{DIST_BINS[k]}-{DIST_BINS[k + 1] if DIST_BINS[k + 1] < 1e8 else 'inf'}" for k in range(nb)]
    db = chk.compare(Pb, labels, np.array(labels)[act_band], f"{label}:dist")
    mean_exp = float((P * Dn).sum(1).mean())
    mean_act = float(D[orig, actual].mean())
    return zc, db, mean_exp, mean_act


def sample_check(b, ids, sample: pl.DataFrame, id_col: str, asim_dc_logsum: np.ndarray | None):
    """Deterministic checks against ActivitySim's saved destination sample (seed 0):
    (1) mode logsum per sampled (chooser, zone) vs ActivitySim's mode_choice_logsum;
    (2) ActivitySim's destination logsum = log sum over the sample of exp(V + min(log(pick/prob), 60)),
        rebuilt from our utilities V, vs the logsum ActivitySim stored for the chooser."""
    pos = {int(i): k for k, i in enumerate(ids)}
    s = sample.filter(pl.col(id_col).is_in(list(pos)))
    r = np.array([pos[int(i)] for i in s[id_col].to_numpy()])
    z = s["alt_dest"].to_numpy().astype(int)
    ls = mode_logsums(b)
    d_mode = np.abs(ls[r, z] - s["mode_choice_logsum"].to_numpy())
    out = {
        "sampled_pairs": len(r),
        "mode_logsum_max_abs_diff": float(d_mode.max()),
        "mode_logsum_mean_abs_diff": float(d_mode.mean()),
    }
    if asim_dc_logsum is not None:
        U = b.utilities()
        corr = np.minimum(np.log(s["pick_count"].to_numpy() / s["prob"].to_numpy().astype(float)), 60)
        v = U[r, z] + corr
        df = (
            pl.DataFrame({"r": r, "v": v})
            .group_by("r")
            .agg((pl.col("v").max() + (pl.col("v") - pl.col("v").max()).exp().sum().log()).alias("ls"))
            .sort("r")
        )
        mine = np.full(len(ids), np.nan)
        mine[df["r"].to_numpy()] = df["ls"].to_numpy()
        d = np.abs(mine - asim_dc_logsum)
        d = d[np.isfinite(d)]
        out.update(
            dc_logsum_compared=len(d), dc_logsum_max_abs_diff=float(d.max()), dc_logsum_mean_abs_diff=float(d.mean())
        )
    return out


def pooled_table(frames, extra: dict):
    frames = [f.with_columns(pl.col("asim").cast(pl.Float64)) for f in frames]
    out = chk.pooled(frames).filter(pl.col("expected") + pl.col("asim") > 0)
    return out.with_columns(*[pl.lit(v).alias(k) for k, v in extra.items()])


def write(out: pl.DataFrame, step: str):
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_csv(RESULTS / f"check_{step}.csv")
    return out


# ---------------------------------------------------------------- what the sampled choice gives
def sample_probs(env, sample_model: str, ch, zones, unit, id_col) -> np.ndarray:
    m = env.model(sample_model)
    return m.bind(env.ctx({unit: ch, "zones": zones}, {unit: id_col})).probabilities()


def sampled_expectation(V: np.ndarray, Q: np.ndarray, size: int = 30, reps: int = 200, seed: int = 12345):
    """Expected choice probabilities of ActivitySim's sampled destination choice, by Monte Carlo
    over its sampling: draw `size` alternatives with replacement from Q (the SAMPLE_SPEC MNL), then
    MNL over the distinct drawn alternatives with utility V + log(pick_count / q). Returns n x J.
    ActivitySim caps the sample size at the number of alternatives (25 zones here, not 30)."""
    rng = np.random.default_rng(seed)
    n, J = V.shape
    size = min(size, J)
    out = np.zeros((n, J))
    eV = np.exp(V - np.nanmax(np.where(np.isfinite(V), V, np.nan), axis=1, keepdims=True))
    eV = np.where(np.isfinite(V), eV, 0.0)
    for i in range(n):
        q = Q[i]
        c = rng.multinomial(size, q / q.sum(), size=reps)  # reps x J pick counts
        w = c * np.divide(eV[i], q, out=np.zeros(J), where=q > 0)
        out[i] = (w / w.sum(1, keepdims=True)).mean(0)
    return out


def sampled_rows(P, Ps, zone_ids, actual, label):
    """(1) ActivitySim vs what its sampled choice gives in expectation;
    (2) full-set expectation ('expected') vs sampled expectation (in the 'asim' column), z in seed-noise sd."""
    a = chk.compare(Ps, list(zone_ids), actual, f"{label}:zone_vs_sampled_expectation")
    b = chk.compare(P, list(zone_ids), np.full(len(P), -(10**9)), f"{label}:zone_fullset_vs_sampled")
    b = b.with_columns(asim=pl.Series([round(float(x), 1) for x in Ps.sum(0)]))
    return [a, b]
