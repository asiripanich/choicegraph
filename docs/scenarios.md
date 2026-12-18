# Scenarios

A scenario is the project run with a few things changed. You write only the changes, in one small file
under `scenarios/`, and run it beside the base run:

```text
 project.yaml, constants.yaml, specs ──► choicegraph run .                          ──► runs/base/
              + scenarios/dearer_driving.yaml ──► choicegraph run . --scenario dearer_driving ──► runs/dearer_driving/
```

The two runs use the same seed and the same households, so they differ only by what the scenario changes.

## Write one

`examples/mtc_loop/scenarios/dearer_driving.yaml` makes driving dearer:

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
| `coefficients:` | coefficient rows of a model | `model: file.csv`: a CSV beside the scenario file with only the changed rows |
| `inputs:` | an input file | an `inputs:` entry, which replaces the base's entry for that table whole |
| `skims:` | the skims | a `skims:` block, which replaces the base's whole |
| `options:` | a data option | the new value |
| `description:` | nothing | one line saying what the scenario is |

A coefficient CSV has the columns `name`, `index` and `value`, and names a row the way the model's own CSV does,
with the alternative last in the slash form of the index:

```text
# scenarios/dearer_driving.csv: the rows that change, nothing else
name,index,value
coef_ivt,work,-0.03
walk_light_rail_ASC,work/WALK_LRF,1.2
```

```yaml
# scenarios/dearer_driving.yaml
constants:
  costPerMile: 25
coefficients:
  tour_mode_choice: dearer_driving.csv
```

Settings are read in this order, each over the one before: `project.yaml`, `local.yaml`, the scenario file,
`--option`. A project that `extends:` another can run its parent's scenarios.

## Run it

```console
$ choicegraph lint . --scenario dearer_driving      # the changes checked, the coefficient rows too
$ choicegraph config . --scenario dearer_driving    # every setting with the file it came from
$ choicegraph run . --scenario dearer_driving       # saved to runs/dearer_driving/
$ choicegraph status dearer_driving                 # which steps an edit to the scenario made stale
```

The run is saved to `runs/<scenario>/` unless `--name` gives another name. Its `run.json` names the scenario,
`choicegraph runs` lists it in the scenario column, and its `config/` keeps a copy of the scenario file and its
CSVs, so the run reads back with the changes that made it. A step is stale when a scenario's coefficient rows for
it change, as when its own CSV changes.

In Python, `choicegraph.open(folder, scenario="dearer_driving")` opens the project with the scenario applied.

## Compare it with the base

:::{note}
**Planned, not built.** `choicegraph compare dearer_driving` will put the scenario's summaries, trip totals,
VMT, VHT, run time, peak memory and loop passes beside the base run's, as CSV and a printed table, leaving out
households that either run skipped. Tracked in [issue 276](https://github.com/asiripanich/choicegraph/issues/276).
:::

## Why a change is the scenario's

Each random draw belongs to one chooser, one step and one alternative: it depends on the seed, the step, the
chooser and the alternative, not on the order in which choosers are run. A scenario keeps the base's seed, so a
chooser whose utilities did not change draws the same numbers and makes the same choice in both runs. A difference
between the runs is then the scenario's doing and not the noise of another draw.

That is why a scenario can't change what would change the draws or the households:

- `seed:` and `method:`, which set the draws.
- `run:`, `packages:`, steps and specs, which set what is drawn.
- the household sample, whether as an `inputs:` entry's `sample:` or the option it reads.

`choicegraph lint` names the key and says why.

## Memory and time

A scenario run is an ordinary run: it takes the full `--memory` budget and every core. Run scenarios one after
another, not side by side, so each run has the machine's memory to itself:

```console
$ choicegraph run . --scenario dearer_driving,free_transit   # runs/dearer_driving, then runs/free_transit
```

Each scenario runs in a process of its own, which gives all of its memory back when it ends. A scenario that fails
is reported and the next one still runs. A misspelt name stops them all before any runs.

A [loop](models/loops.md) between demand and supply costs the most, and a scenario's loop needs fewer passes when it
starts from the base run's final road times instead of the project's own skims. On `examples/mtc_loop` (5,000
households, 4 cores), with driving dearer:

| run | the loop starts from | passes | time |
| --- | --- | --- | --- |
| `--scenario dearer_driving --cold` | the project's skims, as the base did | 3 | 59 s |
| `--scenario dearer_driving` | the base run's final road times | 2 | 43 s |

The two ended 0.5% apart in car trips (the loop stops when under 1% of them move), with the same trips by mode.

When `runs/base` finished with the same seed, flow, packages, mode and options, the scenario's loop starts from its
newest skim version, and the run says so on its first lines:

```text
loop: starts from the final road times of runs/base (its skim version 4); --cold starts from the project's skims
```

Only the loop starts there: the steps before the loop read the skims the base's read, so the warm start changes
none of their choices. The version is copied into the scenario's own run folder, so the base can be run again later, and
`run.json` names it under `warm_start`. Without a base to start from the run says why and starts cold. `--cold`
starts cold anyway, as the base did.

## Scenario or `extends:`

| Use | When |
| --- | --- |
| a scenario | the same model with other numbers or other data: a cost, a fare, a coefficient, a land use file, a skim set |
| a project that `extends:` the base | another model: other steps, specs, packages or seed, or a calibration that becomes the new base |

A scenario of a scenario is a project that `extends:` the base and holds its own `scenarios/`.
