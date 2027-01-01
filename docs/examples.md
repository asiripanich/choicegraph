# Examples

Every folder under `examples/` is a project you can run, and its `README.md` has the details. The commands on this page run from a clone of the
repository (`git clone`, then `uv sync`).

**Without a clone**, the [first page of the app](ui-start.md#a-new-project) and [`choicegraph new --from`](cli.md#new-from-an-example) make a project of your own from
Brisbane, the MTC loop or one of ActivitySim's examples, and download its data.

| example | what it is | goes deeper |
|---|---|---|
| [`mtc/loop`](#mtcloop) | the MTC models with a road assignment loop, small: 25 zones of San Francisco, 5,000 households | [The small version](mtc-loop.md#the-small-version) |
| [`mtc/loop-region`](#mtcloop-region) | the same loop on the whole Bay Area, 50,000 households | [Run the MTC loop example](mtc-loop.md) |
| [`mtc/estimate`](#mtcestimate) | the coefficients of the MTC models fitted to a survey, ActivitySim's own estimation example | [Estimation](estimation.md) |
| [`mtc/shares`](#mtcshares) | car ownership on weighted segments of households, in a fractional run | [Micro and fractional runs](concepts/micro-fractional.md) |
| [`brisbane`](#brisbane) | a new city from open data: survey, map and timetable to fitted and calibrated models and a run of the whole region | [Brisbane, step by step](brisbane.md) |
| [`activitysim`](#activitysim) | ActivitySim's own examples, from San Francisco to Washington, each from its source to a run | [ActivitySim's models](activitysim-models.md) |
| [`own_code`](#own_code) | the MTC models plus a Python step, a summary and an extension kind of the project's own | [Write your own step](models/write-your-own-step.md), [Writing an extension](develop/extensions.md) |

A starter (`choicegraph new NAME --from mtc`, or `sandag`) is a starting point for a project of your own
([`new`](cli.md#new)). An example is a finished project that shows one idea.

## mtc/loop

**What it shows.** Demand and supply repeating until they agree, small enough to run in a minute and to change: the models of
ActivitySim's prototype_mtc, with AequilibraE assigning the car trips to MTC's roads and the riders to its lines. The project
`extends: activitysim/mtc` and holds only what the loop changes.

**What to look at.** `project.yaml`, whose `run:` has a `loop:`, and `packages/aequilibrae/models/`, the settings of the assignment. It
also has a [scenario](scenarios.md), `scenarios/dearer_driving.yaml`, a [study](studies.md), `studies/fares_and_fuel.yaml`, and two
[segments](segments.md) in `segments.yaml`.

**How to run it.** [A few lines](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop#readme) download the data (22 MB) and make the roads and the lines, then:

```console
$ uv run choicegraph run examples/mtc/loop --name loop
```

**Expected output.** Three passes in about 74 seconds on 4 cores, with a 0.94 GB peak. The share of car trips that moved is 2.34% after
pass 2 and 0.29% after pass 3, which stops the loop. The traffic is scaled up by 120 to load the sample's roads, so the run shows
that the parts fit and says nothing about San Francisco.

**See a household's day.** `uv run choicegraph ui examples/mtc/loop` opens [the app](ui.md), whose **Explain** tab draws
where each person goes:

![A household of two men in the app: a map of the 25 zones with a line for each of their trips, from home in zone 19 to work and to shops; the
timeline of their day below it; and beside it their least likely choices](ui-household-mtc.png)

## mtc/loop-region

**What it shows.** The same models and loop at full size: all 1,454 zones of the Bay Area and 50,000 of its households, or as many as
you ask for. [The walkthrough](mtc-loop.md) runs it.

**What to look at.** `build.py`, which downloads and checks the data, draws the households and writes `WORK/project`, a project that
extends `examples/mtc/loop`.

**How to run it.**

```console
$ uv sync --extra aequilibrae
$ uv run python examples/mtc/loop-region/build.py WORK --households 50000
$ uv run choicegraph run WORK/project --out WORK/run
```

`WORK` is a folder of your choosing; the first `build.py` downloads 1.0 GB into it.

**Expected output.** Four passes in 379 seconds on 4 cores, with a 2.1 GB peak. [Its README](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#readme) has the options:
transit in every pass, shadow prices, the traffic that households don't make, and
[the whole region](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#the-whole-region).

## mtc/estimate

**What it shows.** [Estimation](estimation.md) from a survey's own files: 2,000 households of San Francisco with 5,778 tours and
14,352 trips. It is the survey of ActivitySim's estimation example, which a model run made, so the answers can be set beside
the ones ActivitySim publishes.

**What to look at.** `survey/`, which is what a survey of your own would need, and `estimations/`, one folder for each group of models.

**How to run it.**

```console
$ uv run python examples/mtc/estimate/build.py WORK
$ uv run choicegraph estimate modes WORK/project
```

`build.py` downloads 97 MB. There are four more estimations: `destinations`, `frequencies`, `days` and `stops`.

**Expected output.** Each takes 4 to 33 seconds on 4 cores. The last model of the first:

```text
trip_mode_choice: 67 of 264 coefficients fitted to 14,194 choosers
  log-likelihood -10,420.8 now, -8,144.9 fitted; 8 steps, 3.3 s
```

`WORK/project/runs/modes/estimation/report.md` has each coefficient and the share of each mode before and after.
[Its README](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/estimate#readme) puts the results beside ActivitySim's.

## mtc/shares

**What it shows.** A [fractional run](concepts/micro-fractional.md): each row is a segment of households that are alike, and
gets the probability of every number of cars. The models are accessibility and car ownership of the MTC starter, on the
5,000 households of prototype_mtc, which become 1,477 segments.

**What to look at.** `adapters.py`, which makes the segments, and `packages/report/`, which adds up the expected households
by zone.

**How to run it.** [Its README](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/shares#readme) downloads the data (4 MB) to the
project's `inputs/`, then:

```console
$ uv run choicegraph run examples/mtc/shares --mode fractional --name base
```

**Expected output.** A second or two once the skim store is built. `runs/base/outputs/report/summaries/cars.csv` has 3,206
households with no car, 1,723 with one and 72 with two or more.

## brisbane

**What it shows.** How a city that has no model gets one, from files that anyone can download: a household travel survey, the
street map and a transit timetable of South East Queensland. Its own trips make the traffic on
its roads. No traffic count has tested them yet, so nothing here is a forecast.

**What to look at.** `project/` has the models' specs, nine `estimations/` and the fitted `coefficients/`; `calibrated/` the six
`calibrations/`, the constants that they moved, the loop with the roads, scenarios of faster transit and of [two policies for schools](brisbane-lifts.md#what-a-planner-can-try), and
[a study of how sure it is](how-sure.md#brisbane-a-forecast-with-its-range). `tasha/` is [another way to model the same
people](brisbane-tasha.md): a home plans its day together, as in TASHA, the model of Toronto. The app's New project offers it too, as
**Brisbane, the TASHA way**.

**How to run it.**

```console
$ uv run choicegraph fetch examples/brisbane/survey
$ uv run choicegraph fetch examples/brisbane/calibrated    # and the roads
$ uv run choicegraph estimate modes examples/brisbane/project
$ uv run --extra aequilibrae choicegraph run examples/brisbane/calibrated --sample 100000 --flow models    # without the loop
```

**Expected output.** The first two commands download 541 MB, the estimation takes 40 seconds on 4 cores and the run a
minute. [Brisbane, step by step](brisbane.md) explains each part, and [this page](brisbane-calibration.md) sets the region beside
households, tickets and a census it has not seen.

## activitysim

**What it shows.** The models of MTC, ARC, MWCOG, PSRC, SEMCOG and SANDAG, each on the small sample of its region that ActivitySim ships.
[ActivitySim's models](activitysim-models.md) shows them side by side.

**What to look at.** `WORK/NAME`, the project that `build.py` makes: its `import_report.md`, and the specs in `packages/activitysim/models/`. The same
files, without the data, are in the repository as `examples/activitysim/NAME/model/` ([read them on GitHub](activitysim-models.md#read-a-model-without-building-it)).

**How to run it.** `NAME` is `mtc`, `mtc-extended`, `arc`, `mwcog`, `psrc`, `semcog` or `sandag`:

```console
$ uv run python examples/activitysim/build.py arc WORK
$ uv run choicegraph run WORK/arc --sample 2000
```

**Expected output.** 4 to 35 seconds on 4 cores and under 1 GB, once the kernels are compiled. ARC's 2,000 households make 17,729 trips.

## own_code

**What it shows.** Two ways a project adds code of its own to a run, on the MTC starter:

1. a **Python step** and a **summary**: `cars_per_worker` adds a column to the households, and
   `car_sufficiency` counts households by whether they have enough cars;
2. a **model kind** from a small pip package: `av.target_share` makes autonomous vehicle ownership (a SANDAG ABM3
   model that ActivitySim 1.6.0 does not have) come out at a 10% share.

Neither changes a choice of the starter's models.

**What to look at.** `packages/mysteps/` (the step, the summary and the model) and `cg_av/` (the kind, and the entry point that registers it).

**How to run it.** [Its README](https://github.com/asiripanich/choicegraph/tree/main/examples/own_code#how-to-run-it) downloads ActivitySim's data (4.7 MB) to `/tmp/asim_data`, then:

```console
$ uv run choicegraph run examples/own_code --inputs-dir /tmp/asim_data --sample 500 --out runs/own
```

**Expected output.** 10 seconds once the skim store is built. The kind prints its line above the step's row:

```text
av_ownership: coef_av_target_share 0.0000 -> 1.6820; expected share 0.1000, chosen 0.1100 (target 0.1000)
```

`runs/own/outputs/mysteps/summaries/` holds the two summaries, and `final_households.parquet` the new columns. [Write your own
step](models/write-your-own-step.md) builds the first way and [Writing an extension](develop/extensions.md) the second.
