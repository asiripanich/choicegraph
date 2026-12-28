# Fit destinations, schedules and vehicles

**Every model is fitted with the same commands, and as it chooses in a run: over the zones, in its turn, or for several people
at once.** This page says what the survey must hold for each kind of model, and what to read in its result.
[Estimation](estimation.md) has the steps from a survey to accepted values.

| Your model | Observed in | What differs |
| --- | --- | --- |
| Where people work, study or go | a column of zones, such as `tours.destination` | every zone is an alternative, or [a sample](#a-sample-of-zones), and zones have [a size](#the-size-of-a-zone) |
| When a tour leaves and returns | `tours.start` and `end` | [the hours that earlier tours took](#tours-in-rounds) are not free |
| Where a stop is | the trips' destination | [the way to the end of its leg](#stops) |
| Day patterns | `persons.cdap_activity` | [the household chooses as one](#choices-made-together) |
| Who goes on a joint tour | the rows of `joint_tour_participants` | [the party chooses as one](#choices-made-together) |
| The vehicles a household has | `vehicles.body_type`, `age`, `fuel_type` | [each depends on those before it](#vehicles) |
| The vehicle a tour uses | `tours.vehicle_occup_1`, `_2`, `_3_5` | [one cell for a tour](#the-vehicle-of-a-tour) |

[Nest scales](estimation.md#nest-scales) and [weights of the survey](estimation.md#weights-of-the-survey) work the same in all of them.

## Destinations

A destination model is fitted over every zone, whatever its `sample:` says. When it reads the logsum of tour mode choice,
[fit the modes first](estimation.md#several-models-in-order).

The rows are read from files at each step, so memory does not grow with the survey. With 1,454 zones, on 4 cores:

| Tours | Bundle | Fit of 17 coefficients | Own memory of the command | Disk |
| --- | --- | --- | --- | --- |
| 7,312 | 8 s | 3.5 s | 1.0 GB | 88 MB |
| 29,824 | 37 s | 15 s | 1.1 GB | 352 MB |

**Shadow prices are left out**: a school or work location model is fitted as if each zone had room for all who want it, and
a choice among dwellings as if each were free.

### A sample of zones

With tens of thousands of zones, every zone for every chooser is too much to write and read. Fit to a sample:

```{raw} html
:file: _generated/showcase/estimation-sample.html
```

```yaml
models:
  workplace_location:
    sample: 200                     # draws for each chooser
```

Each chooser draws that many zones from the model's own [`sample:` model](models/spec.md#sampling-alternatives), which the spec
must have, and the zone they chose is put in. The utilities are corrected for the draws, so the coefficients are those of the
choice among all the zones.

- **The number is yours to pick**, and need not be the `size:` a run draws. More draws give smaller standard errors, up to
  those of every zone; the standard errors in the report count what the sample leaves out. A number at or above the number of
  zones takes every zone.
- **Draws are with replacement**, whatever `method:` the spec has. The likely zones are drawn several times, so 200 draws
  give fewer than 200 zones.
- **Log-likelihoods are of the choice among the sampled zones.** Compare them only between fits of the same sample. The same
  survey and number of draws give the same sample, as long as the sample model's coefficients are the same.
- **A chooser whose zone the sample model gives no chance** is left out, and counted.
- **A run that draws few zones does not quite follow the model.** With 30 draws, 76% of San Diego's tours went to a zone
  within a mile; by the same coefficients over every zone it is 80%. If a run misses the survey's distances though the fit
  matches them, raise `size:` in the spec's `sample:`.

<details>
<summary>How much a sample saves, and what it costs in standard errors</summary>

Two simulated surveys, fitted on 4 cores (of a slower machine than the table above). The errors are the coefficients' standard
errors, as a multiple of those with every zone (the median, and the largest):

| Survey | Draws | Different zones | Bundle | Fit | Disk | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| Bay Area: 1,454 zones, 7,312 tours, 17 coefficients | 30 | 24 | 5 s | 0.4 s | 5 MB | 1.02 (1.06) |
| | 200 | 98 | 4 s | 0.9 s | 18 MB | 1.00 (1.01) |
| | every zone | 1,454 | 22 s | 6 s | 80 MB | 1 |
| San Diego's small example: 874 zones, 11,937 tours, 13 coefficients | 30 | 25 | 16 s | 1.5 s | 19 MB | 1.15 (1.48) |
| | 200 | 109 | 62 s | 3.6 s | 62 MB | 1.03 (1.12) |
| | every zone | 874 | 386 s | 9 s | 110 MB | 1 |
| The same with 26 copies of each zone: 22,724 zones | 30 | 31 | 35 s | 2 s | 21 MB | |
| | 200 | 186 | 160 s | 6 s | 91 MB | |

All of them gave back the values the choices were simulated with, within about two standard errors. None took more than 1.2 GB of its
own memory. In San Diego most of the time is the tour mode logsum, which is computed for the sampled zones only.

</details>

### The size of a zone

In `log(1 + p.size_jobs * dest.jobs + p.size_homes * dest.homes)`, `size_jobs` and `size_homes` are weights, and they are
fitted too:

- **Only their ratio says much, so one weight is held as the unit**: the one that makes up most of the size of the zones
  people chose. The report names it. Hold another in `fixed:` to make it the unit, or fit every weight with
  `hold_size_unit: false` in estimation.yaml. Segments whose sizes share a weight have one unit in all.
- **A weight of 0 stays 0.** To see whether a column belongs in the size, start its weight above 0. One that falls to a
  thousandth of its start is reported as going to zero.
- **A weight stops at a thousand times its start**, and the report says so. The unit then often adds next to nothing: hold
  another weight in `fixed:`.
- **A weight has a standard error and no t**, as it cannot be below 0.

What the term must look like:

- It is `log(...)` or `log1p(...)`, with or without a coefficient before it. A number before it (`0.5 * log(...)`) leaves the
  weights held.
- The size is the same for everyone, or for everyone of a segment (`p.size_jobs[income_group]`): it reads only `dest.` columns.
  The weights of any other size keep their values.

An import from ActivitySim lists the weights above 0 of its size terms, and has the zeros under `fixed:`.

## Tours in rounds

```{raw} html
:file: _generated/showcase/video-estimate-day.html
```

Tours are scheduled one after the other, and each takes the hours that are still free. A survey has the whole day at once.
So each model is fitted as its turn in your project's run finds the day:

```{raw} html
:file: _generated/showcase/estimation-turns.html
```

```yaml
models:
  mandatory_tour_scheduling_work:   # observed: tours.start and end
  joint_tour_scheduling:
  non_mandatory_tour_frequency:     # reads the longest free time
```

- **The survey needs the number of each tour** that `rounds:` names (`tour_num`): the order in which a person's tours are
  scheduled. [`examples/mtc_estimation`](examples.md#mtc_estimation) makes it from the tours' types, in `survey/adapters.py`.
- **The hours of a joint tour are those of everyone on it.** They come from the survey's `joint_tour_participants`, a row
  for each person on each joint tour. Lint asks for the table when a model needs it.

### Stops

A stop is chosen on the way to the end of its leg, so trip destination reads the time from there to where the leg ends. Give
the trips their own start (`trips.origin`), and `trips.school_escort`, true or false, when the project has escorting.

### The car of a tour

Where a household [shares its cars](extensions/activitysim/household-cars.md), the mode choice knows whether one was left for each tour. The
survey need not say it: it follows from who else was out with a car at that time.

## Choices made together

Two models choose for several people at once: the household's day patterns (`activitysim.cdap`) and who goes on a joint tour
(`activitysim.participation`). The household, or the party, is one chooser, and its alternatives are the combinations:

```{raw} html
:file: _generated/showcase/estimation-together.html
```

```yaml
models:
  cdap:                          # observed: persons.cdap_activity
  joint_tour_participation:      # the rows of joint_tour_participants
    weight: tours.survey_weight  # of the tour, not the person
```

- **One missing answer leaves the whole household out**, as nobody can say which combination it chose. The report counts them.
- **Members beyond `max_members:`** (five in ActivitySim's day patterns) choose by a model of their own, `overflow_model:`,
  which keeps its values.
- **A party is one of those that fit the tour**: two adults or more, two children or more, or at least one of each. A run
  draws until the party fits, which gives the same chances. A tour with more than 12 candidates is left out.
- **The report's shares are of the members**: how many took M (work or school), N (other trips) and H (home).

<details>
<summary>Why not each person apart, as ActivitySim's tool fits who goes</summary>

ActivitySim's tool takes each candidate as a choice of their own between going and not going. But a run never keeps a party that
does not fit, such as one person alone, so more people go than each alone would, and the fit takes that for a wish to go. We
made up 30,000 tours of two to five candidates who had no such wish (a constant of 0) and a taste of 1:

| Fitted | Constant | Taste |
| --- | --- | --- |
| Each person apart | 0.89 | 0.85 |
| The party together, as here | 0.01 | 0.99 |

</details>

## Vehicles

```{raw} html
:file: _generated/showcase/video-estimate-vehicles.html
```

A household's vehicles are chosen one by one, and each depends on those before it: a household with an SUV may want no
second one. A survey has them all at once, so each is fitted with only the earlier ones in view:

```{raw} html
:file: _generated/showcase/estimation-vehicles.html
```

```yaml
models:
  vehicle_type_choice:    # observed: vehicles.body_type, age, fuel_type
  vehicle_allocation:     # observed: tours.vehicle_occup_1, _2 and _3_5
```

The survey's `vehicles` table has a row for each vehicle: its `household`, its number there (`vehicle_num`, from 1), and
`body_type`, `age` and `fuel_type`, which say its type.

- **Number the vehicles in the order your model takes them.** The survey rarely says which was bought first, and the terms on
  what the household already has are read in that order.
- **What follows from the type is filled in**: a vehicle's range, fuel use and cost per mile come from the table of types.
- **A vehicle whose type is not in that table** is left out, and still counts for the ones after it.

### The vehicle of a tour

Each tour takes one of the household's vehicles. A run asks this three times, as it does not know yet how many will be in the
vehicle. A survey knows, so it fills one cell for a tour:

```{raw} html
:file: _generated/showcase/estimation-vehicle-use.html
```

The columns are `vehicle_occup_1`, `vehicle_occup_2` and `vehicle_occup_3_5` of `tours`, by the number of people in the vehicle.
Declare them in the survey's entities.yaml, and leave out a column you have nothing for.

| The vehicle used | The cell holds |
| --- | --- |
| one of the household's | its number (`2`), or its type as a run writes it (`SUV_4_Gas`) |
| one from outside the household | `non_hh_veh` |
| none | nothing: the tour is left out |

<details>
<summary>Make the columns from a survey that has a vehicle number and a number of people</summary>

In the survey's `inputs:`, give tours a function, `python: adapters.py:tours`, and write it beside project.yaml:

```python
import polars as pl


def tours(world, df):
    people, vehicle = pl.col("people_in_vehicle"), pl.col("vehicle_num").cast(pl.String)
    return df.with_columns(
        vehicle_occup_1=pl.when(people == 1).then(vehicle),
        vehicle_occup_2=pl.when(people == 2).then(vehicle),
        vehicle_occup_3_5=pl.when(people >= 3).then(vehicle),
    )
```

</details>

<details>
<summary>Does it find the right values? 5,000 households of the Bay Area example</summary>

A run of the MTC starter chose 8,667 vehicles, and one for each tour at each number of people. We took these for a survey
and fitted every coefficient, on 4 cores:

| Model | Choices | Alternatives | Fitted | Within 1.96 standard errors of the run's value | Bundle | Fit |
| --- | --- | --- | --- | --- | --- | --- |
| Vehicle type | 8,667 | 500 | 100 of 124 | 98 | 12 s | 44 s |
| Vehicle allocation | 51,456 | up to 5 | 43 of 44 | 43 | 0.6 s | 2 s |

By chance alone about 1 in 20 would fall outside. The other coefficients are held, as these choices cannot tell them.

</details>
