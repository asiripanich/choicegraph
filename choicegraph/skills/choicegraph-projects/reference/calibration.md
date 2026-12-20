<!-- Copied from docs/calibration.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Calibration

`choicegraph calibrate` moves the coefficients you name until the [summaries](https://cg.amarin.dev/models/summaries.html) you name
meet their [targets](https://cg.amarin.dev/models/summaries.html#targets). It moves them all together, across models, and it
changes no file of the project until you accept the result.

![How a calibration runs: one checkpoint, passes over the rest of the run, and a solve between passes that reruns nothing](https://cg.amarin.dev/_images/calibration.svg)

You write two things: a **target** beside a summary (what the run should give), and a **calibration
file** (what may move). The run does the rest and leaves a scenario, a saved run and a report.

## What it does

- **Any summary as a target.** Mode shares, shares within groups, a trip length distribution, a mean:
  whatever `summaries.yaml` can say of a model's own table.
- **Several models at once.** Tour mode and workplace location are solved together, so a mode constant that
  also moves destinations (through the mode choice logsum) is allowed for, not fought over in turns.
- **One number for many cells.** A shift is one number added to every coefficient cell it holds: all the
  walk to transit constants, or one shift for each alternative, each segment or each row.
- **A coefficients file is changed once.** Rows follow the file to every step that reads it: the model,
  the logsums other models take from it, and its copies in later steps.
- **Few reruns.** Between passes the summaries are worked out from the models' probabilities, so the
  solve needs no rerun and no random draw. The first two examples below took 2 passes.
- **Nothing is overwritten.** The result is a [scenario](https://cg.amarin.dev/scenarios.html): run it, compare it with the base,
  and only `--accept` writes the coefficient files.
- **Checked before it runs.** `choicegraph lint --calibration NAME` says what will move, what is matched
  and from which step a pass reruns, and it names what cannot work.

## How to

The example: the MTC starter project, with work tours that share rides and take transit too little. The numbers
on this page are from 5,000 households of the MTC region on 4 cores, with invented targets.

### 1. Give a summary a target

```yaml
# packages/activitysim/models/summaries.yaml
summaries:
  work_tour_modes: {from: tours, where: tour_type == 'work', share_of: tour_mode}
targets:
  work_tour_modes: {file: targets/work_tour_modes.csv, tolerance: 0.01, source: 2023 household travel survey}
```

```text
# packages/activitysim/models/targets/work_tour_modes.csv
tour_mode,target
DRIVEALONEFREE,0.378
SHARED2FREE,0.209
SHARED3FREE,0.153
WALK,0.036
WALK_LOC,0.060
...
```

Every run now says how far it is, and writes the comparison to `outputs/activitysim/targets/work_tour_modes.csv`:

```text
targets: work_tour_modes: 13 of 20 target rows inside; furthest: DRIVEALONEFREE is 0.4717 against 0.3784 (tolerance 0.01)
```

### 2. Say what may move

```yaml
# calibrations/work_modes.yaml
description: work tour mode shares to the survey
match: [work_tour_modes]
adjust:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    per: alt
    name: active
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {tour_mode_choice: "ASC_*[work/DRIVE_*]"}
    name: drive to transit
watch: [tour_modes]
```

Each `adjust:` entry picks cells of a model's coefficients CSV with a [row pattern](#row-patterns) and makes
one shift of them, or one for each alternative with `per: alt`. Here 41 cells move as 5 numbers.

### 3. Check it

```console
$ choicegraph lint . --calibration work_modes
calibrations/work_modes.yaml: 5 shifts on 41 cells of tour_mode_choice.csv
calibrations/work_modes.yaml: a pass reruns from school_location; 9 steps read a changed file: activitysim.school_location, activitysim.workplace_location, activitysim.mandatory_tour_scheduling_work, activitysim.mandatory_tour_scheduling_school and 5 more
calibrations/work_modes.yaml: match work_tour_modes: 20 target rows, worked out from the probabilities of tour_mode_choice, atwork_subtour_mode_choice
```

No data is loaded. The second line is worth reading: `tour_mode_choice.csv` is also read by the mode choice
logsums of the location models, so a pass starts at school location, not at tour mode choice.

### 4. Run it

```console
$ choicegraph calibrate work_modes
calibrating work_modes
  5 shifts on 41 cells of tour_mode_choice.csv
  ...
pass 1: 13 of 20 target rows inside, the furthest gap at 9.77 tolerances (17.7 s)
  solved in 3.1 s (20 model calls): expects the furthest gap at 0.58 tolerances
pass 2: 20 of 20 target rows inside, the furthest gap at 0.60 tolerances (16.4 s)
done in 42.5 s after 2 passes: 20 of 20 target rows inside (every matched value is inside its tolerance)
  shared ride: +0.4307
  active {WALK}: +0.6229
  active {BIKE}: -0.3435
  walk to transit: +0.6773
  drive to transit: -0.1702
saved the calibrated run to runs/work_modes; what the calibration did is in runs/work_modes/calibration/report.html
as the saved run drew them (a drawn value differs from its expected one by drawing noise):
  targets: work_tour_modes: 20 of 20 target rows inside
the shifts are the scenario work_modes (scenarios/work_modes.yaml): `choicegraph run --scenario work_modes` runs them, `choicegraph calibrate work_modes --accept` writes them into the coefficient files
```

A gap is counted in tolerances: 1.00 is the edge, and under 1 is inside.

### 5. Look at what it did

`runs/work_modes/` is an ordinary saved run, the run of the best pass. `runs/work_modes/calibration/` holds:

| file | what it holds |
| --- | --- |
| `report.html` | the picture below, then the shifts, the cells, the passes and the watched summaries |
| `shifts.csv` | each shift: its value, its limits, whether it ended at a limit, how many cells it moves |
| `cells.csv` | each cell: model, file, name, index, alternative, value before and after |
| `targets.csv` | each target row: target, tolerance, value and gap before and after, inside or not |
| `passes.csv` | each pass: rows inside, the furthest gap, seconds, and the model calls of its solve |
| `sensitivity.csv` | what one unit of each shift does to each target row, as the solve last had it (`newton` only) |
| `watch/<summary>.csv` | each watched summary before and after, as the runs drew it |

![The report of a calibration of work tour modes and distance to work: a dot for each target row shows its gap to the target before (hollow) and after (filled), in tolerances; after, all 26 are inside the band](https://cg.amarin.dev/_images/report.png)

### 6. Keep it

The shifts are a scenario, `scenarios/work_modes.yaml`, with the moved rows in a CSV beside it. So the
calibrated model is run, [compared with the base](https://cg.amarin.dev/scenarios.html#compare-it-with-the-base) and looked at like
any scenario, and nothing of the project has changed yet.

```console
$ choicegraph run --scenario work_modes        # the calibrated model, as often as you like
$ choicegraph compare work_modes               # what else moved, beside the base run
$ choicegraph calibrate work_modes --accept    # write the cells into the coefficient files
packages/activitysim/models/tour_mode_choice.csv: 41 cells written
scenarios/work_modes.yaml taken away: the project itself is calibrated now
```

`--accept` runs nothing. It edits each cell where it stands in the CSV and leaves every other character of
the file as it was. It refuses when a cell no longer holds the value the calibration started from. A file
that belongs to an extension or to a project this one `extends:` is first copied into the project, where a
project's own files go, so the parent is never edited.

To drop a result instead, delete `scenarios/work_modes.yaml` and its CSVs, or calibrate again: a new
calibration of the same name starts over from the coefficient files and replaces them.

## Examples

### One file read by many steps

Nothing to write: it is the example above. `tour_mode_choice.csv` is read by tour mode choice, by the at-work
subtour mode choice and by the mode choice logsums of five destination and scheduling models. The 41 cells
change once, for all nine steps, and each pass reruns from the first of them. `watch: [tour_modes]` reports the
mode shares of all tours before and after, since the constants that moved also serve the subtours.

### Tour mode and workplace location together

```yaml
# summaries.yaml, added
summaries:
  work_distance: {from: persons, value: distance_to_work, bins: [0, 2, 5, 10, 15, 25, .inf]}
targets:
  work_distance: {file: targets/work_distance.csv, tolerance: 0.01, source: 2023 household travel survey}
```

```yaml
# calibrations/joint.yaml
description: work tour modes and the distance to work, together
match: [work_tour_modes, work_distance]
adjust:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    per: alt
    name: active
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {tour_mode_choice: "ASC_*[work/DRIVE_*]"}
    name: drive to transit
  - rows: {workplace_location: "dist_2_5|dist_5_15|dist_15_up"}
    per: name
    limit: [-0.3, 0.3]
    name: distance
watch: [tour_modes, trips_by_mode_count]
```

```console
$ choicegraph calibrate joint
calibrating joint
  8 shifts on 44 cells of tour_mode_choice.csv, workplace_location.csv
  a pass reruns from school_location; 9 steps read a changed file: ...
  match work_tour_modes: 20 target rows, worked out from the probabilities of tour_mode_choice, atwork_subtour_mode_choice
  match work_distance: 6 target rows, worked out from the probabilities of workplace_location
pass 1: 15 of 26 target rows inside, the furthest gap at 9.77 tolerances (15.1 s)
  solved in 8.9 s (42 model calls): expects the furthest gap at 0.58 tolerances
pass 2: 26 of 26 target rows inside, the furthest gap at 0.58 tolerances (17.3 s)
done in 46.6 s after 2 passes: 26 of 26 target rows inside (every matched value is inside its tolerance)
  shared ride: +0.4311
  active {WALK}: +0.5650
  active {BIKE}: -0.3174
  walk to transit: +0.6786
  drive to transit: -0.1575
  distance {dist_2_5}: -0.0728
  distance {dist_5_15}: +0.0292
  distance {dist_15_up}: +0.0222
```

The eight shifts are found in one solve against all 26 rows. The mode constants reach workplace location
through its mode choice logsum, and a workplace further away changes the modes on offer, so each side's
targets depend on the other side's shifts. Solving them in turns would undo part of each turn's work; here
the solve sees both effects in one table (`sensitivity.csv`). `distance_to_work` is a derived column that
reads the chosen zone, and it follows the choice here too: the summary is worked out from every zone a
worker could have chosen, weighed by its probability.

### Shares within groups, a shift for each group

Mode shares differ by how many cars a household has, and the MTC spec has a set of constants for each group
(`ASC_no_auto`, `ASC_auto_deficient`, `ASC_auto_sufficient`). `per: name` makes a shift for each:

```yaml
# entities.yaml, added to tours: derived:
car_group: where(person.household.auto_ownership == 0, 'no car', where(person.household.auto_ownership < person.household.num_workers, 'fewer cars than workers', 'a car each'))
```

```yaml
# summaries.yaml, added
summaries:
  work_modes_by_cars: {from: tours, where: tour_type == 'work', share_of: tour_mode, within: [car_group]}
targets:
  work_modes_by_cars: {file: targets/work_modes_by_cars.csv, tolerance: 0.01}
```

```text
# targets/work_modes_by_cars.csv: a row's own tolerance where few tours stand behind it
car_group,tour_mode,target,tolerance,n
a car each,DRIVEALONEFREE,0.4506,,4166
a car each,SHARED2FREE,0.2021,,4166
fewer cars than workers,SHARED2FREE,0.2711,0.015,1199
no car,TNC_SINGLE,0.2033,0.03,246
no car,WALK_LOC,0.252,0.03,246
...
```

```yaml
# calibrations/work_modes_by_cars.yaml
description: work tour mode shares for each car group
match: [work_modes_by_cars]
adjust:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    per: name                 # one shift each for ASC_no_auto, ASC_auto_deficient and ASC_auto_sufficient
    limit: [-2, 2]
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    per: name
    limit: [-2, 2]
    name: walk to transit
  - rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}
    per: alt                  # one shift for walk and one for bike, over the three car groups
    limit: [-1, 1]
    name: active
watch: [work_tour_modes]
```

```text
pass 1: 12 of 24 target rows inside, the furthest gap at 10.77 tolerances (16.0 s)
pass 2: 21 of 24 target rows inside, the furthest gap at 1.31 tolerances (16.5 s)
...
done in 116.5 s after 6 passes: 22 of 24 target rows inside (two passes in a row got no nearer; the best one is kept)
  shared ride {ASC_no_auto}: -2.0000 (at its limit)
  shared ride {ASC_auto_deficient}: +0.4312
  shared ride {ASC_auto_sufficient}: +0.4237
  walk to transit {ASC_no_auto}: +0.3977
  ...
```

This one does not end clean, and the output says why. Two rows of the no-car group stay outside: its taxi and
ride-hail share is too high, and no shift moves it. The solve pushed the nearest thing it had, the group's
shared ride constants, to their limit. A shift at its limit means the targets ask for something the `adjust:`
rows cannot give: add the rows that can (here the ride-hail constants), or accept the gap. `limit:` is what
kept the constant from going further for a group of 246 tours. Car ownership is also chosen after the
workplace in this model, so the shifts move tours between the groups themselves; that is why this calibration
took more passes than the others.

### A project with a demand and supply loop

A model inside a [loop](loops.md) cannot be matched, and lint says so:

```text
calibrations/work_modes.yaml: match: work_tour_modes reads tours.tour_mode, which tour_mode_choice writes;
tour_mode_choice is inside a loop, so its choices count as the run drew them. A matched summary needs a model
whose probabilities it can be worked out from: give the calibration a `flow:` of project.yaml's run: that runs
the models without the loop
```

Give `run:` a second [flow](https://cg.amarin.dev/concepts/packages.html) that runs the demand once on the project's skims, and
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
# calibrations/work_modes.yaml, one line more
flow: demand
```

```console
$ choicegraph calibrate work_modes              # passes of the flow `demand`
$ choicegraph run --scenario work_modes         # the loop, with what the calibration found
targets: work_tour_modes: ...
```

The loop's run prints the same target lines, so you see what the congested times did to the calibrated shares.
The calibration itself holds the road times fixed.

### Weights, limits and tolerances

```yaml
match:
  - work_tour_modes                        # weight 1
  - {summary: work_distance, weight: 4}    # its rows count four times as much when not all can be met
adjust:
  - rows: {workplace_location: "dist_*"}
    per: name
    limit: [-0.3, 0.3]                     # a distance coefficient may move by 0.3 at most
passes: 4
```

Tolerances do most of the weighing: the solve works on gaps counted in tolerances, so a row with half the
tolerance pulls twice as hard. Set a tolerance to what the data can bear (a share from 250 observations is not
known to a percentage point), on the target or on single rows of its CSV. `weight:` is for when two summaries
cannot both be met and one matters more.

## The calibration file

`calibrations/NAME.yaml`, in the project's folder. A project that `extends:` another can run its parent's.

| key | what it says |
| --- | --- |
| `match:` | the summaries to bring to their targets: names, or `{summary: NAME, weight: 2}`. Each needs a target |
| `adjust:` | what may move: a list of entries, below |
| `watch:` | summaries reported before and after and never matched (`calibration/watch/`) |
| `passes:` | reruns at most, 6 unless given (`--passes N` on the command line wins) |
| `flow:` | the flow of `run:` the passes run, when it is not the first |
| `method:` | how a solve moves the shifts: `newton` unless given, or `spsa` ([methods](#methods)) |
| `description:` | one line, kept in the scenario and the report |

An `adjust:` entry:

| key | what it says |
| --- | --- |
| `rows:` | `{model: "pattern"}` or `{model: ["pattern", "pattern"]}`: cells of that model's coefficients file |
| `per:` | one shift for each `name`, `index` or `alt` of the cells (or a list of these). Left out: one shift for all the cells |
| `limit:` | `[lowest, highest]` a shift may reach, `[-5, 5]` unless given |
| `name:` | what the shift is called in the output |

### Row patterns

A pattern names coefficients the way a spec reads them, `name[key/key]`, with the alternative as the last key
of a coefficient read by alternative.

| pattern | picks |
| --- | --- |
| `coef_ivt` | every cell of the name `coef_ivt` |
| `"ASC_no_auto[work/WALK]"` | one cell: that name, the row `work`, the column `WALK` |
| `"ASC_*[work/WALK_*]"` | `*` is any text: every name starting `ASC_`, row `work`, the walk to transit columns |
| `"dist_2_5\|dist_5_15"` | `a\|b` is either: both names |
| `"ASC_*[*/BIKE]"` | every purpose's bike constant |

A pattern picks cells of the CSV as written. A row written for several keys at once (`asc,*`) is one cell and
moves for every chooser it serves. A cell at 999 or beyond, either sign, switches an alternative off and is
never moved. A cell belongs to one shift only, and lint names a cell two entries pick. Quote a pattern that has
`[`, `*` or `|` in it.

The steps that read a coefficients file share it, so name its rows under one of them (`tour_mode_choice`, not
also `atwork_subtour_mode_choice`).

### Methods

`method:` names how a solve moves the shifts between two passes. Both methods lower the same thing, the sum of
the squared gaps counted in tolerances and weights, on the same model calls, inside the same limits. They
differ in how they find the way down.

| method | a solve | use it |
| --- | --- | --- |
| `newton` | measures what each shift does to each target row, one model call for each shift, then moves all shifts together (a damped Gauss-Newton least squares) | always, unless comparing. It is the method when `method:` is left out |
| `spsa` | nudges all shifts at once in a random direction, up and down, and steps against the difference of the two losses (simultaneous perturbation, Spall 1998) | to compare with `newton` |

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
| `max_calls` | 60 | model calls a solve may make |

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

Measured side by side on 5,000 households, on the two calibrations of [time and memory](#time-and-memory),
with 100 iterations a solve and a model call counted for each matched model:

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

## The command

```console
$ choicegraph calibrate NAME [PROJECT] [--option key=value] [--passes N]
                                       [--name RUN] [--cores N]
$ choicegraph calibrate NAME [PROJECT] --accept [--name RUN]
$ choicegraph lint [PROJECT] --calibration NAME
```

The passes and the saved run take the project's options and `--option`, as `choicegraph run` does. A
calibration on a sample of households (`--option households=10%`) is a calibration of that sample.

It stops when every target row is inside its tolerance, and otherwise when the solve expects no real gain from
another pass, when two passes in a row got no nearer, or at `passes:`. The best pass is the one kept, and the
last line of the output says which reason it was.

### Time and memory

Measured on a 4 core cloud machine, the MTC region's zones, no shadow pricing, invented targets:

| households | a plain run | work modes (5 shifts, 20 rows) | modes and distance (8 shifts, 26 rows) |
| --- | --- | --- | --- |
| 5,000 | 20 s | 42 s, 2 passes | 47 s, 2 passes |
| 50,000 | 48 s | 116 s, 2 passes, 3.4 GB | 152 s, 2 passes, 4.0 GB |

A calibration costs its passes, each about a plain run from the checkpoint on, plus the solves. A solve is tens
of model calls: the 39 calls of the joint solve on 50,000 households took 37 s. Memory is higher than a
plain run's (1.0 GB at 50,000 households), because a pass keeps its choice log and the matched models' term values.

## How it works

1. **A checkpoint.** The project runs to the first step that reads a file the shifts change, and is saved
   there. Every pass starts from it, with the same seed, so the steps before it run once.
2. **A pass.** The rest of the run, with the shifts so far as a scenario. As it goes by each matched model, the
   pass keeps that model's [call](https://cg.amarin.dev/models/call.html): its choosers and the values of its terms.
3. **Summaries from probabilities.** A matched summary is worked out with every alternative a chooser could
   have chosen in place of the one drawn, weighed by its probability. This is the expected summary: it has no
   drawing noise, and a new set of coefficients changes it in a fraction of a second, with no rerun.
4. **The solve.** All shifts move together to bring all target rows as near as they get, counted in tolerances
   (a damped Gauss-Newton least squares, inside the limits). One model call for each shift measures what the
   shift does to every row; a few more refine it. This is `newton`; [methods](#methods) has the other.
5. **The next pass** reruns with the solved shifts. What the rerun shows that the calls could not see (choices
   upstream of the matched models that moved too) is learned and allowed for in the next solve.

## Limitations

- **The summary's table must be the model's chooser table.** Tour mode shares of `tours` can be matched; trips
  by the mode of their tour cannot yet, nor a summary of households that counts their members' choices. A
  matched summary with no model behind it is an error; lint names it.
- **Models a call cannot stand in for** count as the run drew them and cannot be matched on their own: models
  that choose in rounds, destination models without `sample:`, models run by an extension kind that is not a
  plain model step, and models inside a loop (use `flow:`).
- **Shadow pricing by simulation follows the run.** ActivitySim's `simulation` method sends choosers of full
  zones to choose again, so the run's result is not what the model's probabilities give. For a summary of such
  a model the values the run drew are matched, and the probabilities say only how they answer a shift. It
  needs more passes and ends less exactly: the joint example with it on took 6 passes and ended with 25 of 26
  rows inside (165 s). The other methods are computed with the prices the run settled on; they have not been
  measured.
- **Expected, not drawn.** The calibration brings the expected summaries to the targets. The saved run's drawn
  values differ by drawing noise, which is large on a small sample; the `noise` column of
  `outputs/<package>/targets/` says how large for a share.
- **Road times are held.** There is no calibration to counts, vehicle distance or matrices yet, which need the
  assignment in each pass.
- **Python summaries, and `min` and `max`,** cannot be matched (they can be watched).
- **Coefficients only.** [Constants](inputs.md) (`c.name`) are not calibrated; make a number a
  coefficient to calibrate it. Entity choices and rows read by extension kinds from their own files are not
  reached.
- **One process.** The passes do not run in [blocks](workers-memory-chunks.md) or on several worker
  processes, so a pass needs the memory of a run in one piece and of its saved choice log.
- **Not estimation.** The shifts are fitted to aggregate targets with no standard errors. Many shifts against
  few target rows will fit noise; keep shifts fewer than target rows and set limits.
