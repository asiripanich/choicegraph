# Calibration

`choicegraph calibrate` moves the coefficients you name until the [summaries](models/summaries.md) you name meet
their targets, all of them together and across models. Nothing of the project changes until you accept the result.

![How a calibration runs: one checkpoint, passes that stop after the last model a target needs, and a solve between passes that reruns nothing](calibration.svg)

You write one file, `calibrations/NAME/calibration.yaml`, with the target CSVs beside it, or the name of [your survey](#targets-from-a-survey). Then four commands:

```console
$ choicegraph lint . --calibration work_modes    # what will move, and for which targets
$ choicegraph calibrate work_modes               # find the shifts, run them, report
$ choicegraph compare work_modes                 # what else moved, beside the base run
$ choicegraph calibrate work_modes --accept      # make the result the project's own
```

Or use the [browser app](ui.md#a-calibration): it shows what a calibration will move, starts it, draws each pass while it runs, and
opens the report.

[![A calibration running in the browser app: a bar for each pass, with 16, 24 and 25 of 27 target rows met, and pass 4 running](ui-calibrate.png)](ui.md#a-calibration)

## How to

The example is a project made with `choicegraph new myregion`, a copy of the MTC starter, with 5,000 households of
the MTC region. Its work tours share rides and take transit less than the targets say. The targets are invented.

### 1. Write the calibration

```text
calibrations/work_modes/
  calibration.yaml
  work_tour_modes.csv
```

```yaml
# calibrations/work_modes/calibration.yaml
description: work tour mode shares to the survey
targets:
  work_tour_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    file: work_tour_modes.csv
    tolerance: 0.01
    source: 2023 household travel survey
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
```

```csv
# calibrations/work_modes/work_tour_modes.csv
tour_mode,target
DRIVEALONEFREE,0.384
SHARED2FREE,0.209
SHARED3FREE,0.144
WALK,0.038
WALK_LOC,0.066
...
```

- A **target** is a summary, the CSV of what it should be, and a tolerance: how far the model may be and still count
  as inside. 0.01 of a share is one percentage point.
- A **parameters** entry picks cells of a model's coefficients CSV with a [row pattern](#row-patterns) and moves them
  by one number, a **shift**. `group: alt` gives each alternative a shift of its own.

Here 41 cells move as 5 shifts.

### 2. Check it

```console
$ choicegraph lint . --calibration work_modes
```

Lint loads no data. It says how many cells will move, which steps a pass runs, and which models each target is worked
out from. It writes `calibrations/work_modes/parameters.csv`: every cell that may move, with its value, its limits and
its targets. Read that file before a long calibration.

<details>
<summary>What lint prints, and what to read in it</summary>

```console
$ choicegraph lint . --calibration work_modes
calibrations/work_modes/calibration.yaml: 5 shifts on 41 cells of tour_mode_choice.csv
calibrations/work_modes/calibration.yaml: a pass reruns from school_location and stops after atwork_subtour_mode_choice; the pass kept runs on to the end and is saved; 9 steps read a changed file: activitysim.school_location, activitysim.workplace_location, activitysim.mandatory_tour_scheduling_work, activitysim.mandatory_tour_scheduling_school and 5 more
calibrations/work_modes/calibration.yaml: target work_tour_modes: 20 rows, worked out from the probabilities of tour_mode_choice, atwork_subtour_mode_choice
calibrations/work_modes/calibration.yaml: note: work_tour_modes: school_escort_tour_modes changes tours.tour_mode after tour_mode_choice. A pass runs past it, what it changed is counted in, and the rows it changed answer no shift
  shared ride: 10 cells of tour_mode_choice, now -1.46997 to -0.338031; may move -5 to +5; targets: work_tour_modes
  active {WALK}: 3 cells of tour_mode_choice, now 0.0532653 to 5.76722; may move -5 to +5; targets: work_tour_modes
  active {BIKE}: 3 cells of tour_mode_choice, now -1.58002 to 3.19401; may move -5 to +5; targets: work_tour_modes
  walk to transit: 15 cells of tour_mode_choice, now -0.891651 to 5.03542; may move -5 to +5; targets: work_tour_modes
  drive to transit: 10 cells of tour_mode_choice, now -1.00455 to 0.100816; may move -5 to +5; targets: work_tour_modes
calibrations/work_modes/calibration.yaml: the 41 cells that may move are listed in calibrations/work_modes/parameters.csv
```

- **Where a pass starts.** The mode choice logsums of the location models also read `tour_mode_choice.csv`, so a pass
  starts at school location. The cells change once, for all nine steps that read the file.
- **Where a pass stops.** After at-work subtour mode choice, the last model the target is worked out from. The trip
  models after it run once, at the end.
- **The note** is about [a later step that changes the choice](#where-a-pass-stops): school escorting.

</details>

### 3. Run it

```console
$ choicegraph calibrate work_modes
...
pass 1: 13 of 20 target rows inside, the furthest gap at 9.22 tolerances (8.5 s)
  solved in 1.9 s (14 model calls): expects the furthest gap at 0.19 tolerances
pass 2: 20 of 20 target rows inside, the furthest gap at 0.21 tolerances (8.0 s)
...
pass 2 is kept and run to the end, the run that is saved (9.9 s)
done in 32.9 s after 2 passes: 20 of 20 target rows inside (every calibrated target row is inside its tolerance)
  shared ride: +0.4011
  active {WALK}: +0.6785
  active {BIKE}: -0.2649
  walk to transit: +0.7345
  drive to transit: -0.2222
```

A gap is counted in tolerances: 1.00 is the edge of the tolerance, and under 1 is inside. To try a calibration quickly,
run it on a sample with `--sample 10%`; run the final one on the households the model is used with.

### 4. Look at what it did

`choicegraph ui` shows the report on its [Results tab](ui.md#the-report-of-a-calibration): click a target row to see what moved it.

[![The report of a calibration in the browser app: 24 of 27 target rows met, the three still off, and every row before and after beside its target](ui-calibration.png)](ui.md#the-report-of-a-calibration)

There is a file too. `runs/work_modes/` is a full saved run with the shifts in. `runs/work_modes/calibration/report.html` is the picture
below, then the shifts, the cells and the passes. This one is of the [joint calibration](#several-targets-several-models):

![The report of a calibration of work tour modes and distance to work: a dot for each target row shows its gap to the target before (hollow) and after (filled), in tolerances; after, all 26 are inside the band](_static/calibration/report.png)

<details>
<summary>Every file of the report</summary>

In `runs/work_modes/calibration/`:

| file | what it holds |
| --- | --- |
| `report.html` | the picture above, the shifts, the cells, the passes and the watched summaries |
| `shifts.csv` | each shift: its value, its limits, whether it ended at a limit, how many cells it moves, and [how far off it could be](#does-anything-hold-this-shift) (`newton` only) |
| `cells.csv` | each cell: model, the CSV that gives its value, name, index, alternative, value before and after |
| `parameters.csv` | the parameter table lint writes: each cell with its bounds, group, linked targets and `link:` rows |
| `targets.csv` | each target row: target, tolerance, the [observations behind it](#how-sure-is-a-target) and their error, value and gap before and after, inside or not, calibrated or only reported, and the value the saved run drew |
| `progress/` | what [`--resume`](#carry-on-a-calibration-that-stopped) goes on from |
| `passes.csv` | each pass: rows inside, the furthest gap, seconds, and the model calls of its solve |
| `sensitivity.csv` | what one unit of each shift does to each target row, measured at the shifts kept (`newton` only) |
| `watch/<summary>.csv` | each watched summary before and after, as the full runs drew it |
| `about.json` | how it ended and what each target counts, for `choicegraph ui` |

The folder stays when the scenario is run again, until the next calibration of the same name.

</details>

### 5. Keep it

The shifts are a [scenario](scenarios.md), `scenarios/work_modes.yaml`, with the moved rows in a CSV beside it. Run it
and compare it as any scenario:

```console
$ choicegraph run                                     # the base, if it has not been run
$ choicegraph compare work_modes                      # what else moved
$ choicegraph calibrate work_modes --accept           # make it the project's own
```

`--accept` runs nothing. It writes the moved numbers into the model's own CSV, where they stand, and leaves every other
character as it was:

```console
$ choicegraph calibrate work_modes --accept
packages/activitysim/models/tour_mode_choice.csv: 41 cells written
scenarios/work_modes.yaml taken away: the project itself is calibrated now
```

Two cases are different:

| the number stands in | what `--accept` does |
| --- | --- |
| [`coefficients:`](concepts/packages.md#changing-a-few-coefficients) in `project.yaml`, as `coef_ivt[work]: -0.02`, or a CSV of changed rows that it names | writes it there |
| a CSV of the project that yours [extends](concepts/packages.md#extending-another-project), or of an extension | writes only the moved rows to `coefficients/<model>.csv`, and names that file under `coefficients:` in `project.yaml`. The parent's file does not change |

A later calibration of the same cells writes into the same places again. To drop a result instead, delete
`scenarios/work_modes.yaml` and its CSVs, or calibrate again: it starts over from the project's own coefficients.
A calibration that is stopped (Ctrl-C) or fails puts the last result, its scenario and its saved run, back as it
was. While it runs, the last saved run waits in `runs/NAME.before`, as for any run, with its scenario beside it; one
killed outright leaves them there, and the next calibration of the name puts the scenario back before it starts. A
calibration of a name that is still running is refused. A stopped one [can be carried on](#carry-on-a-calibration-that-stopped).

<details>
<summary>When <code>--accept</code> refuses</summary>

- When a cell no longer holds the value the calibration started from. Calibrate again.
- When the scenario's CSVs have a row the calibration did not move. A value you changed in the scenario by
  hand, or a row you took out, is accepted as the scenario has it, and `--accept` says so: what
  `run --scenario` runs is what is written.
- When `--name` gives another run than the one the scenario came from.
- When the rows go to a new CSV and `project.yaml` says the model takes no changed rows (`tour_mode_choice: null` under
  `coefficients:`). Name the changed rows yourself.
- When one line of `project.yaml` gives several of the numbers, as `asc[*/walk]: 0.5`, and they are no longer the same.
  Write a line for each.
- When the scenario itself gives values. `--accept` reads the CSVs that the calibration wrote beside it.

Nothing is written when any cell is refused. If the project does not read as it should with the new files, or one can't be
written, `--accept` puts every file back and keeps the scenario.

</details>

## Carry on a calibration that stopped

```{raw} html
:file: _generated/showcase/video-carry-on-a-calibration.html
```

A calibration keeps what each pass gave, so one that was stopped, that failed, or that used up its `passes:` goes on from its
last pass:

```console
$ choicegraph calibrate work_modes
...
pass 2: 13 of 14 target rows inside, the furthest gap at 1.04 tolerances (3.0 s)
^C
its 2 passes are kept: choicegraph calibrate work_modes --resume carries on from there

$ choicegraph calibrate work_modes --resume
...
  carries on after pass 2, which is run once more
pass 2: 13 of 14 target rows inside, the furthest gap at 1.04 tolerances (3.0 s)
  solved in 2.0 s (12 model calls): expects the furthest gap at 0.96 tolerances
pass 3: 14 of 14 target rows inside, the furthest gap at 0.94 tolerances (2.9 s)
...
done in 12.0 s after 3 passes: 14 of 14 target rows inside (every calibrated target row is inside its tolerance)
```

```{raw} html
:file: _generated/showcase/calibration-resume.html
```

It ends in the same coefficients as a calibration that never stopped. Going on costs one pass, and the steps before the first
model the shifts change: the models' probabilities are not kept, because they can take gigabytes, so the last pass gives them again.

| To | Write |
| --- | --- |
| go on after Ctrl-C, a full disk or a killed process | `--resume` |
| allow more passes than the first time | `--resume --passes 10`: ten in all, the ones done included |
| go on after a target, a tolerance or a limit was changed | `--resume`: it starts over, and tries the best shifts so far in its second pass |

`--sample` and the other options of the run are the ones it had; you need not give them again.

In the [browser app](ui.md#a-calibration), the same is a button: **Carry on from pass 2**.

<details>
<summary>What it checks before it goes on</summary>

- **The coefficients.** A shift goes on only if its cells hold the values it started from. When you accepted the result or edited
  the CSV since, a shift would count twice, so it starts from 0 again; when that is so for every shift, `--resume` is refused.
- **The calibration.** If its targets, its method, its limits or the run's options are not as they were, the output names what changed, and what
  the passes had shown is dropped. Only the shifts are taken over.
- **Everything else.** The pass that is run once more must give the values it gave before. If it does not, the project or its
  data has changed, and the calibration starts over in the same way.
- **A calibration that is done** is not carried on: every row is inside, or no move brings the values nearer.

The passes are in `runs/NAME/calibration/progress/`, small files. When the last result was put back after a stop, they are beside it,
and that result can still be accepted.

</details>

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

**How they are balanced.** A solve first measures what each shift does to every target row, in every model. A mode
constant also moves workplaces, through the mode choice logsum, and a further workplace changes the modes. The solve
sees both effects, then moves all the shifts together to make one sum as small as it gets:

```text
sum over all target rows of   weight x (gap / tolerance) squared
```

When the smallest sum leaves a row outside its tolerance and other shifts have every row inside, it takes the ones of those with the smallest sum.
Before 0.3 it kept the smallest sum, and it measured only once how the targets answer the shifts. So a calibration made before may give other shifts
when you run it again, most of all where its targets cannot all be met.

So three things decide who gives way when not all targets can be met:

| to make a target count more | do this |
| --- | --- |
| ask for more precision | halve its `tolerance:`: the same gap then counts four times as much |
| say it matters more | give it a `weight:`: with `weight: 4` its rows count four times as much |
| mind its number of rows | every row counts, so a target of 20 rows weighs more than one of 6. Set `weight:` to even them out |

Use `weight:` only when two targets cannot both be met. How precise a target can be is for its data to say:

## How sure is a target?

```{raw} html
:file: _generated/showcase/video-how-sure-is-a-target.html
```

A share that a survey worked out from 19 tours is not known to a percentage point. Say how many **observations** are
behind each share, in an `n` column, and choicegraph does three things with it. `n` is the whole that the shares are of, here
all the work tours of the car group, so it is the same on each row of the group:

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

| it | how |
| --- | --- |
| **says how sure each row is** | its `error`: one standard error of a random sample, as a percentage of the target |
| **lets an unsure row pull less** | a row is held no tighter than two of its errors, however small `tolerance:` is |
| **warns of the rows it is least sure of** | from an error of 25%, and more strongly over 50% |

A warning changes nothing. **You choose** what to do with such a row: keep it, leave it out with `no` in a `use` column, or
take small groups together. A row left out still appears in the results, so you see how far the model is from it.

```console
$ choicegraph lint . --calibration small_survey
...
target work_modes: 19 rows (n 19 to 286; 17 held to twice their sampling error, wider than the tolerance), ...
warning: work_modes: 6 of 19 rows have far too few observations: an error over 50% of the target: a car each, walk (2 observations, error 70%); ...
warning: work_modes: 4 of 19 rows have few observations: an error of 25% to 50% of the target: a car each, bike (7 observations, error 37%); ...
```

After the passes, `calibrate` also warns of a **shift** that hardly anything else holds: at least three quarters of what decides it
comes from rows it warned of.

```text
warning: the shift walk rests on few observations: work_modes fewer cars than workers, walk; work_modes a car each, walk; ...
```

That depends on the model as much as on the survey. The same 19 tours matter little where one constant
serves all car groups, and decide everything where the group has a constant of its own.

**Does it help?** We let one run of the MTC starter play the region, with six known shifts, and drew eight surveys of 400 work
tours from it. Then we calibrated to each survey twice. With `n` counting, the shifts ended nearer the right ones in
seven of the eight, and less than half as far off overall (0.40 against 0.91). Without it, the calibration chased the
few people who walked. One survey went the other way: 400 tours are few, and `n` cannot add what they do not say.

```{raw} html
:file: _generated/showcase/calibration-surveys.html
```

<details>
<summary>What to write as <code>n</code>, and how the error is worked out</summary>

| target | `n` is | error, as a share of the target |
| --- | --- | --- |
| a share `p`, also of `bins:` | **all** the observations of the group, the same number on each of its rows: every work tour of the car group, not the ones by bike | √((1 − p) / (p × n)) |
| a count | the observations counted, before any weights | 1 / √n |
| a mean or a sum | shown, and nothing more: the error depends on how much the values vary, which `n` does not say. Write a `tolerance` | |

So a rare choice needs a far larger survey than a common one:

| share | error with 30 | with 100 | with 1,000 | needed for an error of 25% |
| --- | --- | --- | --- | --- |
| 50% | 18% | 10% | 3% | 16 |
| 10% | 55% | 30% | 9% | 144 |
| 1% | 182% | 99% | 31% | about 1,600 |

- A survey with uneven weights knows less than its number of records says. Write its effective number: the sum of the
  weights, squared, divided by the sum of the squared weights.
- Leave `n` blank where the value is a full count, such as a census or ticket sales. The row keeps its tolerance.
- A row with a `tolerance` of its own keeps it: you have said how precise it is.
- `widen: false` on a target keeps `tolerance:` for all its rows. `warn: [10%, 30%]` sets other levels to warn at.
- The warnings, the report and `targets.csv` also show each row's own **`count`**: the observations of the row itself, such as the
  tours by bike. It is the share times `n`, unless the CSV has a `count` column. It is there to read; the error comes from `n`.
- `targets.csv` has the tolerance used under `tolerance`, the one you wrote under `asked`, and `count`, `n`, `error` and `use`.

</details>

## Does anything hold this shift?

```{raw} html
:file: _generated/showcase/video-can-you-trust.html
```

A calibration can meet every target and still find the wrong number, when the targets would be met as well with another one. So
at the end `newton` measures how far each shift **could be off**: how far it could go, the other shifts making up for it, before
the target rows came out one tolerance further off. The report and `shifts.csv` say it for every shift, and `calibrate` warns of
one that could be off by a quarter or more of the way between its limits:

```text
warning: the targets barely hold 1 of the 3 shifts: logsum (+0.1315, could be 0.51 off). Such a shift could be that far from its value, the others making up for it, before the target rows came out one tolerance further off. ...
```

We tried it on 5,000 households of the MTC starter, with targets made by a run whose shifts were known. All the target rows were met each
time, and each shift came as near the right one as its column says:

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

<details>
<summary>What it is not</summary>

It is not a standard error of the coefficient. It says how much the targets, at the tolerances you wrote, leave open near the shifts found. It takes the targets
as right, and looks only at what the models' probabilities say. A target that is
[counted from each rerun](#any-number-a-run-gives) counts by what the reruns have shown of it. Two shifts that do the same job are both named,
as either could take the place of the other, as far as its limits let it.

</details>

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

The targets it makes are kept as a table, with two numbers from the survey beside each share:

```csv
# calibrations/work_modes/survey/work_modes.csv
# count: the tours of the row; n: all the tours its share is of
tour_mode,target,count,n
DRIVEALONEFREE,0.3083804143126177,655,2124
WALK_LOC,0.14689265536723164,312,2124
TAXI,0.0032956685499058377,7,2124
...
```

| column | what it is | here |
| --- | --- | --- |
| `target` | the share, `count` ÷ `n` (with weights, the weighted share) | 655 ÷ 2,124 = 30.8% drive alone |
| `count` | the tours of this row | 655 tours driving alone, and only 7 by taxi |
| `n` | **all** the tours the shares are of, so the same on every row | 2,124 work tours |

Together they say [how sure each row is](#how-sure-is-a-target): the 7 taxi tours pull less than the 655, and are warned of.

Here are the work tours of 2,000 San Francisco households, from ActivitySim's estimation example (a survey made with a
model run, so it checks the tool, not how San Francisco travels). Six constants moved. Of 14
modes, 7 were inside the tolerance before and all are after three passes, in 20 seconds:

```{raw} html
:file: _generated/showcase/calibration-from-survey.html
```

```console
$ choicegraph calibrate work_modes
work_modes: its target is from 2,124 tours of the survey project survey
...
  target work_modes: 14 rows (n 2,124; 7 held to twice their sampling error, wider than the tolerance), ...
...
done in 19.6 s after 3 passes: 14 of 14 target rows inside (every calibrated target row is inside its tolerance)
```

The last to come inside is driving to a local bus: 0.3% in the survey and 1.3% in the model. No shift was given to it, so the others
move a little further than they would have, to make room for it.

**Expansion weights** go under `survey:`, by table. A count or a sum needs them, since it is of everyone:

```yaml
survey:
  project: ../../../survey
  weights: {tours: person.weight_day, households: 20}    # a column, a path to one, or one number for every row
```

<details>
<summary>What is counted, and how to change a target by hand</summary>

- **The CSV is written for you to see**: `calibrations/NAME/survey/<target>.csv`, by `lint` and by `calibrate`, each time
  anew. To leave a row out or give it a tolerance of its own, copy the file beside `calibration.yaml`, edit the copy and
  name it with `file:`.
- **Rows that nobody told are left out**: a tour with no mode, or with no weight. The output says how many.
- **With weights**, `count` is still the tours counted, each as one, and `n` is what the survey is worth: the sum of the weights, squared, divided by the sum of the squared
  weights. It treats tours as separate observations. Tours of one person are alike, so the true error is somewhat larger.
- **A mode nobody in the survey used** has no row, so nothing holds it. Give it a row in a copy of the CSV if it should
  stay at 0.
- **A table's own `weight` column** counts without being named.
- **Names must be the project's.** Where the survey calls a mode or a column something else, say so with `rename:` under its
  `inputs:`, or with a [`python:` adapter](concepts/packages.md). A column of its own, such as a weight, goes in its
  entities.yaml.
- **A Python summary** of `summaries.yaml` works too: `NAME: {value: share, tolerance: 0.05}`. The text and whole-number
  columns of its table are the groups, and a column `n` the observations.
- **A step of the survey's own** `package.yaml` runs when it makes a column that a summary reads.
- Targets with a `file:` can stand beside these.

</details>

## Any number a run gives

```{raw} html
:file: _generated/showcase/video-calibrate-to-any-number.html
```

Some numbers follow from no model's probabilities: the share of households where everybody stays at home, a median
commute, the mode of the tour that a trip belongs to. They can be targets too. Name the shift that moves the number,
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
them, the next goes between the two. Here the constants pull harder than the guess says, so the third pass goes past
6%, and the fourth comes within the half point allowed. A target of 2% is out of reach: the shift ends at its limit, and
the output says so.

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

<details>
<summary>What to know before you use one</summary>

- **It has drawing noise.** In the example, 12 random seeds gave from 5.5% to 6.7% of the 5,000 households. A tolerance
  under about half a point there cannot be told from chance: take more households, or a wider tolerance.
- **A pass stops after the last step that changes what the summary reads.** So name the columns under `reads:`
  (`persons.cdap_activity`): with the whole table (`persons`), a pass runs until the last step that writes to it.
- **It needs passes.** Four or five in our trials: one number with one shift (above), and the share of trips by the mode of
  their tour, walk and bike with a shift each. More where one shift moves several numbers. `passes:` allows 6 unless
  given.
- **One shift for one number works best.** With several shifts linked to a number, or several numbers to a shift, the
  passes have to tell their effects apart.
- **Shifts that take from each other are fine.** More tours by train leave fewer by bus, so the shift of one moves the
  number of the other too. `link:` need not say so: the passes show it.
- **A row that nobody chose is 0.** A summary by mode has no row for a mode without a trip. In a later pass that row is
  taken as 0 when the target's `value:` is a column named `count`, `sum` or `share`. The line on the saved run at the end
  says `no value for train`, as a run cannot tell such a row from a misspelt name. In the first pass a missing row stops
  the calibration for that reason.
- **Two things still stop a later pass:** a missing row when the column has another name, such as `trips` (call it
  `count`), and a row that is there with an empty value, as a share of nobody is.
- **The link says which way.** If the number goes the other way than the link says, by more than its tolerance, the
  output names it. Check `direction:`, or whether something else moves the number.
- **A model inside a loop** still cannot be calibrated: use a flow without the loop, `run: {flow: NAME}`.

</details>

## Coefficients other than constants

`rows:` takes any coefficient: a nest's scale, or what a mile, a minute or a logsum weighs. The solve treats them as it does a constant.
But a constant moves only its own alternative. These change **how people react**, so they also change what the model says of
a new line, a toll or another year. Move one only when a target speaks about it, and set its limits:

| coefficient | a target that holds it | limits |
| --- | --- | --- |
| distance to work or school | the lengths of those trips, in `bins:` | `bounds: [null, 0]`, and `move:` of a few tenths a mile |
| a nest's scale | the shares inside the nest, for groups that differ in cars or income | none needed: it stays above 0 and no larger than the scale of the nest around it |
| the size of a zone, by kind of job | jobs or workers by zone group and segment | `keep_sign: true`, and `move:` of about the size of the coefficients |
| a mode choice logsum in another model | hard to find: shares of places by how well transit serves them | `bounds: [0, 1]` |
| time and cost | best left alone | |

**Leave time and cost as they were estimated.** Together they say what an hour is worth, which decides what a project is worth. Shares of today's modes say little about
it: a time coefficient that is too weak and a constant that is too low give nearly the same shares. When the values you have are wrong,
[estimate them](estimation.md) on a survey of what people chose. When you must move them, move both by one ratio in a scenario, or keep time within a small `move:` and compare
the value of time before and after.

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

Then read [how far each shift could be off](#does-anything-hold-this-shift).

<details>
<summary>Why the limits matter more here</summary>

- **The default range is made for constants.** `move: [-5, 5]` is wide for a constant and has no meaning for a coefficient of minutes, where 0.01 is a lot. The
  warning of a shift that nothing holds compares with the limits, so it is only as good as they are.
- **Mind the unit.** A shift is written with six decimals. For a distance in metres that is too coarse: write the spec in kilometres or miles.
- **Two nests, one inside the other,** that both move are kept apart: their scales can meet halfway between the values they have now. Lint says how far each may go.
  With one entry and `group: one` they move together.

</details>

## More examples

<details>
<summary>Shares within groups, a shift for each group</summary>

Mode shares differ by how many cars a household has, and the MTC spec has a set of constants for each group
(`ASC_no_auto`, `ASC_auto_deficient`, `ASC_auto_sufficient`). `group: name` makes a shift for each:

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

This one does not end clean, and the output says why. Two rows of the no-car group stay outside: its taxi and
ride-hail share is too high, and no shift moves it. The solve pushed the nearest thing it had, the group's
shared ride constants, to their limit. A shift at its limit means the targets ask for something the
`parameters:` rows cannot give: add the rows that can (here the ride-hail constants), or accept the gap.
`move:` is what kept the constant from going further for a group of 246 tours. Car ownership is also chosen
after the workplace in this model, so the shifts move tours between the groups themselves; that is why this
calibration took more passes than the others.

</details>

<details>
<summary>A target that is reported and not calibrated</summary>

```yaml
targets:
  work_tour_modes: {summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}, file: work_tour_modes.csv, tolerance: 0.01}
  trip_modes:
    summary: {from: trips, share_of: trip_mode}
    file: trip_modes.csv
    tolerance: 0.02
    objective: false           # only compared with its target, before and after
```

`objective: false` is for a target you want to see and not chase: one the parameters should not be bent to,
or one that cannot be calibrated (trip modes follow trip mode choice, which runs after the pass stops, and no
parameter here is one of its own). The report has its rows with their gaps before and after, read from the
full runs as they drew them. `watch:` is the same without a target.

</details>

<details>
<summary>A project with a demand and supply loop</summary>

A model inside a [loop](models/loops.md) cannot be calibrated, and lint says so:

```text
calibrations/work_modes/calibration.yaml: targets: work_tour_modes reads tours.tour_mode, which
tour_mode_choice writes; tour_mode_choice is inside a loop, so its choices count as the run drew them. A
calibrated target needs a model whose probabilities it can be worked out from: give the calibration
run: {flow: NAME}, a flow of project.yaml's run: without the loop
```

Give `run:` a second [flow](concepts/packages.md) that runs the demand once on the project's skims, and
name it in the calibration:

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

The calibration itself holds the road and transit times fixed. Have it hold the ones that the loop settles on, or the loop
moves the choices away from the targets again: run the loop first, and lay its newest skims over the project's. The loop is not
changed by this, as it starts from its own free flow times:

```yaml
# project.yaml
skims: [skims.omx, ../runs/full/state/skims/iter_05]    # the path from the folder of the skims, inputs/ here
```

[The Bay Area's models](bay-area-calibration.md) were calibrated this way: with the times of the loop, 1.6 times as many tours walked to
BART as with the skims that came with the data.

A target written in the calibration file is reported by
the calibration's own runs; to have every run of the project report it, the loop's too, write it in
`summaries.yaml` ([targets](#targets)).

</details>

## The calibration file

The file is in the project's folder. A project that `extends:` another can run its parent's. `choicegraph schema --vscode`
makes VS Code check it as you type.

| key | what it says |
| --- | --- |
| `targets:` | what to meet: a mapping of each target's name to its settings ([targets](#targets)) |
| `survey:` | the survey project that targets with no `file:` are worked out from, or `{project: FOLDER, weights: {TABLE: COLUMN}}` ([targets from a survey](#targets-from-a-survey)) |
| `parameters:` | what may move: a list of entries ([parameters](#parameters)) |
| `run:` | `{through: MODEL}`: the step a pass stops after. `{flow: NAME}`: the flow of `run:` the passes run, when it is not the first ([where a pass stops](#where-a-pass-stops)) |
| `watch:` | summaries reported before and after, with no target (`calibration/watch/`) |
| `passes:` | reruns at most, 6 unless given (`--passes N` on the command line wins) |
| `method:` | how a solve moves the shifts: `newton` unless given, or `log_ratio` or `spsa` ([methods](#methods)) |
| `description:` | one line, kept in the scenario and the report |

### Targets

A target is a summary with the CSV of what it should be. A summary written here belongs to this calibration. One in
`summaries.yaml` with a target there is reported by every run of the project.

<details>
<summary>Every key of a target</summary>

| written as | the summary | the target CSV |
| --- | --- | --- |
| `NAME: {summary: {...}, file: X.csv, tolerance: 0.01}` | written here, as `summaries.yaml` writes one | beside `calibration.yaml` |
| `NAME: {file: X.csv, tolerance: 0.01}` | the summary `NAME` of `summaries.yaml` | beside `calibration.yaml` |
| `NAME: {summary: {...}, tolerance: 0.01}`, or without `summary:` | as in the two rows above | worked out from the [survey](#targets-from-a-survey) named under `survey:` |
| `NAME:` (nothing more, or only `weight:`, `loss:`, `objective:`) | the summary `NAME` of `summaries.yaml` | the one `summaries.yaml` gives it under [`targets:`](models/summaries.md#targets) |

`targets: [work_tour_modes, work_distance]` is short for the last form.

| key | what it says |
| --- | --- |
| `summary:` | the summary: `from:`, `where:`, and `share_of:`, `bins:` or `stat:`, as in [summaries](models/summaries.md) |
| `file:` | the target CSV: the summary's group columns, then `target`, and optionally `tolerance`, [`n`, `count`, `use`](#how-sure-is-a-target) and `note` |
| `tolerance:` | how far the model may be from the target: a number in the value's unit, or a share of the target (`5%`) |
| `widen:` | `true` unless given: a row with `n` is held no tighter than twice its sampling error. `false`: always to `tolerance:` |
| `warn:` | the sampling errors to warn of and to warn of strongly, `[25%, 50%]` unless given |
| `loss:` | `squared` unless given, or `absolute` (below) |
| `objective:` | `true` unless given. `false`: only reported against its target, before and after |
| `weight:` | how much its rows count beside the other targets' rows, 1 unless given |
| `value:`, `source:` | as for a target of [summaries.yaml](models/summaries.md#targets) |

**A row no choice can give is left out.** Lint names a value of `share_of:` that the models writing the
column cannot choose, with the nearest names (`'DRIVEALONE'`: did you mean `'DRIVEALONEPAY'` or
`'DRIVEALONEFREE'`?), and a row of `bins:` that is not one of the summary's bins. A row for a group the data has
none of (an income group no household is in) is found on the first pass. Either row is printed, kept in
`targets.csv` with `objective` false, and the other rows are calibrated without it, so one bad row cannot hold
every shift still.

**A count or a sum on a sample is held to the sample's share.** With `--sample 50%`, a target of 2,500
two-car households is met by 1,250 of the sample's, and its tolerance is halved with it; the run says so. Shares
and means are not scaled. Write the targets for the whole population.

A target written in `summaries.yaml` is reported by every run of the project (`targets:` lines, and
`outputs/<package>/targets/`). One written in the calibration file is reported by the calibration's runs. Use
`summaries.yaml` for the targets the model is held to, and the calibration file for the ones only this
calibration needs.

</details>

<details>
<summary>Squared or absolute loss</summary>

A row's loss is its gap in tolerances, squared, or with `loss: absolute` the gap's size. With a squared loss
a row far from its target pulls much harder than a near one, which is right when every row can be met.
`absolute` lets a row that cannot be met stay far without dragging the others off their targets.

</details>

### Parameters

An entry picks cells and says how they may move. A shift moves all its cells by the same number, so it stops where the
first of them meets its limit.

<details>
<summary>Every key of an entry</summary>

| key | what it says |
| --- | --- |
| `rows:` | `{model: "pattern"}`, `{model: ["pattern", "pattern"]}` or `{model: {re: "expression"}}`: cells of that model's coefficients file |
| `group:` | `one` (unless given): a single shift for all the cells. `name`, `index` or `alt` (or a list of these): a shift for each value. `each`: a shift for every cell |
| `move:` | `[lowest, highest]` a shift may reach from the value now, `[-5, 5]` unless given |
| `bounds:` | `[lowest, highest]` the value of a cell itself must stay inside. `null` leaves an end open |
| `keep_sign:` | `true`: no cell crosses 0 |
| `name:` | what the shift is called in the output |
| `link:` | the target rows the entry's shifts move: needed for a target that is [counted from each rerun](#any-number-a-run-gives), and for `method: log_ratio` (below) |

A shift moves all its cells by the same number, so its range is the tightest of what `move:`, `bounds:` and
`keep_sign:` leave for any of its cells. A cell that is outside `bounds:` in its file is an error. The scale of a nest (`mu[NEST]`) stays
above 0 and no larger than that of the nest around it, whatever the entry says.

</details>

<details>
<summary><code>link:</code>, for the <code>log_ratio</code> method</summary>

`newton` and `spsa` work out by themselves which target rows a shift moves. `log_ratio` does not: it moves a
shift by the target rows the entry links it to, so under it every entry needs `link:`.

```yaml
parameters:
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    group: alt
    link: work_tour_modes            # each shift follows the row of its own alternative
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    link: work_tour_modes            # one shift for five alternatives follows their five rows, summed
  - rows: {workplace_location: dist_15_up}
    link: {target: work_distance, where: {lo: [15, 25]}, damping: 0.1}
```

| `link:` | what it says |
| --- | --- |
| `TARGET` | a calibrated target of this file. The shift follows its rows that hold an alternative of the shift's cells |
| `target:` | the same, in the long form |
| `where:` | `{column: value}` or `{column: [values]}`: only the rows with these values in the target's group columns |
| `direction:` | `up` unless given: a higher parameter raises the linked rows. `down`: it lowers them |
| `damping:` | for this entry's shifts, in place of the method's |

A row is linked to a shift when it passes `where:` and holds, in one of the target's group columns, an
alternative of the shift's cells. For an entry with `group: index` or `group: name` the row must hold that
key or name too. A shift linked to no row is an error, and so is a shift that would follow every row of a
set of shares, which sum to one whatever it does. Lint prints each shift's rows (`link: work_tour_modes:
WALK_COM; WALK_EXP; WALK_HVY and 2 more`) and `parameters.csv` has them in its `link` column. A link is
checked under every method and read only by `log_ratio`, so one file can switch methods.

</details>

### Row patterns

A pattern names coefficients the way a spec reads them, `name[key/key]`, with the alternative as the last key of a
coefficient read by alternative. `*` is any text and `a|b` is either.

<details>
<summary>Patterns, with what each picks</summary>

| pattern | picks |
| --- | --- |
| `coef_ivt` | every cell of the name `coef_ivt` |
| `"ASC_no_auto[work/WALK]"` | one cell: that name, the row `work`, the column `WALK` |
| `"ASC_*[work/WALK_*]"` | `*` is any text: every name starting `ASC_`, row `work`, the walk to transit columns |
| `"dist_2_5\|dist_5_15"` | `a\|b` is either: both names |
| `"ASC_*[*/BIKE]"` | every purpose's bike constant |
| `{re: "^dist_(2_5\|5_15)$"}` | a regular expression, searched for in each cell written as `name[key/key]` |

A pattern picks cells of the CSV as written. A row written for several keys at once (`asc,*`) is one cell and
moves for every chooser it serves. A cell at 999 or beyond, either sign, switches an alternative off and is
never moved. A cell belongs to one shift only, and lint names a cell two entries pick. Quote a pattern that has
`[`, `*` or `|` in it.

The steps that read a coefficients file share it, so name its rows under one of them (`tour_mode_choice`, not
also `atwork_subtour_mode_choice`).

</details>

### Where a pass stops

A pass starts at the first step that reads a coefficients file the shifts change (a step whose code runs
[the models of other steps](models/steps.md#steps-that-use-other-models) reads theirs), and stops after the last step a
calibrated target needs. The pass that is kept runs on to the end, and that full run is the one saved.

<details>
<summary>Stop it later, and what makes the first pass run to the end</summary>

The last step a target needs is the last model it is worked out from, or a later step that changes its choice (below).
`run: {through: MODEL}` names a later step to stop after instead; an earlier one is an error.

The steps after the stop run once, however many passes there were. Two things make the first pass
run to the end too, because they are read from a full run of the project as it was: `watch:`, and a target
with `objective: false`.

</details>

<details>
<summary>When a later step changes the choice</summary>

School escorting runs after tour mode choice and gives an escorted child the mode of the parent's tour. A
target of school tour modes is about the modes the run ends with, not about the ones the model chose. So a
pass runs on past such a step, and lint says so:

```console
note: school_modes: school_escort_tour_modes changes tours.tour_mode after tour_mode_choice. A pass runs past it, what it changed is counted in, and the rows it changed answer no shift
```

The calibrated value is then the expected one of the model's probabilities, plus what the step changed in the pass.

choicegraph finds these steps by the columns each step says it writes. When a step may change more of what the
summary reads than the choice (it writes the whole table, or a column of the summary's `where:`), the rows it
changed cannot be told apart. The target then follows the run: the drawn values are calibrated, as they are for
[shadow pricing by simulation](#limitations). A Python step that changes a column it does not list under
`writes:` is found at the end, when the saved run is further from the calibrated values than drawing noise
explains: the calibration prints a warning that names the rows.

</details>

### Methods

`newton` is the method unless the file names another, and there is seldom a reason to.

| method | a solve | use it |
| --- | --- | --- |
| `newton` | measures what each shift does to each target row, then moves all shifts together | always, unless there is a reason not to |
| `log_ratio` | moves each shift by the logarithm of target over model of the rows it is [linked](#parameters) to, again and again | for constants against shares, the adjustment ActivitySim calibrations make by hand |
| `spsa` | nudges all shifts at once in a random direction and steps against the difference | to compare with `newton` |

<details>
<summary>The options of each method</summary>

All three work on the same model calls and inside the same limits. `newton` and `spsa` lower the sum of the targets'
losses. `log_ratio` does not look at it: each shift follows its own linked rows.

```yaml
method: newton                # the same as leaving it out

method:                       # or a method with its options, in a block of the method's own name
  use: spsa
  spsa:
    iterations: 200
    per_parameter: true
```

A file can keep a block for each method and switch `use:`. An option of a block not in use is still checked.

| `newton:` option | unless given | what it says |
| --- | --- | --- |
| `max_calls` | 60 | model calls the moves of a solve may take, besides the one call for each shift each time it measures what they do |

| `log_ratio:` option | unless given | what it says |
| --- | --- | --- |
| `damping` | 1 | the share of `ln(target / model)` a shift moves by, above 0 and at most 1. A `damping:` under an entry's `link:` replaces it for that entry |
| `iterations` | 20 | steps of a solve at most, one evaluation each |

| `spsa:` option | unless given | what it says |
| --- | --- | --- |
| `iterations` | 100 | steps of a solve, two evaluations each |
| `a` | tuned | the step gain. Left out, the warm-up sets it so the first steps move a shift by about `first_step` |
| `c` | 0.1 | the size of the nudge, in the units of a shift |
| `A` | a tenth of `iterations` | the stability constant: holds the first steps back |
| `alpha`, `gamma` | 0.602, 0.101 | how fast the step and the nudge shrink: step `a / (k + 1 + A) ** alpha`, nudge `c / (k + 1) ** gamma` at iteration `k` (Spall's standard values) |
| `warm_up` | 5 | gradient estimates the tuning of `a` averages |
| `first_step` | 0.1 | what the tuned first steps move a shift by |
| `per_parameter` | false | scale each shift by what it does: each is first nudged alone (one model call a shift), and a shift that does less to the targets is then nudged and moved by more, up to 10 times |
| `seed` | 0 | of the random directions. The same seed gives the same result |

The iteration count carries on from one pass's solve to the next, so the steps keep shrinking over a
calibration. SPSA keeps no table of what a shift does to a target row, so its report has no `sensitivity.csv`.

</details>

<details>
<summary>The log-ratio adjustment</summary>

```yaml
method: log_ratio             # or {use: log_ratio, log_ratio: {damping: 0.5, iterations: 30}}
```

An iteration takes, for each shift, the sum of its linked target rows and the sum of the model's values on
those rows, and adds `damping * ln(target / model)` to the shift (subtracts it with `direction: down`). A mode
whose share is 10% too low gets its constant raised by `ln(1.1)`, about 0.1. Then the model is called once and
the next iteration starts from what it gives. A solve stops when every row is well inside its tolerance, when
no shift moves any more, when the loss has not fallen for three iterations, or at `iterations`, and keeps the
point with the lowest loss it saw. A shift whose linked target or model sum is 0 has no ratio and stays.

What it does not do is the reason `newton` is the default:

- **A shift sees only its own rows.** It never learns what the other shifts do to them, or what it does to
  rows it is not linked to. A row no shift is linked to is reported and not calibrated; lint says how many.
- **It suits a constant against a share**, where the logarithm of the ratio is about the move the constant
  needs. A coefficient that multiplies a distance or a time moves its rows by far more for the same step:
  give its link a small `damping:`, or use `newton`.
- **Each shift needs its link written.** `newton` needs none.

Measured back to back on 5,000 households, the two calibrations above with a `link:` on each entry and no
`watch:`. The distance coefficients are one entry each, linked to the bins from their own distance up with
`damping: 0.1`. The machine ran slower that hour than for time and memory, [below](#the-command), so compare
the two methods with each other, not with that table:

| calibration | method | passes | model calls | time | ended with |
| --- | --- | --- | --- | --- | --- |
| work modes (5 shifts, 20 rows) | `newton` | 2 | 20 | 42 s | 20 of 20 rows inside |
| | `log_ratio` | 2 | 28 | 45 s | 20 of 20 rows inside |
| modes and distance (8 shifts, 26 rows) | `newton` | 2 | 42 | 56 s | 26 of 26 rows inside |
| | `log_ratio` | 3 | 39 | 71 s | 23 of 26, the furthest gap at 1.4 tolerances |

For the mode constants the two end in the same place: every row inside, and shifts within 0.2 of each
other. On the joint case the log-ratio adjustment brings the modes in and leaves three distance rows
outside: the three distance coefficients share the same bins, and each moves as if it were alone.

</details>

<details>
<summary><code>newton</code> and <code>spsa</code> side by side</summary>

Measured side by side on 5,000 households, on the two calibrations of time and memory, [below](#the-command),
with 100 iterations a solve and a model call counted for each model a target follows. These runs were made
when every pass still ran to the end of the run, so the times are a little above today's for both methods;
the model calls and the results are not affected:

| calibration | method | passes | model calls | time | ended with |
| --- | --- | --- | --- | --- | --- |
| work modes (5 shifts, 20 rows) | `newton` | 2 | 20 | 42 s | 20 of 20 rows inside |
| | `spsa` | 6 | 2,026 | 406 s | 20 of 20 rows inside |
| | `spsa`, `per_parameter` | 2 | 428 | 97 s | 20 of 20 rows inside |
| modes and distance (8 shifts, 26 rows) | `newton` | 2 | 42 | 47 s | 26 of 26 rows inside |
| | `spsa` | 2 | 1,236 | 290 s | 17 of 26, the furthest gap at 4.5 tolerances |
| | `spsa`, `per_parameter` | 2 | 1,254 | 296 s | 12 of 26, the furthest gap at 5.4 tolerances |
| | `spsa`, `per_parameter`, `first_step: 0.02`, `c: 0.02` | 6 | 3,063 | 705 s | 25 of 26, the furthest gap at 1.3 tolerances |

SPSA as it comes meets the mode shares and not the joint case: a first step of 0.1 suits a mode constant and
is several times what a distance coefficient needs (these moved by 0.02 to 0.07), and the two joint runs
stopped after their second solve found nothing nearer. With the step and the nudge set by hand to the size
of the distance shifts it comes to within 1.3 tolerances in six passes. `newton` needs no such setting,
because it measures what each shift does before it moves.

</details>

## The command

```console
$ choicegraph calibrate NAME [PROJECT] [--passes N] [--name RUN] [--cores N]
              [--sample 10%] [--inputs-dir FOLDER] [--skims-dir PATH] [--option key=value]
$ choicegraph calibrate NAME [PROJECT] --resume [--passes N] [--name RUN]
$ choicegraph calibrate NAME [PROJECT] --accept [--name RUN]
$ choicegraph lint [PROJECT] --calibration NAME
```

`--sample`, `--inputs-dir`, `--skims-dir` and `--option` are those of [`choicegraph run`](cli.md#run), for the passes and for the
run that is saved. The project's own settings, in `project.yaml` and `local.yaml`, hold for a calibration too, `cores:` and [`save:`](concepts/packages.md#what-a-run-keeps)
among them. `memory:` does not: a calibration runs in one piece.

A calibration stops when every calibrated target row is inside its tolerance. Otherwise it stops when the solve expects no
real gain from another pass, when two passes in a row got no nearer, or at `passes:`. The best pass is kept, and the
output says which reason it was.

<details>
<summary>Time and memory</summary>

Measured on 2026-12-21, before the setting files moved; the work modes run above now takes 33 s without `watch:`.

Measured on a 4 core cloud machine, the MTC region's zones, no shadow pricing, invented targets:

| households | a plain run | work modes (5 shifts, 20 rows, `watch:`) | modes and distance (8 shifts, 26 rows) |
| --- | --- | --- | --- |
| 5,000 | 20 s | 37 s, 2 passes | 43 s, 2 passes |
| 50,000 | 48 s | 122 s, 2 passes | 130 s, 2 passes, 2.5 GB |

A calibration costs its passes plus the solves, and one run of the steps after the stop. On 50,000 households
a pass from school location to at-work subtour mode choice took 32 s, and the steps after it 19 s. A solve is
tens of model calls: the 39 calls of the joint solve on 50,000 households took 33 s. Memory is higher than a
plain run's (1.0 GB at 50,000 households), because a pass keeps its choice log and the term values of the
models the targets follow: 2.0 GB for the work modes without `watch:`, 2.5 GB for the joint calibration. One
pass is held at a time, so more passes take no more memory.

Stopping a pass early saves the steps after the stop once for each pass but the last. With two passes that is
little: the joint calibration on 50,000 households took 152 s when every pass ran to the end (it also watched
two summaries then), and 130 s now. `watch:` takes the saving away for a calibration of two passes, because
the first pass then runs to the end for the values before: the work modes calibration, which watches all
tours' modes, took 116 s before and 122 s now. A calibration that needs more passes gains more.

</details>

## Is a gap real, or chance?

A calibration works on **expected** values, worked out from the models' probabilities. The saved run is one set of random
draws, so its values differ a little from the calibrated ones. In the joint example above all 26 rows are inside, and in the
saved run 25 are: one drive alone share was drawn 1.1 points under its target. The smaller the
sample, the larger this noise, and calibrating again does not remove it.

To see how much a summary moves by chance, run the calibrated model with several seeds and compare. `compare` then gives
[the range each change lies in](scenarios.md#is-the-change-real-or-chance):

```console
$ choicegraph run --seeds 5
$ choicegraph run --scenario work_modes --seeds 5
$ choicegraph compare work_modes
```

The `noise` column of `outputs/<package>/targets/` says for one run how large the drawing noise of a share is.

## How it works

<details>
<summary>The six steps of a calibration</summary>

1. **A checkpoint.** The project runs to the first step that reads a file the shifts change, and is saved
   there. Every pass starts from it, with the same seed, so the steps before it run once.
2. **A pass.** The run from the checkpoint to the last model a target needs, with the shifts so far as a
   scenario. As it goes by each model a target follows, the pass keeps that model's [call](models/call.md):
   its choosers and the values of its terms.
3. **Summaries from probabilities.** A calibrated target's summary is worked out with every alternative a chooser
   could have chosen in place of the one drawn, weighed by its probability. This is the expected summary: it
   has no drawing noise, and a new set of coefficients changes it in a fraction of a second, with no rerun.
4. **The solve.** All shifts move together to bring all target rows as near as they get, counted in tolerances
   (a damped Gauss-Newton least squares, inside the limits). One model call for each shift measures what the
   shift does to every row; a few more refine it. When no move helps any more and a row is still outside its tolerance, it
   measures once more from there, and goes on if that shows a better move. The closest fit on the whole may still leave a row just outside.
   When other shifts have every row inside, it takes the closest of those. This is `newton`; [methods](#methods) has the other two.
5. **The next pass** reruns with the solved shifts. What the rerun shows that the calls could not see (choices
   upstream of the models that moved too) is learned and allowed for in the next solve.
6. **The end of the run.** The pass that is kept runs on from where it stopped to the end of the run, and is
   saved. When an earlier pass is the one kept, its shifts are run once more from the checkpoint to the end. Before that, one
   more call for each shift measures [how far the targets hold it](#does-anything-hold-this-shift).

</details>

## Limitations

- **A calibrated summary's table must be the model's chooser table.** Tour mode shares of `tours` can be calibrated. Trips by the
  mode of their tour are [counted from each rerun](#any-number-a-run-gives), which needs a `link:`. Lint names such a target; `objective: false` only reports it.
- **Road times are held.** There is no calibration to counts, vehicle distance or matrices yet.
- **Not estimation.** The shifts are calibrated to aggregate targets, with no standard errors. Many shifts against few target
  rows follow noise: keep shifts fewer than target rows, set limits, and read [how far each could be off](#does-anything-hold-this-shift).

<details>
<summary>The other limitations</summary>

- **Two models behind one target.** When a target reads what two models choose for the same rows (the hours
  of drive-alone work tours: the start, then the mode; the distance of car tours: the destination, then the
  mode), the last of them is worked out for each of its alternatives, and each earlier one counts as the run
  drew it, weighted by its chance of that choice at the shifts tried. The tie between the two choices (a tour's
  mode follows its hour) is kept, and an earlier model's shifts are found, with the drawing noise of its
  choices; lint says which models are counted this way. The same holds when the later model chooses only for
  the rows the earlier one gives it (mandatory tour frequency for persons with a mandatory day pattern).
  Tours that two frequencies make are each one's own.
- **A target that reads a choice of other rows too** (persons whose household all stay home, from the members'
  day patterns) is not worked out from that model, whose choices then count as the run drew them; lint says so.
- **Day pattern is calibrated from each member's own probabilities.** A household's members choose their patterns
  together; a summary of the members' own patterns (`share_of: cdap_activity`, by person type) is worked out
  from what the household's choice gives each member.
- **Tours made from a frequency choice are made again for each alternative.** Tours per person
  (`value: num_non_mand`, a count of the person's tours) and tours by purpose (`from: tours, share_of:
  tour_type`) are worked out from the frequency model's probabilities: for each alternative, the tours it makes
  stand in for the ones the run made, the extra tours of `extend:` drawn as the run drew them. A summary may
  read only what the frequency step gives its tours (type, numbers, `set:` and `links:` columns), not what
  later models choose for them; a count of tours of another category (`tour_category == 'joint'`) is left to
  the model that makes those. A pass runs past a later model that makes more of the rows (at-work subtours
  for all tours per person), and those rows count as the run drew them. Trips per tour (a count of a tour's
  trips) and stops by direction are worked out the same way from stop frequency. Where a later step takes some
  of the rows away or gives them new keys (school escorting puts its own trips in place of an escorted half
  tour's, and trip destination drops the stops that found no zone), those choosers' rows count as the run left
  them and answer no shift; lint says which steps can do it.
- **Time of day is calibrated round by round.** A summary of what a scheduling model keeps on its tours (`start`,
  `end`) is worked out from each round's probabilities, each round on the hours the run drew for the rounds
  before it, so a later round answers a shift of an earlier one only through the next pass.
- **Models a call cannot stand in for** count as the run drew them. A target of nothing else is
  [counted from each rerun](#any-number-a-run-gives):
  destination models over every zone without `sample:`, models run by an extension kind that is not a plain
  model step, and models that choose in rounds but keep none of their alternatives' columns. Models inside a
  loop cannot be calibrated either way (use `run: {flow: NAME}`).
- **Shadow pricing by simulation follows the run.** ActivitySim's `simulation` method sends choosers of full
  zones to choose again, so the run's result is not what the model's probabilities give. For a summary of such
  a model the values the run drew are calibrated, and the probabilities say only how they answer a shift. It
  needs more passes and ends less exactly: the joint example with it on took 6 passes and ended with 25 of 26
  rows inside (165 s). The other methods are computed with the prices the run settled on; they have not been
  measured.
- **A choice that a later step changes** needs more passes, and may have rows no shift can reach: the rows the
  step changed keep the value it gave them. On 5,000 households, school tour modes with escorting took 5 passes.
- **Python summaries, and `min` and `max`,** have no probabilities to be worked out from, so they are
  [counted from each rerun](#any-number-a-run-gives). A count that a Python summary gives is not scaled under
  `--sample`: write its target for the sample.
- **Coefficients only.** [Constants](models/inputs.md) (`c.name`) are not calibrated; make a number a
  coefficient to calibrate it. Entity choices and rows read by extension kinds from their own files are not
  reached.
- **One process.** The passes do not run in [blocks](workers-memory-chunks.md) or on several worker
  processes, so a pass needs the memory of a run in one piece and of its saved choice log.

</details>
