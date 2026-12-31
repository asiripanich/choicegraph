<!-- Copied from docs/scenarios.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Scenarios

**A scenario is the project run with a few things changed.** You write only the changes, in one small file under `scenarios/`,
run it beside the base run, and `choicegraph compare` shows what moved.


Both runs have the same seed and the same households, so they differ [only by what the scenario changes](#why-a-change-is-the-scenario-s).
A [future year](future-years.md) is a scenario too, with its own people, land use and roads, and the policies of that year start from it.

[Segments](segments.md), [studies](studies.md) and [a search](find-a-value.md) answer other questions:

| | The question | You write | New runs |
| --- | --- | --- | --- |
| **Scenario** | What happens if fuel costs more? | `scenarios/NAME.yaml`: what changes | one for each scenario |
| **Segment** | Who gains and who loses? | `segments.yaml`: a part of the population | none, it counts runs you have |
| **Study** | How sure is that result? | `studies/NAME.yaml`: how uncertain the numbers are | many, each with other numbers |
| **Goal seek** | What must fuel cost, for 5% fewer car trips? | one line: [`choicegraph find`](find-a-value.md) | 4 to 10, one after another |

**Coming from ActivitySim:** there, a scenario is usually a copy of the configs folder with a few files changed.
Here it is one small file.


[The app](https://cg.amarin.dev/stable/ui-scenarios.html) shows every scenario side by side, and writes these files as you type.

## Write one

`examples/mtc/loop/scenarios/dearer_driving.yaml` makes driving dearer:

```yaml
# scenarios/dearer_driving.yaml
description: driving costs 25 cents a mile instead of 18.29
constants:
  costPerMile: 25
```

A scenario file holds any of these keys, and only what it changes:

| Key | What it changes | How |
| --- | --- | --- |
| `extends:` | what this scenario starts from: another one, and not the project | its name, as [`extends: 2050`](future-years.md). The file then holds only what differs from that one |
| `constants:` | a constant of `constants.yaml` (`c.costPerMile`) | the new value; a table may give only the keys it changes, as `fare_factor: {bus: 0.0}` |
| `coefficients:` | coefficients of a model | a few values, as `workplace_location: {mode_logsum: 0.4}`, or `model: file.csv`: a CSV beside the scenario file with only the changed rows |
| `specs:` | terms, nests and attributes of a model | a folder beside the scenario file with [the scenario's own copy of the spec](other-terms.md) |
| `inputs:` | an input file | `table: file`, or [the keys of the entry that change](inputs.md#over-another-project), as `persons: {args: {above: 21}}` |
| `skims:` | the skims | a `skims:` block, which replaces the base's whole; or `times:` alone, which [scales some of the base's](#scale-skims) |
| `options:` | an option the project has (any other name is an error; what a run keeps, as `save.state`, goes on [the command](https://cg.amarin.dev/stable/cli.html#the-projects-own-options)) | the new value |
| `groups:` | skims and constants for [one group of people](one-group.md) | as `over_65: {constants: {costPerMile: 9}}` |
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

<details>
<summary><code>times:</code> beside stores, and in both files</summary>

`times:` beside `store:` scales the store named there. Beside a list of stores it is the last entry, for the skims of them all:
`skims: [skims.omx, new_line.omx, {times: {"*_FAR": 1.2}}]`. `project.yaml` may hold `times:` too, beside its `store:`. A skim that both
scale takes the scenario's number, and a scenario that names its own skims leaves the project's `times:` out. `run.json` and the choice log record the numbers.

</details>

## Run it

```console
$ choicegraph lint . --scenario dearer_driving
$ choicegraph config . --scenario dearer_driving
$ choicegraph run . --scenario dearer_driving
$ choicegraph status dearer_driving
```

In [the app](ui-run.md#start-a-run), tick the project as it is and your scenarios on the Run tab: they go one after the other, and one click compares them.

`lint` checks the changes, the coefficients too. Without `--scenario` it checks only that each scenario's file can be read, and names them. `config` shows every setting with the file
it came from. `status` says which steps an edit to the scenario made stale.

The run is saved to `runs/dearer_driving/`, unless `--name` gives another name. [Its `config/`](run-output.md#the-folder) keeps a copy of the
scenario file, its CSVs and its specs, so you can edit the scenario and still read the old run.

In Python, `choicegraph.run(folder, scenario="dearer_driving")` runs it the same way, and
`choicegraph.open(folder, scenario="dearer_driving")` opens the project with the scenario applied, whose `save()` writes to the same folder.


`--scenario` also takes the path of a scenario file, which ends in `.yaml`. So a script can write many scenarios and keep them out of the project's own.

<details>
<summary>A file that is not in <code>scenarios/</code></summary>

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

</details>

## Compare it with the base

```console
$ choicegraph compare dearer_driving
dearer_driving beside base

                              base  dearer_driving           change               range
seconds                       16.1            18.4    +2.3 (+14.3%)                   -  
peak memory (GB)             0.474           0.468   -0.006 (-1.3%)                   -  
trips in the matrices       35,716          35,754    +37.8 (+0.1%)                   - *
tours                       18,868          18,855      -13 (-0.1%)      -0.2% to +0.1% ?
trips                       47,279          47,192      -87 (-0.2%)     -0.3% to -0.04%  
person_tours                19,362          19,352      -10 (-0.1%)      -0.2% to +0.1% ?
person_trips                48,551          48,467      -84 (-0.2%)     -0.3% to -0.03%  
total_vmt                  244,186         225,189  -18,997 (-7.8%)      -8.7% to -6.9%  
vmt_per_capita                18.7            17.2    -1.45 (-7.8%)      -8.7% to -6.9%  
tours_per_household_count     3.87            3.87   -0.002 (-0.1%)      -0.2% to +0.1% ?
trips_per_household_count     9.71            9.69  -0.0168 (-0.2%)     -0.3% to -0.03%  

trips_by_mode_count (sum)
  BIKE                         639             698      +59 (+9.2%)     -1.2% to +19.7% ?
  DRIVEALONEFREE            18,852          18,433     -419 (-2.2%)      -2.7% to -1.7%  
  SHARED2FREE                8,881           8,595     -286 (-3.2%)      -4.3% to -2.2%  
  SHARED3FREE                7,803           7,591     -212 (-2.7%)      -4.2% to -1.2%  
  TNC_SHARED                   801             874      +73 (+9.1%)     +5.1% to +13.1%  
  TNC_SINGLE                 1,850           1,933      +83 (+4.5%)      +1.2% to +7.8%  
  WALK                       5,321           5,593     +272 (+5.1%)      +3.5% to +6.7%  
  WALK_LOC                   1,914           2,050     +136 (+7.1%)     +3.9% to +10.3%  
  and 12 rows that changed less
```

**Every change has [the range that chance leaves it](#is-the-change-real-or-chance).** A `?` marks a change that may be chance.

The base is the run of the same flow without a scenario (`runs/base`), or of the scenario that this one [starts from](future-years.md#run-and-compare).
`--base RUN` names another. `compare` loads no model. It writes `runs/<scenario>/compare/`:

| file | what it holds |
| --- | --- |
| `summaries/<name>.csv` | every [summary](https://cg.amarin.dev/stable/models/summaries.html) both runs wrote: its group columns, then each value as `<value>_base`, `<value>_scenario` and `<value>_change`, and its range as `<value>_low` and `<value>_high` |
| `trips.csv` | the total of each trip matrix the runs wrote (`.omx`): `file`, `matrix`, `base`, `scenario`, `change` |
| `roads.csv` | vehicle distance (VMT) and vehicle hours (VHT) by period and over all of them, from the road assignment's `links.parquet` |
| `transit.csv` | transit boardings, passenger hours and passenger distance by period and line type and over all of them, from the [transit assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html#transit-assignment) `transit.parquet` |
| `runs.csv` | each run's time, peak memory, households skipped and loop passes |
| `seeds.csv` | with [several seeds](how-sure.md#when-to-run-several-seeds): each seed's totals |
| `compare.json` | the runs, and `ranges`: what the ranges are worked out from, what they hold, and which numbers have none, with the command that gives them one |

The printed table starts with the totals. Then come the summaries that changed most, each with the rows that changed most.
[`--models`](https://cg.amarin.dev/stable/cli.html#compare) adds what every model chose. A loop's run also has its vehicle distance and hours, its transit riders and its passes.

- **A table by zone** is counted, not printed, because one zone holds few trips and moves the most by chance.
- **Rows are matched** on the summary's group columns (`by:`, `within:`, `share_of:`, or a histogram's `lo` and `hi`). A group that only
  one run has counts 0 in the other. A share of nobody has no value: when nobody walks in one of the runs, the shares of the walkers
  by hour (`within: [mode]`) are `-` there and in the change, and empty in the CSV. When one run has only numbers as labels and another has text such as `75+` too, a label
  `05` is shown as 5.
- **Vehicle distance** needs `distance:` among the [road assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html) `links:` settings, and is in the unit
  of that column (miles on MTC's roads).
- **[Another year](future-years.md#run-and-compare) has other households**, and a note says how many. Totals hold that difference; shares, and numbers per household or
  person, do not.
- **Runs of another sample or another seed** are refused, because most of the change would be the sample's or the draws'.
  `--anyway` compares them all the same. When the runs differ in an option, a flow or their packages, or the project was edited
  between them, a `note:` line says so.
- **Households that either run [skipped](https://cg.amarin.dev/stable/models/spec.html#utilities)** are left out of both, and the summaries are worked out again without them.
  The trip matrices, road volumes and transit riders stay as the runs wrote them.

### Several scenarios at once

Give the runs with commas between them, and each has a column for its change from its base:


```console
$ choicegraph compare dearer_driving,fast_transit,free_transit
dearer_driving, fast_transit and free_transit beside base

                              base  dearer_driving      fast_transit      free_transit
trips in the matrices       35,716           +0.1% *          -0.02% *           +0.3% *
tours                       18,868      -0.1% ±0.1 ?     +0.01% ±0.1 ?      -0.2% ±0.2 ?
trips                       47,279      -0.2% ±0.1        -0.1% ±0.1        -0.7% ±0.2  
person_tours                19,362      -0.1% ±0.1 ?     +0.01% ±0.1 ?      -0.2% ±0.2  
person_trips                48,551      -0.2% ±0.1        -0.1% ±0.1        -0.8% ±0.2  
total_vmt                  244,186      -7.8% ±0.9        -0.9% ±0.4        -5.6% ±0.9  
vmt_per_capita                18.7      -7.8% ±0.9        -0.9% ±0.4        -5.6% ±0.9  
tours_per_household_count     3.87      -0.1% ±0.1 ?     +0.01% ±0.1 ?      -0.2% ±0.2  
trips_per_household_count     9.71      -0.2% ±0.1        -0.1% ±0.1        -0.8% ±0.2  

trip_mode_choice (share): 47,279 trips by trip_mode
  AUTO                       73.4%   -1.8 ±0.3 pts     -0.4 ±0.2 pts     -3.2 ±0.4 pts  
    DRIVEALONEFREE           39.9%   -0.8 ±0.2 pts     -0.3 ±0.1 pts     -2.2 ±0.3 pts  
  NONMOTORIZED               12.4%   +0.7 ±0.2 pts    -0.03 ±0.1 pts ?   -1.0 ±0.3 pts  
    WALK                     11.1%   +0.6 ±0.2 pts    -0.03 ±0.1 pts ?   -0.7 ±0.2 pts  
  TRANSIT                     8.6%   +0.7 ±0.2 pts     +0.4 ±0.1 pts     +4.4 ±0.4 pts  
    WALK_HVY                  0.9%   +0.1 ±0.1 pts    +0.04 ±0.1 pts ?   +0.9 ±0.2 pts  
    WALK_LOC                  4.0%   +0.3 ±0.1 pts     +0.1 ±0.1 pts     +1.9 ±0.3 pts  
  RIDEHAIL                    5.6%   +0.4 ±0.1 pts    -0.05 ±0.1 pts ?   -0.2 ±0.1 pts  
  and 16 alternatives that changed less
```

The other models and summaries follow, and every alternative is in `runs/<scenario>/compare/models/<model>.csv`. Households that
any of the runs skipped are left out of all of them. A run that can't stand beside the base is named with the reason, and the
command then ends with 1.

For one scenario, `--parts` says [the effect of each change](https://cg.amarin.dev/stable/what-did-what.html).

`--segment low_income` compares the runs for a [part of the population](segments.md). The
[Results screen](ui-results.md#compare) draws the same numbers. `--benefits` says [who gains](who-gains.md), in dollars and minutes.

## Is the change real, or chance?

One run is one set of random draws, and a small change, such as tours down 0.1%, may be only those draws. So `compare` gives each change a range. It holds
the average change of many runs, with other random numbers and other households like these, [95 times in 100](how-sure.md#how-to-read-it). A change with 0 in its range is marked `?`.

**One run of each side is enough.** `compare` sees how differently the households changed, and works the range out from that:


- **Few households give wide ranges.** For a narrower one, run more of them.
- **A number marked `*` has no range**, such as traffic on the roads. The households alone can't tell it: run both sides
  [with several seeds](how-sure.md#when-to-run-several-seeds).
- **It is the range of chance alone.** How sure the coefficients and the inputs are is [another question](how-sure.md), and `choicegraph study` answers it.

## Why a change is the scenario's

Each random draw depends on the seed, the step, the chooser and the alternative, not on the order in which choosers are run. So a
chooser whose utilities did not change makes the same choice in both runs, and a difference between the runs is the scenario's
doing.

So a scenario can't change these keys (`choicegraph lint` names the one it finds):

- `seed:` and `method:`, which set the draws.
- `run:` and steps, which set what is drawn.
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

Runs one after another each draw their [screen](https://cg.amarin.dev/stable/cli.html#run); of runs at the same time you see a line when each starts and
ends, and the rest is in each run's `run.log`. A run that fails is reported and the others still run. A misspelt name stops
all of them.


### Starting from another run

A scenario's run starts from what an earlier run found: that of the scenario it [starts from](future-years.md), else `runs/base`. The earlier run must have
finished with the same seed, flow, packages, mode and options. The first lines say which it is:

```text
loop: starts from the final road times of runs/base (its skim version 4); --cold starts from the project's skims
shadow prices: start from those of runs/base; --cold starts afresh
```

**A [loop](loops.md)** between demand and supply starts from the base's final road times, which saves passes when the scenario leaves
the roads much as they were. On `examples/mtc/loop` (5,000 households) the base takes 3 passes and a scenario that changes nothing 2.
`dearer_driving` takes 4 with or without this start, as a handful of its about 350 car trips can add a pass.
The two `dearer_driving` runs ended 1.3% apart in vehicle hours.

- Only the loop starts there. The steps before it read the skims that the base's read.
- The run's folder gets the road times as links (copies where the disk cannot link), so the base can be run again later.
- A scenario whose `skims:` names another store starts from that store's times; with `times:` alone it starts from the base's.

**[Shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html#results-and-saved-prices)** start from the base's, with or without a loop. A zone whose target changed,
because the scenario moves jobs or school places, starts afresh. So does every zone with the `simulation` method. A model that
the scenario leaves alone fits in its first round and makes the base's choices.

Without a base to start from, the run says why and starts cold, as the base did. `--cold` does so anyway. `--base RUN` names another
base run, by name or folder:

```console
$ choicegraph run . --name base_2000 --option households=2000
$ choicegraph run . --scenario dearer_driving --option households=2000 --base base_2000
```

That run must fit as `runs/base` would: one with other options, or of a scenario that this one does not start from, is no base. `compare` then puts the
scenario beside it unless you give another. `run.json` names what the run started from (`base_run`, `warm_start`, `warm_prices`). A run
[carried on from a checkpoint](https://cg.amarin.dev/stable/models/call.html#carrying-on-from-a-checkpoint) starts as the checkpoint's run did, and warns
when it cannot, because the base was run again since or is gone.


## Scenario or a project of its own

`extends:` in `project.yaml` makes [a project](changing-a-project.md#extending-another-project) that starts from another one.

| Use | When |
| --- | --- |
| a scenario | the same model with other numbers or other data: a cost, a fare, a coefficient, a skim set, a [future year](future-years.md) |
| [the scenario made the project](new-base.md) | the new base for all others: a later year, or a better calibration |
| [a scenario with `specs:`](other-terms.md) | the same steps with other terms in a model or two |
| a project that `extends:` the base | another model: other steps or packages |

