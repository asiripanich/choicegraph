# ARC: Atlanta

**ActivitySim's `prototype_arc`, from the Atlanta Regional Commission's model, on 36 zones: the example to look at for a day in half hours.**

```{raw} html
:file: ../_generated/showcase/asim-model-arc.html
```

<p><b>Nothing to install:</b> <a class="reference external" href="../in-your-browser/index.html?example=arc">open Atlanta in the app, online</a>, with some of its homes.</p>

## Get it and run it

From a clone of the repository, with a folder of your choosing for `WORK`:

```console
$ uv run python examples/activitysim/build.py arc WORK
$ uv run choicegraph run WORK/arc --sample 2000
```

The run takes about 10 seconds and 0.7 GB on 4 cores of a cloud machine. The first run also compiles the kernels, which
takes about a minute.

<details>
<summary>What the run printed</summary>

```{literalinclude} ../activitysim_models_output/arc.txt
:language: console
:class: cg-wide
```

</details>

## What is special here

### A day in 48 half hours

The day starts at 3:00 and has 48 periods, so a tour can start and end at any of 1,176 pairs of half hours. San Francisco's
MTC model has whole hours from 5:00 to 23:00.

![Trips of the run by the half hour they leave](../_static/activitysim-models/arc-half-hours.svg)

### Two models give trips their hours

MTC draws a trip's hour from a table of shares. ARC computes utilities, twice:

1. `trip_scheduling_choice` splits a tour with stops into the part out, the time at the main place and the part back.
2. `trip_departure_choice` gives each trip between two others its half hour.

![One work tour of the run split into three parts, with the hour of each of its trips](../_static/activitysim-models/arc-tour-hours.svg)

The alternatives of the second are how many half hours to stay at the stop before the trip:

```yaml
# packages/activitysim/models/trip_departure_choice.yaml, in part
type: mnl
unit: trips
filter: chooser.trip_num > 1 and chooser.trip_num < chooser.trip_count
alternatives_from:
  grid:
    stop_time_duration: 0..47
alternatives: [stop]
keys:
  direction: {from: chooser.direction, values: [out, in]}
utilities:
- |-
  p.coef_trip_time_and_duration_interaction_effect[direction] * (alt.stop_time_duration * chooser.tripFFT)
- p.coef_stoptimework[direction] * (chooser.is_work * alt.stop_time_duration)
# and 33 more terms
```

### Where a trip parks

ARC's configs have a `parking_location` model, switched off. Switch it on and the import makes it a choice among zones:
[where a trip parks](../import-activitysim.md#where-a-trip-parks).

### A car city

| | by car | on foot or by bike | by transit | households with no car |
| --- | ---: | ---: | ---: | ---: |
| ARC, Atlanta | 86% | 10% | under 1% | under 4% |
| MTC, San Francisco | under 5% | 68% | 27% | 64% |

Shares of trips in a run of 2,000 households of each. By car counts taxi and ride hail. The rest of ARC's trips, 4%, are by
school bus.

## Try a change

What if every car trip took a quarter longer? `build.py` put this file in your project:

```{literalinclude} ../../examples/activitysim/arc/scenarios/slower_roads.yaml
:language: yaml
:caption: scenarios/slower_roads.yaml
```

`times:` scales a skim in every period, so the roads are slower all day.

```console
$ uv run choicegraph run WORK/arc --sample 2000 --scenario slower_roads
$ uv run choicegraph compare slower_roads WORK/arc --models
```

The first part of what it answers:

```{literalinclude} ../activitysim_models_output/arc/slower_roads.txt
:language: console
:class: cg-wide
:end-before: stop_frequency (share)
```

People make fewer trips, fewer of them by car, and more of them short. A `?` marks a change that may be chance. The hours
move too: in these two runs, trips that leave from 19:00 to 3:00 fall from 2,884 to 2,740, and trips that leave before 6:00
rise from 194 to 220.

## How far it matches ActivitySim

25 of 26 models choose the same as ActivitySim 1.6. The one that differs, `stop_frequency`, does so
[by a fault of ActivitySim's](../import-check.md#what-is-left-in-activitysims-examples).

## With 100,000 households

```{include} ../_generated/showcase/asim-model-arc-larger.md
```

## What it is not

- The data of this page is 36 zones cut out of the region. Its numbers say nothing about Atlanta.
- It has no road assignment, and no parking zones.
- ActivitySim's
  [list of examples](https://github.com/ActivitySim/activitysim/blob/v1.6.0/activitysim/examples/example_manifest.yaml)
  also has ARC on all 5,922 zones, which was not tried here.
