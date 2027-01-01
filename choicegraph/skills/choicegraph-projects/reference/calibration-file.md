<!-- Copied from docs/calibration-file.md by scripts/update_skills.py. Edit that page, not this copy. -->

# The calibration file

**`calibrations/NAME/calibration.yaml` says what to meet, what may move and how.** This page lists every key of it, then how a
calibration works, what it cannot do, and what it costs. [Calibration](calibration.md) shows how to write your first one.

```yaml
description: work tour mode shares to the survey
targets:                                    # what to meet
  work_tour_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    file: work_tour_modes.csv               # beside this file
    tolerance: 0.01
parameters:                                 # what may move
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
```

| key | what it says |
| --- | --- |
| `targets:` | what to meet: each target's name with its settings ([targets](#targets)) |
| `parameters:` | what may move: a list of entries ([parameters](#parameters)) |
| `survey:` | the survey project that targets with no `file:` are worked out from, or `{project: FOLDER, weights: {TABLE: COLUMN}}` ([targets from a survey](calibration-targets.md#targets-from-a-survey)) |
| `run:` | `{through: MODEL}`: the step a pass stops after. `{flow: NAME}`: the flow of `run:` the passes run, when it is not the first ([where a pass stops](#where-a-pass-stops)) |
| `watch:` | summaries reported before and after, with no target |
| `passes:` | reruns at most, 6 unless given (`--passes N` on the command line wins) |
| `method:` | how a solve moves the shifts: `newton` unless given, or `log_ratio` or `spsa` ([methods](#methods)) |
| `description:` | one line, kept in the scenario and the report |

The file is in the project's folder. A project that `extends:` another can run its parent's. `choicegraph schema --vscode`
makes VS Code check it as you type.

## Targets

A target is a summary with the CSV of what it should be. Each of the two can be in this file or elsewhere:

| written as | the summary | the target CSV |
| --- | --- | --- |
| `NAME: {summary: {...}, file: X.csv, tolerance: 0.01}` | written here, as `summaries.yaml` writes one | beside `calibration.yaml` |
| `NAME: {file: X.csv, tolerance: 0.01}` | the summary `NAME` of `summaries.yaml` | beside `calibration.yaml` |
| `NAME: {summary: {...}, tolerance: 0.01}`, or without `summary:` | as in the two rows above | worked out from the [survey](calibration-targets.md#targets-from-a-survey) named under `survey:` |
| `NAME: {counts: X.csv, tolerance: 10%}` | the vehicles that the road assignment puts there | [traffic counts](calibration-counts.md) beside `calibration.yaml` |
| `NAME:` (nothing more, or only `weight:`, `loss:`, `objective:`) | the summary `NAME` of `summaries.yaml` | the one `summaries.yaml` gives it under [`targets:`](https://cg.amarin.dev/stable/models/summaries.html#targets) |

`targets: [work_tour_modes, work_distance]` is short for the last form. Every run of the project reports a target of
`summaries.yaml`. One written here is reported by this calibration's runs only.

| key | what it says |
| --- | --- |
| `summary:` | the summary: `from:`, `where:`, and `share_of:`, `bins:` or `stat:`, as in [summaries](https://cg.amarin.dev/stable/models/summaries.html) |
| `file:` | the target CSV: the summary's group columns, then `target`, and optionally `tolerance`, [`n`, `count`, `use`](calibration-targets.md#how-sure-is-a-target) and `note` |
| `counts:`, `by:` | a CSV of [traffic counts](calibration-counts.md#write-it), and the columns whose rows are added up |
| `tolerance:` | how far the model may be from the target: a number in the value's unit, or a share of the target (`5%`) |
| `widen:` | `true` unless given: a row with `n` is held no tighter than twice its sampling error. `false`: always to `tolerance:` |
| `warn:` | the sampling errors to warn of and to warn of strongly, `[25%, 50%]` unless given |
| `loss:` | `squared` unless given: a row far from its target pulls much harder than a near one. `absolute` lets a row that cannot be met stay far without dragging the others off their targets |
| `objective:` | `true` unless given. `false`: [only reported](calibration-targets.md#a-target-that-is-reported-and-not-calibrated) against its target, before and after |
| `weight:` | how much its rows count [beside the other targets' rows](calibration-targets.md#several-targets-several-models), 1 unless given |
| `value:`, `source:` | as for a target of [summaries.yaml](https://cg.amarin.dev/stable/models/summaries.html#targets) |

**A row no choice can give is left out**, and the others are calibrated without it. `check` names a value of `share_of:` that no
model can choose, with the nearest names (`'DRIVEALONE'`: did you mean `'DRIVEALONEPAY'` or `'DRIVEALONEFREE'`?), and a row of
`bins:` that is not one of the summary's bins. A row for a group that has nobody in it is found on the first pass. Such a row is
printed, and kept in `targets.csv` with `objective` false.

**Write the targets for the whole population.** With `--sample 50%`, a count or a sum is held to half its target, with half the
tolerance, and the run says so. Shares and means are not scaled. A count that a Python summary gives is not scaled either: write
that target for the sample. [Traffic counts](calibration-counts.md) are not scaled, as the assignment has everybody's trips.

## Parameters

An entry picks cells and says how they may move. A shift adds the same number to all its cells, so it stops where the first of
them meets its limit.

| key | what it says |
| --- | --- |
| `rows:` | `{model: "pattern"}`, `{model: ["pattern", "pattern"]}` or `{model: {re: "expression"}}`: cells of that model's coefficients file ([row patterns](#row-patterns)) |
| `group:` | `one` (unless given): a single shift for all the cells. `name`, `index` or `alt` (or a list of these): a shift for each value. `each`: a shift for every cell |
| `move:` | `[lowest, highest]` a shift may reach from the value the cells start at, `[-5, 5]` unless given |
| `bounds:` | `[lowest, highest]` the value of a cell itself must stay inside. `null` leaves an end open. A cell that is outside in its file is an error |
| `keep_sign:` | `true`: no cell crosses 0 |
| `name:` | what the shift is called in the output |
| `link:` | the target rows the entry's shifts move ([below](#link)) |

The scale of a nest (`mu[NEST]`) stays above 0 and no larger than that of the nest around it, whatever the entry says.

### link

Two cases need a link: a target that is [counted from each rerun](calibration-targets.md#any-number-a-run-gives), and every
entry under `method: log_ratio`. In all others choicegraph works out by itself which target rows a shift moves.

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
| `TARGET`, or `target:` in the long form | a calibrated target of this file |
| `where:` | `{column: value}` or `{column: [values]}`: only the rows with these values in the target's group columns |
| `direction:` | `up` unless given: a higher parameter raises the linked rows. `down`: it lowers them |
| `damping:` | for this entry's shifts, in place of the method's (`log_ratio` only) |

Under `log_ratio`, a shift follows the rows that pass `where:` and hold an alternative of its cells in one of the target's group
columns. With `group: index` or `group: name` the row must hold that key or name too. A shift linked to no row is an error, and
so is one that would follow every row of a set of shares, which sum to one whatever it does. `check` prints each shift's rows
(`link: work_tour_modes: WALK_COM; WALK_EXP; WALK_HVY and 2 more`), and `parameters.csv` has them in its `link` column. `newton`
and `spsa` check these links and do not use them, so one file can switch methods.

## Row patterns

A pattern names coefficients the way a spec reads them, `name[key/key]`, with the alternative as the last key of a
coefficient read by alternative. Quote one that has `[`, `*` or `|` in it.

| pattern | picks |
| --- | --- |
| `coef_ivt` | every cell of the name `coef_ivt` |
| `"ASC_no_auto[work/WALK]"` | one cell: that name, the row `work`, the column `WALK` |
| `"ASC_*[work/WALK_*]"` | `*` is any text: every name starting `ASC_`, row `work`, the walk to transit columns |
| `"dist_2_5\|dist_5_15"` | `a\|b` is either: both names |
| `"ASC_*[*/BIKE]"` | every purpose's bike constant |
| `{re: "^dist_(2_5\|5_15)$"}` | a regular expression, searched for in each cell written as `name[key/key]` |

- **A row written for several keys at once** (`asc,*`) is one cell and moves for every chooser it serves.
- **A cell at 999 or beyond, either sign,** switches an alternative off and is never moved.
- **A cell belongs to one shift only.** `check` names a cell that two entries pick.
- **Steps that read the same coefficients file share it.** Name its rows under one of them (`tour_mode_choice`, not also
  `atwork_subtour_mode_choice`).

## Where a pass stops

A pass starts at the first step that reads a coefficients file the shifts change (a step whose code runs
[the models of other steps](https://cg.amarin.dev/stable/models/steps.html#steps-that-use-other-models) reads theirs). It stops after the last step a
calibrated target needs: the last model it is worked out from, or a later step that changes that model's choice. The pass that is
kept runs on to the end, and that full run is the one saved.

- `run: {through: MODEL}` names a later step to stop after. An earlier one is an error.
- `watch:`, or a target with `objective: false`, makes the first pass run to the end too, for the values before.

### When a later step changes the choice

School escorting runs after tour mode choice and gives an escorted child the mode of the parent's tour. A
target of school tour modes is about the modes the run ends with, so a pass runs on past such a step, and `check` says so:

```console
note: school_modes: school_escort_tour_modes changes tours.tour_mode after tour_mode_choice. A pass runs past it, what it changed is counted in, and the rows it changed answer no shift
```

The calibrated value is then the expected one of the model's probabilities, plus what the step changed in the pass. It takes more
passes, and some rows may be out of every shift's reach. On 5,000 households, school tour modes with escorting took 5 passes.

choicegraph finds these steps by the columns each step says it writes:

- **A step that may change more of what the summary reads** than the choice (it writes the whole table, or a column of the
  summary's `where:`) leaves no way to tell its rows apart. The values the run drew are then calibrated, as for
  [shadow pricing by simulation](#all-limitations).
- **A Python step that changes a column it does not list under `writes:`** is found at the end, when the saved run is
  further from the calibrated values than drawing noise explains. A warning names the rows.

## Methods

`newton` is the method unless the file names another, and there is seldom a reason to.

| method | a solve | use it |
| --- | --- | --- |
| `newton` | measures what each shift does to each target row, then moves all shifts together | always, unless there is a reason not to |
| `log_ratio` | moves each shift by the logarithm of target over model of the rows it is [linked](#link) to, again and again | for constants against shares, the adjustment ActivitySim calibrations make by hand |
| `spsa` | nudges all shifts at once in a random direction and steps against the difference | to compare with `newton` |

All three stay inside the same limits. `newton` and `spsa` lower the sum of the targets' losses. With `log_ratio` each shift follows its own rows.

```yaml
method: newton                # the same as leaving it out

method:                       # or a method with its options, in a block of the method's own name
  use: spsa
  spsa:
    iterations: 200
    per_parameter: true
```

A file can keep a block for each method and switch `use:`. An option of a block not in use is still checked.

### Options

| method | option | unless given | what it says |
| --- | --- | --- | --- |
| `newton` | `max_calls` | 60 | model calls the moves of a solve may take, besides the one call for each shift each time it measures what they do |
| `log_ratio` | `damping` | 1 | the share of `ln(target / model)` a shift moves by, above 0 and at most 1 |
| | `iterations` | 20 | steps of a solve at most, one model call each |
| `spsa` | `iterations` | 100 | steps of a solve, two model calls each |
| | `a` | tuned | the step gain. Left out, the warm-up sets it so the first steps move a shift by about `first_step` |
| | `c` | 0.1 | the size of the nudge, in the units of a shift |
| | `A` | a tenth of `iterations` | the stability constant: holds the first steps back |
| | `alpha`, `gamma` | 0.602, 0.101 | how fast the step and the nudge shrink: step `a / (k + 1 + A) ** alpha`, nudge `c / (k + 1) ** gamma` at iteration `k`, which counts on from one pass's solve to the next |
| | `warm_up` | 5 | gradient estimates the tuning of `a` averages |
| | `first_step` | 0.1 | what the tuned first steps move a shift by |
| | `per_parameter` | false | scale each shift by what it does: each is first nudged alone (one model call a shift), and a shift that does less to the targets is then nudged and moved by more, up to 10 times |
| | `seed` | 0 | of the random directions. The same seed gives the same result |

### The log-ratio adjustment

```yaml
method: log_ratio             # or {use: log_ratio, log_ratio: {damping: 0.5, iterations: 30}}
```

Each step takes the sum of a shift's linked target rows and the sum of the model's values on them, and adds
`damping * ln(target / model)` to the shift (subtracts it with `direction: down`). A mode whose share is 10% too low gets its
constant raised by about 0.1. Then the model is called once, and the next step starts from what it gives. A solve stops when every
row is well inside its tolerance, when no shift moves any more, when the loss has not fallen for three steps, or at
`iterations`, and keeps the best point it saw. A shift whose linked target or model sum is 0 stays.

- **A shift sees only its own rows.** It never learns what the other shifts do to them, or what it does to
  rows it is not linked to. A row no shift is linked to is reported and not calibrated. `check` says how many.
- **It suits a constant against a share.** A coefficient that multiplies a distance or a time moves its rows by far more for
  the same step: give its link a small `damping:`, or use `newton`.

### The methods side by side

On 5,000 households, on the [mode shares](calibration.md#1-write-the-calibration) and on
[modes and distance together](calibration-targets.md#several-targets-several-models):

| calibration | method | passes | model calls | ended with |
| --- | --- | --- | --- | --- |
| work modes (5 shifts, 20 rows) | `newton` | 2 | 20 | 20 of 20 rows inside |
| | `log_ratio` | 2 | 28 | 20 of 20 |
| | `spsa` | 6 | 2,026 | 20 of 20 |
| | `spsa`, `per_parameter` | 2 | 428 | 20 of 20 |
| modes and distance (8 shifts, 26 rows) | `newton` | 2 | 42 | 26 of 26 rows inside |
| | `log_ratio`, distance with `damping: 0.1` | 3 | 39 | 23 of 26, the furthest gap at 1.4 tolerances |
| | `spsa` | 2 | 1,236 | 17 of 26, at 4.5 |
| | `spsa`, `per_parameter` | 2 | 1,254 | 12 of 26, at 5.4 |
| | `spsa`, `per_parameter`, `first_step: 0.02`, `c: 0.02` | 6 | 3,063 | 25 of 26, at 1.3 |

In time, `log_ratio` took a little longer than `newton`, and `spsa` 2 to 15 times as long. With `log_ratio` the three distance coefficients share the
same bins, and each moves as if it were alone. With `spsa` a first step of 0.1 suits a mode constant and is several times what a
distance coefficient needs, so you must set the step and the nudge by hand. `newton` measures what each shift does before it moves.

## How it works

1. **A checkpoint.** The project runs to the first step that reads a file the shifts change, and is saved
   there. Every pass starts from it, with the same seed, so the steps before it run once.
2. **A pass.** The run from the checkpoint to the last step a target needs, with the shifts so far as a
   scenario. It keeps the [call](https://cg.amarin.dev/stable/models/call.html) of each model a target follows: its choosers and the values of its terms.
3. **Summaries from probabilities.** A target's summary is worked out with every alternative a chooser
   could have chosen in place of the one drawn, weighed by its probability. This expected summary
   has no drawing noise, and new coefficients change it in a fraction of a second, with no rerun.
4. **The solve.** All shifts move together to bring all target rows as near as they get, counted in tolerances
   (a damped Gauss-Newton least squares, inside the limits). One model call for each shift measures what the
   shift does to every row, and a few more refine it. When no move helps and a row is still outside, it measures once more from
   there. When other shifts have every row inside, it takes the closest of those.
5. **The next pass** reruns with the solved shifts. What the rerun shows that the calls could not see (choices
   upstream of the models that moved too) is allowed for in the next solve.
6. **The end of the run.** The best pass runs on to the end and is saved. If it was an earlier one, its shifts are run once more
   from the checkpoint. Before that, one more call for each shift measures
   [how far the targets hold it](calibration-targets.md#does-anything-hold-this-shift).

Step 4 is `newton`. The [other methods](#methods) solve in their own way.

## All limitations

A calibration has two ways to see what a shift does to a target:

| | How | Good to know |
| --- | --- | --- |
| **From the probabilities** | works out from the model what share of the people would choose otherwise, without a run | fast: [two passes](#time-and-memory) in the examples below |
| **[Counted from each rerun](calibration-targets.md#any-number-a-run-gives)** | runs the model again and looks | works for any number a run gives, needs more passes, and a `link:` that says which shift moves the target |

**Only the summary of a model's own choosers comes from its probabilities**, such as the modes of `tours`. The ones below are counted from each rerun, and `check`
names each one. Give them a `link:`, or only watch them with `objective: false`:

- a summary of another table, such as trips by the mode of their tour. The tours and stops that a frequency model makes are the exception, see the table below
- a summary written in Python, and a `min` or `max`
- [traffic counts](calibration-counts.md)
- a target of a model that only [the code of another step](https://cg.amarin.dev/stable/models/steps.html#steps-that-use-other-models) runs. Its coefficients can move like any other's
- a target of nothing but models that can't be asked for their probabilities alone: a destination model over every zone without `sample:`, a model of an
  extension that is no plain model step, and one that chooses in rounds and keeps none of its options' columns. Beside other models, these count
  as the run drew them

**What can't be calibrated, and what to do instead:**

- **A model inside a loop**, from its probabilities. Calibrate [the demand without the loop](calibration-targets.md#a-project-with-a-demand-and-supply-loop),
  or use a target that is [counted from each rerun](calibration-targets.md#any-number-a-run-gives), which runs the loop in each pass.
- **Road times, distances driven and matrices.** Road times stay as they are, unless [traffic counts](calibration-counts.md) are a target: then each pass
  runs the roads too.
- **[Constants](inputs.md) (`c.name`)**, choices of whole [entities](https://cg.amarin.dev/stable/concepts/entities.html), and rows that an extension reads from its own files.
  Write the number as a coefficient, and it can move.

**It is not estimation.** A shift has no standard error. With many shifts and few target rows it follows noise: keep fewer shifts than target
rows, set limits, and read [how far each could be off](calibration-targets.md#does-anything-hold-this-shift).

**It runs in one process**, without [blocks](workers-memory-chunks.md) or workers. If the memory is too small, calibrate on a sample.

**Some models need more passes, or count in another way:**

| Case | What happens |
| --- | --- |
| **Two models behind one target.** The hours of drive-alone work tours come from the start hour, then the mode. The same holds for the distance of car tours (destination, then mode), and tour frequency for persons with a mandatory day | The last model comes from its probabilities. The first counts as the run drew it, so its shifts have the noise of that draw in them. `check` says which models |
| **A target that looks at other people's choices too**, such as persons whose household all stay home | It counts as the run drew it. `check` says so |
| **Day pattern** | Each person's share is worked out from the choice that the household makes together (`share_of: cdap_activity`, by person type) |
| **Tour frequency**: tours per person (`value: num_non_mand`, or a count), and tours by purpose (`from: tours, share_of: tour_type`) | It is worked out from the model's probabilities, times the tours that each option makes. The summary may read only what the frequency step gives its tours (type, numbers, `set:` and `links:` columns), and columns that no later step fills. So `isnull(school_escort_direction)` leaves out the tours that [school escorting](https://cg.amarin.dev/stable/extensions/activitysim/school-escorting.html) made only for a school. Tours of another category (`tour_category == 'joint'`) belong to the model that makes them. Tours that a later model adds (at-work subtours) count as the run drew them |
| **Stop frequency**: trips per tour, stops by direction | The same. A later step may take stops away or renumber them: school escorting puts its own trips in an escorted half tour, and trip destination drops a stop that found no zone. Those people count as the run left them, and no shift moves them. `check` says which steps can do it |
| **Time of day** (`start`, `end`), for people with several tours | The second tour is fitted round the first as the run drew it. So a shift that moves the first shows in the second only in the next pass |
| **Shadow pricing by simulation** sends people whose zone is full to choose again | What they chose in the end is calibrated, and the probabilities only say which way a shift goes. It needs more passes and ends less exactly: the joint example took 6 passes and ended with 25 of 26 rows inside (165 s). The other ways of shadow pricing use the prices that the run settled on. They have not been measured |
| **Cars that a home shares**, and [park-and-ride lots that fill up](https://cg.amarin.dev/stable/extensions/activitysim/park-and-ride.html#when-a-lot-is-full) | Those who find none [choose again](https://cg.amarin.dev/stable/extensions/activitysim/household-cars.html). So here too the target is how people travel in the end, not how they would with a car for everyone |
| **A later step changes the choice**, such as a child who gets the mode of the parent's tour | [See above](#when-a-later-step-changes-the-choice) |

## Time and memory

Measured on a 4 core cloud machine, the MTC region's zones, no shadow pricing, invented targets:

| households | a plain run | work modes (5 shifts, 20 rows, `watch:`) | modes and distance (8 shifts, 26 rows) |
| --- | --- | --- | --- |
| 5,000 | 20 s | 37 s, 2 passes | 43 s, 2 passes |
| 50,000 | 48 s | 122 s, 2 passes | 130 s, 2 passes |

- **Time** is the passes, the solves, and one run of the steps after the stop. On 50,000 households a pass took 32 s, the
  steps after it 19 s, and the 39 model calls of the joint solve 33 s. Leave out `watch:` to save the steps after the stop in the first pass.
- **Memory** is higher than a plain run's, because a pass keeps its choice log and the term values of the models the targets
  follow. At 50,000 households a plain run took 1.0 GB, the work modes without `watch:` 2.0 GB, and the joint calibration 2.5 GB.
  One pass is held at a time, so more passes take no more memory.
