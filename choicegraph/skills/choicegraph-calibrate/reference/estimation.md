<!-- Copied from docs/estimation.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Estimation

> **Experimental.** The settings and the files may change.

**`choicegraph estimate` finds the coefficients that make what a survey's people chose most likely.** This page takes you
from a survey to fitted values that your project uses, with tour and trip modes as the example. Nothing of the project
changes until you accept the values.


The model you fit is the one you run: its own spec, skims and engine compute what each coefficient multiplies (the
*bundle*). So a coefficient means the same in the fit as in a run.

**Coming from ActivitySim:** one command writes the bundle and fits it, with no other tool. A project made by
`choicegraph import activitysim` already says which coefficients to fit. Both tools fitted ActivitySim's own example survey:
[how close they are](#beside-activitysims-own-tool).

You make a small project of the survey. Then set the estimation up [in the app](ui-estimate.md), or write one file,
`estimations/NAME/estimation.yaml`, and use four commands:

```console
$ choicegraph check my_project --estimation modes          # check it
$ choicegraph estimate modes my_project                   # fit, and write a report
$ choicegraph run my_project --scenario modes_estimated   # try the new values
$ choicegraph estimate modes my_project --accept          # make them the project's own
```

In a notebook, [`cg.Estimation`](https://cg.amarin.dev/stable/api/fit.html) does the same and returns every step as a table. So does [an AI chat](https://cg.amarin.dev/stable/ai-chat-fit.html).


| To fit | Read first |
| --- | --- |
| modes, cars, or how many work and school tours | this page |
| where people go | [Destinations](estimation-models.md#destinations), [a sample of zones](estimation-models.md#a-sample-of-zones) and [the size of a zone](estimation-models.md#the-size-of-a-zone) |
| when tours leave and return, the other tours a day has room for, or where stops are | [Tours in rounds](estimation-models.md#tours-in-rounds) |
| day patterns, or who goes on a joint tour | [Choices made together](estimation-models.md#choices-made-together) |
| vehicle types, or the vehicle of a tour | [Vehicles](estimation-models.md#vehicles) |

To see a fit before you write your own, run [`examples/mtc/estimate`](https://cg.amarin.dev/stable/examples.html#mtcestimate): it fetches a survey and
fits 24 models in about a minute and a half.

## Estimate a model

### 1. Make a project of the survey

It [extends](https://cg.amarin.dev/stable/concepts/changing-a-project.html#extending-another-project) yours and has the survey's own tables, with the
choices as columns:

```yaml
# survey/project.yaml
extends: ../my_project
skims: ../../my_project/inputs/skims.omx    # from the survey's inputs/ folder
inputs:
  tours: tours               # a run makes these two tables; the survey observed them
  trips: trips
  persons: survey_persons    # a file that has another name than your project's
```

The files go in the survey's own `inputs/` folder. `inputs:` holds [only what differs](https://cg.amarin.dev/stable/models/inputs.html#over-another-project):
households and zones are read as your project reads them, from files of the same names.

| The survey has | Do this |
| --- | --- |
| every column the models read | nothing more |
| a column your project does not declare, such as a weight or a choice under another name | declare it in an `entities.yaml` of the survey's own |
| no column that another model chooses, such as a tour's start | add it to the survey's table: it must be observed |
| no column that a step works out, such as accessibility | list that step in a `package.yaml` of the survey's own. The models need not be there |

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  trips: {key: trip_id, attrs: [reported_mode, expansion_factor]}
```

```yaml
# survey/packages/activitysim/package.yaml
package: activitysim
steps:
  # an import from ActivitySim has one step here: accessibility
  accessibility: [accessibility_peak, accessibility_offpeak]
```

`check` (step 4) names the step that makes a missing column.

The survey does not take your project's `sample:`, nor the stages and loops of its `run:`, and it needs no input that the
models do not read, such as a road network. Keep changed coefficients in your project, not in the survey's. A calibration can
work out its [targets](calibration-targets.md#targets-from-a-survey) from the same survey project.

### 2. Name the models

[The app writes this file for you](ui-estimate.md). By hand, in your project:

```yaml
# my_project/estimations/modes/estimation.yaml
survey: ../../../survey              # from this file's folder
models:
  tour_mode_choice:                  # observed in the column it writes, tours.tour_mode
  trip_mode_choice:
    observed: trips.reported_mode    # or in another column
    weight: trips.expansion_factor   # leave out to count every chooser once
```

- A yes or no may be observed in any True/False column.
- For alternatives that are the rows of a grid (`alternatives_from: {grid: ...}`), the column holds the row's number, from 0.
- Two models of one name, in two packages, go in two estimations.

### 3. Say which coefficients to fit

**An imported project has this already**: a `<spec>.parameters.yaml` beside each spec, with ActivitySim's own coefficients.
Where ActivitySim's spec has the numbers themselves (most of ARC's), that file holds them all, so name the ones to fit yourself.

Otherwise add `parameters:` to estimation.yaml. The shortest way fits every coefficient the survey can tell, each by itself,
and holds the rest:

```yaml
parameters:
  - rows: {trip_mode_choice: "*"}
    group: each
```

Or name them. A coefficient belongs to one entry:

```yaml
parameters:
  - rows: {trip_mode_choice: "asc[*/bus]"}      # name[index/alternative]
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

A row of the CSV for several keys (`work|school`) is one cell. `group:` says how many numbers the cells get. For a constant
with a cell per income and mode:


| `group:` | Fits |
| --- | --- |
| nothing, or `one` | **one number for all the cells of the entry**. Cells that differ now become equal, and `check` says so |
| `each` | a number for every cell |
| `name`, `index`, `alt` or a list of them | a number for each value of these |

| Also in an entry | |
| --- | --- |
| `keep_sign: true` | the number does not cross 0. When the choices want it on the other side, it stops at 0 and the report says so |
| `move: [-0.5, 0.5]` | how far it may go from where it is |
| `bounds: [0, 1]` | where it must stay |

`choicegraph schema my_project --vscode` makes VS Code check these files as you type.

### 4. Check it, then fit

`check --estimation` loads no data. `estimate` checks each observed choice, then fits:

```console
$ choicegraph check my_project --estimation modes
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

Many choosers [left out](#who-is-left-out) for one reason point at the spec, the skims or the coding of the survey. A
coefficient that is [held](#what-is-held) keeps its value.

### 5. Read the report

`runs/modes/estimation/report.md` has each coefficient before and after, its standard error, and what was held and why. It
sets the share of each mode as observed beside the shares by the present and the fitted values. Look there first when a
constant is fixed, held or shared.

This is a fit of tour modes to a made-up survey of 5,000 households, so the answer is known: its people mind time in the vehicle
1.4 times as much as the project says.


Before the fit the project has too many people walking and too few sharing a car. After it, each share is within half a
percentage point of the survey's, and every purpose's 95% range has the 1.4 in it.

**Warnings.** choicegraph also says which fitted numbers may [make no sense](https://cg.amarin.dev/stable/ai-chat-fit.html#warnings).

### 6. Try the new values, then keep them

They are a [scenario](https://cg.amarin.dev/stable/scenarios.html), so your project has not changed yet:

```console
$ choicegraph run my_project --scenario modes_estimated
$ choicegraph estimate modes my_project --accept
```

`--accept` does not fit again. It writes each number where the value it replaces stands, and leaves the rest of the file as it
was. When you changed a value in the scenario's CSV by hand, that one is written, and `--accept` says so.

It also puts `covariance.csv` into `estimations/modes/`: how far each number may be from its estimate, and which of them go together. A
[study](https://cg.amarin.dev/stable/studies.html#coefficients-that-you-estimated) reads it, and gives a forecast [the range that the survey's errors leave](https://cg.amarin.dev/stable/how-sure.html).

<details>
<summary>Which file it writes to, and when it refuses</summary>

| the value stands in | what `--accept` does |
| --- | --- |
| a CSV of your project, as in one made with `choicegraph new` or by the import | writes it there |
| a CSV of the project that yours `extends:`, or of an extension | writes a row to `coefficients/<model>.csv`, and names that file under [`coefficients:`](https://cg.amarin.dev/stable/concepts/changing-a-project.html#extending-another-project) in project.yaml |
| `coefficients:` in project.yaml, or a CSV of changed rows that it names already | writes it there |

It refuses, and writes nothing, when:

- the last fit did not settle
- a fitted model has changed since: a coefficient, a constant, its spec or a logsum it reads
- one line of project.yaml, as `asc[*/walk]: 0.5`, stands for numbers that the fit tells apart

</details>

### 7. Try another way to write the model

First see where the saved base run and the survey differ. These run nothing:

```console
$ choicegraph estimate modes my_project --look               # by which columns they are furthest apart
$ choicegraph estimate modes my_project --look distance      # what each group chose
$ choicegraph estimate modes my_project --coefficients       # what each one is of, and worth in minutes of riding
```

[Compare specifications](compare-specifications.md): copies of the model with other terms or nests, fitted to the same survey, and the best one written to your project.

## Several models, in order

A destination model reads the logsum of tour mode choice: how easy each zone is to reach by all the modes together. So
fit the modes first. Models are fitted in the order of `models:`, and each one reads the new values of those before it:


```yaml
models:
  tour_mode_choice:                 # fitted first
  non_mandatory_tour_destination:   # its logsum has the new tour mode values
    observed: tours.destination
```

- In the wrong order, `check` and `estimate` stop and print the right one.
- You can also accept the modes first and fit the destination in an estimation of its own.
- When a fit does not settle, the models that read its logsum are not fitted. The others are. No value is kept.
- The standard errors take the logsum as known: its own error is not in them.
- A step that runs before the models, such as disaggregate accessibility, has the project's old values. `check` and the
  report name it.

**Models that share a coefficients file are fitted together**, as ActivitySim's tour mode and at-work subtour mode are. So are
models that one entry of `parameters:` names together.

## What is fitted

Plain and nested logit, with each coefficient that multiplies something in the utilities:

- **Two coefficients may multiply each other**, as in cost times the value of time. The cost may start at 0 or with the wrong
  sign. But when `keep_sign: true` stops the cost at 0 and its value of time is fitted too, the fit does not settle, as the
  two would run away together.
- **An entry for a model in estimation.yaml replaces its `.parameters.yaml` whole.** `fixed:` always counts. The report says
  which file was used.
- **One number for cells that differ now** can fit worse than the values they have. The report warns when it does.
- **Some names are taken.** A coefficient cannot be called `fixed`, `chosen`, `alternative` or `sample_correction`, nor a weight
  of a size `base`. `check` says so.

### Nest scales

Name a nest's scale as any coefficient: `mu[TRANSIT]`. It is fitted between 0 and the scale of the nest around it (1 for the
outermost). Its t in the report says whether the nest is there: how far the scale is below the one around it, in standard errors.

A scale that reaches the one around it stops there, and the report says the nest changes nothing. A scale you hold limits
those inside it and around it too.

### Weights of the survey

`weight:` names a column of the model's own table. When the weight is the household's, give the table a
[derived column](https://cg.amarin.dev/stable/concepts/entities.html) in the survey, and write `weight: tours.household_weight`:

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  households: {key: household_id, attrs: [survey_weight]}
  tours: {key: tour_id, derived: {household_weight: person.household.survey_weight}}
```

- An empty weight leaves the row out. Text that is no number stops the estimation, which names it.
- Weights count as shares: doubling them all changes nothing. The report says how many choosers of equal weight would say as much.
- The log-likelihoods are weighted sums, so do not test one model against another with their difference.

### What is held

A coefficient the survey cannot tell keeps its value. The report names each one and says why:

| Why it is held | |
| --- | --- |
| too few choices tell | fewer than 10 choosers ask for a higher value, or for a lower one. `min_choosers:` in estimation.yaml sets the number |
| changes no one's choice, or no chooser reads it | |
| only moves together with others | the choices give their sum or their ratio, not each. One is held, as a rule the last; name another in `fixed:` to hold that one |
| inside a term | a power, such as a Box-Cox one |
| the unit of its size, or 0 in its size | [the size of a zone](estimation-models.md#the-size-of-a-zone) |

This is judged where the fit starts, and again where it settles. If the choices tell a number by then, such as a value of time
when the cost started at 0, the fit goes on with it.

If two or more numbers run away together, one goes back to its value and is held. A constant and a column do that when the
column is the same for nearly everyone, or when it settles the choice: everyone below some distance walks and no one above it
does, which larger and larger values fit better and better.

**Standard errors** are robust and take the choices of a household together, because one household's choices are not
independent. They take what is held as known.

## Who is left out

A chooser is left out, and counted, when the model could not have made its choice. `left_out.parquet` in each model's folder
names them.

| Reason | Usually |
| --- | --- |
| no observed choice | the question was not answered |
| no weight, or one that is not above 0 | |
| the observed choice is not an alternative of the model | another code or spelling: recode the survey's column |
| a utility is blank | a value the model reads is missing: in a term, in `availability:`, in the model whose logsum it reads, a link (a tour with no person), or the zone or period a skim is read by. The line names the column |
| no alternative is available to them | with a sample of zones, also when the sample model leaves them no zone |
| the observed alternative is not available to them | the survey and the model disagree: a transit trip where the skims have no transit |
| the observed alternative is switched off | the same, where the spec uses a -999 term. Or a coefficient is in the wrong unit now, such as dollars an hour for dollars a minute |
| the sample model gives the observed alternative no chance | the same, with [a sample of zones](estimation-models.md#a-sample-of-zones) |

A formula can hide a missing value: `where(start <= 5, 'EA', ..., 'EV')` makes a tour with no start hour an evening tour.
Have the survey check for it, and the estimation stops with the tours' ids:

```yaml
# survey/packages/activitysim/entities.yaml
entities:
  tours: {key: tour_id, checks: [{that: isnull(start) == 0, says: a tour has a start hour}]}
```

## The files

`runs/modes/estimation/` holds the result, with a folder for each model, and `runs/modes/specifications/NAME/` that of a specification.

<details>
<summary>What each file holds</summary>

| File | A row per | Holds |
| --- | --- | --- |
| `report.md` | | the fit, to read |
| `estimates.csv` | number | the value before and after, its standard error, or why it is held. For one number of several cells, `before` is their mean; `before_lowest` and `before_highest` say how far they differ |
| `warnings.csv` | warning | what may make no sense, and the coefficients that it is of |
| `cells.csv` | cell of a coefficients file | the value before and after |
| `shares.csv` | alternative of a model | how many chose it, and its share as observed, by the present values and by the fitted ones |
| `covariance.csv` | number with a standard error | how it goes with the others of its fit, for a [study](https://cg.amarin.dev/stable/studies.html#coefficients-that-you-estimated) |
| `fit.json` | | log-likelihoods, steps, whether each fit settled, and what the models were, for `--accept` |
| `<model>/` | | the bundle it was fitted to, and `likelihood.parquet`: how likely each choice is by the fit |

</details>

<details>
<summary>The files of a bundle, and how to use one in a fit of your own</summary>

`choicegraph estimate modes my_project --bundle-only` writes the bundles and stops. It replaces the last fit's report, so
`--accept` then needs a new fit.

| File | A row per | Holds |
| --- | --- | --- |
| `utilities/*.parquet` | chooser and alternative it can choose | `chosen`, `fixed`, and a column per coefficient: what it multiplies. With a sample of zones, `sample_correction` too, which `fixed` includes |
| `choosers.parquet` | chooser | `observed`, `weight`, `household` and the columns the model reads |
| `coefficients.csv` | value | the model's coefficients and constants, as they are now |
| `patterns.parquet` | combination | for a [choice made together](estimation-models.md#choices-made-together): how many of its members take each alternative. The files of `utilities/` then have the number of members first in their names |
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

In `bundle.json`, `held` names the values that no column stands for, because they are inside a term (a Box-Cox power).
`logsums_of` names the models whose logsum this one reads. They have the project's coefficients, or new ones for the models
of `logsums_with_fitted`, which were fitted before.

</details>

## Beside ActivitySim's own tool

This is the survey of ActivitySim's own estimation example, fitted by both tools. Each dot is a coefficient, and on the dashed
line the two agree:


<details>
<summary>What was compared, and what is left out of the chart</summary>

- **The utilities are ActivitySim's**: for every tour and trip by every mode, and every zone its destination models sample,
  the largest difference is 0.000004.
- **Cars and free parking**: 49 of 55 coefficients are within a tenth of a standard error. The other six are not shown, as
  only sums of them count: everyone in the survey lives in San Francisco, so a constant and its San Francisco one move together. The
  sums agree. We [hold one of the two](#what-is-held); ActivitySim moves both, and some run off (one is 568, ours is 10).
- **Where people go**: all 39 are within 1.1 standard errors. They need not be equal, as ActivitySim fits to a sample of zones.
  The survey's destinations look almost random: even fitted, these models are less likely than an equal chance for every zone.
  So they check the tool, and say nothing about how far people travel.
- **Tour and trip modes** are not in the chart. ActivitySim's tool fits them a little differently from how ActivitySim runs them.
  With the same model and the same coefficients the two agree within 0.005 standard errors.
  [The example's README](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/estimate#readme) says what differs.
- ActivitySim made this survey with a model run. It checks the tool, not how San Francisco travels.

</details>

For a fit to a real survey, see [the estimates of South East Queensland](https://cg.amarin.dev/stable/brisbane-estimates.html).

## Two traps

- **A child who is driven to school did not choose the car.** In a project with ActivitySim's school escorting, a later step gives the child the mode of
  the parent who drives. The survey says "car" for that child, and the fit would take it for the child's own choice: the school coefficients come out
  too much in favour of the car. *What to do:* give those tours an empty [weight](#weights-of-the-survey), which leaves them out.
- **Your own Python in `prepare:` can see too much.** A survey holds the whole day from the start. At work tours, a run has made no shopping tours
  yet, but the survey's table has them. A function that counts a person's other tours finds 3 in the survey and 0 in a run, and the fitted coefficient
  is wrong. *What to do:* have the function keep only the rows that earlier steps make, such as those of one `tour_category`. `check` names each model
  that has such a function. The hours that later models choose are empty in both.

