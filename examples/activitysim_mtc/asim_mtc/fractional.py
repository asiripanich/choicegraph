"""Fractional (STM-style) runs: choice fractions applied to weighted population segments.

python -m asim_mtc.fractional SEED_DIR OUT_CSV

For the steps where it fits, we group choosers into segments, average the other attributes,
weight each segment by its count, and let the model give expected shares (weight x probability).
Each step is reported three ways, so the aggregation error and the simulation noise are separate:
  segments    : fractional run on segments (what an STM does)
  enumeration : the same model on every chooser with weight 1 (sample enumeration, no draws)
  micro       : the shares the micro chain drew for the same choosers
Steps that need discrete outcomes (CDAP, scheduling, trip destination and timing) are not run here;
PARITY.md says why.
"""

from __future__ import annotations
import re
import sys
import time
from pathlib import Path

import numpy as np
import polars as pl

from asim_mtc import choosers as tch
from asim_mtc.common import SPECS
from asim_mtc.env import Env
from asim_mtc.models import trip_mode_choice as tmc, _trips

ID = "segment_id"
# STM-style coarse segments: zones, periods and these integer columns are keys, the rest is averaged
# plus age band and income segment: averaging age or income inside a segment biases mode shares
# by up to 1.7 points (age enters through dummies, income through value of time)
COARSE_TOUR = ["origin", "destination", "auto_ownership", "hhsize", "income_segment"]
COARSE_TRIP = COARSE_TOUR


def age_band():
    return {"age_band": pl.col("age").cut([17, 24, 34, 49, 64]).cast(pl.String)}


def chooser_refs(spec_file: str) -> set[str]:
    return set(re.findall(r"chooser\.([A-Za-z_][A-Za-z0-9_]*)", (SPECS / spec_file).read_text()))


def segment(ch: pl.DataFrame, refs: set[str], extra_keys: dict, max_levels=30, coarse: list | None = None):
    """Group choosers into segments. Fine: every categorical column the model uses (text,
    true/false, integers with few values) is a key. Coarse (STM style): only the `coarse` integer
    columns plus text and true/false columns are keys. Other numeric columns are averaged."""
    ch = ch.with_columns(**extra_keys) if extra_keys else ch
    keys, means = list(extra_keys), []
    for c in sorted(refs & set(ch.columns)):
        dt = ch.schema[c]
        if c in keys:
            continue
        small_int = dt.is_integer() and ch[c].n_unique() <= max_levels and (coarse is None or c in coarse)
        if dt in (pl.String, pl.Boolean, pl.Categorical) or small_int:
            keys.append(c)
        elif dt.is_numeric():
            means.append(c)
        else:
            keys.append(c)
    seg = ch.group_by(keys).agg([pl.col(c).mean() for c in means] + [pl.len().cast(pl.Float64).alias("weight")])
    return seg.with_row_index(ID, offset=1).with_columns(pl.col(ID).cast(pl.Int64)), keys, means


def _shares(alts, expected) -> dict:
    tot = expected.sum()
    return {str(a): float(e / tot) for a, e in zip(alts, expected)}


def run(seed_dir: str, out_csv: str | None = None):
    env = Env.load(seed=0, mode="fractional")
    d = Path(seed_dir)
    hh, p, t, tr = (pl.read_parquet(d / f"final_{k}.parquet") for k in ("households", "persons", "tours", "trips"))
    rows, notes = [], []

    def record(step, by, frac_shares, enum_shares, micro_shares, n_choosers, n_segments, secs):
        for a in sorted(set(frac_shares) | set(enum_shares) | set(micro_shares)):
            rows.append(
                dict(
                    step=step,
                    by=by,
                    alternative=a,
                    segments=frac_shares.get(a, 0.0),
                    enumeration=enum_shares.get(a, 0.0),
                    micro=micro_shares.get(a, 0.0),
                )
            )
        notes.append(dict(step=step, choosers=n_choosers, segments=n_segments, seconds=round(secs, 2)))

    # 1 auto ownership: household segments
    t0 = time.time()
    model = env.model("auto_ownership")
    inc = pl.col("income_in_thousands")
    band = pl.when(inc < 30).then(1).when(inc < 60).then(2).when(inc < 100).then(3).otherwise(4).alias("income_band")
    seg, keys, means = segment(hh, chooser_refs("auto_ownership.yaml") | {"home_zone_id"}, {"income_band": band})
    b = model.bind(env.ctx({"households": seg}, {"households": ID}))
    alts = list(b.alt_names)
    frac = b.enumerate("weight")["expected"].to_numpy()
    enum = model.bind(env.ctx({"households": hh}, {"households": "household_id"})).enumerate()["expected"].to_numpy()
    micro = hh["auto_ownership"].value_counts()
    mic = {f"cars{k}": v for k, v in zip(micro["auto_ownership"], micro["count"])}
    record(
        "auto_ownership",
        "all",
        _shares(alts, frac),
        _shares(alts, enum),
        _shares(alts, np.array([mic.get(a, 0) for a in alts], float)),
        hh.height,
        seg.height,
        time.time() - t0,
    )

    # 2 tour mode: tour segments (destinations and times taken from the micro run)
    model = env.model("tour_mode")
    ch = tch.tours_for_mode(t.filter(pl.col("tour_category") != "atwork"), p, hh, env.lu)
    for label, coarse in (("fine", None), ("coarse", COARSE_TOUR)):
        t0 = time.time()
        seg, keys, means = segment(
            ch,
            chooser_refs("tour_mode.yaml") | {"tour_category", "income_segment"},
            age_band() if coarse else {},
            coarse=coarse,
        )
        bs = model.bind(env.ctx({"tours": seg}, {"tours": ID}))
        be = model.bind(env.ctx({"tours": ch}, {"tours": "tour_id"}))
        alts = list(bs.alt_names)
        Ps, Pe = bs.probabilities() * seg["weight"].to_numpy()[:, None], be.probabilities()
        secs = time.time() - t0
        micro_modes = ch.select("tour_id").join(t.select("tour_id", "tour_mode"), on="tour_id")["tour_mode"].to_numpy()
        for cat in [None, "mandatory", "non_mandatory", "joint"]:
            ms = np.ones(seg.height, bool) if cat is None else (seg["tour_category"] == cat).to_numpy()
            me = np.ones(ch.height, bool) if cat is None else (ch["tour_category"] == cat).to_numpy()
            mic = np.array([(micro_modes[me] == a).sum() for a in alts], float)
            record(
                f"tour_mode ({label})",
                cat or "all",
                _shares(alts, Ps[ms].sum(0)),
                _shares(alts, Pe[me].sum(0)),
                _shares(alts, mic),
                ch.height,
                seg.height,
                secs,
            )

    # 3 trip mode: trip segments
    model = env.model("trip_mode")
    tm = _trips.tours_merged(t, p, hh, env.lu)
    ch = tmc.choosers(tr, tm)
    be = model.bind(env.ctx({"trips": ch}, {"trips": "trip_id"}))
    enum = be.probabilities().sum(0)
    mic = ch.select("trip_id").join(tr.select("trip_id", "trip_mode"), on="trip_id")["trip_mode"].to_numpy()
    for label, coarse in (("fine", None), ("coarse", COARSE_TRIP)):
        t0 = time.time()
        seg, keys, means = segment(
            ch, chooser_refs("trip_mode.yaml") | {"income_segment"}, age_band() if coarse else {}, coarse=coarse
        )
        bs = model.bind(env.ctx({"trips": seg}, {"trips": ID}))
        alts = list(bs.alt_names)
        frac = (bs.probabilities() * seg["weight"].to_numpy()[:, None]).sum(0)
        record(
            f"trip_mode ({label})",
            "all",
            _shares(alts, frac),
            _shares(alts, enum),
            _shares(alts, np.array([(mic == a).sum() for a in alts], float)),
            ch.height,
            seg.height,
            time.time() - t0,
        )

    # 4 non-mandatory tour destination: tour segments by purpose, home zone, cars (destination fractions)
    from asim_mtc.models.non_mandatory_tour_destination import TD
    from asim_mtc.models import _dutil as du

    ch = TD.choosers_for(t, p, hh, env.lu)
    D = np.asarray(env.skims.matrix("DIST", "MD"))
    be = TD.bind(env, ch)
    zones = np.asarray(be.alt_names).astype(int)
    Pe = be.probabilities()
    orig = ch["home_zone_id"].to_numpy()
    micro_dest = ch.select("tour_id").join(t.select("tour_id", "destination"), on="tour_id")["destination"].to_numpy()
    refs = chooser_refs(f"{TD.step}.yaml") | chooser_refs(f"{du.MODE_NONTOUR}.yaml") | {"home_zone_id"}
    for label, coarse in (("fine", None), ("coarse", ["home_zone_id", "auto_ownership"])):
        t0 = time.time()
        seg, keys, means = segment(ch, refs, {}, coarse=coarse)
        bs = TD.bind(env, seg.with_columns(pl.col(ID).alias("tour_id")))
        W = bs.probabilities() * seg["weight"].to_numpy()[:, None]
        so = seg["home_zone_id"].to_numpy()
        secs = time.time() - t0
        dist = {
            "segments": (W * D[so][:, zones]).sum() / W.sum(),
            "enumeration": (Pe * D[orig][:, zones]).sum() / Pe.sum(),
            "micro": D[orig, micro_dest].mean(),
        }
        rows.append(
            dict(step=f"non_mandatory_tour_destination ({label})", by="mean distance (miles)", alternative="", **dist)
        )
        for z, ws, we in zip(zones, W.sum(0) / W.sum(), Pe.sum(0) / Pe.sum()):
            rows.append(
                dict(
                    step=f"non_mandatory_tour_destination ({label})",
                    by="destination share",
                    alternative=str(z),
                    segments=float(ws),
                    enumeration=float(we),
                    micro=float((micro_dest == z).mean()),
                )
            )
        notes.append(
            dict(
                step=f"non_mandatory_tour_destination ({label})",
                choosers=ch.height,
                segments=seg.height,
                seconds=round(secs, 2),
            )
        )

    res = pl.DataFrame(rows).with_columns(
        aggregation_error=pl.col("segments") - pl.col("enumeration"), noise=pl.col("micro") - pl.col("enumeration")
    )
    info = pl.DataFrame(notes).unique(subset=["step"], keep="first", maintain_order=True)
    if out_csv:
        res.write_csv(out_csv)
        info.write_csv(str(out_csv).replace(".csv", "_segments.csv"))
    return res, info


if __name__ == "__main__":
    res, info = run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    with pl.Config(tbl_rows=200, tbl_width_chars=200):
        print(info)
        print(
            res.group_by("step", "by")
            .agg(
                pl.col("aggregation_error").abs().max().alias("max_abs_agg_err"),
                pl.col("noise").abs().max().alias("max_abs_noise"),
            )
            .sort("step", "by")
        )
