# Kernels: where a run's time goes, and whether a change keeps the choices

Scripts behind [the plan for wider Numba coverage](../../docs/plans/numba-coverage.md).
They time a project step by step, compare two runs choice by choice, and show where a
step's time and a kernel's compile time go. Each pull request of the plan runs them and
records what `compare_runs.py` prints.

| Script | What it does |
| --- | --- |
| `region_project.py OUT` | Copies the MTC starter project for the whole region: 256 MB chunks, no shadow pricing |
| `compare_runs.py BEFORE AFTER` | Counts the choices that differ between two saved runs (exit 1 if any) and lists each step's seconds and memory; several runs a side, separated by commas, give medians |
| `profile_steps.py run PROJECT ...` | `choicegraph run` with a profile of the steps named in `PROFILE_STEPS` |
| `compile_profile.py KERNEL.py` | Compiles a copy of a generated kernel and prints the Numba passes that took the time |
| `spike_first_steps.py run PROJECT ...` | The plan's steps A1 and A2 as patches at run time; delete it when A2 lands |

## The two data sets

```bash
# sample area: prototype_mtc's 25 zones, its 5,000 households ten times over
python benchmarks/activitysim/scripts/inflate_population.py MTC_DATA DATA50K 10
# whole region: 10,000 households of prototype_mtc_full on 1,454 zones (downloads 1.0 GB once)
python benchmarks/aequilibrae/region.py CACHE REGION --households 10000
python benchmarks/kernels/region_project.py REGION_PROJECT
```

`MTC_DATA` is the data folder of `activitysim create -e prototype_mtc`. The 25 zones
hide what a real zone system costs (a sample of 30 zones is every zone), so time both.

## A comparison

```bash
choicegraph run REGION_PROJECT --option data_dir=REGION --option skim_store=SKIMS \
    --option log.reasons=none --out RUN        # on main, then on the branch
python benchmarks/kernels/compare_runs.py MAIN1,MAIN2,MAIN3 BRANCH1,BRANCH2,BRANCH3
```

Run main and the branch on the same machine, one after the other, and leave out each
side's first run (it compiles kernels). `log.reasons=none` is what the kernels are for,
and becomes the default with the plan's step A0: a run that keeps reasons works every
term out in NumPy.

## Results

2026-12-15, a cloud machine with 4 cores and 16 GB, Python 3.13, main at `d84709c`,
against `spike_first_steps.py`. Medians of three runs unless noted; every choice is the same.

| Run | Main | With A1 and A2 | Choices that differ |
| --- | --- | --- | --- |
| Sample area, 5,000 households (one run each) | 19.3 s | 14.9 s | 0 of 162,365 |
| Sample area, 50,000 households | 73.1 s | 53.6 s | 0 of 1,629,113 |
| Whole region, 10,000 households, 1,454 zones | 63.0 s | 46.3 s | 0 of 606,303 |

`results/spike_a1_a2_*.json` hold every step. `results/compile_profile_tour_mode_choice.txt`
is the compile profile of the tour mode logsum kernel: 37.6 s, more than half of it in
Numba's own passes over the one large function; `compile_profile_tour_mode_choice_after_a6.txt`
is the same kernel after step A6 (16.7 s).
