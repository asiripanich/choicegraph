"""A choice step on STM-sized skims, read two ways.

  store : the skim store (lazy float32 memory maps, shared between processes)
  omx   : every OMX matrix read into memory first, as ActivitySim's loader does

usage:
  python run_stm_scale.py --store STORE --omx FILE.omx --loader store|omx
                          [--tours 1000000] [--dest-tours 5000] [--workers 1]
Prints one JSON line of timings and memory. Linux only: memory is read from /proc.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import re
import sys
import time
from pathlib import Path

import numpy as np
import polars as pl

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from choicegraph import SkimStore
from choicegraph.data import DataContext, Skims
from choicegraph.engine import compile_model
from choicegraph.rng import RandomStreams
from choicegraph.spec_files import load_spec

SPECS = ROOT / "benchmarks" / "skims" / "specs"
PERIODS = ["AM", "IP", "PM", "EV", "NT"]


def mem():
    s = open("/proc/self/status").read()
    g = lambda k: round(int(re.search(rf"{k}:\s+(\d+)", s).group(1)) / 1024)
    pss = round(int(re.search(r"Pss:\s+(\d+)", open("/proc/self/smaps_rollup").read()).group(1)) / 1024)
    return {"peak_rss_mb": g("VmHWM"), "anon_mb": g("RssAnon"), "pss_mb": pss}


def load_omx_eager(path):
    """ActivitySim's legacy loader: every matrix, in full, into this process's memory (float32)."""
    import h5py

    with h5py.File(path, "r") as f:
        zones = np.asarray(f["lookup"][list(f["lookup"])[0]])
        mats = {}
        for k in f["data"]:
            name, _, per = k.partition("__")
            a = np.empty((len(zones), len(zones)), np.float32)
            a[:] = f["data"][k][:]
            mats[(name, per or "ALL")] = a
    return Skims(zones, mats)


def population(zone_ids, n, seed):
    rng = np.random.default_rng(seed)
    Z = len(zone_ids)
    weight = rng.gamma(0.7, 1.0, Z)  # some zones much bigger than others
    home = rng.choice(zone_ids, n, p=weight / weight.sum())
    dest = rng.choice(zone_ids, n, p=weight / weight.sum())
    n_hh = max(n // 2, 1)
    households = pl.DataFrame(
        {
            "hh_id": np.arange(1, n_hh + 1),
            "income_k": rng.lognormal(4.4, 0.5, n_hh).clip(10, 250),
            "cars": rng.choice([0, 1, 2, 3], n_hh, p=[0.1, 0.4, 0.4, 0.1]),
        }
    )
    persons = pl.DataFrame(
        {"person_id": np.arange(1, n + 1), "hh_id": rng.integers(1, n_hh + 1, n), "licensed_adult": rng.random(n) < 0.8}
    )
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(1, n + 1),
            "person_id": np.arange(1, n + 1),
            "home_zone": home,
            "dest_zone": dest,
            "purpose": np.where(rng.random(n) < 0.7, "work", "education"),
            "period": rng.choice(PERIODS, n, p=[0.3, 0.3, 0.25, 0.1, 0.05]),
        }
    ).with_columns(pl.col("purpose", "period").cast(pl.Categorical))
    zones = pl.DataFrame(
        {"zone_id": zone_ids, "log_jobs": np.log1p(weight * 2000), "is_cbd": (np.arange(Z) < 20).astype(np.int64)}
    )
    return {"tours": tours, "persons": persons, "households": households, "zones": zones}


def context(tables, skims):
    return DataContext(
        tables=tables,
        ids={"tours": "tour_id", "persons": "person_id", "households": "hh_id", "zones": "zone_id"},
        relations={"person": ("persons", "person_id"), "hh": ("households", "person.hh_id")},
        skims=skims,
        zones="zones",
    )


def run(args, worker=0, barrier=None, out=None):
    res = {"loader": args.loader, "worker": worker}
    t = time.perf_counter()
    skims = SkimStore.open(args.store) if args.loader == "store" else load_omx_eager(args.omx)
    res["open_s"] = round(time.perf_counter() - t, 2)
    n = args.tours // args.workers
    tables = population(skims.zone_ids, n, seed=100 + worker)
    ctx = context(tables, skims)
    mode = compile_model(load_spec(SPECS / "stm_tour_mode.yaml"))
    streams = RandomStreams(seed=42)
    t = time.perf_counter()
    choices = mode.bind(ctx).simulate(streams)
    res["mode_tours"] = n
    res["mode_s"] = round(time.perf_counter() - t, 2)
    res["mode_shares"] = {k: round(v, 4) for k, v in choices["stm_tour_mode"].value_counts(normalize=True).iter_rows()}
    if args.dest_tours and worker == 0:
        dest = compile_model(load_spec(SPECS / "stm_work_destination.yaml"), submodels={"stm_tour_mode": mode})
        small = dict(tables, tours=tables["tours"].head(args.dest_tours))
        t = time.perf_counter()
        d = dest.simulate(context(small, skims), streams, chunk_size=args.dest_chunk)
        res["dest_chunk"] = args.dest_chunk
        res["dest_tours"] = d.height
        res["dest_s"] = round(time.perf_counter() - t, 2)
        res["dest_mean_car_km"] = round(
            float(
                np.mean(
                    skims.lookup(
                        "CAR_DIST",
                        d["home_zone"].to_numpy()
                        if "home_zone" in d.columns
                        else small["tours"].filter(pl.col("purpose") == "work")["home_zone"].to_numpy(),
                        d["stm_work_destination"].to_numpy(),
                        "AM",
                    )
                )
            ),
            2,
        )
    if barrier is not None:
        barrier.wait()  # everyone holds their data now: measure together
    res.update(mem())
    if barrier is not None:
        out.put(res)
        barrier.wait()
    return res


def _worker(args, i, barrier, q):
    run(args, i, barrier, q)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--store")
    ap.add_argument("--omx")
    ap.add_argument("--loader", default="store")
    ap.add_argument("--tours", type=int, default=1_000_000)
    ap.add_argument("--dest-tours", type=int, default=5000)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--dest-chunk", type=int, default=100)
    a = ap.parse_args()
    if a.workers == 1:
        print(json.dumps(run(a)))
    else:
        ctx = mp.get_context("spawn")
        b, q = ctx.Barrier(a.workers), ctx.Queue()
        t = time.perf_counter()
        ps = [ctx.Process(target=_worker, args=(a, i, b, q)) for i in range(a.workers)]
        [p.start() for p in ps]
        rs = [q.get() for _ in ps]
        [p.join() for p in ps]
        print(
            json.dumps(
                {
                    "loader": a.loader,
                    "workers": a.workers,
                    "wall_s": round(time.perf_counter() - t, 1),
                    "total_pss_mb": sum(r["pss_mb"] for r in rs),
                    "total_anon_mb": sum(r["anon_mb"] for r in rs),
                    "max_mode_s": max(r["mode_s"] for r in rs),
                    "per_worker": rs,
                }
            )
        )
