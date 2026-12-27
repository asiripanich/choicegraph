# Estimation

:::{note}
**Experimental.** The settings and the files may change.
:::

`choicegraph estimate` finds the coefficients that make what a survey's people chose most likely:

```{raw} html
:file: _generated/showcase/estimation-flow.html
```

The model is the one you run. Its spec, its skims and its engine compute what each coefficient multiplies (the
*bundle*), so an estimated coefficient means the same in the fit as in a run.

Here is a fit of tour modes to 5,000 households of the Bay Area example. The survey is made up, so the answer is known: its
people mind time in the vehicle 1.4 times as much as the project says. The fit starts from the project's values:

```{raw} html
:file: estimation_output/fit.html
```

Before the fit the project has too many people walking and too few sharing a car. After it, each share is within half a
percentage point of the survey's, and every purpose's 95% range has the 1.4 in it.

And here is the survey of ActivitySim's own estimation example, fitted by both tools. Each dot is a coefficient, and on the
dashed line the two agree:

```{raw} html
:file: estimation_output/activitysim.html
```

You can run it: [`examples/mtc_estimation`](examples.md#mtc_estimation) fetches the survey and fits 24 models in about a minute
and a half.

<details>
<summary>What was compared, and what is left out of the chart</summary>

- **The utilities are ActivitySim's**: for every tour and trip by every mode, and every zone its destination models sample,
  the largest difference is 0.000004.
- **Cars and free parking**: 49 of 55 coefficients are within a tenth of a standard error. The other six are not shown, as
  only sums of them count: everyone in the survey lives in San Francisco, so a constant and its San Francisco one move together. The
  sums agree. We [hold one of the two](#what-is-held); ActivitySim moves both, and some run off (one is 568, ours is 10).
  CI fits these two models again on every change and compares them with the published values, and all 24 of the example at night when code changed.
- **Where people go**: all 39 are within 1.1 standard errors. They need not be equal, as ActivitySim fits to a sample of zones.
  The survey's destinations look almost random: even fitted, these models are less likely than an equal chance for every zone.
  So they check the tool, and say nothing about how far people travel.
- **Tour and trip modes** are not in the chart. ActivitySim's tool fits them a little differently from how ActivitySim runs them.
  With the same model and the same coefficients the two agree within 0.005 standard errors. The example's `README.md` says what differs.
- ActivitySim made this survey with a model run. It checks the tool, not how San Francisco travels.

</details>

## Estimate a model

**1. Make a project of the survey.** It [extends](concepts/packages.md#extending-another-project) yours and has the
survey's own tables, with the choices as columns:

```yaml
# survey/project.yaml
extends: ../my_project
skims: ../../my_project/inputs/skims.omx    # from the survey's inputs/ folder
inputs:
  tours: tours               # a run makes these two tables; the survey observed them
  trips: trips
  persons: survey_persons    # a file that has another name than your project's
```

The files are in the survey's own `inputs/` folder. `inputs:` holds [only what differs](models/inputs.md#over-another-project) from your
project's, so households and zones are read as your project reads them, from files of the same names.

A column that your project does not declare, such as an observed choice under another name or a weight, goes in an
entities.yaml of the survey's own:

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  trips: {key: trip_id, attrs: [reported_mode, expansion_factor]}
```

When the survey's files hold every column the models read, that is all. When they lack one, `lint` names the step that
makes it. If another model chooses it (a tour's start), the survey must hold it. If a step works it out (accessibility), list
that step in a package.yaml of the survey's own; the models need not be there:

```yaml
# survey/packages/activitysim/package.yaml
package: activitysim
steps:
  accessibility: [accessibility_peak, accessibility_offpeak]    # an import from ActivitySim has one: accessibility
```

The survey does not take your project's `sample:`, nor the stages and loops of its `run:`, and it needs no input that the
models do not read, such as a road network. Keep changed coefficients in your project, not in the survey's.
A calibration can work its [targets](calibration.md#targets-from-a-survey) out from the same survey project.

**2. Name the models**, in your project:

```yaml
# my_project/estimations/modes/estimation.yaml
survey: ../../../survey                 # from this file's folder
models:
  tour_mode_choice:                     # observed in the column the model writes, tours.tour_mode
  trip_mode_choice:
    observed: trips.reported_mode       # or in another column
    weight: trips.expansion_factor      # leave out to count every chooser once
```

A yes or no may be observed in any True/False column. For alternatives that are the rows of a grid
(`alternatives_from: {grid: ...}`) the column holds the row's number, from 0. Two models of one name, in two packages, go in
two estimations.

**3. Say which coefficients to fit.** A project made by `choicegraph import activitysim` has this already: a
`<spec>.parameters.yaml` beside each spec, with ActivitySim's own coefficients. Where ActivitySim's spec has the numbers
themselves (most of ARC's), that file holds them all, so name the ones to fit yourself. Otherwise add it to estimation.yaml. The
shortest way fits every coefficient the survey can tell, each by itself, and holds the rest:

```yaml
parameters:
  - rows: {trip_mode_choice: "*"}
    group: each
```

Or name them. A coefficient belongs to one entry:

```yaml
parameters:
  - rows: {trip_mode_choice: "asc[*/bus]"}      # name[index/alternative], as in the coefficients CSV
    group: index                                # one number for each value of the index
  - rows: {trip_mode_choice: [b_time, b_wait]}  # one number for all these cells
    name: time
  - rows: {trip_mode_choice: b_cost}
    keep_sign: true
fixed:
  trip_mode_choice: ["asc[*/walk]"]             # cells that keep their values
```

| In `rows:` and `fixed:` | Picks |
| --- | --- |
| `asc` | every cell of that name |
| `asc[*/bus]` | `*` is any text |
| `asc[low/bus\|rail]` | either |
| `asc[[*]/bus]` | only the CSV's own `*` row |
| `{re: "^asc"}` | what the regular expression finds |

| `group:` | Fits |
| --- | --- |
| nothing, or `one` | **one number for all the cells of the entry**. Cells that differ now become equal, and `lint` says so |
| `each` | a number for every cell |
| `name`, `index`, `alt` or a list of them | a number for each value of these |

For a constant with a cell per income and mode:

```{raw} html
:file: _generated/showcase/estimation-groups.html
```

A row of the CSV for several keys (`work|school`) is one cell. `choicegraph schema my_project --vscode` makes VS Code check
these files as you type.

**4. Check it, then fit:**

```console
$ choicegraph lint my_project --estimation modes
$ choicegraph estimate modes my_project
modes: 2 models on the tables of /work/survey
  runs first: accessibility_peak, accessibility_offpeak
  tour_mode_choice  observed: tours.tour_mode
  trip_mode_choice  observed: trips.reported_mode, weighted by trips.expansion_factor
  fits 279 coefficients of tour_mode_choice
  fits 264 coefficients of trip_mode_choice
tour_mode_choice: writing the bundle
tour_mode_choice: 35,609 of 35,788 choosers written
  left out 179: the observed alternative is not available to them: DRIVE_HVY 54, WALK_HVY 22, WALK_LRF 20, ...
...
```

Then, for each model, what the fit did. This one is of 5,000 made-up households in the Bay Area example:

```text
trip_mode_choice: 95 of 264 coefficients fitted to 43,580 choosers
  log-likelihood -18,338.1 now, -18,291.3 fitted; 4 steps, 9.4 s
  held 100: too few choices tell
  held 69: changes no one's choice
```

`lint --estimation` loads no data. `estimate` checks each observed choice. A long fit says how far it is.

A list of several models is fitted [one after the other](#several-models-in-order).

**5. Read `runs/modes/estimation/report.md`, and try the new values.** They are a scenario, so your project has not changed.
The report sets the share of each mode as observed beside the shares by the present and the fitted values; look there
first when a constant is fixed, held or shared:

```console
$ choicegraph run my_project --scenario modes_estimated
$ choicegraph estimate modes my_project --accept
```

`--accept` makes them the project's own, each where the value it replaces stands, so the numbers beside a model are the ones it
uses:

| the value stands in | what `--accept` does |
| --- | --- |
| a CSV of your project, as in one made with `choicegraph new` or by the import | writes it there and leaves every other character as it was |
| a CSV of the project that yours `extends:`, or of an extension | writes a row to `coefficients/<model>.csv`, and names that file under [`coefficients:`](concepts/packages.md#extending-another-project) in project.yaml |
| `coefficients:` in project.yaml, or a CSV of changed rows that it names already | writes it there |

It does not fit again. When you changed a value in the scenario's CSV by hand, that one is written, and `--accept` says so.
It refuses, and writes nothing, when the last fit did not settle, or when a fitted model has changed since: a coefficient, a
constant, its spec or a logsum it reads. It refuses too when one line of project.yaml, as `asc[*/walk]: 0.5`, stands for
numbers that the fit tells apart.

## What is fitted

- **Plain and nested logit**, with each coefficient that multiplies something in the utilities. Two may multiply each other,
  as in cost times the value of time. The cost may start at 0 or with the wrong sign. When it has `keep_sign: true` and
  the choices want it on the other side of 0, it stops at 0 and the report says so. If a value of time that multiplies it is
  fitted too, the fit does not settle, as the two would run away together.
- **Models that share a coefficients file are fitted together**, as ActivitySim's tour mode and at-work subtour mode
  are. So are models that one entry of `parameters:` names together.
- **An entry for a model in estimation.yaml replaces its `.parameters.yaml` whole.** `fixed:` always counts. The report says
  which file was used.
- **One number for cells that differ now** can fit worse than the values they have. The report warns when it does.
- **The scales of nests**, each between 0 and that of the nest around its own ([more](#nest-scales)).
- **The weights in the size of a zone** ([more](#the-size-of-a-zone)).
- `move:` and `bounds:` limit a number: `move: [-0.5, 0.5]` from where it is now, `bounds: [0, 1]` in all. Without them it
  goes where the choices take it.
- A coefficient cannot be called `fixed`, `chosen`, `alternative` or `sample_correction`, nor a weight of a size `base`: the
  bundle has columns of those names. `lint` says so.

### Several models, in order

A destination model reads the logsum of tour mode choice: how easy each zone is to reach by all the modes together. So
fit the modes first. Models are fitted in the order of `models:`, and each one reads the new values of those before it:

```{raw} html
:file: _generated/showcase/estimation-order.html
```

```yaml
models:
  tour_mode_choice:                 # fitted first
  non_mandatory_tour_destination:   # its logsum has the new tour mode values
    observed: tours.destination
```

- In the wrong order, `lint` and `estimate` stop and print the right one.
- You can also accept the modes first and fit the destination in an estimation of its own. Its logsum has the accepted values.
- When a fit does not settle, the models that read its logsum are not fitted. The others are. No value is kept.
- The standard errors take the logsum as known: its own error is not in them. The report says so.
- A step that runs before the models, such as disaggregate accessibility, has the project's old values. Lint and the
  report name it.

### Tours in rounds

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
  scheduled. `examples/mtc_estimation/survey/adapters.py` makes it from the tours' types.
- **The hours of a joint tour are those of everyone on it.** They come from the survey's `joint_tour_participants`, a row
  for each person on each joint tour. Lint asks for the table when a model needs it.
- **A stop is chosen on the way to the end of its leg**, so trip destination reads the time from there to where the leg ends.
  Give the trips their own start (`trips.origin`) and `trips.school_escort`, true or false, when the project has escorting.

### Vehicles

```{raw} html
:file: _generated/showcase/video-estimate-vehicles.html
```

A household's vehicles are chosen one by one, and each depends on those before it: a household with an SUV may want no
second one. A survey has them all at once, so each is fitted with only the earlier ones in view:

```{raw} html
:file: _generated/showcase/estimation-vehicles.html
```

Then each tour takes one of them. A run asks this three times, as it does not know yet how many will be in the vehicle. A
survey knows, so it fills one cell for a tour:

```{raw} html
:file: _generated/showcase/estimation-vehicle-use.html
```

```yaml
models:
  vehicle_type_choice:    # observed: vehicles.body_type, age, fuel_type
  vehicle_allocation:     # observed: tours.vehicle_occup_1, _2 and _3_5
```

| The survey's table | Holds |
| --- | --- |
| `vehicles` | a row for each vehicle: its `household`, its number there (`vehicle_num`, from 1), and `body_type`, `age` and `fuel_type`, which say its type |
| `tours` | `vehicle_occup_1`, `vehicle_occup_2` and `vehicle_occup_3_5`, the vehicle by the number of people in it. Declare them in the survey's entities.yaml, and leave out a column you have nothing for |

- **A cell of `tours` holds** the vehicle's number (`2`), its type as a run writes it (`SUV_4_Gas`), or `non_hh_veh` for a vehicle
  from outside the household. A tour with no vehicle has empty cells, and is left out.
- **What follows from the type is filled in**: a vehicle's range, fuel use and cost per mile come from the table of types.
- **A vehicle whose type is not in that table** is left out, and still counts for the ones after it.
- **Number the vehicles in the order your model takes them.** The survey rarely says which was bought first, and the terms on
  what the household already has are read in that order.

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

### Choices made together

Two models choose for several people at once: the household's day patterns (`activitysim.cdap`) and who goes on a joint tour
(`activitysim.participation`). They are fitted as they choose: the household, or the party, is one chooser, and its
alternatives are the combinations.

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
- The report's shares are of the members: how many took M, N and H.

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

### Destinations

A destination model is fitted over every zone, whatever its `sample:` says. The
rows are read from the bundle's files at each step, so memory does not grow with the survey. With 1,454 zones, on 4 cores:

| Tours | Bundle | Fit of 17 coefficients | Own memory of the command | Disk |
| --- | --- | --- | --- | --- |
| 7,312 | 8 s | 3.5 s | 1.0 GB | 88 MB |
| 29,824 | 37 s | 15 s | 1.1 GB | 352 MB |

With 10 weights of the size among 29 coefficients, the fit of 7,312 tours takes 8 s.

#### A sample of zones

With tens of thousands of zones, every zone for every chooser is too much to write and read. Fit to a sample:

```{raw} html
:file: _generated/showcase/estimation-sample.html
```

```yaml
models:
  workplace_location:
    sample: 200                     # draws for each chooser
```

Each chooser draws that many zones from the model's own [`sample:` model](models/spec.md#sampling-alternatives), and the
zone they chose is put in. The utilities are corrected for the draws, so the coefficients are those of the choice among
all the zones, not among the sample.

<details>
<summary>How much a sample saves, and what it costs in standard errors</summary>

Two simulated surveys, fitted on 4 cores (of a slower machine than the table above). The errors are the coefficients' standard errors, as a multiple of those with
every zone (the median, and the largest):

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

- **The number is yours to pick**, and need not be the `size:` a run draws. More draws give smaller standard errors, up to
  those of every zone; the standard errors in the report count what the sample leaves out. A number at or above the number of
  zones takes every zone.
- **Draws are with replacement**, whatever `method:` the spec has. The likely zones are drawn several times, so 200 draws
  give fewer than 200 zones.
- **Log-likelihoods are of the choice among the sampled zones.** Compare them only between fits of the same sample. The same
  survey and number of draws give the same sample, as long as the sample model's coefficients are the same.
- **A run that draws few zones does not quite follow the model.** With 30 draws, 76% of San Diego's tours went to a zone
  within a mile; by the same coefficients over every zone it is 80%. If a run misses the survey's distances though the fit
  matches them, raise `size:` in the spec's `sample:`.
- A chooser whose zone the sample model gives no chance is left out, and counted.
- The spec needs a `sample:` model to draw from.

**Shadow prices are left out**: a school or work location model is fitted as if each zone had room for all who want it, and
a choice among dwellings as if each were free.

### Nest scales

Name a nest's scale as any coefficient: `mu[TRANSIT]`. Its t in the report says whether the nest is there: how far the scale
is below that of the nest around its own (1 for the outermost), in standard errors.

A scale that reaches the one around it stops there, and the report says the nest changes nothing. A scale you hold limits
those inside it and around it too.

### The size of a zone

In `log(1 + p.size_jobs * dest.jobs + p.size_homes * dest.homes)`, `size_jobs` and `size_homes` are weights:

- **Only their ratio says much, so one weight is held as the unit**: the one that makes up most of the size of the zones
  people chose. The report names it. Hold another in `fixed:` to make it the unit, or fit every weight with
  `hold_size_unit: false`. Segments whose sizes share a weight have one unit in all.
- **A weight of 0 stays 0.** To see whether a column belongs in the size, start its weight above 0. One that falls to a
  thousandth of its start is reported as going to zero.
- **A weight stops at a thousand times its start**, and the report says so. The unit then often adds next to nothing: hold
  another weight in `fixed:`.
- A weight has a standard error and no t, as it cannot be below 0.
- The term is `log(...)` or `log1p(...)`, with or without a coefficient before it. A number before it (`0.5 * log(...)`)
  leaves the weights held.
- The size must be the same for everyone, or everyone of a segment (`p.size_jobs[income_group]`): it reads only
  `dest.` columns. The weights of another keep their values.

An import from ActivitySim lists the weights above 0 of its size terms, and has the zeros under `fixed:`.

### Weights of the survey

`weight:` names a column of the model's own table. When the weight is the household's, give the table a
[derived column](concepts/entities.md) in the survey, and write `weight: tours.household_weight`:

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  households: {key: household_id, attrs: [survey_weight]}
  tours: {key: tour_id, derived: {household_weight: person.household.survey_weight}}
```

An empty weight leaves the row out. Text that is no number stops the estimation, which names it.

Weights count as shares: doubling them all changes nothing. The report says how many choosers of equal weight would say as
much. The log-likelihoods are weighted sums, so do not test one model against another with their difference.

### What is held

A coefficient the survey cannot tell keeps its value. The report names each one and says why it is held:

| Why it is held | |
| --- | --- |
| too few choices tell | fewer than 10 choosers ask for a higher value, or for a lower one. `min_choosers:` sets the number |
| changes no one's choice, or no chooser reads it | |
| only moves together with others | the choices give their sum or their ratio, not each. One is held, as a rule the last; name another in `fixed:` to hold that one |
| inside a term | a power, such as a Box-Cox one |
| the unit of its size, or 0 in its size | [the size of a zone](#the-size-of-a-zone) |

What is held is judged where the fit starts, and again where it settles. If the choices tell a number by then, such as a
value of time when the cost started at 0, the fit goes on with it. If two or more run away together, one goes back to its
value and is held. A constant and a column do that when the column is the same for nearly everyone, or when it settles the
choice: everyone below some distance walks and no one above it does, which larger and larger values fit better and better.

**Standard errors** are robust and take the choices of a household together, because one household's choices
are not independent. They take what is held as known.

## Who is left out

A chooser is left out, and counted, when the model could not have made its choice:

| Reason | Usually |
| --- | --- |
| no observed choice | the question was not answered |
| no weight, or one that is not above 0 | |
| the observed choice is not an alternative of the model | another code or spelling: recode the survey's column |
| a utility is blank | a value the model reads is missing: in a term, in `availability:`, in the model whose logsum it reads, a link (a tour with no person), or the zone or period a skim is read by. The line names the column |
| no alternative is available to them | with a sample, also when the sample model leaves them no zone |
| the observed alternative is not available to them | the survey and the model disagree: a transit trip where the skims have no transit |
| the observed alternative is switched off | the same, where the spec uses a -999 term. Or a coefficient is in the wrong unit now, such as dollars an hour for dollars a minute |
| the sample model gives the observed alternative no chance | the same, with [a sample of zones](#a-sample-of-zones) |

`left_out.parquet` in each bundle names them. Many of one kind point at the spec, the skims or the coding.

A formula can hide a missing value: `where(start <= 5, 'EA', ..., 'EV')` makes a tour with no start hour an evening tour.
Have the survey check for it, and the estimation stops with the tours' ids:

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  tours: {key: tour_id, checks: [{that: isnull(start) == 0, says: a tour has a start hour}]}
```

## The files

`runs/modes/estimation/` holds the result:

| File | A row per | Holds |
| --- | --- | --- |
| `report.md` | | the fit, to read |
| `estimates.csv` | number | the value before and after, its standard error, or why it is held. For one number of several cells, `before` is their mean; `before_lowest` and `before_highest` say how far they differ |
| `cells.csv` | cell of a coefficients file | the value before and after |
| `fit.json` | | log-likelihoods, steps, whether each fit settled, and what the models were, for `--accept` |

and `runs/modes/estimation/<model>/` the bundle it was fitted to. `--bundle-only` writes the bundles and stops, for a fit of
your own. It replaces the last fit's report, so `--accept` then needs a new fit:

| File | A row per | Holds |
| --- | --- | --- |
| `utilities/*.parquet` | chooser and alternative it can choose | `chosen`, `fixed`, and a column per coefficient: what it multiplies. With a sample of zones, `sample_correction` too, which `fixed` includes |
| `choosers.parquet` | chooser | `observed`, `weight`, `household` and the columns the model reads |
| `coefficients.csv` | value | the model's coefficients and constants, as they are now |
| `patterns.parquet` | combination | for a [choice made together](#choices-made-together): how many of its members take each alternative. The files of `utilities/` then have the number of members first in their names |
| `parameters.parquet` | chooser | which row of `coefficients.csv` each coefficient reads (they may differ by purpose or income) |
| `alternatives.parquet` | alternative | for a model with size terms: what each weight multiplies, and the rest of the size |
| `bundle.json` | | the alternatives, the nests, the size terms, each coefficient's formula, what is held, and counts |
| `left_out.parquet`, `spec.yaml` | | who is not in the bundle, and the spec |

The utility is `fixed` plus each column times its coefficient, plus the size terms (`sizes` in `bundle.json`). In Python,
with your own values if you like:

```python
from choicegraph.core.estimation.bundle import Bundle

b = Bundle("my_project/runs/modes/estimation/tour_mode_choice")
values = b.coefficients["value"].to_numpy().copy()  # one per row of coefficients.csv
values[0] *= 1.1
b.utilities(values)  # tour_id, alternative, chosen, utility
```

`held` in `bundle.json` names the values that no column stands for, because they are inside a term (a Box-Cox power).
`logsums_of` names the models whose logsum this one reads. They have the project's coefficients, or new ones for the models
of `logsums_with_fitted`, which were fitted before.

## What it cannot do yet

- **A Python function of `prepare:`** reads the survey's tables whole. The hours that later models choose are empty for
  it, as in a run, but the tours they make are there. Lint names the models that have one.
- **Escorted schoolchildren.** In a project with ActivitySim's school escorting, a step after tour mode choice gives a child who is
  driven to school the driver's mode. So give those tours an empty weight: otherwise the fit takes the ride for the child's
  own choice, and the school coefficients come out wrong.
