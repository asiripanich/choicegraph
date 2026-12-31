# Benchmarks

| Folder | What it measures |
|---|---|
| `run_region.sh` (this page) | Two git refs of choicegraph on the MTC region: time per step, peak and held memory, cold and warm. The one to run for "is this change faster or smaller?" |
| `release/` | [The release benchmark](#the-release-benchmark): the figures of every release, measured the same way |
| `activitysim/` | choicegraph against ActivitySim and sharrow, and parity of results. The results (the whole region on a Mac) are on the [Performance page](../docs/performance.md) |
| `kernels/`, `memory/` | Numba kernels, and what a run holds in memory |
| `aequilibrae/` | the data scripts of the road assignment examples, and the figures of the loop's first runs |

## The release benchmark

The figures that the README and the docs show for a release. One command times that release's own code with
[`choicegraph benchmark`](../docs/cli.md#benchmark), with fixed settings, and puts the result on the pages.

```text
run.py COMMIT ─► checkout + locked packages ─► choicegraph benchmark, whole regions ─► docs/_benchmark.json
                                                                                         │ figures.py
                                                              pages and charts ◄─ docs/_figures.yaml
```

```bash
uv run python benchmarks/release/run.py COMMIT               # on the maintainer's Mac: the headline figures
uv run python benchmarks/release/run.py COMMIT --four-cores  # on a Linux machine: the comparison on 4 cores
uv run python benchmarks/release/run.py v0.7.0 --check       # after the tag: is this the code that was measured?
uv run python benchmarks/release/run.py COMMIT --unreleased  # on the Mac: the next release, while it is in development
```

| Set | Settings | Bay Area | San Diego | Runs |
| --- | --- | --- | --- | --- |
| on the Mac | `--cores 8 --workers 8` | `--memory 20` | `--memory 32` | Bay Area 3 times (the middle one counts), San Diego once |
| on 4 cores | `--cores 4` | `--memory 14` | `--memory 14` | the same |

Shadow prices are on, the draws are Monte Carlo and every household runs. The kernels are compiled first, and the skims are
dropped from memory before each run. It waits for a quiet computer, and it refuses one on battery or in Low Power Mode. A run
that is done is kept, so after a stop the same command goes on. On the Mac it takes a bit over two hours.

A release is measured on its tag, or on the commit with the new version that becomes it. `--unreleased` measures a commit on the
way to the next release: the result has that version with `.dev`, the figures are marked `development: true`, the pages say that
they are in development, and the tests ask for new ones when that release is made.

**The data**, once per computer, in `~/choicegraph-bench` (or `--work`):

| Region | Folder | How to get it |
| --- | --- | --- |
| Bay Area (MTC) | `data/region-full/`, `data/skims/` | `scripts/data_pack.sh build`, then `use ~/choicegraph-bench/data skims region-full`, both with `CHOICEGRAPH_DATA_PACK` set to a folder for the pack |
| San Diego (SANDAG), 58 GB of matrices | `sandag/work/fullin/`, `sandag/work/skfull/` | `uv run --with h5py --with hdf5plugin python benchmarks/release/sandag_data.py ~/choicegraph-bench/sandag/work` |

Making the San Diego data needs the downloaded files and the 58 GB store on the disk at once. That is more than a small cloud
machine may have free, so check the disk before `--four-cores`; it has not been tried there with these scripts.

To try the benchmark on a sample without changing a page: `run.py HEAD --trial --regions bay_area --bay-inputs FOLDER`.

## Compare two refs: `run_region.sh`

```bash
git commit ...                                     # the change to test; the script runs commits, not your working tree
benchmarks/run_region.sh --old origin/main --new HEAD --households 5k
```

One command, one folder of results (`~/choicegraph-bench/results/5k-<old>-<new>/`, or `--out`):

| File | What |
|---|---|
| `headline.png` | four bars, old (grey) and new (blue): warm run, cold run, peak memory, memory held between steps |
| `step_time.png` | seconds per step for the 15 slowest steps, the rest added up in one row |
| `summary.md` | the same numbers as a table, with the machine and the settings |
| `steps.csv`, `summary.json` | every step, warm and cold, time and held memory; all numbers |
| `raw/` | each run's log, memory samples and `steps.csv` |

What it does, in order: makes a git worktree and an environment (`uv sync --frozen --no-dev`) for each ref; copies the
data pack's region and skim store to local disk with `scripts/data_pack.sh use` (once; the skims are memory-mapped, so never read them from
the network mount); runs each side cold (empty kernel cache, so it compiles) and then `--runs` times warm, always one run at a time and
interleaved (old, new, old, new), one thread by default; and writes the report. It starts `choicegraph run` from inside each worktree, because
`python -m choicegraph` puts the current folder first on the path and would run the wrong code.

| Option | Default | |
|---|---|---|
| `--old REF`, `--new REF` | `origin/main`, `HEAD` | any two refs; the same ref twice measures the noise |
| `--households` | `5k` | `5k`, `50k` or `full`: the pack's `region-N`. 5k takes about 9 minutes in all with the setup done (measured on the 4 vCPU cloud machine; the cold runs are 3 minutes of it); 50k and `full` take longer, and `full` belongs on the 32 GB machine |
| `--runs` | `3` | warm runs per side; the report shows medians |
| `--no-cold` | cold run on | skip the cold run (kernels are compiled first, unmeasured) |
| `--threads` | `1` | threads for Numba, NumPy and Polars in each run; `all` sets no thread variable, so choicegraph's own core rules (`--cores`, `--workers`) decide |
| `--run-args "ARGS"` | none | extra arguments for every `choicegraph run`, both sides, for example `--run-args "--workers 4 --memory 16"` (split on spaces) |
| `--max-gb GB` | off | the memory watchdog: stop a run whose process tree's resident memory passes GB (SIGTERM, then SIGKILL) and record it as failed. macOS has no hard memory cap, so this stands in for one |
| `--max-cpu-ratio R` | off | fail a run whose CPU time / wall time is above R; a run meant for one core passes at `1.05` |
| `--data` | `$CHOICEGRAPH_DATA_PACK` (no other default) | the data pack (`scripts/data_pack.sh`) |
| `--work` | `~/choicegraph-bench` (`$CHOICEGRAPH_BENCH_WORK`) | worktrees, environments, kernel caches and the local data; reused by the next run, so a second run skips the setup. `git worktree remove` cleans up |
| `--project` | the MTC starter | another project folder inside the worktree |
| `--skims-old`, `--skims-new` | the pack's store | a skim store for one side, for a ref that reads another store layout |

Reading the numbers:

- **Peak** is the resident memory of the whole process tree, sampled every 0.1 s, so memory-mapped skim pages count while they are in memory. **Held** is choicegraph's own memory column after each step, which is what `benchmarks/memory/` explains.
- **The watchdog counts resident memory**, which includes memory-mapped skim pages while they are in memory (about 3 GB on the full MTC region). choicegraph's own summed peak per phase (`steps.csv`, the run's log) leaves them out. Report both and say which the cap used. A run stopped by `--max-gb` or `--max-cpu-ratio` is listed as failed in `summary.md` with the reason (`run2 (over 16 GB)`), left out of the medians, and the script carries on; its raw log and memory samples stay in `raw/`.
- `summary.md` also shows CPU time / wall time (user + system of the run and everything it started, over wall time): a one-core run should read at most 1.05.
- Run on a quiet machine, and compare only within one report: a cloud machine can land on a different CPU from one day to the next. Two runs of the same ref differ by a few percent; trust a difference once it is larger than that and shows in every run (`summary.json` keeps each run's wall time).
- A ref must read the pack's skim store and tables; a ref that cannot stops at once with the reader's message (pass `--skims-old` or `--skims-new` with a store it reads). For a ref that reads only CSV it makes CSV copies of the pack's Parquet tables.
- Bring your own harness only for something this does not do (ActivitySim or sharrow side by side: `benchmarks/activitysim/`). Do not copy the per-step timing wrappers older threads used: `choicegraph run --out` already saves each step's time and memory as `steps.csv`.

The pieces: `region/harness.py` runs one command and samples its memory (standard library only), `region/report.py` makes the tables and charts (matplotlib, which `uv run --no-project --with matplotlib` supplies).
