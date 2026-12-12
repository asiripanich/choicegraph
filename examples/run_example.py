"""End-to-end example: data layer -> specs -> engine -> pipeline (micro-simulation)."""

from pathlib import Path

import polars as pl

from choicegraph import RandomStreams, compile_model, load_spec
from choicegraph.pipeline import Step, run_pipeline
from toy_data import build_context

HERE = Path(__file__).parent
pl.Config.set_tbl_rows(30).set_tbl_width_chars(140).set_fmt_str_lengths(70)

# 1. data layer: validated, model-ready Polars tables
ctx = build_context()

# 2. specs: pure description, checked at load time
mode_spec = load_spec(HERE / "specs/tour_mode.yaml")
dest_spec = load_spec(HERE / "specs/work_destination.yaml")
print("tour_mode needs:", sorted(map(str, mode_spec.requires())))

# 3. engine: compile (spec + coefficients), then bind (data)
mode = compile_model(mode_spec)
dest = compile_model(dest_spec, submodels={"tour_mode": mode})

bound = mode.bind(ctx)
print("\nexpected tours by mode (sample enumeration, no draws):")
print(bound.enumerate())

streams = RandomStreams(seed=42)
print("\nsimulated tours by mode (Monte Carlo):")
print(bound.simulate(streams)["tour_mode"].value_counts(sort=True))

print("\nwhy tour 3 chose what it did:")
print(bound.explain(3).select("alternative", "term", "beta", "x", "contribution", "probability"))

# 4. pipeline: destination, then mode on the chosen destinations
ctx_out, results = run_pipeline(
    [
        Step("work_destination", dest, writes="tours.dest_zone", chunk_size=500),
        Step("tour_mode", mode, writes="tours.tour_mode"),
    ],
    ctx,
    streams,
    checkpoint_dir=HERE / "output",
)
print("\nwork destinations chosen:")
print(results["work_destination"]["dest_zone"].value_counts(sort=True))
print("\nmode shares after destination choice:")
print(ctx_out.table("tours")["tour_mode"].value_counts(normalize=True, sort=True))
