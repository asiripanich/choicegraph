<!-- Copied from docs/scenarios.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Scenarios

**A scenario is the project run with a few things changed.** You write only the changes, in one small file under `scenarios/`,
run it beside the base run, and `choicegraph compare` shows what moved. This page shows how to do each.


Both runs have the same seed and the same households, so they differ [only by what the scenario changes](#why-a-change-is-the-scenario-s).

[Segments](segments.md) and [studies](studies.md) answer other questions about the future:

| | The question | You write | New runs |
| --- | --- | --- | --- |
| **Scenario** | What happens if fuel costs more? | `scenarios/NAME.yaml`: what changes | one for each scenario |
| **Segment** | Who gains and who loses? | `segments.yaml`: a part of the population | none, it counts runs you have |
| **Study** | How sure is that result? | `studies/NAME.yaml`: how uncertain the numbers are | many, each with other numbers |

**Coming from ActivitySim:** there, a scenario is usually a copy of the configs folder with a few files changed.
Here it is one file with only the changes.


## Write one

`examples/mtc_small/scenarios/dearer_driving.yaml` makes driving dearer:

```yaml
# scenarios/dearer_driving.yaml
description: driving costs 25 cents a mile instead of 18.29
constants:
  costPerMile: 25
```

A scenario file holds any of these keys, and only what it changes:

| Key | What it changes | How |
| --- | --- | --- |
| `constants:` | a constant of `constants.yaml` (`c.costPerMile`) | the new value; a table may give only the keys it changes, as `fare_factor: {bus: 0.0}` |
| `coefficients:` | coefficients of a model | a few values, as `workplace_location: {mode_logsum: 0.4}`, or `model: file.csv`: a CSV beside the scenario file with only the changed rows |
| `inputs:` | an input file | `table: file`, or [the keys of the entry that change](inputs.md#over-another-project), as `persons: {args: {above: 21}}` |
| `skims:` | the skims | a `skims:` block, which replaces the base's whole; or `times:` alone, which [scales some of the base's](#scale-skims) and replaces the project's own `times:` whole |
| `options:` | an option the project has (any other name is an error; what a run keeps, as `save.state`, goes on [the command](https://cg.amarin.dev/stable/cli.html#the-projects-own-options)) | the new value |
| `description:` | nothing | one line saying what the scenario is |

A coefficient is named by its index in brackets, with the alternative last:

```yaml
# scenarios/dearer_driving.yaml
constants:
  costPerMile: 25
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.03
    walk_light_rail_ASC[work/WALK_LRF]: 1.2
```

`*` in the brackets is any key and `a|b` either. For many values, name a CSV beside the scenario file,
`tour_mode_choice: dearer_driving.csv`:

```csv
# scenarios/dearer_driving.csv: the rows that change, nothing else
name,index,value
coef_ivt,work,-0.03
walk_light_rail_ASC,work/WALK_LRF,1.2
```

Both work as [`coefficients:` in project.yaml](changing-a-project.md#changing-a-few-coefficients) does, and go over it. Every step
that reads the model's CSV gets them: a new `coef_ivt` in tour mode choice also changes the logsum that work location takes from it.

Settings are read in this order, each over the one before: `project.yaml`, `local.yaml`, the scenario file, the command's own
flags. A project that `extends:` another can run its parent's scenarios.

[`choicegraph calibrate`](calibration.md) keeps what it finds as a scenario of the calibration's name, to run and compare
like any other. `choicegraph calibrate NAME --accept` makes its rows the project's own and takes the scenario away.

### Scale skims

`times:` reads some of the project's skims times a number. No new skim file is needed:

```yaml
# scenarios/dearer_transit.yaml
description: transit fares 20% up, and bridge tolls 10%
skims:
  times: {"*_FAR": 1.2, "SOV_BTOLL|HOV2_BTOLL": 1.1}
```

- A pattern is a skim's name without its period: `*` is any text and `a|b` either. The number, 0 or more, goes for every
  period and for everything that reads the skim: models, derived columns and steps.
- A pattern that fits no skim is an error, and so are two that fit the same skim. `choicegraph lint . --scenario NAME`
  finds both once the skim store is made.
- A skim that a step of the run writes, such as the car times of a [road assignment](loops.md), cannot be scaled.
- Every cell is scaled, also one that stands for "no path", such as 999.
- Nothing is written to disk, and most skims cost no memory. One that the store keeps as float32 and not as
  [codes](https://cg.amarin.dev/stable/skims.html#design-rules) is copied by each process that reads it: 9 MB a matrix for the MTC region.

`times:` beside `store:` scales the store named there. Beside a list of stores it is the last entry, for the skims of them all:
`skims: [skims.omx, new_line.omx, {times: {"*_FAR": 1.2}}]`. `project.yaml` may hold `times:` too, beside its `store:`; the
scenario's `skims:` then replaces it. `run.json` and the choice log record the numbers.

## Run it

```console
$ choicegraph lint . --scenario dearer_driving
$ choicegraph config . --scenario dearer_driving
$ choicegraph run . --scenario dearer_driving
$ choicegraph status dearer_driving
```

`lint` checks the changes, the coefficients too. Without `--scenario` it does not read the scenarios, and says so with their names. `config` shows every setting with the file it came from. `status`
says which steps an edit to the scenario made stale.

The run is saved to `runs/dearer_driving/`, unless `--name` gives another name. [Its `config/`](run-output.md#the-folder) keeps a copy of the
scenario file and its CSVs, so you can edit the scenario and still read the old run.

In Python, `choicegraph.run(folder, scenario="dearer_driving")` runs it the same way, and
`choicegraph.open(folder, scenario="dearer_driving")` opens the project with the scenario applied, whose `save()` writes to the same folder.

### A file that is not in `scenarios/`

`--scenario` also takes the path of a scenario file, which ends in `.yaml`. So a script can write many scenarios and keep them out
of the project's own:

```console
$ choicegraph run . --scenario studies/made/high_fuel_007.yaml --out studies/runs/007
```

- The path is from the current folder.
- The scenario's name is the file's name without `.yaml` (`high_fuel_007`), and so is the run's without `--name` or `--out`.
- Its coefficient CSVs are beside it, or in a folder under its own. The files that `inputs:` and `skims:` name are found
  as the project's are.
- `run.json` has the path under `scenario_file`: from the project's folder for a file inside it, so the project can be moved, else
  the whole path. `status`, and a run carried on from a checkpoint, read the file there. Once it is gone, `status` reads the copy
  in the run's `config/`.
- `lint`, `config`, `status`, `--seeds` and Python take a path too. A list (`--scenario a,b`) takes names only.

## Compare it with the base

```console
$ choicegraph compare dearer_driving
dearer_driving beside base

                               base  dearer_driving            change
seconds                        74.2            96.1    +21.9 (+29.5%)
peak memory (GB)              0.942           0.971    +0.029 (+3.1%)
loop passes: demand_supply        3               4       +1 (+33.3%)
vehicle distance            497,041         472,057   -24,984 (-5.0%)
vehicle hours                26,416          24,934    -1,483 (-5.6%)
transit boardings            72,719          72,715    -3.97 (-0.01%)
trips in the matrices        23,926          23,928     +2.5 (+0.01%)
person_trips                 24,514          24,511       -3 (-0.01%)
total_vmt                     963.9           935.0     -28.9 (-3.0%)
...

trips_by_mode_count (sum)
  DRIVEALONEFREE                242             231       -11 (-4.5%)
  SHARED2FREE                   152             150        -2 (-1.3%)
  SHARED3FREE                   109             104        -5 (-4.6%)
  WALK                       16,273          16,281       +8 (+0.05%)
  WALK_HVY                       90              94        +4 (+4.4%)
  ...
  and 4 rows that changed less

non_motorized_trip_distance_bins (share)
  0 to 0.25                   14.8%           14.8%         +0.01 pts
  1 to 1.25                   14.9%           14.9%         -0.02 pts
  ...

changes are in percent of the base; those of shares are in points (pts): 12% to 13% is +1.0 pts
one seed each, so a small change may be chance: run them with --seeds 4 to see which are
9 more tables changed, and 4 did not
every table is in runs/dearer_driving/compare
```

The base is the run of the same flow without a scenario (`runs/base`); `--base RUN` names another. `compare` loads no model. It
writes `runs/<scenario>/compare/`:

| file | what it holds |
| --- | --- |
| `summaries/<name>.csv` | every [summary](https://cg.amarin.dev/stable/models/summaries.html) both runs wrote: its group columns, then each value as `<value>_base`, `<value>_scenario` and `<value>_change` |
| `trips.csv` | the total of each trip matrix the runs wrote (`.omx`): `file`, `matrix`, `base`, `scenario`, `change` |
| `roads.csv` | vehicle distance (VMT) and vehicle hours (VHT) by period and over all of them, from the road assignment's `links.parquet` |
| `transit.csv` | transit boardings, passenger hours and passenger distance by period and line type and over all of them, from the [transit assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html#transit-assignment) `transit.parquet` |
| `runs.csv` | each run's time, peak memory, households skipped and loop passes |
| `seeds.csv` | with [several seeds](#is-the-change-real-or-chance): each seed's totals |

The printed table starts with the totals. Then come the summaries that changed most, each with the rows that changed most.
[`--models`](https://cg.amarin.dev/stable/cli.html#compare) adds what every model chose.

- **A table by zone** is counted, not printed, because one zone holds few trips and moves the most by chance.
- **Rows are matched** on the summary's group columns (`by:`, `within:`, `share_of:`, or a histogram's `lo` and `hi`). A group that only
  one run has counts 0 in the other. A share of nobody has no value: when nobody walks in one of the runs, the shares of the walkers
  by hour (`within: [mode]`) are `-` there and in the change, and empty in the CSV. When one run has only numbers as labels and another has text such as `75+` too, a label
  `05` is shown as 5.
- **Vehicle distance** needs `distance:` among the [road assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html) `links:` settings, and is in the unit
  of that column (miles on MTC's roads).
- **Runs with other households or another seed** are refused, because most of the change would be the sample's or the draws'.
  `--anyway` compares them all the same. When the runs differ in an option, a flow or their packages, or the project was edited
  between them, a `note:` line says so.
- **Households that either run [skipped](https://cg.amarin.dev/stable/models/spec.html#utilities)** are left out of both, and the summaries are worked out again without them.
  The trip matrices, road volumes and transit riders stay as the runs wrote them.

### Several scenarios at once

Give the runs with commas between them, and each has a column for its change:


```console
$ choicegraph compare dearer_driving,fast_transit,free_transit
dearer_driving, fast_transit and free_transit beside base

                              base  dearer_driving  fast_transit  free_transit
trips in the matrices       35,716           +0.1%        -0.02%         +0.3%
tours                       18,868           -0.1%        +0.01%         -0.2%
trips                       47,279           -0.2%         -0.1%         -0.7%
person_tours                19,362           -0.1%        +0.01%         -0.2%
person_trips                48,551           -0.2%         -0.1%         -0.8%
total_vmt                  244,186           -7.8%         -0.9%         -5.6%
vmt_per_capita                18.7           -7.8%         -0.9%         -5.6%
tours_per_household_count     3.87           -0.1%        +0.01%         -0.2%
trips_per_household_count     9.71           -0.2%         -0.1%         -0.8%

trip_mode_choice (share): 47,279 trips by trip_mode
  AUTO                       73.4%        -1.8 pts      -0.4 pts      -3.2 pts
    DRIVEALONEFREE           39.9%        -0.8 pts      -0.3 pts      -2.2 pts
  NONMOTORIZED               12.4%        +0.7 pts     -0.03 pts      -1.0 pts
    WALK                     11.1%        +0.6 pts     -0.03 pts      -0.7 pts
  TRANSIT                     8.6%        +0.7 pts      +0.4 pts      +4.4 pts
    WALK_HVY                  0.9%        +0.1 pts     +0.04 pts      +0.9 pts
    WALK_LOC                  4.0%        +0.3 pts      +0.1 pts      +1.9 pts
  RIDEHAIL                    5.6%        +0.4 pts     -0.05 pts      -0.2 pts
  and 16 alternatives that changed less
```

The other models and summaries follow, and every alternative is in `runs/<scenario>/compare/models/<model>.csv`. Households that
any of the runs skipped are left out of all of them. A run that can't stand beside the base is named with the reason, and the
command then ends with 1.

`--segment low_income` compares the runs for a [part of the population](segments.md). The
[Results screen](ui-results.md#compare) of the browser app draws the same numbers.

## Is the change real, or chance?

One run is one set of random draws, and a small change, such as walking up 0.1%, may be only those draws. Run the base
and the scenario with several seeds, and `compare` gives the range each change lies in:

```console
$ choicegraph run . --seeds 5
$ choicegraph run . --scenario dearer_driving --seeds 5
$ choicegraph compare dearer_driving
```

The runs are saved to `runs/base/seed_0` to `seed_4`, and the same under `runs/dearer_driving/`.

Here are 200 households (`--sample 200`) over 4 seeds, in runs named `base_200` and `dearer_200`:

```console
$ choicegraph compare dearer_200 --base base_200
dearer_200 beside base_200

                           base_200  dearer_200           change               range
tours_count                   770.5       768.8    -1.75 (-0.2%)      -0.7% to +0.3% ?
trips_count                   1,900       1,892     -7.5 (-0.4%)     -0.8% to -0.02%  
person_tours                  792.5         791     -1.5 (-0.2%)      -0.8% to +0.4% ?
person_trips                  1,954       1,946     -7.5 (-0.4%)     -0.8% to -0.02%  
total_vmt                     9,683       9,027   -656.3 (-6.8%)     -10.9% to -2.7%  
vmt_per_capita                 18.1        16.8    -1.23 (-6.8%)     -11.0% to -2.6%  
tours_per_household_count      3.96        3.96  -0.0075 (-0.2%)      -0.8% to +0.4% ?
trips_per_household_count      9.77        9.73  -0.0375 (-0.4%)     -0.8% to -0.02%  

trips_by_mode_count (sum)
  BIKE                         21.5          26    +4.5 (+20.9%)     +6.8% to +35.1%  
  DRIVEALONEFREE              736.8         714    -22.8 (-3.1%)      -4.1% to -2.0%  
  DRIVE_LRF                       8           8                0    -36.3% to +36.3% ?
  SHARED2FREE                 342.5       348.8    +6.25 (+1.8%)      +1.0% to +2.6%  
  SHARED3FREE                 291.8       279.2    -12.5 (-4.3%)     -10.4% to +1.8% ?
  TNC_SHARED                     35        37.2    +2.25 (+6.4%)     -9.9% to +22.8% ?
  WALK                        242.5       246.5       +4 (+1.6%)      -1.0% to +4.3% ?
  WALK_LOC                     78.5        85.5       +7 (+8.9%)     +5.2% to +12.6%  
  and 12 rows that changed less

means over 4 seeds; ? marks a change that may be chance: the range that holds it 95 times in 100 has
  0 in it
```

That is enough to say that dearer driving cuts driving: the range of `total_vmt` stays below zero. It says nothing sure of
the lines with a `?`. More households, or more seeds, narrow the range.

Seed 3 of the scenario is paired with seed 3 of the base. The change is the mean over the pairs, and the range is that mean plus or
minus Student's t times the standard error of the pairs' changes. It needs 3 seeds or more. In the CSVs each `<value>_change` then
has `<value>_low` and `<value>_high` beside it.

`--seeds N` runs the project's `seed:` and the ones after it; `--seed K` sets the first, or the seed of one run. A
sampled run draws its households again with each seed, so the range covers the sample too. `Project.load("runs/base/seed_3")` opens
the run of one seed, and `compare dearer_driving/seed_3` compares one pair.

## Why a change is the scenario's

Each random draw depends on the seed, the step, the chooser and the alternative, not on the order in which choosers are run. So a
chooser whose utilities did not change makes the same choice in both runs, and a difference between the runs is the scenario's
doing.

So a scenario can't change these keys (`choicegraph lint` names the one it finds):

- `seed:` and `method:`, which set the draws.
- `run:`, steps and specs, which set what is drawn.
- `sample:`, the households a run uses.

## Memory and time

Several scenarios, or several seeds, run at the same time when they fit in memory:

```console
$ choicegraph run . --scenario dearer_driving,free_transit --seeds 5 --memory 24
```

1. One run's memory is estimated. If two or more fit `--memory`, as many start as fit, sharing the cores evenly.
2. When the first run ends, the memory it really took replaces the estimate, and the next runs start to fit that.
3. If two don't fit, the runs go one after another, each with all the memory and every core.

Without `--memory` the budget is [the memory available](workers-memory-chunks.md#which-option-when) when the command starts. A tenth of the
budget stays spare. Runs at once share the skims in memory. `--at-once N` sets the number yourself, and `--at-once 1` runs them in
turn. Each run divides its households [for its share of the cores](workers-memory-chunks.md#what-a-run-picks). A run given `--blocks` or `--workers` has the machine to itself. Four seeds of a 200-household city took 19 seconds at once on
4 cores, and 53 seconds in turn.

Runs that go one after another each draw their [screen](https://cg.amarin.dev/stable/cli.html#run); of runs at the same time you see a line when each starts and
ends, and the rest is in each run's `run.log`. A run that fails is reported and the others still run. A misspelt scenario stops
them all before any runs.

### Starting from the base run

A scenario starts from what `runs/base` found, when that run finished with the same seed, flow, packages, mode and options. The first lines of
the run say so:

```text
loop: starts from the final road times of runs/base (its skim version 4); --cold starts from the project's skims
shadow prices: start from those of runs/base; --cold starts afresh
```

**A [loop](loops.md)** between demand and supply starts from the base's final road times, which saves passes when the scenario leaves
the roads much as they were. On `examples/mtc_small` (5,000 households) the base takes 3 passes and a scenario that changes nothing 2.
`dearer_driving` takes 4 with or without this start, as the example has only about 350 car trips and a handful of them can add a pass.
The two `dearer_driving` runs ended 1.3% apart in vehicle hours.

- Only the loop starts there. The steps before it read the skims that the base's read.
- The run's folder gets the road times as links (copies where the disk cannot link), so the base can be run again later.
- A scenario whose `skims:` names another store starts from that store's times; with `times:` alone it starts from the base's.

**[Shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html#results-and-saved-prices)** start from the base's, with or without a loop. A zone whose target changed,
because the scenario moves jobs or school places, starts afresh. So does every zone with the `simulation` method. A model that
the scenario leaves alone fits in its first round and makes the base's choices.

Without a base to start from, the run says why and starts cold, as the base did. `--cold` does so anyway. `--base RUN` names another
base run, by its name or its folder:

```console
$ choicegraph run . --name base_2000 --option households=2000
$ choicegraph run . --scenario dearer_driving --option households=2000 --base base_2000
```

That run must fit as `runs/base` would: one that ran a scenario itself, or with other options, is no base. `compare` then puts the scenario beside
it unless you give another. `run.json` names what the run started from (`base_run`, `warm_start`, `warm_prices`). A run
[carried on from a checkpoint](https://cg.amarin.dev/stable/models/call.html#carrying-on-from-a-checkpoint) starts as the checkpoint's run did, and warns
when it cannot, because the base was run again since or is gone.

## Many runs of uncertain numbers

To see how far results move when costs, fares or coefficients are uncertain, write a [study](studies.md): one file with the
ranges and one command that makes all the runs.

## Scenario or `extends:`

| Use | When |
| --- | --- |
| a scenario | the same model with other numbers or other data: a cost, a fare, a coefficient, a land use file, a skim set |
| a project that `extends:` the base | another model: other steps, specs or packages, or a calibration that becomes the new base |

A scenario of a scenario is a project that `extends:` the base and holds its own `scenarios/`.
