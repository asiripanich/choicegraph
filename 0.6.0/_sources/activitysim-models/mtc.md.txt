# MTC: San Francisco

**ActivitySim's primary example, `prototype_mtc`: the MTC model of the Bay Area on 25 zones of San Francisco, small enough to learn the whole chain on.**

```{raw} html
:file: ../_generated/showcase/asim-model-mtc.html
```

## Get it and run it

From a clone of the repository, with a folder of your choosing for `WORK` ([all seven models](../activitysim-models.md#get-one-and-run-it)):

```console
$ uv sync
$ uv run python examples/activitysim/build.py mtc WORK
$ uv run choicegraph run WORK/mtc --sample 2000
```

The run takes 4 seconds and 0.33 GB of memory on a cloud machine with 4 cores; the first one also compiles the kernels, and took
43 seconds.

```{literalinclude} ../activitysim_models_output/mtc.txt
:language: console
:class: cg-tall
```

## What is special here

### The whole chain of a day

![The 31 steps of the imported model, in order: where people work and study, cars, the day's pattern, tours with their mode, stops, trips, and the files a run writes](../_static/activitysim-models/mtc-chain.svg)

Each stage reads what the ones before it chose: the number of cars reads where the workers travel to, tours read the day's
pattern, and trips read their tour. `choicegraph graph WORK/mtc` draws the chain from the project.

### One spec, side by side

Auto ownership is a good first spec to read. In ActivitySim, a row names a coefficient for each number of cars, and a second
file has the values:

```{code-block} csv
:class: cg-wrap

Label,Description,Expression,cars0,cars1,cars2,cars3,cars4
util_drivers_2,2 Adults (age 16+),num_drivers==2,,coef_cars1_drivers_2,coef_cars2_drivers_2,coef_cars3_drivers_2,coef_cars4_drivers_2
```

```csv
coefficient_name,value,constrain
coef_cars1_drivers_2,0,T
coef_cars2_drivers_2,3.0773,F
coef_cars3_drivers_2,3.1962,F
coef_cars4_drivers_2,2.6616,F
```

In choicegraph the row is one term, in `auto_ownership.yaml`, and its values are one row of `auto_ownership.csv`, with a column
for 1, 2, 3 and 4 or more cars (no car is the zero the others are measured from):

```yaml
- p.drivers_2[alt] * (chooser.num_drivers == 2)
```

```csv
name,index,value,1,2,3,4
drivers_2,"",,0.0,3.0773,3.1962,2.6616
```

ActivitySim also reads one coefficient in two rows: household income above \$30,000 and above \$75,000. The import keeps that
as one number for [estimation](../estimation.md), in `auto_ownership.parameters.yaml`.

### Import or starter?

The [MTC starter](../quickstart.md) (`choicegraph new NAME --from mtc`) has the same base model, kept by hand and with more in it:

| | This import | MTC starter |
|---|---|---|
| How it was made | by `choicegraph import activitysim`, from `prototype_mtc`'s configs | by hand |
| Steps | 31 | 45 |
| Adds | nothing | vehicle types and their use, school escorting, trip distances |
| Take it to | see what the import makes, or compare with your ActivitySim run | start a model of your own |

For roads and transit in a loop, see [Run the MTC loop example](../mtc-loop.md); for the whole region, the [Bay Area](../bay-area.md).

## Try a change: dearer driving

`build.py` put this scenario in `WORK/mtc/scenarios/dearer_driving.yaml`:

```{literalinclude} ../../examples/activitysim/mtc/scenarios/dearer_driving.yaml
:language: yaml
```

Run the base and the scenario with all 5,000 households, four times each with other random numbers, and compare them:

```console
$ uv run choicegraph run WORK/mtc --seeds 4
$ uv run choicegraph run WORK/mtc --scenario dearer_driving --seeds 4
$ uv run choicegraph compare dearer_driving WORK/mtc
```

```{literalinclude} ../activitysim_models_output/mtc/compare.txt
:language: console
:end-before: trips_by_purpose_count
```

Trips by car fall by 7% to 10%, and transit takes a few more. Walking, two trips in three, stays where it was: all 25 zones lie
within 2.7 miles of each other. A `?` marks a change that may be chance.

## How far it matches ActivitySim

24 of 25 models choose what ActivitySim chose, for 2,000 households; `stop_frequency` differs, by a fault of ActivitySim's
([Check that it chooses the same](../import-check.md#what-is-left-in-activitysim-s-examples)).

## With 100,000 households

```{include} ../_generated/showcase/asim-model-mtc-larger.md
```

## What it is not

A 5,000-household sample on 25 zones, so its numbers say nothing about San Francisco. The skims are given: no road or transit
is assigned. The whole region has 1,454 zones ([Bay Area](../bay-area.md)).
