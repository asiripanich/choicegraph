<!-- Copied from docs/scenarios.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Scenarios

A scenario is the project run with a few things changed. You write only the changes, in one small file
under `scenarios/`, and run it beside the base run:


The two runs use the same seed and the same households, so they differ only by what the scenario changes.

Scenarios, [segments](segments.md) and [studies](studies.md) answer three different questions about the future:

| | The question | You write | New runs |
| --- | --- | --- | --- |
| **Scenario** | What happens if fuel costs more? | `scenarios/NAME.yaml`: what changes | one for each scenario |
| **Segment** | Who gains and who loses? | `segments.yaml`: a part of the population | none, it counts runs you have |
| **Study** | How sure is that result? | `studies/NAME.yaml`: how uncertain the numbers are | many, each with other numbers |

**Coming from ActivitySim:** there, a scenario is usually a copy of the configs folder with a few files changed.
Here it is one file with only the changes, and `choicegraph compare` puts its results beside the base run's.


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
| `options:` | an option the project has (any other name is an error) | the new value |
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

Both change the model's CSV itself, so every step that reads it gets them: with a new `coef_ivt` in tour mode
choice, the logsum that work location takes from tour mode choice changes too. They go over what `coefficients:` in
project.yaml changes, which [works the same way](packages.md#changing-a-few-coefficients).

[`choicegraph calibrate`](calibration.md) keeps what it finds as a scenario of the calibration's name. Run and compare it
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
- A skim that a step of the run writes, such as the car times of a [road assignment](loops.md), cannot be scaled:
  the step would write over it.
- Every cell is scaled, also one that stands for "no path", such as 999.
- The store stays the project's, so nothing is written to disk and runs at once still share it. A skim that the store keeps
  as [codes](https://cg.amarin.dev/stable/skims.html#design-rules), as it does most, costs no memory. One it keeps as float32 is copied by each process that
  reads it, 4 bytes a cell: 9 MB a matrix for the MTC region.

`times:` beside `store:` scales the store named there. Beside a list of stores it is the last entry, for the skims of them all:
`skims: [skims.omx, new_line.omx, {times: {"*_FAR": 1.2}}]`. `project.yaml` may hold it too, beside its `store:`; the
scenario's `skims:` then replaces it. `run.json` and the choice log keep the numbers beside the store's digest, so a scaled run is
never taken for one that is not.

Settings are read in this order, each over the one before: `project.yaml`, `local.yaml`, the scenario file,
the command's own flags. A project that `extends:` another can run its parent's scenarios.

## Run it

```console
$ choicegraph lint . --scenario dearer_driving
$ choicegraph config . --scenario dearer_driving
$ choicegraph run . --scenario dearer_driving
$ choicegraph status dearer_driving
```

`lint` checks the changes, the coefficients too. `config` shows every setting with the file it came from. `status`
says which steps an edit to the scenario made stale.

The run is saved to `runs/<scenario>/` unless `--name` gives another name. Its `run.json` names the scenario,
`choicegraph list` shows it in the scenario column, and its `config/` keeps a copy of the scenario file and its
CSVs, so the run reads back with the changes that made it. A step is stale when a scenario's coefficients for
it change, as when its own CSV changes.

In Python, `choicegraph.run(folder, scenario="dearer_driving")` runs it the same way, and
`choicegraph.open(folder, scenario="dearer_driving")` opens the project with the scenario applied, whose `save()` writes `runs/dearer_driving`, as the command does.

### A file that is not in `scenarios/`

`--scenario` also takes the path of a scenario file, which ends in `.yaml`. A script that writes many scenarios can
keep them out of the project's own:

```console
$ choicegraph run . --scenario studies/made/high_fuel_007.yaml --out studies/runs/007
```

- The path is from the current folder, as any path on the command line, and messages name it as you gave it.
- The scenario's name is the file's name without `.yaml` (`high_fuel_007`), and so is the run's when `--name` and
  `--out` are left out.
- Its coefficient CSVs are beside it, or in a folder under its own. The files that `inputs:` and `skims:` name are found
  as the project's are.
- `run.json` has the name under `scenario` and the path under `scenario_file`: from the project's folder for a file inside it,
  so the project can be moved, else the whole path. `status`, and a run carried on from a checkpoint, read the file there.
  Once it is gone, `status` reads the copy in the run's `config/`.
- `lint`, `config`, `status`, `--seeds` and `choicegraph.run` and `open` in Python take a path too. A list (`--scenario a,b`)
  takes names only.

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

`compare` reads two saved runs and loads no model. The base is the run of the scenario's flow without a scenario
(`runs/base`); `--base RUN` names another. It writes `runs/<scenario>/compare/`:

| file | what it holds |
| --- | --- |
| `summaries/<name>.csv` | every [summary](https://cg.amarin.dev/stable/models/summaries.html) both runs wrote: its group columns, then each value as `<value>_base`, `<value>_scenario` and `<value>_change` |
| `trips.csv` | the total of each trip matrix the runs wrote (`.omx`): `file`, `matrix`, `base`, `scenario`, `change` |
| `roads.csv` | vehicle distance (VMT) and vehicle hours (VHT) by period and over all of them, from the road assignment's `links.parquet` |
| `transit.csv` | transit boardings, passenger hours and passenger distance by period and line type and over all of them, from the [transit assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html#transit-assignment) `transit.parquet` |
| `runs.csv` | each run's time, peak memory, households skipped and loop passes |
| `seeds.csv` | with [several seeds](#is-the-change-real-or-chance): each seed's totals |

The printed table starts with the totals: what each run cost, the roads, the transit lines, the trips, and each
summary of one row. Then come the summaries that changed most, each with the rows that changed most. A share changes in
points: from 12% to 13% is `+1.0 pts`. A table by zone is counted, not printed, because
one zone holds few trips and moves the most by chance. `--models` adds what every model chose. A summary's rows are matched on its
group columns (`by:`, `within:`, `share_of:`, or a histogram's `lo` and `hi`); a group only one run has counts 0
in the other. When one run has only numbers as labels and another has text such as `75+` too, a label `05` is shown
as 5. Vehicle distance needs `distance:` among the [road assignment's](https://cg.amarin.dev/stable/extensions/aequilibrae.html)
`links:` settings; it is in the unit of that column (miles on MTC's roads).

`compare` stops when the runs drew different households or ran with different seeds, because most of the change
would then be the sample's or the random draws', not the scenario's. `--anyway` compares them all the same. When the runs differ in an option, a flow or their packages, or the
project was edited between them, `compare` goes on and says so in a `note:` line.

Households that either run [skipped](https://cg.amarin.dev/stable/models/spec.html#utilities) (`skip_failed_households`) are left out of both: each run is loaded again without them and
its summaries are worked out afresh, so a skipped household is not counted as a change. The trip matrices, the
road volumes and the transit riders stay as the runs wrote them.

### Several scenarios at once

Give the runs with commas between them, and each has a column for its change. Dearer driving, faster trains and free transit, side by
side:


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

The other models and summaries follow. The models are here too, with every alternative in
`runs/<scenario>/compare/models/<model>.csv` beside the files above. Households that any of the runs skipped are left out of all of
them. A run that can't stand beside the base is named with the reason, and the command then ends with 1.

`--segment low_income` compares the runs for a part of the population: see [Segments](segments.md). The
[Compare screen](ui.md#compare) of the browser app draws the same numbers.

## Is the change real, or chance?

One run is one set of random draws. A small change, such as walking up 0.1%, may be only those draws. Run the base
and the scenario with several seeds, and `compare` gives the range each change lies in:

```console
$ choicegraph run . --seeds 5
$ choicegraph run . --scenario dearer_driving --seeds 5
$ choicegraph compare dearer_driving
```

The runs are saved to `runs/base/seed_0` to `seed_4`, and the same under `runs/dearer_driving/`.

Of what the example above prints with 200 households instead of 5,000 (`--sample 200`), over 4 seeds, the runs named `base_200` and
`dearer_200`:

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

200 households are enough to say that dearer driving cuts driving: the range of `total_vmt` stays below zero. They are too
few to say what becomes of shared ride hailing or of walking, whose lines have a `?`. More households, or more seeds, narrow the range.

Seed 3 of the scenario is paired with seed 3 of the base, so each pair differs only by what the scenario changes.
The change is the mean over the pairs, and the range is that mean plus or minus Student's t times the standard error
of the pairs' changes. It needs 3 seeds or more. In the CSVs each `<value>_change` then has `<value>_low` and
`<value>_high` beside it, and `seeds.csv` has the totals of every seed.

`--seeds N` runs the project's `seed:` and the ones after it; `--seed K` sets the first, or the seed of one run. A
sampled run draws its households again with each seed, so the range covers the sample too. Each seed is an
ordinary run folder: `Project.load("runs/base/seed_3")` opens one, and `compare dearer_driving/seed_3` compares one
pair.

## Why a change is the scenario's

Each random draw belongs to one chooser, one step and one alternative: it depends on the seed, the step, the
chooser and the alternative, not on the order in which choosers are run. A scenario keeps the base's seed, so a
chooser whose utilities did not change draws the same numbers and makes the same choice in both runs. A difference
between the runs is then the scenario's doing and not the noise of another draw.

That is why a scenario can't change what would change the draws or the households:

- `seed:` and `method:`, which set the draws.
- `run:`, steps and specs, which set what is drawn.
- `sample:`, the households a run uses.

`choicegraph lint` names the key and says why.

## Memory and time

Several scenarios, or several seeds, run at the same time when they fit in memory:

```console
$ choicegraph run . --scenario dearer_driving,free_transit --seeds 5 --memory 24
```

1. One run's memory is estimated. If two or more fit `--memory`, as many start as fit, sharing the cores evenly.
2. When the first run ends, the memory it really took replaces the estimate, and the next runs start to fit that.
3. If two don't fit, the runs go one after another, each with all the memory and every core.

Without `--memory` the budget is the memory available when the command starts, less 10% of the machine's. A tenth of
the budget stays spare. Runs at once map the same skim files, so the skims are in memory once. `--at-once N` sets the
number yourself, and `--at-once 1` runs them in turn. A run given `--blocks` or `--workers` has the machine to itself.
Four seeds of a 200-household city took 19 seconds at once on 4 cores, and 53 seconds in turn.

Each run is a process of its own and keeps what it prints in `run.log` in its folder. Runs that go one after another
each draw their [screen](https://cg.amarin.dev/stable/cli.html#run) on a terminal; of runs at the same time you see a line when each starts and ends. A run that fails is reported
and the others still run. A misspelt scenario stops them all before any runs.

A [loop](loops.md) between demand and supply costs the most. A scenario's loop starts from the base run's final
road times, which fit its demand better than the project's own skims do. Passes on `examples/mtc_small` (5,000
households), measured on 2026-12-26:

| run | the loop starts from | passes |
| --- | --- | --- |
| the base | the project's skims | 3 |
| a scenario that changes nothing | the base run's final road times | 2 |
| `--scenario dearer_driving` | the base run's final road times | 4 |
| `--scenario dearer_driving --cold` | the project's skims | 4 |

So a warm start helps when the scenario leaves the roads much as they were. This example has only about 350 car
trips and the loop stops when under 1% of them move, so a handful of trips can add a pass. The two
`dearer_driving` runs ended 1.3% apart in vehicle hours.

When `runs/base` finished with the same seed, flow, packages, mode and options, the scenario's loop starts from its
newest skim version, and the run says so on its first lines:

```text
loop: starts from the final road times of runs/base (its skim version 4); --cold starts from the project's skims
```

Only the loop starts there: the steps before the loop read the skims the base's read, so the warm start changes
none of their choices. The scenario's own run folder gets the version's files as links (copies where the disk cannot link), so
the base can be run again later, and `run.json` names it under `warm_start`. A scenario whose `skims:` names another store
starts from that store's times instead; with `times:` alone it starts from the base's. Without a base to start from the run says why and starts cold. `--cold`
starts cold anyway, as the base did. A run [carried on from a checkpoint](https://cg.amarin.dev/stable/models/call.html#carrying-on-from-a-checkpoint)
starts as the checkpoint's run did, and warns when it cannot, because the base was run again since or is gone.

`--base RUN` names another base run to start from, by its name or its folder. The scenario must fit that run as it would
fit `runs/base`: one that ran a scenario itself, or with other options, is no base, and the run says so and starts cold.

```console
$ choicegraph run . --name base_2000 --option households=2000
$ choicegraph run . --scenario dearer_driving --option households=2000 --base base_2000
```

`run.json` keeps the name under `base_run`. A run carried on from a checkpoint uses the same one, and `compare` puts
the scenario beside it unless you give another.

Shadow prices start from the base run's too, with or without a loop. Each model with
[shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html) starts from the prices the base saved, zone by zone where the zone's target
is the same in the scenario; a zone whose target changed, because the scenario moves jobs or school places, starts
afresh. A model the scenario leaves alone fits in its first round and makes the base's choices. The run says so on its
first lines, and `run.json` names the folder under `warm_prices`:

```text
shadow prices: start from those of runs/base; --cold starts afresh
```

## Many runs of uncertain numbers

To see how far results move when costs, fares or coefficients are uncertain, write a [study](studies.md) rather than many
scenarios: one file with the ranges and one command that makes all the runs.

## Scenario or `extends:`

| Use | When |
| --- | --- |
| a scenario | the same model with other numbers or other data: a cost, a fare, a coefficient, a land use file, a skim set |
| a project that `extends:` the base | another model: other steps, specs or packages, or a calibration that becomes the new base |

A scenario of a scenario is a project that `extends:` the base and holds its own `scenarios/`.
