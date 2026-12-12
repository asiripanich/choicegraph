"""Run the ported MTC example end to end with choicegraph (micro simulation).

python -m asim_mtc.chain build            # import every spec from the ActivitySim configs into specs/
python -m asim_mtc.chain run SEED [OUT] [--households N]
    # run all steps, write final tables + timings to OUT; --households N runs on a fixed
    # sample of N households (same sample for every seed), for quick development
"""

from __future__ import annotations
import importlib
import json
import time
from pathlib import Path

import numpy as np
import polars as pl

from asim_mtc import inputs
from asim_mtc.env import Env

STEPS = [
    "school_location",
    "workplace_location",
    "auto_ownership",
    "free_parking",
    "cdap_simulate",
    "mandatory_tour_frequency",
    "mandatory_tour_scheduling",
    "joint_tour_frequency",
    "joint_tour_composition",
    "joint_tour_participation",
    "joint_tour_destination",
    "joint_tour_scheduling",
    "non_mandatory_tour_frequency",
    "non_mandatory_tour_destination",
    "non_mandatory_tour_scheduling",
    "tour_mode",
    "atwork_subtour_frequency",
    "atwork_subtour_destination",
    "atwork_subtour_scheduling",
    "atwork_subtour_mode_choice",
    "stop_frequency",
    "trip_purpose",
    "trip_destination",
    "trip_scheduling",
    "trip_mode_choice",
]


def build_all():
    env = Env.load()
    t = time.time()
    for name in STEPS:
        mod = importlib.import_module(f"asim_mtc.models.{name}")
        if name == "auto_ownership":
            mod.build(lu_columns=env.lu.columns)
        elif hasattr(mod, "build"):
            mod.build()
        if hasattr(mod, "build_extension"):
            mod.build_extension()
    print(f"built specs in {time.time() - t:.1f}s")


def initial_state(env: Env, households: int | None = None) -> dict:
    hh, p = inputs.load_population(env.lu, np.random.default_rng(env.seed))
    if households is not None and households < hh.height:
        hh = hh.sample(households, seed=0).sort("household_id")
        p = p.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    empty_tours = pl.DataFrame()
    return {
        "households": hh,
        "persons": p,
        "tours": empty_tours,
        "joint_tour_participants": pl.DataFrame(),
        "trips": pl.DataFrame(),
    }


def run(seed: int = 0, out: str | None = None, steps=STEPS, households: int | None = None) -> dict:
    t_all = time.time()
    env = Env.load(seed=seed)
    timings = {"load_inputs": time.time() - t_all}
    t = time.time()
    state = initial_state(env, households)
    timings["annotate_population"] = time.time() - t
    for name in steps:
        mod = importlib.import_module(f"asim_mtc.models.{name}")
        t = time.time()
        state = mod.run(state, env)
        timings[name] = time.time() - t
        print(f"{name:34s} {timings[name]:6.2f}s", flush=True)
    timings["total"] = time.time() - t_all
    print(f"{'total':34s} {timings['total']:6.2f}s")
    if out:
        o = Path(out)
        o.mkdir(parents=True, exist_ok=True)
        for k in ("households", "persons", "tours", "joint_tour_participants", "trips"):
            if isinstance(state.get(k), pl.DataFrame) and state[k].height:
                state[k].write_parquet(o / f"final_{k}.parquet")
        (o / "timing.json").write_text(json.dumps(timings, indent=1))
    return state


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="python -m asim_mtc.chain")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    r = sub.add_parser("run")
    r.add_argument("seed", type=int)
    r.add_argument("out", nargs="?")
    r.add_argument("--households", type=int, default=None)
    c = sub.add_parser("check")
    c.add_argument("steps", nargs="*")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build_all()
    elif a.cmd == "check":
        env = Env.load()
        for name in a.steps or STEPS:
            mod = importlib.import_module(f"asim_mtc.models.{name}")
            if hasattr(mod, "check"):
                t = time.time()
                mod.check(env=env)
                print(f"{name:34s} checked in {time.time() - t:5.1f}s", flush=True)
    else:
        run(a.seed, a.out, households=a.households)


if __name__ == "__main__":
    main()
