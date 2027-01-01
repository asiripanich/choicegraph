<!-- Copied from docs/calibration.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Calibration

**`choicegraph calibrate` moves the coefficients you name until the [summaries](summaries.md) you name meet their
targets, all of them together and across models.** This page takes you from the first file to a result you keep. Nothing of the
project changes until you accept it.

![How a calibration runs: one checkpoint, passes that stop after the last model a target needs, and a solve between passes that reruns nothing](https://cg.amarin.dev/stable/_images/calibration.svg)

**Coming from ActivitySim:** you do not adjust constants by hand after each run. One command runs the models, works out what each
coefficient does to every target, and moves them all at once. The adjustment by `ln(target / model)` is there too, as
[a method](calibration-file.md#the-log-ratio-adjustment).

Set it up [in the app](https://cg.amarin.dev/stable/ui-run.html#set-one-up) with no file to write, or write one file, `calibrations/NAME/calibration.yaml`, with the target CSVs beside it, or the name of
[your survey](calibration-targets.md#targets-from-a-survey). Then four commands:

```console
$ choicegraph check . --calibration work_modes    # what will move, and for which targets
$ choicegraph calibrate work_modes               # find the shifts, run them, report
$ choicegraph compare work_modes                 # what else moved, beside the base run
$ choicegraph calibrate work_modes --accept      # make the result the project's own
```

| On other pages | |
| --- | --- |
| [Targets, and how far to trust them](calibration-targets.md) | several targets at once, targets from a survey or from any number a run gives, and how sure a result is |
| [Calibrate to traffic counts](calibration-counts.md) | the vehicles counted on the roads as targets, with a trial |
| [The calibration file](calibration-file.md) | every key, row patterns, methods, how it works, all limitations, time and memory |
| [The app](https://cg.amarin.dev/stable/ui-run.html#a-calibration) | the same with buttons: set it up, follow each pass, read the report and accept its numbers |
| [From Python](https://cg.amarin.dev/stable/api/fit.html) | `cg.Calibration`, for a notebook: every step as a table |
| [With an AI chat](https://cg.amarin.dev/stable/ai-chat-fit.html) | the AI looks at the data with you, suggests and runs. You decide |

[![A calibration running in the app: a bar for each pass, with 16, 23 and 24 of 27 target rows met, and pass 4 running](https://cg.amarin.dev/stable/_images/ui-calibrate.png)](https://cg.amarin.dev/stable/ui-run.html#a-calibration)

## How to

The example is a project made with `choicegraph new myregion`, with 5,000 households of the MTC region. Its work tours share
rides and take transit less than the targets say. The targets are invented.

### 1. Write the calibration

[The app writes these files for you](https://cg.amarin.dev/stable/ui-run.html#set-one-up). By hand, they are:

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
- A **parameters** entry picks cells of a model's coefficients CSV with a [row pattern](calibration-file.md#row-patterns) and
  moves them by one number, a **shift**. `group: alt` gives each alternative a shift of its own.

Here 41 cells move as 5 shifts.

### 2. Check it

```console
$ choicegraph check . --calibration work_modes
```

`check` loads no data. It says how many cells will move, which steps a pass runs, and which models each target is worked
out from. It writes `calibrations/work_modes/parameters.csv`: every cell that may move, with its value, its limits and
its targets. Read that file before a long calibration.

<details>
<summary>What `check` prints, and what to read in it</summary>

```console
$ choicegraph check . --calibration work_modes
calibrations/work_modes/calibration.yaml: 5 shifts on 41 cells of tour_mode_choice.csv
calibrations/work_modes/calibration.yaml: a pass reruns from school_location and stops after atwork_subtour_mode_choice; the pass kept runs on to the end and is saved; 9 steps read a changed file: activitysim.school_location, activitysim.workplace_location, activitysim.mandatory_tour_scheduling_work, activitysim.mandatory_tour_scheduling_school and 5 more
calibrations/work_modes/calibration.yaml: target work_tour_modes: 20 rows, worked out from the probabilities of tour_mode_choice, atwork_subtour_mode_choice
calibrations/work_modes/calibration.yaml: note: work_tour_modes: school_escort_tour_modes changes tours.tour_mode after tour_mode_choice. A pass runs past it, what it changed is counted in, and the rows it changed answer no shift
calibrations/work_modes/calibration.yaml: note: work_tour_modes: atwork_subtour_frequency makes more tours rows after tour_mode_choice; a pass runs past it, and those rows count as the run drew them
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
- **The notes** are about [later steps that change the choice](calibration-file.md#when-a-later-step-changes-the-choice), here school escorting,
  and that make more tours, here the ones from work.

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
run it on a sample with `--sample 10%`. Run the final one on the households the model is used with.

A calibration stops when every calibrated target row is inside its tolerance, when the solve expects no real gain from another pass, when
two passes in a row got no nearer, or after `passes:` (6 unless given). It keeps the best pass, and the output says why it stopped.

### 4. Look at what it did

`choicegraph ui` shows the report on its [Results tab](https://cg.amarin.dev/stable/ui-results.html#the-report-of-a-calibration): click a target row to see what moved it.

`runs/work_modes/` is a full saved run with the shifts in. Its report is also a file, `runs/work_modes/calibration/report.html`:
the picture below, then the shifts, the cells and the passes. This one is of a
[calibration of modes and distance together](calibration-targets.md#several-targets-several-models):

![The report of a calibration of work tour modes and distance to work: a dot for each target row shows its gap to the target before (hollow) and after (filled), in tolerances; after, all 26 are inside the band](https://cg.amarin.dev/stable/_images/report.png)

<details>
<summary>Every file of the report</summary>

In `runs/work_modes/calibration/`, which stays when the scenario is run again, until the next calibration of the same name:

| file | what it holds |
| --- | --- |
| `report.html` | the picture above, the shifts, the cells, the passes and the watched summaries |
| `shifts.csv` | each shift: its value, its limits, whether it ended at a limit, how many cells it moves, and [how far off it could be](calibration-targets.md#does-anything-hold-this-shift) (`newton` only) |
| `cells.csv` | each cell: model, the CSV that gives its value, name, index, alternative, value before and after |
| `parameters.csv` | the table `check` writes: each cell with its bounds, group, linked targets and `link:` rows |
| `targets.csv` | each target row: the target, the tolerance used (`tolerance`) and the one you wrote (`asked`), its [observations and error](calibration-targets.md#how-sure-is-a-target) (`count`, `n`, `error`, `use`), value and gap before and after, inside or not, calibrated or only reported, and the value the saved run drew |
| `passes.csv` | each pass: rows inside, the furthest gap, seconds, and the model calls of its solve |
| `sensitivity.csv` | what one unit of each shift does to each target row, at the shifts kept (`newton` only) |
| `watch/<summary>.csv` | each watched summary before and after, as the full runs drew it |
| `progress/` | what [`--resume`](#carry-on-a-calibration-that-stopped) goes on from |
| `about.json` | how it ended and what each target counts, for `choicegraph ui` |

</details>

**Warnings.** At its end choicegraph says which numbers may [make no sense](https://cg.amarin.dev/stable/ai-chat-fit.html#warnings), such as a constant that moved by more than an hour of riding is worth. A warning stops nothing.

### 5. Keep it

The shifts are a [scenario](https://cg.amarin.dev/stable/scenarios.html), `scenarios/work_modes.yaml`, with the moved rows in a CSV beside it. Compare it
as any scenario, then make it the project's own:

```console
$ choicegraph run                                     # the base, if it has not been run
$ choicegraph compare work_modes                      # what else moved
$ choicegraph calibrate work_modes --accept
packages/activitysim/models/tour_mode_choice.csv: 41 cells written
scenarios/work_modes.yaml taken away: the project itself is calibrated now
```

A scenario that [started from](https://cg.amarin.dev/stable/future-years.html) it starts from the project from then on, which has the same numbers.

`--accept` runs nothing. It writes the moved numbers where they stand and leaves every other character as it was:

| the number stands in | what `--accept` does |
| --- | --- |
| the model's own CSV | writes it there |
| [`coefficients:`](https://cg.amarin.dev/stable/concepts/changing-a-project.html#changing-a-few-coefficients) in `project.yaml`, as `coef_ivt[work]: -0.02`, or a CSV of changed rows that it names | writes it there |
| a CSV of the project that yours [extends](https://cg.amarin.dev/stable/concepts/changing-a-project.html#extending-another-project), or of an extension | writes only the moved rows to `coefficients/<model>.csv`, and names that file under `coefficients:` in `project.yaml`. The parent's file does not change |

**To drop a result**, delete `scenarios/work_modes.yaml` and its CSVs, or calibrate again: it starts over from the project's own
coefficients.

<details>
<summary>When <code>--accept</code> refuses</summary>

It writes nothing when any cell is refused:

- A cell no longer holds the value the calibration started from. Calibrate again.
- The scenario's CSVs have a row the calibration did not move. (A value you changed in the scenario by hand, or a row you
  took out, is accepted as the scenario has it, and `--accept` says so.)
- The scenario itself gives values. `--accept` reads only the CSVs that the calibration wrote beside it.
- `--name` gives another run than the one the scenario came from.
- The rows go to a new CSV, and `project.yaml` says the model takes no changed rows (`tour_mode_choice: null` under
  `coefficients:`). Name the changed rows yourself.
- One line of `project.yaml` gives several of the numbers, as `asc[*/walk]: 0.5`, and they are no longer the same.
  Write a line for each.

If the project does not read as it should with the new files, or one can't be written, `--accept` puts every file back and
keeps the scenario.

</details>

## Look before you calibrate

With a saved base run, two flags tell what to aim at and what to move. They run nothing:

```console
$ choicegraph calibrate work_modes --look               # how far each target is, and by which columns the model is furthest from the survey
$ choicegraph calibrate work_modes --look car_group     # what each group of a column chose, in the survey and in the run
$ choicegraph calibrate work_modes --moves              # how far each shift may go, and what that is worth in minutes of travel
```

They look at the saved base run. Run it again first when you changed the project since: a line says so.

A gap by a column that the model does not know is a sign to add a term, not to move a constant. What is said by column needs a [survey](calibration-targets.md#targets-from-a-survey).

## Try it in several ways

There is seldom one right way to calibrate. Keep each one as a **try**: a small file with only what differs from `calibration.yaml`.

```yaml
# calibrations/work_modes_by_cars/tries/tied.yaml
description: one shift for every car group
parameters:
  - {rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}, move: [-2, 2], name: shared ride}
  - {rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}, move: [-2, 2], name: walk to transit}
  - {rows: {tour_mode_choice: "ASC_*[work/WALK|BIKE]"}, group: alt, move: [-1, 1], name: active}
```

```console
$ choicegraph calibrate work_modes_by_cars.tied       # run a try
$ choicegraph calibrate work_modes_by_cars.tied --look car_group   # what it left, and what it made worse
$ choicegraph calibrate work_modes_by_cars --compare  # all of them beside each other
           shifts  rows met  in the run  furthest         at limit  barely held  warnings
as set up  8       24 of 27  26 of 27    1.37 tolerances            1
free_cars  9       27 of 27  24 of 27    0.96 tolerances  1                      2
tied       4       22 of 27  21 of 27    3.70 tolerances
```

Here `free_cars` meets every target, with one shift at the end of its range and two warnings. More shifts always come nearer, also when they only follow chance, so weigh what
each one cost. `--compare tied free_cars` shows two of them row by row.

- A key that the try gives, such as `parameters:`, takes the place of the whole key. Under `targets:`, each target that it names does, and `NAME: null` leaves one out.
- Its run and its scenario are called `work_modes_by_cars.tied`, and `--accept` and `--resume` take that name too.

## Carry on a calibration that stopped


A calibration keeps what each pass gave. One that was stopped, that failed, or that used up its `passes:` goes on from its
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


It ends in the same coefficients as a calibration that never stopped. Going on costs one pass, and the steps before the first
model the shifts change.

| To | Write |
| --- | --- |
| go on after Ctrl-C, a full disk or a killed process | `--resume` |
| allow more passes than the first time | `--resume --passes 10`: ten in all, the ones done included |
| go on after a target, a tolerance or a limit was changed | `--resume`: it starts over, and tries the best shifts so far in its second pass |

`--sample` and the other options of the run are the ones it had. In [the app](https://cg.amarin.dev/stable/ui-run.html#a-calibration) the same is a
button: **Carry on from pass 2**.

A stopped or failed calibration puts the last result, its scenario and its saved run, back as it was, and you can still accept that
result. A calibration of a name that is still running is refused.

<details>
<summary>What it checks before it goes on, and where the files are</summary>

- **The coefficients.** A shift goes on only if its cells hold the values it started from. If you accepted the result or edited
  the CSV since, that shift would count twice, so it starts from 0. When that is so for every shift, `--resume` is refused.
- **The calibration.** If its targets, its method, its limits, a summary under `watch:` or the run's options are not as
  they were, the output names what
  changed. Only the shifts are taken over.
- **Everything else.** The pass that is run once more must give the values it gave before. If it does not, the project or its
  data has changed, and only the shifts are taken over.
- **A calibration that is done** is not carried on: every row is inside, or no move brings the values nearer.

The passes are small files in `runs/NAME/calibration/progress/`. While a calibration runs, the last saved run waits in
`runs/NAME.before` with its scenario. A process that is killed outright leaves them there, and the next calibration of the
name puts the scenario back before it starts.

</details>

## What else it can do


[Targets, and how far to trust them](calibration-targets.md) has:

- [Several targets, several models](calibration-targets.md#several-targets-several-models): solved together, and who gives way when not all can be met
- [How sure is a target?](calibration-targets.md#how-sure-is-a-target) A share from a few people should pull less
- [Does anything hold this shift?](calibration-targets.md#does-anything-hold-this-shift) Targets can be met and a number still be wrong
- [Targets from a survey](calibration-targets.md#targets-from-a-survey): name the survey and write no target CSV
- [Any number a run gives](calibration-targets.md#any-number-a-run-gives), such as a median or a Python summary
- [Coefficients other than constants](calibration-targets.md#coefficients-other-than-constants): distance, nests, sizes, logsums, time and cost
- [Is a gap real, or chance?](calibration-targets.md#is-a-gap-real-or-chance)
- [More examples](calibration-targets.md#more-examples): a shift for each group, a target only reported, a project with a loop


[The calibration file](calibration-file.md) has every key of `calibration.yaml` ([targets](calibration-file.md#targets),
[parameters](calibration-file.md#parameters), [row patterns](calibration-file.md#row-patterns)),
[where a pass stops](calibration-file.md#where-a-pass-stops), the [methods](calibration-file.md#methods) and
[how it works](calibration-file.md#how-it-works).

## What it can't do, and what to do instead

- **It can't aim at road times, distances driven or trip matrices.** Aim at [traffic counts](calibration-counts.md), or at how far from
  home people work (a [summary](calibration-targets.md#several-targets-several-models) of persons by distance).
- **It doesn't say why people choose.** It moves numbers until the totals fit, and many wrong numbers can give the right total. With 20 numbers to
  move and 5 targets, it only copies noise. Move fewer numbers than you have target rows, limit how far each may go, and read
  [how far each could be off](calibration-targets.md#does-anything-hold-this-shift). To learn from what each person chose, use
  [estimation](estimation.md).
- **It can't look inside a demand and supply loop**, where travel times change with every pass. Calibrate
  [the demand alone](calibration-targets.md#a-project-with-a-demand-and-supply-loop), on the times that the loop settled on.
- **It moves coefficients, not [constants](https://cg.amarin.dev/stable/models/inputs.html)** (`c.name`), such as the price of fuel. To calibrate such a number, write it as a coefficient.
- **It needs more memory than a run**, as it can't work in [blocks](https://cg.amarin.dev/stable/workers-memory-chunks.html) or on several workers. Each pass holds all households and
  [their choice log](calibration-file.md#time-and-memory) at once. If they don't fit, calibrate on a sample of the households.

[All limitations](calibration-file.md#all-limitations) says which summaries of which models can be calibrated.

## The command

```console
$ choicegraph calibrate NAME [PROJECT] [--passes N] [--name RUN] [--cores N]
              [--sample 10%] [--inputs-dir FOLDER] [--skims-dir PATH] [--option key=value]
$ choicegraph calibrate NAME [PROJECT] --resume [--passes N] [--name RUN]
$ choicegraph calibrate NAME [PROJECT] --accept [--name RUN]
$ choicegraph calibrate NAME [PROJECT] --look [COLUMN] | --moves | --compare [TRY TRY]
$ choicegraph check [PROJECT] --calibration NAME
```

`NAME.TRY` is a [try](#try-it-in-several-ways) of it.

[The command line](https://cg.amarin.dev/stable/cli.html#calibrate) explains each option. The settings of `project.yaml` and `local.yaml` hold for a calibration
too, `cores:` and [`save:`](https://cg.amarin.dev/stable/run-output.html#what-a-run-keeps) among them. `memory:` does not: a calibration runs in one piece.

