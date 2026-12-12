"""Peak memory and time of work destination choice at 5,000 zones.

Runs one configuration per process and prints one JSON line. Memory is the
process's private (anonymous) memory, sampled every 2 ms in a background
thread: skim pages read through the memory map are shared file cache and are
not counted, so the number is what destination choice itself allocates.

usage:
  python profile_dest.py --store DIR --path numpy|stream_micro|fused|stream|probs_numpy|probs_stream
                         [--tours 1000] [--chunk 100] [--block 0] [--out mem64|mem32|disk32]
                         [--save OUT.npz]

  numpy        : micro, NumPy reference path, chunked (the path before this change)
  stream_micro : micro, compiled kernel drawing destinations block by block
  fused        : fractional OD matrices, kernel with full zone-grid precompute (old code only)
  stream       : fractional OD matrices, kernel by origin block
  probs_*      : destination probabilities for every tour, to compare the paths
"""
from __future__ import annotations

import argparse, json, re, sys, threading, time
from pathlib import Path

import numpy as np
import polars as pl

import os
# CHOICEGRAPH_ROOT points at another checkout (the code before this change, say)
ROOT = Path(os.environ.get("CHOICEGRAPH_ROOT", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(ROOT))
from choicegraph import DataContext, RandomStreams, SkimStore, compile_model, load_spec  # noqa: E402

SPECS = ROOT / "examples" / "specs"
PERIODS = ["AM", "IP", "PM", "EV", "NT"]


def anon_mb():
    s = open("/proc/self/status").read()
    return int(re.search(r"RssAnon:\s+(\d+)", s).group(1)) / 1024


class Peak:
    """Highest private memory seen while the block runs, above the level at entry."""
    def __enter__(self):
        self.base = anon_mb()
        self.peak = self.base
        self._stop = False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()
        self.t0 = time.perf_counter()
        return self

    def _run(self):
        while not self._stop:
            self.peak = max(self.peak, anon_mb())
            time.sleep(0.002)

    def __exit__(self, *_):
        self.secs = time.perf_counter() - self.t0
        self._stop = True
        self._t.join()
        self.peak = max(self.peak, anon_mb())
        self.extra_mb = self.peak - self.base


def population(zone_ids, n, seed=100):
    """Work tours like the skim-store choice step (same generator, work only)."""
    rng = np.random.default_rng(seed)
    Z = len(zone_ids)
    weight = rng.gamma(0.7, 1.0, Z)
    home = rng.choice(zone_ids, n, p=weight / weight.sum())
    n_hh = max(n // 2, 1)
    households = pl.DataFrame({"hh_id": np.arange(1, n_hh + 1),
                               "income_k": rng.lognormal(4.4, 0.5, n_hh).clip(10, 250),
                               "cars": rng.choice([0, 1, 2, 3], n_hh, p=[0.1, 0.4, 0.4, 0.1])})
    persons = pl.DataFrame({"person_id": np.arange(1, n + 1), "hh_id": rng.integers(1, n_hh + 1, n),
                            "licensed_adult": rng.random(n) < 0.8})
    tours = pl.DataFrame({"tour_id": np.arange(1, n + 1), "person_id": np.arange(1, n + 1),
                          "home_zone": home, "dest_zone": home,
                          "purpose": np.full(n, "work"),
                          "period": rng.choice(PERIODS, n, p=[0.3, 0.3, 0.25, 0.1, 0.05]),
                          # fractional runs: each row stands for a segment of people
                          "weight": rng.uniform(0.5, 20.0, n)}) \
        .with_columns(pl.col("purpose", "period").cast(pl.Categorical))
    zones = pl.DataFrame({"zone_id": zone_ids, "log_jobs": np.log1p(weight * 2000),
                          "jobs": np.round(weight * 2000),
                          "is_cbd": (np.arange(Z) < 20).astype(np.int64)})
    return {"tours": tours, "persons": persons, "households": households, "zones": zones}


def context(tables, skims):
    return DataContext(tables=tables, ids={"tours": "tour_id", "persons": "person_id",
                                           "households": "hh_id", "zones": "zone_id"},
                       relations={"person": ("persons", "person_id"), "hh": ("households", "person.hh_id")},
                       skims=skims, zones="zones")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True)
    ap.add_argument("--path", default="numpy")
    ap.add_argument("--tours", type=int, default=1000)
    ap.add_argument("--chunk", type=int, default=100)
    ap.add_argument("--block", type=int, default=0)
    ap.add_argument("--spec", default="stm_work_destination.yaml")
    ap.add_argument("--save")
    ap.add_argument("--save-od", dest="save_od", help="folder for --out disk32")
    ap.add_argument("--out", default="", help="mem64 | mem32 | disk32 (stream path output)")
    a = ap.parse_args()

    skims = SkimStore.open(a.store)
    tables = population(skims.zone_ids, a.tours)
    ctx = context(tables, skims)
    mode = compile_model(load_spec(SPECS / "stm_tour_mode.yaml"))
    dest = compile_model(load_spec(SPECS / a.spec), submodels={"stm_tour_mode": mode})
    streams = RandomStreams(seed=42)
    res = {"path": a.path, "zones": len(skims.zone_ids), "tours": a.tours}
    saved = {}

    if a.path == "fused" or a.path == "stream":
        from choicegraph.fused import compile_fused
        k = compile_fused(dest, mode)
        kw = {} if a.path == "fused" else {"block": a.block or None}
        if a.path == "stream" and a.out:
            kw.update(dtype=np.float32 if "32" in a.out else np.float64)
            if a.out.startswith("disk"):
                kw.update(out_dir=a.save_od or "od_out")
            res["out"] = a.out
        res["block"] = a.block if a.path == "stream" else None
        # warm the Numba cache outside the measurement
        small = context(dict(tables, tours=tables["tours"].head(3)), skims)
        k.run(small, "weight", **kw)
        with Peak() as pk:
            od = k.run(ctx, "weight", **kw)
        tot = sum(m.sum() for m in od.values())
        res.update(total=round(float(tot), 6),
                   mode_shares={f"{m}|{p}": round(float(v.sum() / tot), 6) for (m, p), v in od.items()
                                if p == "AM"})
        saved = {f"{m}__{p}": v for (m, p), v in od.items()}
    elif a.path in ("numpy", "stream_micro"):
        res["chunk"] = a.chunk
        kw = {"chunk_size": a.chunk}
        if a.path == "numpy" and not os.environ.get("CHOICEGRAPH_ROOT"):
            kw["engine"] = "numpy"            # the old code has no engine argument
        if a.path == "stream_micro":
            kw.update(engine="fused", block=a.block or None)
            res["block"] = a.block
            dest.simulate(context(dict(tables, tours=tables["tours"].head(3)), skims), streams, **kw)
        with Peak() as pk:
            d = dest.simulate(ctx, streams, **kw)
        z = d["stm_work_destination"].to_numpy()
        res["mean_car_km"] = round(float(np.mean(skims.lookup(
            "CAR_DIST", tables["tours"]["home_zone"].to_numpy(), z, "AM"))), 4)
        saved = {"tour_id": d["tour_id"].to_numpy(), "dest": z}
    elif a.path in ("probs_numpy", "probs_stream"):
        # destination probabilities for every tour (to compare paths), one chunk
        if a.path == "probs_numpy":
            with Peak() as pk:
                b = dest.bind(ctx)
                P = b.probabilities()
        else:
            from choicegraph.fused import compile_fused
            k = compile_fused(dest, mode)
            with Peak() as pk:
                P = k.destination_probabilities(ctx, block=a.block)
        saved = {"P": P}
    res.update(secs=round(pk.secs, 2), peak_extra_mb=round(pk.extra_mb), base_mb=round(pk.base))
    if a.save:
        np.savez(a.save, **saved)
    print(json.dumps(res), flush=True)


if __name__ == "__main__":
    main()
