# Targets, and how far to trust them

**A target can be a share, a count, a mean or any number a run gives, from a CSV or straight from your survey, and one
calibration can meet many of them across models.** This page shows how to write each kind, and how to tell whether the
result can be trusted. [Calibration](calibration.md) has the steps from first file to accepted result, and
[the calibration file](calibration-file.md) every key.

| You ask | Read |
| --- | --- |
| How do I calibrate two models at once? | [Several targets, several models](#several-targets-several-models) |
| My survey is small. Does that matter? | [How sure is a target?](#how-sure-is-a-target) |
| All targets are met. Are the shifts right? | [Does anything hold this shift?](#does-anything-hold-this-shift) |
| Must I write the target CSV? | [Targets from a survey](#targets-from-a-survey) |
| My number is not a share or a mean of a choice | [Any number a run gives](#any-number-a-run-gives) |
| I have traffic counts | [Calibrate to traffic counts](calibration-counts.md) |
| May I move a distance or time coefficient? | [Coefficients other than constants](#coefficients-other-than-constants) |
| The saved run is a little off its targets | [Is a gap real, or chance?](#is-a-gap-real-or-chance) |

## Several targets, several models

List all the targets and all the parameters in one file. They are solved together, not in turns:

```yaml
# calibrations/joint/calibration.yaml, with work_tour_modes.csv and work_distance.csv
description: work tour modes and the distance to work, together
targets:
  work_tour_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    file: work_tour_modes.csv
    tolerance: 0.01
  work_distance:
    summary: {from: persons, value: distance_to_work, bins: [0, 2, 5, 10, 15, 25, .inf]}
    file: work_distance.csv
    tolerance: 0.01
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    group: alt
    name: active
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {tour_mode_choice: "ASC_*[work/DRIVE_*]"}
    name: drive to transit
  - rows: {workplace_location: {re: "^dist_(2_5|5_15|15_up)$"}}   # a regular expression
    group: name
    move: [-0.3, 0.3]          # a distance coefficient moves by 0.3 at most
    bounds: [null, 0]          # and stays at or below 0, whatever the targets ask
    name: distance
```

This run is of the MTC starter without its [shadow prices](models/shadow-pricing.md):

```console
pass 1: 15 of 26 target rows inside, the furthest gap at 9.64 tolerances (9.9 s)
  solved in 9.2 s (39 model calls): expects the furthest gap at 0.46 tolerances
pass 2: 26 of 26 target rows inside, the furthest gap at 0.64 tolerances (9.8 s)
...
  shared ride: +0.4176
  ...
  distance {dist_2_5}: -0.0753
  distance {dist_5_15}: +0.0307
  distance {dist_15_up}: +0.0209
```

A mode constant also moves workplaces, through the mode choice logsum, and a further workplace changes the modes. The solve
measures what each shift does to every target row, in every model, then moves all the shifts together to make one sum as small as
it gets:

```text
sum over all target rows of   weight x (gap / tolerance) squared
```

When that leaves a row outside its tolerance and other shifts have every row inside, it takes the best of those.

When not all targets can be met, three things decide who gives way:

| to make a target count more | do this |
| --- | --- |
| ask for more precision | halve its `tolerance:`: the same gap then counts four times as much |
| say it matters more | give it a `weight:`: with `weight: 4` its rows count four times as much |
| mind its number of rows | every row counts, so a target of 20 rows weighs more than one of 6. Set `weight:` to even them out |

Use `weight:` only when two targets cannot both be met. How precise a target can be is for its data to say.

## How sure is a target?

```{raw} html
:file: _generated/showcase/video-how-sure-is-a-target.html
```

A share that a survey worked out from 19 tours is not known to a percentage point. Say how many **observations** are
behind each share, in an `n` column. `n` is the whole that the shares are of, here all the work tours of the car group, so it is
the same on each row of the group:

```csv
# calibrations/small_survey/survey.csv
car_group,way,target,n
a car each,drive alone,0.48951,286
a car each,bike,0.02447,286
fewer cars than workers,walk,0.01052,95
no car,shared ride,0.21052,19
...
```

```{raw} html
:file: _generated/showcase/calibration-sure.html
```

| choicegraph | how |
| --- | --- |
| **says how sure each row is** | its `error`: one standard error of a random sample, as a percentage of the target |
| **lets an unsure row pull less** | a row is held no tighter than two of its errors, however small `tolerance:` is |
| **warns of the rows it is least sure of** | from an error of 25%, and more strongly over 50% |

```console
$ choicegraph check . --calibration small_survey
...
calibrations/small_survey/calibration.yaml: target work_modes: 19 rows (n 19 to 286; 17 held to twice their sampling error, wider than the tolerance), ...
calibrations/small_survey/calibration.yaml: warning: work_modes: 6 of 19 rows have far too few observations: an error over 50% of the target: a car each, walk (2 observations, error 70%); ...
calibrations/small_survey/calibration.yaml: warning: work_modes: 4 of 19 rows have few observations: an error of 25% to 50% of the target: a car each, bike (7 observations, error 37%); ...
```

A warning changes nothing. **You choose** what to do with such a row: keep it, leave it out with `no` in a `use` column, or
take small groups together. A row left out still appears in the results, so you see how far the model is from it.

After the passes, `calibrate` also warns of a **shift** when at least three quarters of what decides it comes from rows it warned
of. The same 19 tours matter little where one constant serves all car groups, and decide everything where the group has a constant
of its own.

```text
warning: the shift walk rests on few observations: work_modes fewer cars than workers, walk; work_modes a car each, walk; ...
```

**Does it help?** We drew eight surveys of 400 work tours from a run with six known shifts, and calibrated to each survey with
and without `n`. With it, the shifts ended nearer the right ones in seven of the eight, and a third as far off overall
(0.38 against 1.13). Without it, the calibration chased the few people who walked.

```{raw} html
:file: _generated/showcase/calibration-surveys.html
```

<details>
<summary>What to write as <code>n</code>, and how the error is worked out</summary>

| target | `n` is | error, as a share of the target |
| --- | --- | --- |
| a share `p`, also of `bins:` | **all** the observations of the group: every work tour of the car group, not the ones by bike | √((1 − p) / (p × n)) |
| a count | the observations counted, before any weights | 1 / √n |
| a mean or a sum | shown, and nothing more: the error depends on how much the values vary. Write a `tolerance` | |

So a rare choice needs a far larger survey than a common one:

| share | error with 30 | with 100 | with 1,000 | needed for an error of 25% |
| --- | --- | --- | --- | --- |
| 50% | 18% | 10% | 3% | 16 |
| 10% | 55% | 30% | 9% | 144 |
| 1% | 182% | 99% | 31% | about 1,600 |

- **Uneven weights** make a survey worth less than its number of records. Write its effective number: the sum of the
  weights, squared, divided by the sum of the squared weights.
- **Leave `n` blank** where the value is a full count, such as a census or ticket sales. The row keeps its tolerance.
- **A row with a `tolerance` of its own** keeps it: you have said how precise it is.
- **`widen: false`** on a target keeps `tolerance:` for all its rows. `warn: [10%, 30%]` sets other levels to warn at.
- **`count`** is the observations of the row itself, such as the tours by bike: the share times `n`, unless the CSV has a
  `count` column. The warnings and the report show it. The error comes from `n`.

</details>

## Does anything hold this shift?

```{raw} html
:file: _generated/showcase/video-can-you-trust.html
```

A calibration can meet every target and still find the wrong number, when another number would meet them as well. So
at the end `newton` measures how far each shift **could be off**: how far it could go, the other shifts making up for it, before
the target rows came out one tolerance further off. The report and `shifts.csv` say it for every shift, and `calibrate` warns of
one that could be off by a quarter or more of the way between its limits:

```text
warning: the targets barely hold 1 of the 3 shifts: logsum (+0.1315, could be 0.51 off). Such a shift could be that far from its value, the others making up for it, before the target rows came out one tolerance further off. ...
```

We tried it on 5,000 households of the MTC starter, with targets made by a run whose shifts were known. All the target rows were
met each time, and each shift came as near the right one as its column says:

| what was moved | right | found | could be off |
| --- | --- | --- | --- |
| the constant of walk to transit | +0.40 | +0.42 | 0.03 |
| the scale of the nest of car modes | +0.25 | +0.24 | 0.14 |
| time in the vehicle, per minute | −0.0050 | −0.0057 | 0.0010 |
| the first two miles to work, per mile | −0.30 | −0.26 | 0.07 |
| the mode choice logsum in workplace location | +0.30 | +0.13 | **0.51** |

For a shift it warns of, do one of these:

- **Add a target that tells it from the others**, such as mode shares by distance for a coefficient of time.
- **Give its cells one shift with others** that do the same job, with `group:` or in one entry.
- **Leave it out**, and keep the value it was estimated at.

A narrower `move:` only limits how wrong the shift can be. The targets hold it no better, and the warning stays.

**It is not a standard error.** It takes the targets as right, at the tolerances you wrote, and looks only near the shifts
found. A target [counted from each rerun](#any-number-a-run-gives) counts by what the reruns have shown of it. Two shifts that do
the same job are both named.

## Targets from a survey

```{raw} html
:file: _generated/showcase/video-calibrate-to-your-survey.html
```

If you have the survey itself, you need no target CSV. Name the survey, and choicegraph works out each target from it, with
the same summary that it uses for the run:

```{raw} html
:file: _generated/showcase/calibration-survey.html
```

```yaml
# calibrations/work_modes/calibration.yaml
survey: ../../../survey                # the survey's project, from this file's folder
targets:
  work_modes:                          # tolerance: and no file: it comes from the survey
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    tolerance: 0.01
```

The survey is a small project that [extends yours](estimation.md#estimate-a-model) and has the survey's tables. It is the
one `choicegraph estimate` reads, so one survey project serves both.

`check` and `calibrate` write the targets to a CSV for you to see, with two numbers beside each share that say
[how sure the row is](#how-sure-is-a-target):

```csv
# calibrations/work_modes/survey/work_modes.csv
# count: the tours of the row; n: all the tours its share is of
tour_mode,target,count,n
DRIVEALONEFREE,0.3083804143126177,655,2124
WALK_LOC,0.14689265536723164,312,2124
TAXI,0.0032956685499058377,7,2124
...
```

`target` is `count` ÷ `n`: 655 of the 2,124 work tours drive alone, 30.8%. The 7 taxi tours pull less than the 655, and are
warned of.

Here are the work tours of 2,000 San Francisco households, from ActivitySim's estimation example (a survey made with a
model run, so it checks the tool, not how San Francisco travels). Six constants moved. Of 14 modes, 7 were inside the tolerance
before and all are after three passes, in 20 seconds:

```{raw} html
:file: _generated/showcase/calibration-from-survey.html
```

**Expansion weights** go under `survey:`, by table. A count or a sum needs them, since it is of everyone:

```yaml
survey:
  project: ../../../survey
  weights: {tours: person.weight_day, households: 20}    # a column, a path to one, or one number for every row
```

A table's own `weight` column counts without being named.

<details>
<summary>What is counted, names, and how to change a target by hand</summary>

- **To leave a row out or give it a tolerance of its own**, copy the CSV beside `calibration.yaml`, edit the copy and
  name it with `file:`. The one in `survey/` is written anew each time. Targets with a `file:` can stand beside ones from the survey.
- **Names must be the project's.** Where the survey calls a mode or a column something else, say so with `rename:` under its
  `inputs:`, or with a [`python:` adapter](concepts/packages.md). A column of its own, such as a weight, goes in its
  entities.yaml.
- **Rows with no answer are left out**: a tour with no mode, or with no weight. The output says how many.
- **A mode nobody in the survey used** has no row, so nothing holds it. Give it a row in a copy of the CSV if it should
  stay at 0.
- **With weights**, `target` is the weighted share, `count` is still the tours counted, each as one, and `n` is what the survey is
  worth: the sum of the weights, squared, divided by the sum of the squared weights. Tours of one person are alike, so the true
  error is somewhat larger.
- **A Python summary** of `summaries.yaml` works too: `NAME: {value: share, tolerance: 0.05}`. The text and whole-number
  columns of its table are the groups, and a column `n` the observations.
- **A step of the survey's own** `package.yaml` runs when it makes a column that a summary reads.

</details>

## Any number a run gives

```{raw} html
:file: _generated/showcase/video-calibrate-to-any-number.html
```

Some numbers follow from no model's probabilities: the share of households where everybody stays at home, a median
commute, the mode of the tour that a trip belongs to. They can be targets too. Name the target that the shift moves,
with `link:`, and choicegraph runs the models again in each pass and counts it.

```python
# packages/activitysim/counts.py
def home_all_day(persons):
    homes = persons.group_by("household").agg(home=(pl.col("cdap_activity") == "H").all())
    return homes.select(share=pl.col("home").mean())
```

```yaml
# packages/activitysim/models/summaries.yaml
summaries:
  home_all_day: {python: counts.home_all_day, reads: [persons.cdap_activity, persons.household]}

# calibrations/home/calibration.yaml
targets:
  home_all_day: {file: home_all_day.csv, value: share, tolerance: 0.005}
parameters:
  - rows: {cdap: "coef_H_*"}
    name: home together
    link: home_all_day        # a higher shift gives more of it; else {target: home_all_day, direction: down}
```

```{raw} html
:file: _generated/showcase/calibration-counted.html
```

The first step is a guess, and each pass shows what the shift really did. Once two passes have the target between
them, the next goes between the two. Here the fourth pass comes within the half point allowed:

```console
$ choicegraph calibrate home
...
  target home_all_day: 1 row, counted from each rerun
pass 1: 0 of 1 target rows inside, the furthest gap at 3.80 tolerances (0.1 s)
  counted: home_all_day is 0.041 against 0.06
...
pass 4: 1 of 1 target rows inside, the furthest gap at 0.96 tolerances (0.1 s)
  counted: home_all_day is 0.0552 against 0.06
```

Such a target can stand beside ones that are worked out from probabilities, in one calibration. Prefer those where you
have the choice: they need fewer passes and have no drawing noise.

- **Mind the noise.** In the example, 12 random seeds gave from 5.5% to 6.7% of the 5,000 households, so a tolerance
  under about half a point cannot be told from chance. Take more households, or a wider tolerance.
- **Name the columns under `reads:`** (`persons.cdap_activity`). A pass stops after the last step that changes what the summary
  reads: with the whole table (`persons`), it runs until the last step that writes to it.
- **Give each number one shift.** That took four or five passes in our trials. With several shifts linked to a number, or
  several numbers to a shift, it takes more, and you may need more than the 6 `passes:`.

<details>
<summary>Missing rows, and links that go the wrong way</summary>

- **A row that nobody chose is 0.** A summary by mode has no row for a mode without a trip. After the first pass that row is
  taken as 0 when the target's `value:` is a column named `count`, `sum` or `share`. The line on the saved run at the end
  says `no value for train`, as a run cannot tell such a row from a misspelt name.
- **What stops the calibration:** a missing row in the first pass, or in any pass when the column has another name, such as `trips`
  (call it `count`), and a row that is there with an empty value, as a share of nobody is.
- **The link says which way.** If the number goes the other way than the link says, by more than its tolerance, the
  output names it. Check `direction:`, or whether something else moves the number.
- **Shifts that take from each other are fine.** More tours by train leave fewer by bus, so the shift of one moves the
  number of the other too. `link:` need not say so: the passes show it.

</details>

## Coefficients other than constants

`rows:` takes any coefficient. But a constant moves only its own alternative. The scale of a nest, or what a mile, a minute or a logsum
weighs, changes **how people react**, and so what the model says of a new line, a toll or another year. Move one only when a
target speaks about it, and set its limits:

| coefficient | a target that holds it | limits |
| --- | --- | --- |
| distance to work or school | the lengths of those trips, in `bins:` | `bounds: [null, 0]`, and `move:` of a few tenths a mile |
| a nest's scale | the shares inside the nest, for groups that differ in cars or income | none needed: it stays above 0 and no larger than the scale of the nest around it |
| the size of a zone, by kind of job | jobs or workers by zone group and segment | `keep_sign: true`, and `move:` of about the size of the coefficients |
| a mode choice logsum in another model | hard to find: shares of places by how well transit serves them | `bounds: [0, 1]` |
| time and cost | best left alone | |

```yaml
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {tour_mode_choice: "mu[AUTO]"}           # stays between 0 and 1 by itself
    name: nest of car modes
  - rows: {workplace_location: {re: "^dist_(0_1|1_2)$"}}
    move: [-0.3, 0.3]                               # per mile
    bounds: [null, 0]
    name: a mile to work
```

**Leave time and cost as they were estimated.** Together they say what an hour is worth, which decides what a project is worth.
Shares of today's modes say little about it: a time coefficient that is too weak and a constant that is too low give nearly the
same shares. When the values are wrong, [estimate them](estimation.md) on a survey of what people chose. When you must move them,
move both by one ratio in a scenario, or keep time within a small `move:` and compare the value of time before and after.

- **The default range is made for constants.** `move: [-5, 5]` has no meaning for a coefficient of minutes, where 0.01 is a lot.
  The warning of [a shift that nothing holds](#does-anything-hold-this-shift) compares with the limits, so it is only as good as they are.
- **Mind the unit.** A shift is written with six decimals. For a distance in metres that is too coarse: write the spec in
  kilometres or miles.
- **Two nests, one inside the other,** that both move are kept apart: their scales can meet halfway between their starting values,
  and `check` says how far each may go. With one entry and `group: one` they move together.

## Is a gap real, or chance?

A calibration works on **expected** values, worked out from the models' probabilities. The saved run is one set of random
draws, so its values differ a little. In the [joint example](#several-targets-several-models) all 26 rows are inside, and in the
saved run 25 are: one drive alone share was drawn 1.1 points under its target. The smaller the sample, the larger this noise, and
calibrating again does not remove it.

To see how much a change from the base may be chance, compare the two runs. Each change has [the range it lies in](how-sure.md#chance-shown-by-itself):

```console
$ choicegraph compare work_modes
```

The `noise` column of `outputs/<package>/targets/` says for one run how large the drawing noise of a share is.

## More examples

### Shares within groups, a shift for each group

Mode shares differ by how many cars a household has, and the MTC spec has a set of constants for each group
(`ASC_no_auto`, `ASC_auto_deficient`, `ASC_auto_sufficient`). `within:` makes shares for each group, and `group: name` a shift
for each.

<details>
<summary>The files, and what the calibration says</summary>

```yaml
# packages/activitysim/entities.yaml: only what the project adds
entities:
  tours:
    key: tour_id
    derived:
      car_group: where(person.household.auto_ownership == 0, 'no car', where(person.household.auto_ownership < person.household.num_workers, 'fewer cars than workers', 'a car each'))
```

```csv
# calibrations/work_modes_by_cars/work_modes_by_cars.csv: a tolerance of its own for a row of a small group
car_group,tour_mode,target,tolerance
a car each,DRIVEALONEFREE,0.4506,
a car each,SHARED2FREE,0.2021,
fewer cars than workers,SHARED2FREE,0.2711,0.015
no car,TNC_SINGLE,0.2033,0.03
no car,WALK_LOC,0.252,0.03
...
```

```yaml
# calibrations/work_modes_by_cars/calibration.yaml
description: work tour mode shares for each car group
targets:
  work_modes_by_cars:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode, within: [car_group]}
    file: work_modes_by_cars.csv
    tolerance: 0.01
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    group: name               # one shift each for ASC_no_auto, ASC_auto_deficient and ASC_auto_sufficient
    move: [-2, 2]
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    group: name
    move: [-2, 2]
    name: walk to transit
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    group: alt                # one shift for walk and one for bike, over the three car groups
    move: [-1, 1]
    name: active
watch: [trips_by_mode_count]
```

```console
pass 1: 12 of 24 target rows inside, the furthest gap at 10.77 tolerances (8.0 s)
pass 2: 21 of 24 target rows inside, the furthest gap at 1.31 tolerances (9.6 s)
...
pass 4 is kept and run to the end, the run that is saved (19.8 s)
done in 110.7 s after 6 passes: 22 of 24 target rows inside (two passes in a row got no nearer; the best one is kept)
  shared ride {ASC_no_auto}: -2.0000 (at its limit)
  shared ride {ASC_auto_deficient}: +0.4312
  shared ride {ASC_auto_sufficient}: +0.4238
  walk to transit {ASC_no_auto}: +0.3965
  ...
```

Car ownership is chosen after the workplace in this model, so the shifts also move tours between the groups. That is why it took
more passes than the others.

</details>

**A shift at its limit** means the targets ask for something the `parameters:` rows cannot give. Here two rows of the no-car group
stay outside: its taxi and ride-hail share is too high, and no shift moves it, so the solve pushed the group's shared ride
constants to their limit. Add the rows that can (here the ride-hail constants), or accept the gap.

### A target that is reported and not calibrated

```yaml
targets:
  work_tour_modes: {summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}, file: work_tour_modes.csv, tolerance: 0.01}
  trip_modes:
    summary: {from: trips, share_of: trip_mode}
    file: trip_modes.csv
    tolerance: 0.02
    objective: false           # only compared with its target, before and after
```

`objective: false` is for a target you want to see and not chase, or one that no parameter here can move. The report has
its gaps before and after, as the full runs drew them. `watch:` is the same without a target.

### A project with a demand and supply loop

A model inside a [loop](models/loops.md) cannot be calibrated from its probabilities, and `check` says so (a target of
[traffic counts](calibration-counts.md) runs the loop whole in each pass). Give `run:` a second [flow](concepts/packages.md)
that runs the demand once on the project's skims, and name it in the calibration:

```yaml
# project.yaml
run:
  full:
    - aequilibrae.free_flow
    - loop: {name: demand_supply, max_iterations: 10, until: {demand_change: 0.01}, steps: [activitysim, aequilibrae.assign]}
    - activitysim.outputs
  demand: [activitysim]        # the demand once, on the skims the project has
```

```yaml
# calibrations/work_modes/calibration.yaml, one line more
run: {flow: demand}
```

```console
$ choicegraph calibrate work_modes              # passes of the flow `demand`
$ choicegraph run --scenario work_modes         # the loop, with what the calibration found
```

The calibration holds the road and transit times fixed. Have it hold the ones that the loop settles on, or the loop
moves the choices away from the targets again: run the loop first, and lay its newest skims over the project's. The loop does not
change by this, as it starts from its own free flow times:

```yaml
# project.yaml
skims: [skims.omx, ../runs/base/state/skims/iter_05]    # the path from the folder of the skims, inputs/ here
```

[The Bay Area's models](bay-area-calibration.md) were calibrated this way: with the times of the loop, 1.6 times as many tours
walked to BART as with the skims that came with the data.

To have every run of the project report a target, the loop's too, write it in
[`summaries.yaml`](models/summaries.md#targets) instead of the calibration file.
