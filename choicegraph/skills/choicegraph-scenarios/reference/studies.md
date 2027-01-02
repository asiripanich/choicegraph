<!-- Copied from docs/studies.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Studies

A forecast rests on numbers nobody knows exactly: the price of fuel, next year's fares, a coefficient estimated from a
survey. A study says how uncertain they are, runs the project many times with other values of them, and tells you how
far each result can move and **which number moves it most**. Chance has [a range of its own](how-sure.md), which needs no study:



A [scenario](scenarios.md) is one change you choose. A study draws many values for numbers you are not sure of, for the
base or for a scenario against it.

## Write one

In [the app](ui-studies.md) a study is a column that you type ranges in, and no file to write. Without the app, it is one file, `studies/NAME.yaml` in the project:

```yaml
# studies/fares_and_fuel.yaml
description: how far could transit demand be from our forecast?
runs: 100
scenarios: [free_transit]
vary:
  constants:
    costPerMile: {from: -20%, to: +50%}
  skims:
    "*_FAR": {from: -20%, to: +20%, name: fares}
  coefficients:
    tour_mode_choice: {coef_ivt: {sd: 10%}}
```

| Key | What it says |
| --- | --- |
| `runs:` | how many times to draw. 100 is a good start; 20 or more give a range of 90 in 100 runs |
| `vary:` | the numbers that are uncertain, each with its range, under the headings of a [scenario file](scenarios.md) |
| `scenarios:` | scenarios to run with the same draws too, for the range of what each one changes |
| `keep:` | `results` (the default) keeps each run's summaries and totals and drops the rest; `runs` keeps each run whole |
| `description:` | the question the study answers |

### The range of a number


| Write | The number is |
| --- | --- |
| `{from: -20%, to: +50%}` | anywhere between, each value as likely |
| `{from: -20%, likely: 0%, to: +50%}` | between, most often near `likely:` |
| `{sd: 10%}` | on a bell curve around the project's own value, with this standard deviation; `mean: +5%` moves its middle |
| `{values: [-10%, 0%, +10%]}` | one of these |

**A percent is a change from the project's own value**, so it has a sign. A plain number is the value itself:
`costPerMile: {from: 15, to: 27}`.

In the runs of a scenario a percent is a change from the scenario's own value, and what the scenario sets to 0 or switches
off stays as it is. A plain number would undo what the scenario changes, so the study refuses it there.

### What can vary

| Under | Write |
| --- | --- |
| `constants:` | a [constant](https://cg.amarin.dev/stable/models/inputs.html#constants), `costPerMile`; all numbers of a table, `fare_factor`, or one, `fare_factor[bus]` |
| `skims:` | skims by name without the period, `*` for any text and `a\|b` for either. Always a percent; the skim store stays shared, as when a scenario [scales skims](scenarios.md#scale-skims) |
| `coefficients:` | by model: a coefficient with all its rows, `coef_ivt`, or some, `coef_ivt[work]` and `asc[*/walk]` (the last key is the alternative), as [`coefficients:` of a project](https://cg.amarin.dev/stable/concepts/changing-a-project.html#changing-a-few-coefficients) names them |
| `options:` | an option of the project, with `values:` |
| `estimations:` | the names of [estimations](https://cg.amarin.dev/stable/estimation.html): every coefficient that they fitted, by the [errors of the fit](#coefficients-that-you-estimated) |

Every cell of a skim is scaled, also one that stands for "no path", such as 999: with a rule such as `ivt < 999`, a draw
below 0% would open those pairs.

Every entry is one **input** of the study: all numbers it stands for move by the same percent. `name:` is what the results
call it. To move two entries together, give one the range and let the other follow it with `as:`:

```yaml
  coefficients:
    tour_mode_choice: {coef_ivt: {sd: 10%}}
    trip_mode_choice: {coef_ivt: {as: tour_mode_choice.coef_ivt}}
```

### Coefficients that you estimated

A fit gives each coefficient a standard error, and says which of them go together. One line has a study use both:

```yaml
vary:
  estimations: [modes, destinations]
```

[`choicegraph estimate NAME --accept`](https://cg.amarin.dev/stable/estimation.html#6-try-the-new-values-then-keep-them) leaves them in the project, in `estimations/NAME/covariance.csv`.

- **All coefficients of a fit are drawn together.** Where time counts a little less than estimated, the constants count a little more, and the survey is matched
  as well as before. Drawn one by one, they would give results that the survey rules out: in [Brisbane](how-sure.md#brisbane-a-forecast-with-its-range) the
  ranges would be 2 to 10 times too wide.
- **A draw is a change from the estimate**, added to the project's own value. So a constant that was [calibrated](https://cg.amarin.dev/stable/calibration.html) since keeps what the calibration
  gave it. The bounds of the estimation hold, and so does 0 to 1 for the scale of a nest.
- **What was held or fixed counts as certain**, as the fit has no error for it.
- **The results have them as one input**, *estimated coefficients*. There are hundreds, so their share is what the other inputs do not explain.
- A coefficient can't stand under `coefficients:` too, and two estimations can't have fitted the same one.

## Run it

```console
$ choicegraph study fares_and_fuel --plan
$ choicegraph study fares_and_fuel
```

In [the app](https://cg.amarin.dev/stable/ui-run.html#start-a-run), tick it on the Run tab.

`--plan` checks the study and says what it would run. Without it, the project runs once as it is, and then with every
draw, as many runs at once as fit [the memory and the cores](scenarios.md#memory-and-time):

```console
study fares_and_fuel: how far could transit demand be from our forecast?
  varies       in the project                  drawn
  costPerMile  18.29                           from -20% to +50%
  fares        15 skims                        from -20% to +20%
  coef_ivt     10 numbers of tour_mode_choice  sd 10%
100 draws, for the project and for free_transit: 203 runs, saved to runs/fares_and_fuel
base_000, the project as it is; how far it is: runs/fares_and_fuel/runs/base_000/run.log
base_000: finished in 19 s, 0.5 GB
4 runs at once (0.5 GB each estimated, in 14.5 GB), 1 of 4 cores each; 202 to go
1 of 202 runs done, about 19 min left
...
199 of 202 runs done, about 22 s left
```

- **Stopped, or a run failed?** Give the same command again, without `--again`. It keeps the runs that finished and makes
  the others.
- **Want a narrower answer?** `--runs 200` adds 100 runs to the 100 that are there.
- **Changed the project, or a range?** Runs of two different projects can't be put together, so the command names what
  changed and stops, also when it is the version of choicegraph. `--again` makes them all again. An edit while the study runs stops it too: undo the edit to carry
  on. (A change to the input data itself is not noticed.)
- **`choicegraph study`** alone lists the project's studies.
- **In Python**, `choicegraph.study(folder, "fares_and_fuel")` does the same and gives [the results as tables](https://cg.amarin.dev/stable/api/compare.html#run-a-study).

## Read the results


The command prints the same, and more results:

```console
                               project   90 in 100 runs lie between   moved most by
person_tours                    19,362   19,341 and 19,383            no one input ?
person_trips                    48,551   48,340 and 48,690            coef_ivt 74%, costPerMile 13%
total_vmt                      244,186   221,000 and 253,000          costPerMile 88%, coef_ivt 11%
tours_count                     18,868   18,845 and 18,888            coef_ivt 43%
tours_per_household_count       3.8724   3.8682 and 3.8766            no one input ?
trips_count                     47,279   47,060 and 47,420            coef_ivt 76%, costPerMile 11%
trips_per_household_count        9.710   9.667 and 9.739              coef_ivt 74%, costPerMile 13%
vmt_per_capita                    18.7   16.9 and 19.4                costPerMile 88%, coef_ivt 11%
trips_by_mode_count (sum)
  DRIVEALONEFREE                18,852   17,900 and 19,400            coef_ivt 69%, costPerMile 26%
  SHARED2FREE                    8,881   8,430 and 9,000              costPerMile 52%, coef_ivt 44%
  SHARED3FREE                    7,803   7,370 and 8,020              coef_ivt 66%, costPerMile 29%
  WALK                           5,321   5,090 and 5,730              costPerMile 52%, coef_ivt 45%
  WALK_LOC                       1,914   1,760 and 2,280              coef_ivt 68%, fares 16%
  TNC_SINGLE                     1,850   1,810 and 1,980              coef_ivt 60%, costPerMile 35%
  and 14 more
```

- **project** is the result with the project's own numbers.
- **90 in 100 runs lie between** is the range: the 5th and the 95th percentile of the drawn runs. With fewer than 20 runs it is
  the lowest and the highest.
- **moved most by** names the inputs that explain the most of a result's ups and downs, with their share. An input that
  chance alone could have given that share is not named. `no one input ?` marks a result that the inputs one by one explain
  less than half of: they act together, or the result bends or jumps. It takes at least two runs for each input and two
  more to say any of this (three inputs, 8 runs).

What a scenario changes is taken draw by draw, each run of the scenario beside the project's run with the same draw:

```console
free_transit beside the base, same draws
                            project   90 in 100 runs lie between                             moved most by
person_tours                    -40   -70 and -26                  down in 100 of 100 runs   no one input ?
person_trips                   -369   -460 and -290                down in 100 of 100 runs   no one input ?
total_vmt                   -13,636   -15,100 and -11,100          down in 100 of 100 runs   fares 56%, coef_ivt 19%
tours_count                     -34   -64 and -25                  down in 100 of 100 runs   no one input ?
tours_per_household_count   -0.0080   -0.0140 and -0.0052          down in 100 of 100 runs   no one input ?
trips_count                    -343   -440 and -270                down in 100 of 100 runs   no one input ?
trips_per_household_count    -0.074   -0.092 and -0.059            down in 100 of 100 runs   no one input ?
vmt_per_capita                -1.04   -1.15 and -0.85              down in 100 of 100 runs   fares 56%, coef_ivt 19%
trips_by_mode_count (sum)
  DRIVEALONEFREE             -1,152   -1,420 and -1,050            down in 100 of 100 runs   fares 59%, costPerMile 25%
  WALK_LOC                     +896   +760 and +1,060              up in 100 of 100 runs     fares 52%, costPerMile 24%
  WALK_HVY                     +424   +370 and +520                up in 100 of 100 runs     costPerMile 56%, fares 18%
  WALK                         -366   -480 and -280                down in 100 of 100 runs   costPerMile 30%, coef_ivt 24%
  SHARED3FREE                  -325   -430 and -230                down in 100 of 100 runs   costPerMile 23%, fares 22%
  SHARED2FREE                  -303   -370 and -200                down in 100 of 100 runs   coef_ivt 43%, costPerMile 9%
```

That range is often much narrower than the results' own, as most of what is uncertain moves both sides alike:


A scenario that [starts from another one](future-years.md), as a policy of 2050 does, is taken beside that one. Name both under `scenarios:`, else its change holds that of 2050 too.

The study's folder holds the rest:

| In `runs/NAME/` | |
| --- | --- |
| `report.html` | the main results as a page with charts |
| `ranges/<table>.csv` | the range of every total and of every row of every [summary](https://cg.amarin.dev/stable/models/summaries.html), and what moves it most: [its columns](#the-columns-of-the-files) |
| `effects.csv` | every input's part in every result |
| `inputs.csv` | what each draw gave every input |
| `values.parquet` | every number of every run, to look further yourself |
| `runs/base_007/` | the project with draw 7; `base_000` is the project as it is, kept whole. `choicegraph compare NAME/free_transit_007 --base NAME/base_007` compares the summaries of one pair |
| `runs/base_007/outputs/panels.parquet` | the tables of that run, for everyone and for [each segment](#for-a-part-of-the-population) |
| `changes/base_007.yaml` | the scenario file of that run |
| `result_tables/` | what the Results screen worked out of the runs, for the next time you open the study |

To look into one draw, make its run again and keep all of it, with the `--option` and `--sample` that the study had:

```console
$ choicegraph run . --scenario runs/NAME/changes/base_007.yaml --base NAME/base_000 --name draw_7
```

### For a part of the population

How far could fuel prices move the trips of poorer households, or of commuters? Save each part as a [segment](segments.md), in
`segments.yaml` at the top of the project, before the study runs:

```yaml
low_income:
  households: income < 50000
commuters:
  persons: ptype == 1
  tours: tour_type == 'work'
```

As each run of the study ends, it works out its tables for everyone and for every segment. The [Results screen](https://cg.amarin.dev/stable/ui-results.html#compare)
then shows the study as one entry: the project's own value in every table, its range, and what moves it most. It also puts
[several studies side by side](https://cg.amarin.dev/stable/ui-results.html#how-sure-the-numbers-are), and draws every run behind a number.
`choicegraph compare NAME --segment low_income` prints it.

- **Saved or changed a segment since?** The study goes on, and says how many of its runs have no tables for it.
  `--again` makes them again. New runs have it, so after `--runs 200` the ranges are of the runs that do, and the screen
  says how many.
- **Two meanings are never put together.** Tables are found by the filters of the segment, not by its name, so a segment
  that changed has none until runs were made with its new filters.
- **Filters that are not saved** can't reach a run that is over, as its households are gone. Save them as a segment, or
  let the study say `keep: runs`: it then answers any filter, for the disk that whole runs take, and takes longer the
  first time.
- **A mistake in `segments.yaml`** stops the study before its first run, or after it when only the data can show it.

### The columns of the files

`ranges/<table>.csv` has a row for the base, for each scenario and for each scenario's change (`free_transit beside base`, `2050_dearer_driving beside 2050`):

| Column | |
| --- | --- |
| `project` | the result with the project's own numbers |
| `low`, `middle`, `high` | the 5th, 50th and 95th percentile of the drawn runs; the lowest, the median and the highest of fewer than 20 |
| `mean`, `sd` | the mean and the standard deviation of the drawn runs |
| `moved_by`, `share` | the input that moves it most, and its share of the ups and downs (0 to 1); empty when no one input can be said to |
| `explained` | the share that all inputs explain one by one, less what chance would give; under 0.5 is the `?` |
| `runs` | how many drawn runs the figures are of: all of them for a count, a sum or a share, where a run without the row counts as 0; for a mean, those that have the row, and for the shares of a table, or within a group of it (`within:`), those in which it counts anyone there |

In `effects.csv`, `effect` is what the result changes by, in its own unit, when the input goes from its 5th percentile
to its 95th and the others stay. `share` is that input's part of the ups and downs, and `chance` the share that an
input which does nothing would stay under in 19 of 20 studies.

## What the range is, and is not

- **Every draw has the same households and the same random numbers**, so the draws differ only by the inputs. (A
  [loop](https://cg.amarin.dev/stable/models/loops.html) stops when it is close enough, which leaves small differences of its own.) A study doesn't
  measure chance: [`choicegraph compare`](how-sure.md#chance-shown-by-itself) does, from one run of each side.
- **It is the range of your inputs' doubt.** What the study doesn't vary counts as certain, also [the model itself](how-sure.md#the-model-itself-in-no-range).
- The draws are spread evenly over each range ([randomised Halton
  points](https://en.wikipedia.org/wiki/Halton_sequence)), so fewer
  runs are enough: in our tests 100 gave the range about as closely as 300 random ones with up to four inputs, and as 200
  with ten.
- A share is found by fitting each result to all inputs at once, with a line and, given enough runs, a curve for each input.

## Memory and disk

The runs share one copy of the skims, and each has its own memory, as [several scenarios](scenarios.md#memory-and-time)
do. The road times and shadow prices of a run start from those of the project's own run, so a
loop needs fewer passes. With a loop or shadow prices the project is run once more as it is, `base_again`, from the same
start as the others, and the results are set beside that run. A run that finished keeps about half a megabyte; the
project's own run is kept whole.

The study above, of 5,000 Bay Area households without a road loop, made its 203 runs in 20 minutes on a machine with four
cores: four at once, 0.5 GB each. It left 124 MB. The tables for everyone add 14 MB, and a segment 4 to 8 MB.
