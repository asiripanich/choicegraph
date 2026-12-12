"""Run the MTC-lite tour mode choice model in choicegraph (or the historical
stmchoice copies) and time it.

usage: run_stm.py INPUT_DIR SKIM_DIR SPEC [--probs OUT.parquet] [--simulate]
Prints one JSON line: load_s, bind_s (design matrix), prob_s, sim_s, total_s, peak_rss_mb.
Threads are pinned to 1, as in the ActivitySim harness.
The package imported is choicegraph, or the one named in CG_PACKAGE (bench_stm.sh
sets stmchoice for the snapshot and tuned copies).
"""
import os
for v in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMBA_NUM_THREADS",
          "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS", "POLARS_MAX_THREADS"):
    os.environ[v] = "1"
import importlib, json, resource, sys, time
t_import = time.perf_counter()
import numpy as np
import polars as pl
_pkg = importlib.import_module(os.environ.get("CG_PACKAGE", "choicegraph"))
DataContext, RandomStreams, Skims, compile_model, load_spec = (
    _pkg.DataContext, _pkg.RandomStreams, _pkg.Skims, _pkg.compile_model, _pkg.load_spec)

PERIODS = ["EA", "AM", "MD", "PM", "EV"]
ALIASES = {"WLK_LOC_WLK_": "WALK_LOC_", "WLK_HVY_WLK_": "WALK_HVY_"}


def open_skims(folder):
    base = Skims.open(folder)
    mats = {}
    for (name, period), m in base._m.items():
        for old, new in ALIASES.items():
            if name.startswith(old):
                name = new + name[len(old):]
        for p in (PERIODS if period == "ALL" else [period]):
            mats[(name, p)] = m
    return Skims(base.zone_ids, mats)


def load(input_dir, skim_dir):
    tours = pl.read_parquet(f"{input_dir}/tours.parquet").with_columns(
        pl.col("tour_type").cast(pl.Utf8), pl.col("tour_category").cast(pl.Utf8))
    persons = pl.read_parquet(f"{input_dir}/persons.parquet")
    # ActivitySim's rule: school tours by university students use the 'univ' coefficients.
    # A parameter index must be a data column, so this lives in the data layer.
    tours = tours.join(persons.select("person_id", "is_university"), on="person_id", how="left").with_columns(
        tour_purpose=pl.when((pl.col("tour_type") == "school") & pl.col("is_university"))
        .then(pl.lit("univ")).otherwise(pl.col("tour_type"))).drop("is_university")
    hh = pl.read_parquet(f"{input_dir}/households.parquet").with_columns(
        autos=pl.when(pl.col("auto_ownership") == 0).then(pl.lit("none"))
        .when(pl.col("auto_ownership") < pl.col("num_workers")).then(pl.lit("deficient"))
        .otherwise(pl.lit("sufficient")))
    zones = pl.read_parquet(f"{input_dir}/zones.parquet")
    return DataContext(
        tables={"tours": tours, "persons": persons, "households": hh, "zones": zones},
        ids={"tours": "tour_id", "persons": "person_id", "households": "household_id", "zones": "zone_id"},
        relations={"person": ("persons", "person_id"), "hh": ("households", "household_id")},
        skims=open_skims(skim_dir), zones="zones")


def main():
    args = sys.argv[1:]
    input_dir, skim_dir, spec_path = args[:3]
    probs_out = args[args.index("--probs") + 1] if "--probs" in args else None
    t0 = time.perf_counter()
    model = compile_model(load_spec(spec_path))
    ctx = load(input_dir, skim_dir)
    t1 = time.perf_counter()
    bound = model.bind(ctx)
    t2 = time.perf_counter()
    P = bound.probabilities()
    t3 = time.perf_counter()
    sim_s = None
    if "--simulate" in args:
        bound.choose(RandomStreams(seed=42))
        sim_s = time.perf_counter() - t3
    if probs_out:
        df = pl.DataFrame({"tour_id": bound.ids, **{a: P[:, j] for j, a in enumerate(bound.alt_names)}})
        df.write_parquet(probs_out)
    print(json.dumps({
        "n": int(bound.n), "J": int(bound.J), "K": int(bound.X.shape[-1]),
        "X_mb": round(bound.X.nbytes / 2**20, 1),
        "import_s": round(t0 - t_import, 3), "load_s": round(t1 - t0, 3),
        "bind_s": round(t2 - t1, 3), "prob_s": round(t3 - t2, 3),
        "sim_s": None if sim_s is None else round(sim_s, 3),
        "step_s": round((t3 - t1) + (sim_s or 0), 3), "total_s": round(t3 - t0 + (sim_s or 0), 3),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}))


if __name__ == "__main__":
    main()
