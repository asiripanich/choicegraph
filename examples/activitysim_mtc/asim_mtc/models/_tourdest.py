"""Tour destination choice (non_mandatory, joint, atwork): one implementation, three configs.

The DC spec is imported with import_location (segment columns -> coefficient template on
chooser.tour_type, size_term = zones.size_<segment>, mode_choice_logsum -> logsum sub-model
tour_mode_nontour). Full 25-zone choice set, so the sample correction row is dropped.

ActivitySim computes the mode logsum on destination_sample rows merged with persons_merged
(no tour columns), with purpose = segment, fixed IN/OUT periods 14 (MD) and duration 0: the same
tour_mode_nontour sub-model as the location models, origin home zone (atwork: workplace zone).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from asim_mtc import asim_state as st, choosers
from asim_mtc.common import RUNS
from asim_mtc.models import _dutil as du, _location as loc


@dataclass
class TourDest:
    step: str
    spec_yaml: str
    category: str  # tour_category of the choosers
    selector: str  # size term model_selector
    segments: dict  # spec column -> tour_type (segment value)
    orig_col: str  # chooser column with the origin zone
    in_checkpoint: str  # ActivitySim checkpoint with the choosers
    hour: int = 14
    purpose: str | None = None  # logsum purpose; None = tour_type (ActivitySim: the segment name)

    # ---- build
    def build(self):
        du.build_mode_nontour()
        size_names = {v: v for v in dict.fromkeys(self.segments.values())}
        seg_col = "tour_type" if len(size_names) > 1 else None
        du.import_sample(self.spec_yaml, self.step, "tours", seg_col, self.segments, size_names, self.orig_col)
        return du.import_location(self.spec_yaml, self.step, "tours", seg_col, self.segments, size_names, self.orig_col)

    def zones(self, env):
        return du.size_terms(env.lu, self.selector)

    # ---- choosers: tours of the category + persons_merged (the tour's person) + logsum columns
    def choosers_for(self, tours, persons, households, lu):
        t = tours.filter(pl.col("tour_category").cast(pl.String) == self.category).with_columns(
            pl.col("tour_type").cast(pl.String)
        )
        keep = ["tour_id", "person_id", "household_id", "tour_type", "tour_category"]
        pm = du.persons_merged(persons, households, lu)
        ch = choosers.merged(t.select(keep), pm, "person_id")
        if self.orig_col == "workplace_zone_id":
            ch = ch.filter(pl.col("workplace_zone_id") >= 0)
        purpose = pl.col("tour_type") if self.purpose is None else pl.lit(self.purpose)
        return du.logsum_columns(ch, self.orig_col, self.hour, self.hour, purpose)

    def bind(self, env, ch, Z=None):
        return loc.bind(env, self.step, ch, self.zones(env) if Z is None else Z, "tours", "tour_id")

    # ---- run on the chain's tables
    def run(self, state: dict, env) -> dict:
        ch = self.choosers_for(state["tours"], state["persons"], state["households"], env.lu)
        if ch.height == 0:
            return state
        b = self.bind(env, ch)
        choice, ls = loc.choose(b, env, self.step)
        res = pl.DataFrame({"tour_id": ch["tour_id"], "_dest": choice, "_dls": ls})
        t = state["tours"]
        for c, dt in (("destination", pl.Int64), ("destination_logsum", pl.Float64)):
            if c not in t.columns:
                t = t.with_columns(pl.lit(None, dt).alias(c))
        t = t.join(res, on="tour_id", how="left").with_columns(
            destination=pl.coalesce(pl.col("_dest").cast(t.schema["destination"]), pl.col("destination")),
            destination_logsum=pl.coalesce(pl.col("_dls"), pl.col("destination_logsum").cast(pl.Float64)),
        )
        state["tours"] = t.drop("_dest", "_dls")
        return state

    # ---- check
    def check(self, n_seeds=10, env=None):
        from asim_mtc.env import Env

        env = env or Env.load()
        t = du.Timer()
        Z, D = self.zones(env), loc.dist_matrix(env)
        frames, extra, mexp, mact, segmean = [], {}, [], [], {}
        segs = list(dict.fromkeys(self.segments.values()))
        for s in range(n_seeds):
            R = RUNS / f"seed{s}"
            tin = st.read(R, "tours", self.in_checkpoint)
            per = st.read(R, "persons", self.in_checkpoint)
            hh = st.read(R, "households", self.in_checkpoint)
            res = st.read(R, "tours", self.step)
            ch = self.choosers_for(tin, per, hh, env.lu)
            b = self.bind(env, ch, Z)
            P = b.probabilities()
            got = ch.select("tour_id").join(
                res.select("tour_id", "destination", "destination_logsum"), on="tour_id", how="left"
            )
            act = got["destination"].cast(pl.Int64).to_numpy()
            orig = ch[self.orig_col].to_numpy()
            zc, db, me, ma = loc.compare_location(P, b.alt_ids, act, orig, D, self.step)
            frames += [zc, db]
            Q = (
                du.compiled(env, f"{self.step}_sample")
                .bind(env.ctx({"tours": ch, "zones": Z}, {"tours": "tour_id"}))
                .probabilities()
            )
            Ps = loc.sampled_expectation(b.utilities(), Q, seed=s)
            frames += loc.sampled_rows(P, Ps, b.alt_ids, act, self.step)
            mexp.append(me), mact.append(ma)
            if len(segs) > 1:
                for seg in segs:
                    m = (ch["tour_type"] == seg).to_numpy()
                    if m.any():
                        _, dbs, mes, mas = loc.compare_location(
                            P[m], b.alt_ids, act[m], orig[m], D, f"{self.step}:{seg}"
                        )
                        frames.append(dbs)
                        segmean.setdefault(seg, []).append((mes, mas))
            if s == 0:
                smp = st.read(loc.SAMPLES_RUN, "tour_destination_sample", self.step)
                extra = loc.sample_check(
                    b, ch["tour_id"].to_numpy(), smp, "tour_id", got["destination_logsum"].to_numpy()
                )
                # size terms of the sampled pairs vs ours
                pos = {int(i): k for k, i in enumerate(ch["tour_id"].to_numpy())}
                sm = smp.filter(pl.col("tour_id").is_in(list(pos)))
                tt = (ch["tour_type"] if len(segs) > 1 else pl.Series([segs[0]] * ch.height)).to_numpy()[
                    [pos[int(i)] for i in sm["tour_id"].to_numpy()]
                ]
                mine = np.array([Z[f"size_{ty}"][int(z)] for ty, z in zip(tt, sm["alt_dest"].to_numpy())])
                extra["size_term_max_abs_diff"] = float(np.abs(mine - sm["size_term"].to_numpy()).max())
        extra.update(
            choosers_per_seed=ch.height,
            mean_dist_expected=round(float(np.mean(mexp)), 4),
            mean_dist_asim=round(float(np.mean(mact)), 4),
            check_seconds=t(),
        )
        for seg, v in segmean.items():
            extra[f"mean_dist_{seg}"] = f"{np.mean([a for a, _ in v]):.3f}/{np.mean([b for _, b in v]):.3f}"
        frames = [f.with_columns(pl.col("asim").cast(pl.Float64)) for f in frames]
        return loc.write(loc.pooled_table(frames, extra), self.step)
