# SEMCOG: Southeast Michigan

**The production model of Southeast Michigan's planning agency, cut down to the Ann Arbor area: a university town with two levels of
zones.**

```{raw} html
:file: ../_generated/showcase/asim-model-semcog.html
```

The agency is SEMCOG, the Southeast Michigan Council of Governments. Its model is ActivitySim's `production_semcog`: a model in
use, not a prototype.

<p><b>Nothing to install:</b> <a class="reference external" href="../in-your-browser/index.html?example=semcog">open Southeast Michigan in the app, online</a>, with some of its homes.</p>

## Get it and run it

From a clone of the repository, with a folder of your choosing for `WORK`:

```console
$ uv sync
$ uv run python examples/activitysim/build.py semcog WORK
$ uv run choicegraph run WORK/semcog --sample 2000
```

The run prints this, here on a cloud machine with 4 cores and 16 GB. The first run also compiles the kernels and takes about a
minute. This is the second one.

```{literalinclude} ../activitysim_models_output/semcog.txt
:language: text
:class: cg-tall
```

## What is special here

Two zone levels and a university set it apart. MWCOG's model, for example, has neither.

### Two levels of zones

The model has 184 small zones inside 51 large ones. Car and transit skims go between large zones. Walking and cycling distances go
between small zones, from a table of pairs. [Two zone levels](../two-zone.md) explains how that works.

### The university's own buses

The sample lies in Washtenaw County, and some of its zones belong to the University of Michigan. Only people who study or work in
one of those zones can ride a campus bus:

![Who may ride which bus: the 1,622 of 3,699 people in this run who study or work at the university can choose its campus buses and Ann Arbor's buses, the other 2,077 only Ann Arbor's](../_static/activitysim-models/semcog-buses.svg)

The spec says it in two places:

```yaml
# packages/activitysim/models/tour_mode_choice.yaml, two lines of it
umich_affiliate: chooser.umich_worker or chooser.umich_student

WALK_LOC: |-
  not (walk_local_available == False) and not (od.WLK_LOC_IVTT_UMT + do.WLK_LOC_IVTT_UMT > 0 and umich_affiliate == False)
```

A transit pass also counts differently on each operator's buses. With a pass, a full-time worker pays 74% of the fare on Detroit's
buses (DDOT), 65% on the suburban ones (SMART) and 8% on Ann Arbor's (AAATA).

### Households in group quarters

4,695 of the 35,769 people in the data live in group quarters, such as student halls, each as a household of one. The model holds a
college-age resident of one to at most one car:

```yaml
# packages/activitysim/models/auto_ownership.yaml, the choice of two cars
availability:
  2: not (chooser.num_college_age > 0 and chooser.type == 3)
```

![Cars owned in the run: of 488 households in group quarters, 94% have no car; of the 1,512 other households, 20% have no car, 46% one, 25% two and 9% three or more](../_static/activitysim-models/semcog-cars.svg)

It also chooses who works from home, who telecommutes, who holds a transit pass and who parks free at work, as
[some other models here](../activitysim-models.md#which-one-to-look-at) do.

### Four university models are left out

ActivitySim's example carries four models written in its own Python. The import leaves them out on purpose:

| Model | What it would do |
| --- | --- |
| `university_location_zone_override` | move the school of some students to another zone of their university |
| `trip_destination_univ_zone_override` | move the university trips of some students to another of its zones |
| `parking_location_choice_at_university` | pick a parking lot for tours that drive to a university |
| `stop_frequency_university_parking` | add a stop at that lot to those tours |

## Try a change: no free parking at work

54 of the 184 zones charge for parking. About half of the 1,904 people who work away from home park free at work. This scenario,
which `build.py` puts in the project, ends that:

```yaml
# WORK/semcog/scenarios/no_free_parking.yaml
description: nobody parks free at work
coefficients:
  free_parking:
    calib_constant[free]: -30
```

```console
$ uv run choicegraph run WORK/semcog --sample 2000 --scenario no_free_parking
$ uv run choicegraph compare no_free_parking WORK/semcog --models
```

Part of what it answered. The columns are the base, the scenario, the change and the range that chance leaves open:

```{literalinclude} ../activitysim_models_output/semcog/no_free_parking.txt
:language: text
:start-at: free_parking (share)
:end-before: stop_frequency (share)
```

Where nothing charges for parking, people still park free. Elsewhere they now pay, and fewer drive alone.

## How far it matches ActivitySim

On 3,000 households, 22 of the 23 models compared chose the same as ActivitySim 1.6.0. The other one, `stop_frequency`, differs
because of a fault of ActivitySim's. The destination models and the four university models were not compared.
[How it is compared](../import-check.md).

## With 100,000 households

```{include} ../_generated/showcase/asim-model-semcog-larger.md
```

Its longest step, `accessibility`, takes 1 of those minutes. It adds up the jobs that each of the 28,637 small zones can reach in all the
others, and works out the travel times between the 2,811 large zones for that. `trip_destination` computes utilities for all
the small zones, not for the large ones first, since its sample reads the bike distance between small zones. That takes three quarters
of a minute.

## What it is not

- This page's run is a small cut of the region: 184 small zones and 19,548 households. Its numbers say nothing about Ann Arbor or Southeast
  Michigan.
- It has no university models, so where students go to class and park is simpler than in the agency's model.
- The larger data lacks two matrices that the model reads, so `build.py` makes them: `COUNTY` from the land use, and `DIST` from
  the distance by car at night, which is close to it but not the same.
