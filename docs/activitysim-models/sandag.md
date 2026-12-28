# SANDAG: San Diego

**SANDAG's resident model (ABM3) on a sample of the San Diego region. It is the largest of these examples, and the one to open
for travel that leaves the region, for what a household owns besides cars, and for parking.**

```{raw} html
:file: ../_generated/showcase/asim-model-sandag.html
```

## Get it and run it

SANDAG's model ships with choicegraph as a starter, so nothing is imported. `build.py` downloads its data, 330 MB, from
[sandag-abm3-example](https://github.com/ActivitySim/sandag-abm3-example) and makes a project in `WORK/sandag`, where `WORK`
is a folder of your choosing. From a clone of the repository:

```console
$ uv sync
$ uv run python examples/activitysim/build.py sandag WORK
$ uv run choicegraph run WORK/sandag --sample 2000
```

The run prints every step with its time and memory:

```{literalinclude} ../activitysim_models_output/sandag.txt
:language: console
:class: cg-tall
```

On 4 cores of a 16 GB cloud machine a run takes 35 to 45 s and under 1 GB of memory, and about 85 s the first time, while its
kernels compile. Trips are between 874 small zones, with road and transit skims between 385 large ones
([two zone levels](../two-zone.md)).

## What is special here

### Travel that leaves the region

![The sample region with 874 small zones and 12 external stations on its edge. Of 1,906 people who work away from home, 12 work
outside the region. Of 4,381 tours, 63 end at a station.](../_static/activitysim-models/sandag-leaving.svg)

Before a worker chooses a workplace, they choose whether to work inside the region or outside it. A tour that is not to work
can leave too. Either way it ends at one of 12 **external stations**, chosen instead of a zone:

```yaml
# packages/activitysim/models/external_worker_identification.yaml
alternatives: [work_external, work_internal]
utilities:
- p.coef_dist_to_nearest_ext_station[alt] * chooser.dist_to_external_zone
- p.coef_size_of_nearest_ext_station[alt] * log(1 + chooser.nearest_external_work)
```

### What a household owns, besides cars

| In the 2,000 households | How many | Where it counts |
| --- | ---: | --- |
| with a toll transponder | 260 | which road, time and toll a drive alone reads |
| with an e-bike | 13 | no rent to pay when they ride one |
| with a self-driving car | 0 | the kinds of vehicle they can own |

Nobody owns a self-driving car, as in ABM3's 2022 base year. Its constant in `av_ownership.csv` is -999:

```text
coef_av_target_share,,,-999
```

A higher value gives households self-driving cars, and a transponder with them. Mode choice here leaves out ABM3's faster and
cheaper ride in such a car, so their trips hardly change.

### Where to park

A drive to a small zone that charges for parking chooses **where to leave the car**, and the rest is walked. Here 2,431 trips
choose, and the median walk on is 0.17 miles.

```yaml
# packages/activitysim/models/parking_location_choice.yaml
utilities:
  - p.parking_size * log(max(alt.parking_spaces, 1))
  - p.walk_distance * vd.DISTWALK
```

The run ends by writing **25 matrix files** with 205 tables, for road and transit assignment: by time of day, value of time and
transponder. They are in `WORK/sandag/runs/base/outputs/activitysim/`.

### Full jobs send workers elsewhere

Where more workers pick a zone than it has jobs, some of them choose again. In ActivitySim's own example this step never
moves anyone: [the starter's README says why and shows the
difference](https://github.com/asiripanich/choicegraph/blob/main/choicegraph/extensions/activitysim/projects/sandag/README.md#workplace-shadow-pricing).

## Try a change: free transit

The project has a scenario that reads every transit fare skim times 0:

```{literalinclude} ../../examples/activitysim/sandag/scenarios/free_transit.yaml
:language: yaml
:caption: scenarios/free_transit.yaml
```

```console
$ uv run choicegraph run WORK/sandag --sample 2000 --scenario free_transit
$ uv run choicegraph compare free_transit WORK/sandag --models
```

```{literalinclude} ../activitysim_models_output/sandag/free_transit.txt
:language: console
:end-before: workplace_location (share)
```

Transit goes from 0.8% to 1.0% of trips, and driving alone from 30.2% to 29.6%. Where some people work changes too, further
down in what `compare` prints. The numbers are small at this size, and a `?` marks a change that may be chance.

## How far it matches ActivitySim

With ActivitySim's own random draws on 100 households, the starter's models were checked one by one against the results in
SANDAG's repository. Every choice is the same, apart from what the [starter's
README](https://github.com/asiripanich/choicegraph/blob/main/choicegraph/extensions/activitysim/projects/sandag/README.md#models-so-far)
names for each model, and the workplace of external workers, which those households could not check. For run time and memory on
50,000 households, see [performance](../performance.md).

## What it is not

- **Not San Diego's travel.** It is a small sample cut out of the region, so its numbers say nothing about the city. For
  example, only 284 of the 148,225 pairs of large zones have a toll, so a dearer toll changes nothing here.
- **Not all of ABM3.** Terms that do nothing in the 2022 base year are left out; each spec says which at its top.
- **Not the full-size data.** SANDAG's repository has a script, `exercise.py`, that downloads it; this example has not been run
  on it.
