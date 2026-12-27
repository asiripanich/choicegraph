# Examples

Every folder under `examples/` is a project you can run. Each is explained the same four ways: what it shows,
what to look at, how to run it and what you should see. They run from a clone of the repository (`git clone`,
then `uv sync`), because the example folders are not in the pip package.

| example | what it is | goes deeper |
|---|---|---|
| [`mtc_region`](#mtc_region) | the MTC models with a road assignment loop on the whole Bay Area, 50,000 households | [Run the MTC loop example](mtc-loop.md) |
| [`mtc_small`](#mtc_small) | the same loop, small: 25 zones of San Francisco, 5,000 households | [The small version](mtc-loop.md#the-small-version) |
| [`mtc_estimation`](#mtc_estimation) | the coefficients of the MTC models fitted to a survey, ActivitySim's own estimation example | [Estimation](estimation.md) |
| [`brisbane`](#brisbane) | a new city from open data: survey, map and timetable to fitted and calibrated models and a run of the whole region | [Brisbane, step by step](brisbane.md) |
| [`own_code`](#own_code) | the MTC models plus a Python step, a summary and an extension kind of the project's own | [Write your own step](models/write-your-own-step.md), [Writing an extension](develop/extensions.md) |

To start a project of your own, not run an example, use a starter:
`choicegraph new NAME --from mtc` (or `sandag`) makes one with every file of the starter, yours to change
([`new`](cli.md#new)). A starter is a starting point; an example is a finished project that shows one idea.

## mtc_small

**What it shows.** The small version of [the region example](#mtc_region): the same loop on a few zones, quick to run
and to change. Demand and supply repeating until they agree. ActivitySim's prototype_mtc example
(25 zones of downtown San Francisco, 5,000 households) on choicegraph's models, with AequilibraE assigning
the car trips to MTC's road network. The congested times, and walk to transit skims of MTC's 2015 lines on those
roads, go back to the models until under 1% of the car trips move. The project `extends: activitysim/mtc` and holds only what the loop changes.

**What to look at.** `project.yaml` (`run:` has a `loop:`), `packages/aequilibrae/models/free_flow.yaml` (the
assignment's settings), `packages/aequilibrae/models/classes.yaml` (the classes of traffic, and under `transit:` the
transit riders: the skims each writes, and the lines each is assigned to after the loop). The folder's
`README.md` lists every difference from the starter. `scenarios/dearer_driving.yaml` is a
[scenario](scenarios.md) of it: `--scenario dearer_driving` runs it with driving at 25 cents a mile. `studies/fares_and_fuel.yaml` is a [study](studies.md) of
it. The traffic is
scaled up by 120 to load the sample's roads, so the run shows that the parts fit and says nothing about San Francisco.

**How to run it.**

```console
$ uv sync --extra aequilibrae
$ B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
$ mkdir -p examples/mtc_small/inputs
$ (cd examples/mtc_small/inputs && curl -fsSLO $B/land_use.csv -O $B/households.csv -O $B/persons.csv -O $B/skims.omx)
$ (cd examples/mtc_small/inputs && curl -fsSL --remote-name-all "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies/bayarea_rtaz1454_rev1_WGS84.{shp,dbf,prj}")
$ uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_small/inputs/network/links.parquet
$ uv run python benchmarks/aequilibrae/transit.py /tmp/cache examples/mtc_small/inputs/network
$ uv run choicegraph run examples/mtc_small --name mtc_small
```

On a Mac, run `brew install libomp` first; on Windows, run these lines in Git Bash. The two `curl` lines download the example's data (4.7 MB) and the
shapes of its zones (3 MB), and the two scripts make its roads and its transit lines (14 MB). If you skip one of these lines, `choicegraph lint`, a run and the browser app name what is missing, with the command that brings it.

**See a household's day.** `uv run choicegraph ui examples/mtc_small` opens [the browser app](ui.md), whose **Households** tab draws where each
person goes, on MTC's zones of downtown San Francisco:

![A household of two men in the app: a map of the 25 zones with a line for each of their trips, from home in zone 19 to work and to shops; the
timeline of their day below it; and beside it their least likely choices](ui-household-mtc.png)

**Expected output.** Three passes, a little over a minute on a 4-core cloud machine, `done in 74.0 s: 162,000 choice
rows, 0.94 GB peak`. `demand_change` (the share of car trips that moved) is 2.34% after pass 2, then 0.29% after
pass 3, which stops the loop. [The walkthrough](mtc-loop.md) shows every command's real output, from a run of the region version.

## mtc_region

**What it shows.** The same models and loop at full size: all 1,454 zones of the Bay Area, a sample of the
region's households (50,000 by default) and no invented traffic, because the sample stands for the whole
region. It is the example [the walkthrough](mtc-loop.md) runs and captures.

**What to look at.** `build.py`, which downloads and checks the data, draws the households and writes
`WORK/project`, a project that extends `examples/mtc_small`. The folder's `README.md` lists what differs
(the data paths, the assignment's `scale:`, the household to explain and the loop's passes). Transit is opt-in
here: `--transit` skims the lines each pass and assigns the riders after the loop, which adds 2 to 5 minutes a
pass on 4 cores; without it the models read the input transit skims. Shadow pricing is opt-in too:
`--shadow-pricing [METHOD]` holds each zone's workers and pupils to its jobs and school places, and the README compares
the methods.

**How to run it.**

```console
$ uv sync --extra aequilibrae
$ uv run python examples/mtc_region/build.py WORK --households 50000
$ uv run choicegraph run WORK/project --out WORK/run
```

`WORK` is a folder of your choosing. The first `build.py` downloads 1.0 GB into it.

**Expected output.** On a cloud machine with 4 cores and 16 GB, with warm kernels and skim store, the loop settles in
four passes (4.49%, 1.13% and 0.66% of car trips moved after passes 2, 3 and 4) in 405 seconds, with a 1.5 GB
peak by the run's own count. The first run also compiles the kernels and converts the skims into a 3.0 GB store, which
later runs share. The [whole region](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#the-whole-region) has been
run too, in blocks.

## mtc_estimation

**What it shows.** [Estimation](estimation.md) from a survey's own files: 2,000 households of San Francisco (190 zones) with
5,778 tours and 14,352 trips. It is the survey of ActivitySim's estimation example, so the answers can be set beside
the ones ActivitySim publishes. ActivitySim made it with a model run.

**What to look at.** `survey/` is what a survey of your own would need: `project.yaml` (its files and links), `adapters.py`
(the columns that a run works out as it goes) and `packages/activitysim/package.yaml` (the one step the models need first).
`estimations/` has five: `modes`, `destinations`, `frequencies`, `days` (day patterns, joint tours and when tours are made) and `stops`. The folder's `README.md` compares the results with ActivitySim's.

**How to run it.**

```console
$ uv run python examples/mtc_estimation/build.py WORK
$ uv run choicegraph estimate modes WORK/project
$ uv run choicegraph estimate destinations WORK/project
$ uv run choicegraph estimate frequencies WORK/project
$ uv run choicegraph estimate days WORK/project
$ uv run choicegraph estimate stops WORK/project
```

`WORK` is a folder of your choosing. `build.py` downloads 97 MB into it, imports ActivitySim's configs as `WORK/project`
and puts the survey beside it.

**Expected output.** They take 18, 10, 4, 33 and 28 seconds on 4 cores, and the first run about 40 seconds more to compile. The first one's last model:

```text
trip_mode_choice: 67 of 264 coefficients fitted to 14,194 choosers
  log-likelihood -10,420.8 now, -8,144.9 fitted; 8 steps, 3.3 s
```

`WORK/project/runs/modes/estimation/report.md` has each coefficient and the share of each mode before and after.

## brisbane

**What it shows.** How a city that has no model gets one, from files that anyone can download: a household travel survey, the
street map and a transit timetable of South East Queensland. The models are fitted, calibrated to the newest survey, and run on
people who add up to the 2021 census of each zone. Its roads don't yet carry its own traffic, so nothing here is a forecast.

**What to look at.** `build.py`, which downloads and checks the files (`sources.csv`) and makes the zones, the network, the travel times
and the survey's tables. `survey.py` turns a survey's trips into tours and finds who travelled together. `census.py` reads what the census says of each zone, and `population.py` makes the people who add up to it. `project/` has the models'
specs, eight `estimations/` and the fitted `coefficients/`, and `calibrated/` the five `calibrations/` and the constants that they moved. [These pages](brisbane.md) explain each step.

**How to run it.**

```console
$ uv run --extra aequilibrae --with access-parser==0.0.6 --with rdata==1.1.0 --with fastexcel==0.22.0 \
    python examples/brisbane/build.py
$ uv run choicegraph estimate modes examples/brisbane/project
$ uv run choicegraph run examples/brisbane/calibrated --sample 100000
```

**Expected output.** The build downloads 430 MB and takes about 7 minutes on 4 cores, and the estimation about a minute and a half.
`examples/brisbane/project/runs/modes/estimation/report.md` has each coefficient and the share of each mode before and after. The run
takes about a minute, and [this page](brisbane-calibration.md) shows how the whole region compares with households, tickets and a census it has not seen.

## own_code

**What it shows.** Two ways a project adds code of its own to a run, on the MTC starter (500 households of
ActivitySim's prototype_mtc data):

1. a **Python step** and a **summary**: `cars_per_worker` adds a column to the households, and
   `car_sufficiency` counts households by whether they have enough cars;
2. a **model kind** from a small pip package: `av.target_share` makes autonomous vehicle ownership (a SANDAG ABM3
   model that ActivitySim 1.6.0 does not have) come out at a 10% share.

Neither changes a choice of the starter's models.

**What to look at.** `project.yaml`: a `run:` that names the new package's
two stages (a package that `run:` does not name does not run). `packages/mysteps/package.yaml` (the two steps) and the
file of each in `packages/mysteps/models/`,
`packages/mysteps/steps.py` (plain Polars), `packages/mysteps/models/summaries.yaml` and, for the kind,
`cg_av/` (its `pyproject.toml` entry point and `KINDS`). The folder's `README.md` has the file-by-file guide.

**How to run it.** The kind comes from the `cg-av` package, which `uv sync` installs here. Get ActivitySim's
data (4.7 MB) once, then run:

```console
$ mkdir -p /tmp/asim_data && cd /tmp/asim_data
$ B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
$ curl -fsSLO $B/land_use.csv && curl -fsSLO $B/households.csv && curl -fsSLO $B/persons.csv && curl -fsSLO $B/skims.omx
$ cd -
$ uv run choicegraph lint examples/own_code
$ uv run choicegraph run examples/own_code --inputs-dir /tmp/asim_data --sample 500 --out runs/own
```

`lint` needs no data: it checks the project, prints the run order and says which files a run lacks.
The first run builds the skim store from `skims.omx` and takes about a minute on 4 cores.
Add `--blocks 2` to run the households in two blocks: the choices, summaries and final tables come out the same.

**Expected output.** 10 seconds once the store is built, with `done in 10.2 s: 16,175 choice rows, 0.28 GB peak`.
The kind prints its line above the step's row:

```text
av_ownership: coef_av_target_share 0.0000 -> 1.6820; expected share 0.1000, chosen 0.1100 (target 0.1000)
```

The constant moved from 0 to 1.6820, so that the probabilities add up to 10.00% of the households; 55 of the 500
then chose to own an AV (11.0%, within the noise of drawing). `runs/own/outputs/mysteps/summaries/` holds
`car_sufficiency.csv` (no car 339, fewer cars than workers 35, enough cars 126) and `av_ownership.csv` (445
without, 55 with). `final_households.parquet` has the new columns `cars_per_worker` and `av_ownership`.
The starter's final persons (806), tours (971) and trips (2,301) are the same as without the added steps.
