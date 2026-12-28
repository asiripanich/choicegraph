<!-- Copied from docs/ui-run.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Run and calibrate in the app

**Open the Run tab, give the run a name and press Start the run: the app follows it step by step and links to its results.**
This page shows how to run the model or a scenario, set the limits of a loop, and start a calibration, all in
[the browser app](ui.md).


## Start a run

![the Run screen while non_mandatory_tour_frequency runs: steps done and running, and what the run prints](https://cg.amarin.dev/stable/_images/ui-run.png)

On the **Run** tab, under **Run the model**, fill in what you need. The name is there already, and the rest may stay as it is:

| Field | What it does |
|---|---|
| **Name** | the run is saved to `runs/NAME`. The name offered is a free one: `base`, then `run-2`, or the scenario's |
| **Flow** | shown when the project has several. The run order and the check follow your choice |
| **Scenario** | one of the project's [scenarios](scenarios.md), or none for the project as it is |
| **Memory** | the memory budget: GB (`16`) or a percent of the machine's (`80%`) |
| **Workers** | a number, or `auto` ([what they do](workers-memory-chunks.md)) |

The form shows the `choicegraph run` command that it starts, the same as you would type. One run goes at a time.

**To compare a scenario with the project as it is**, run the project once with no scenario, then again with the scenario picked. Then open
[Results](ui-results.md#compare) and tick both.

**To replace a saved run**, type its name. The button then asks once more. The old run is kept beside the new one as `NAME.before` until the
new one finishes, and stays when the new one fails.

## When the button is grey

Start the run waits for two things:

- **Every step fits.** The app makes the check of [`choicegraph lint`](https://cg.amarin.dev/stable/cli.html#lint), and lists each problem with a link to its step.
- **Everything the run needs is on this machine.** When a data file or a Python package is missing, the tab shows the command that brings it:

![the Run screen of a new project: its data files are missing, with the command that downloads them and a Copy button, and Start the run is greyed out](https://cg.amarin.dev/stable/_images/ui-to-get.png)

Copy the command and run it in a terminal. The note goes away by itself when the files are there. The command for the files is the project's own, under
[`fetch:`](inputs.md#say-where-the-files-come-from) in `project.yaml`.

## While it runs

- **The run order** marks each step done, running or stopped.
- **A table** gives the seconds, rows and peak memory of each step. Of a step that runs in blocks, the app shows which blocks are in it, and its peak is that
  of its processes added up.
- **At the top** stand the time so far and the memory that the run holds.
- **Stop** ends it as Ctrl-C would, and the run is saved as stopped. One that goes on all the same is ended after 20 seconds.

You can close the app: the run goes on, and the app follows it when you open it again. It also follows a run that a shell started. Of a run of several
seeds it shows the seed that started last, and **Stop** stops them all.

## When it ends

A finished run has **See the results**. One that failed says why in a red box at its top, with a link to the step it failed in.

On the right are the saved runs, as [`choicegraph list`](https://cg.amarin.dev/stable/cli.html#list) lists them. Click one to see its [results](ui-results.md#results). A
[study](studies.md) is listed too: you start it on the command line, and look at it on the [Results](ui-results.md#how-sure-the-numbers-are) tab.

## The limits of a loop


![The loop demand_supply open: its head in the run order says at most 6 passes, or under 1%, and its page has a box for each of the two limits](https://cg.amarin.dev/stable/_images/ui-loop.png)

A [demand and supply loop](loops.md) ends at the first of its two limits. Click the loop in the run order of the **Models** tab, type a number in
a box and press Enter:

| Box | In project.yaml | What it does |
|---|---|---|
| **At most … passes** | `max_iterations: 10` | the loop never runs more passes than this |
| **Once demand moves under … %** | `until: {demand_change: 0.01}` | it ends sooner, when a pass moves less demand than this; `1` is `0.01` |

Leave the second box empty to run every pass: the file then says `until: {}`. A change is listed [with the others](ui.md#undo-and-revert), with **Undo** and
**Revert this loop**. The steps of a loop, and new loops, are written in project.yaml.

A project that [extends](changing-a-project.md#extending-another-project) another may have no `run:` of its own. The first change then copies the
parent's `run:` into your project.yaml, and later changes to the parent's run order do not reach it. Undo the change while the same app runs, and the copy goes.

## A calibration


A [calibration](calibration.md) moves numbers of a model until the run meets your targets. Write its file and its targets first
([how to](calibration.md#1-write-the-calibration)). Then choose **Calibrate it**, beside **Run the model**: the app lists what it finds in `calibrations/`.
The targets in these pictures are made up.

### Before it starts

![the calibrations of a project, one picked, and what it will do: move 31 numbers of tour_mode_choice, run 31 of 45 steps, compare 27 target rows, again until every row is met](https://cg.amarin.dev/stable/_images/ui-calibrate-plan.png)

Pick a calibration to see what it will do:

- **Move**: the numbers that it may change.
- **Run**: the steps that each pass runs again, also marked in the run order.
- **Compare**: the target rows it is held to.

Open a line under the boxes for each target with its sample, how far each number may move, and warnings about targets that rest on few observations.
When something in the file is wrong, the app says what, and the button waits.

For a quick try, type a number of **Households**. **Passes, at most** is how many times it may run the model again.

Targets [from a survey](calibration-targets.md#targets-from-a-survey) are shown as they were worked out last. When there are none yet, or their summary has other
columns since, they are worked out as you pick the calibration.

### While it goes

![a calibration while it runs: a bar for each pass, with 16, 24 and 25 of 27 target rows met, and pass 4 running](https://cg.amarin.dev/stable/_images/ui-calibrate.png)

Each pass has a bar with how many target rows it met, and the pass that is kept is marked. A calibration started from a shell shows here too.

**See the report** opens [its report](ui-results.md#the-report-of-a-calibration) when it is done. Your project does not change until you accept the
result, with the command that the report shows. The result is also a run and a scenario of the calibration's name, so you can
[compare](ui-results.md#compare) it with other runs.

### When it stopped

![a stopped calibration: its two passes, the last result put back, and a button that carries on from pass 2](https://cg.amarin.dev/stable/_images/ui-calibrate-stopped.png)

After **Stop** or a failure, the result you had before is back, and the passes made so far are kept:

- **Carry on from pass 2** goes on from there ([`--resume`](calibration.md#carry-on-a-calibration-that-stopped)).
- A calibration that used up its passes can have more in the same way.
- When its targets changed since, the box says so, and it starts over from the best numbers so far.

The app offers this for a calibration saved under its own name. For one saved under another name, use the command line.
