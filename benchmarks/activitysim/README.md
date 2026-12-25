# stmchoice vs ActivitySim: tour mode choice benchmark

This benchmark was run on **stmchoice**, the prototype that is now the `choicegraph` package. Its results and the copies it timed keep the old name; the package at the top of this repository is `choicegraph`.

Run on 2026-12-11. Everything here re-runs from the scripts in `scripts/`.

## Headline

- **Same answers.** On the same 7-mode nested logit and the same inputs, stmchoice's probabilities match ActivitySim's to within 2.3e-7 for every tour at all three sizes (9k, 91k and 363k tours). The same alternatives are unavailable in both.
- **Speed.** The prototype as copied was faster than ActivitySim at 9k tours but 2x slower at 363k. Two lookups in `bind` scale badly. With those fixed (65 changed lines, now part of the package), stmchoice is about 3.4x faster than ActivitySim with sharrow at 363k tours, and the probabilities are unchanged bit for bit.
- **Memory.** Peak memory is similar: 1.34 GB for stmchoice against 1.6 GB for ActivitySim at 363k tours. stmchoice's dense design matrix (tours x modes x terms, 562 MB here) is the main cost and will grow with bigger models.
- **Spec size.** The model is 83 lines of YAML plus a 261-row coefficient file in stmchoice. ActivitySim needs 268 lines across three files plus 221 coefficient and template rows. The model logic takes roughly 8x fewer characters.

![step time](results/step_time.png)

## Results (median of 3 runs, single thread)

"Step" is the model step only: ActivitySim's logged time for `tour_mode_choice_simulate`, and stmchoice's bind + probabilities + simulate. "Process" adds start-up and data loading. Memory is the process's peak resident memory.

| Setup | 9k tours | 91k tours | 363k tours | Peak memory at 363k |
|---|---|---|---|---|
| ActivitySim, lite model, no sharrow | 2.44 s | 3.52 s | 7.29 s | 1.63 GB |
| ActivitySim, lite model, sharrow (warm cache) | 3.79 s | 4.38 s | 7.16 s | 1.60 GB |
| stmchoice as copied | 0.29 s | 3.52 s | 14.90 s | 1.39 GB |
| stmchoice + 2 fixes | 0.06 s | 0.49 s | 2.11 s | 1.34 GB |
| *ActivitySim, full 23-mode model, no sharrow* | 4.41 s | 8.18 s | 18.57 s | 1.91 GB |
| *ActivitySim, full 23-mode model, sharrow* | 5.22 s | 6.56 s | 11.66 s | 1.72 GB |

Sharrow's first run compiles: about 22 s of extra step time (84 s for the whole first process). The sharrow rows above use a warm cache.

Full numbers, including min and max per setup, are in `results/summary.csv`. Raw runs are in `results/asim_runs.jsonl` and `results/stm_runs.jsonl`. Probability checks are in `results/probcheck_*.json`.

## What was compared

- **Example:** ActivitySim's `prototype_mtc` (25 zones, 5,000 households). The households and persons were copied 10x and 40x to give 91k and 363k tours. Every run used the same skims.
- **Model ("MTC-lite"):** ActivitySim's MTC tour mode choice, cut to 7 modes in 3 nests: drive alone, shared ride 2 and 3+ (free), walk, bike, walk to local transit and walk to heavy rail. It keeps 102 of the spec rows, all purpose-specific coefficients and the round-trip skims. The cut-down config is in `activitysim_configs/configs_lite`, made by `scripts/make_lite_config.py`. The full 23-mode model was also timed in ActivitySim for reference. It was not rewritten in stmchoice.
- **stmchoice spec:** `tour_mode_mtc_lite.yaml` with `tour_mode_mtc_lite.csv`, now in `choicegraph_spec/` with today's skim names. The CSV was generated from ActivitySim's own coefficient resolution by `scripts/make_stm_coefficients.py`.
- **Inputs:** ActivitySim ran every upstream model once per size. Then only tour mode choice was timed, resumed from that checkpoint (`scripts/run_asim_step.sh`). `scripts/export_inputs.py` exported the same tours, persons, households and zones to Parquet for stmchoice. It also exported ActivitySim's probabilities, captured from the no-sharrow run.

## Versions and hardware

- ActivitySim 1.6.0, sharrow 2.16.2, numpy 2.5.5, pandas 2.3.3, openmatrix 0.3.5.0 (0.4.0 breaks sharrow's skim loading), Python 3.13.
- stmchoice: a copy of the prototype taken before shadow pricing was added, plus one benchmark change (below). Polars 2.2.0, numpy 2.5.5, numba 0.68.1. That copy and its spec are no longer in this folder because they use spec names that have since been dropped (`skim.`, `skim_back.`) and the retired Python spec builder. They are in git history at commit `2c1f2d2` (`benchmarks/activitysim/stmchoice_snapshot`, `stmchoice_spec` and `stmchoice_tuned.patch`).
- Linux cloud container: 4 vCPU Intel Xeon at 2.3 GHz, 15 GB RAM. All thread pools were pinned to 1 in both frameworks, and runs were done one at a time.

## What I changed in stmchoice, and why

1. **Return-leg skims (`skim_back`)**, in the benchmarked copy. Tour mode choice needs the outbound skim (origin to destination at the outbound period) and the return skim (destination to origin at the return period). stmchoice had no way to express the return leg. I added a `skim_back[...]` namespace and an `od.back_period` key: 6 small edits, and the original tests still pass. The `choicegraph` package at the top of this repository has it under the names `od.` (outbound) and `do.` (return).
2. **Two speed fixes**, applied on top of the benchmarked copy ("tuned" in the results). The 73 tests of that copy passed.
   - Skim lookups sorted the period strings again on every lookup (`np.unique` on an object array, 48 times per bind). Periods are now grouped once per bind.
   - Indexed parameters such as `p.asc[alt, hh.autos, purpose]` joined strings row by row. Index values are now coded once as integers.
   The `choicegraph` package has both fixes. Run against it with `scripts/bench_stm.sh`. On the 9k-tour inputs its probabilities are identical to the tuned copy's (checked again 2026-12-12: largest difference from ActivitySim 1.8e-7 for both).

## Findings for the framework design

- **Round trips are a basic need.** Any tour-based model needs outbound and return legs at different periods. This belongs in the core spec, not as an add-on.
- **A parameter index must be a data column.** ActivitySim treats school tours by university students as the `univ` purpose. stmchoice can't index `p.ivt[...]` by an expression, so that rule went into the data layer (`scripts/run_stm.py`). That's arguably the right place, but the error message could point there.
- **The dense design matrix sets the memory.** At 7 modes x 29 terms it is fine. A 23-mode model with more terms would roughly triple it. Chunking, which the engine already supports, or a sparse layout should be the default for large runs.
- **Time periods need one definition.** My first export put hour 5 in AM. ActivitySim uses right-closed bins, so hour 5 is EA. That off-by-one made 2% of tours disagree until I fixed it. The framework should own the period mapping, so it can't drift between steps.

## Caveats

- The test network is tiny: 25 zones, so the skims are about 7 MB. Larger zone systems shift time toward skim lookups, and sharrow is built for that. Its advantage should grow on a real region.
- The populations are copies of one sample, so the mix of tours is the same at every size.
- ActivitySim's step time includes its own preprocessor, which derives the same variables stmchoice gets from the spec and from a few lines of Polars in `run_stm.py`. It also includes some fixed overhead (about 2 s at the smallest size). ActivitySim's peak memory covers the whole pipeline state it loads, not only mode choice.
- At-work subtours aren't included. In this pipeline they're created after tour mode choice, so the step sees none.
- stmchoice timings exclude Python start-up. ActivitySim timings exclude its upstream models. The `process_wall_s` column in `summary.csv` includes start-up for both.
- The full 23-mode model was only run in ActivitySim.

## Run time and memory of every model

`results/mtc_time_memory.json` holds the whole starter MTC project timed against
ActivitySim 1.6.0 on an idle Linux machine, and the docs' performance page shows it.
`scripts/mtc_time_memory_chart.py` redraws its charts. The script that ran the timings
is not kept here.

## What is in this folder

- `choicegraph_spec/`: the MTC-lite tour mode model for the `choicegraph` package (used by `scripts/bench_stm.sh`).
- `activitysim_configs/`: the ActivitySim configs used (lite model, step settings).
- `scripts/`: everything needed to rebuild inputs and rerun both frameworks.
- `results/`: timings, probability checks and the chart, and `mtc_port_parity.md`, the record of a retired port of the whole MTC example. The per-tour probability Parquet files are not kept in git; rerunning `bench_stm.sh` writes them again.

## Getting the data

The input data is not kept in git. To rebuild it:

1. Install ActivitySim 1.6 (with sharrow 2.16 and openmatrix 0.3.5.0) in its own virtual environment and create the MTC example: `activitysim create -e prototype_mtc -d <asim_dir>`. Its `data/` folder has the households, persons, land use and `skims.omx` (about 7 MB).
2. Run the full example once to get the pipeline checkpoint. Make the larger populations with `python scripts/inflate_population.py <asim_dir>/data <data_x10> 10` (and `40`), then run the example on those too.
3. Export the inputs stmchoice reads:
   ```
   python scripts/export_inputs.py <pipeline_dir> inputs/x1 <capture_run_dir>
   python scripts/make_skim_store.py <asim_dir>/data/skims.omx inputs/skims_stm
   ```
   Repeat the export for `x10` and `x40`.

## Re-running

```
# ActivitySim (venv with activitysim 1.6, openmatrix 0.3.5.0)
scripts/bench_asim.sh                   # models x modes x sizes x 3 reps -> results/asim_runs.jsonl
# stmchoice (venv with polars, numpy, numba, pyyaml, pyarrow); PY=<python> to pick one
scripts/bench_stm.sh                    # the choicegraph package at the top of this repository
python scripts/summarise.py && python scripts/make_chart.py
```

Once `inputs/x1` and `inputs/skims_stm` exist, choicegraph runs on its own at the smallest size:

```
python scripts/run_stm.py inputs/x1 inputs/skims_stm choicegraph_spec/tour_mode_mtc_lite.yaml --simulate
```

`bench_asim.sh` and `run_asim_step.sh` set `B` (the working folder) and `EX` (the ActivitySim example) to absolute paths from the benchmark machine. Change those two lines to rerun elsewhere.

## Every model, against ActivitySim

The timings above cover tour mode choice alone. `scripts/mtc_full_parity.py` compares
the starter MTC project with ActivitySim on every model, over 40 seeds each, against
the ActivitySim configs `scripts/mtc_reference_configs.py` writes. The results are in
`results/mtc_full_parity.json`, and the starter project's README
(`choicegraph/extensions/activitysim/projects/mtc/README.md`) explains them and how to
rerun them.

## Choice by choice

`choicegraph compare activitysim ASIM_OUTPUT PROJECT` holds any project against a finished ActivitySim run, with
ActivitySim's own tables and random numbers
([how](../../docs/import-activitysim.md#6-check-that-it-chooses-the-same)). It needs no script from this folder.

`scripts/sandag_replay.py` does the same for the SANDAG starter alone, from the tables that SANDAG's example repository
holds. It stays because the command cannot do two things that starter needs: draw the destination samples in
ActivitySim's two steps (large zones, then small zones within them), and follow the passes of ActivitySim's shadow
pricing.
