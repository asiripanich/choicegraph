<!-- Copied from docs/ui-run.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Run and calibrate in the app

**Open the Run tab and press Start the run: each step of the model shows its time as it runs, and you see where the time goes.**
This page shows how to run the model or a scenario, read the graph of the model, set the limits of a loop, and start a calibration, all in
[the browser app](ui.md).


## Start a run

![the Run tab before a run: every step of the model by name, a card for each stage, and beside it the form that starts a run](https://cg.amarin.dev/stable/_images/ui-run-form.png)

The **Run** tab shows every step of the model in the order they run, and beside them the form. The name is filled in already, and the rest may stay as it is:

| Field | What it does |
|---|---|
| **Scenario** | one of the project's [scenarios](scenarios.md), or none for the project as it is |
| **Flow** | shown when the project has several. The graph and the check follow your choice |
| **Save it as** | the run is saved to `runs/NAME`. The name offered is a free one: `base`, then `run-2`, or the scenario's |
| **Memory** | the memory budget: GB (`16`) or a percent of the machine's (`80%`) |
| **Workers** | a number, or `auto` ([what they do](workers-memory-chunks.md)) |

Under the button stands the `choicegraph run` command that it starts, the same as you would type. The app starts one run at a time.

**To compare a scenario with the project as it is**, run the project once with no scenario, then again with the scenario picked. Then open
[Results](ui-results.md#compare) and tick both.

**To replace a saved run**, type its name. The button then asks once more. The old run is kept beside the new one as `NAME.before` until the
new one finishes, and stays when the new one fails.

## When the button is grey

Start the run waits for two things:

- **Every step fits.** The app makes the check of [`choicegraph lint`](https://cg.amarin.dev/stable/cli.html#lint), and lists each problem with a link to its step.
- **Everything the run needs is on this machine.** When a data file or a Python package is missing, the tab shows the command that brings it:

![the Run tab of a new project: its data files are missing, with the command that downloads them and a Copy button, and Start the run is greyed out](https://cg.amarin.dev/stable/_images/ui-to-get.png)

Copy the command and run it in a terminal. The note goes away by itself when the files are there. The command for the files is the project's own, under
[`fetch:`](inputs.md#say-where-the-files-come-from) in `project.yaml`.

## While it runs

![a run in 4 blocks: the steps that are done have their time, those that some blocks have done say 2/4, and the ones that run now are yellow](https://cg.amarin.dev/stable/_images/ui-run.png)

| On a step | What it says |
|---|---|
| yellow, with a line around it | it runs now |
| `1.2 s` | it is done, and took this long. The longer the bar behind its name, the more of the time it took |
| `2/4` | in a [run in blocks](workers-memory-chunks.md): two of the four blocks have done it |
| grey time | in a loop: the time of the pass before, until this pass gets there |

The graph follows the step that runs. Scroll, and it stays where you put it; **Follow** takes it back. **Rows** shows how many choices each step made in place
of its time.

Above the graph stand the time so far, the pass of the loop, the memory in use and how long your last run took. **What it prints**, at the bottom, opens
what a shell would show.

**Several at once.** Runs that you start from a shell show here too, each with a button at the top. Click one to see its times. Of a run of several seeds, each
seed has a button.

**Stop** ends the run whose times you see, as Ctrl-C would, and saves it as stopped. One that goes on all the same is ended after 20 seconds. You can close
the app: the run goes on, and the app follows it when you open it again.

## When it ends

![a finished run: assign and free_flow have the longest bars, the passes stand above the graph, and the panel lists where the time went](https://cg.amarin.dev/stable/_images/ui-run-done.png)

The times stay on the graph, and the panel lists the steps that took the longest. **See the results** opens [its results](ui-results.md).

- **Each pass of a [loop](loops.md)** has a button with its time and how much of the demand it moved. The tick marks the pass that settled it.
- **Click a step** for its time, rows and memory in each pass and in each block.
- **Times of** picks another saved run. The Results tab leads here too, with **See the times on the graph**.

**When a run fails**, its step is red, and the panel says why, with a button that opens the step. The names of the steps that did not run are grey:

![a run that failed: atwork_subtour_destination is red, the panel says that 682 choosers have no available alternative, and the steps after it are grey](https://cg.amarin.dev/stable/_images/ui-run-failed.png)


## What feeds a step

![the graph with tour_mode_choice picked: 16 steps that feed it in blue, 8 that it feeds in orange, and a wire from each](https://cg.amarin.dev/stable/_images/ui-graph.png)

The colour before a step is the table that it writes.

- **Click a step**: what feeds it turns blue, what it feeds turns orange, and the panel names the columns that pass between them.
  **Open the step** goes to its page. **Show in the graph**, in the step's **⋯** menu, comes back.
- **All the way** adds the steps that are linked through others: everything that a change to this step can reach.
- **Click a table** above the drawing: blue steps write it, orange ones only read it.
- **!** marks a step that does not fit.

[`choicegraph graph -o page.html`](https://cg.amarin.dev/stable/cli.html#the-interactive-page) saves the same drawing, without the times, as a page to send to someone.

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


A [calibration](calibration.md) moves numbers of a model until the run meets your targets. Choose **Calibrate it** on the Run tab, beside **Run the model**:
set one up there, start it, read its report and accept its numbers. The targets in these pictures are made up.

### Set one up


**+ New calibration** opens a page of three parts. Nothing is written until you press **Make the calibration**.

**1. What it should meet.** Pick a decision of the model, and the page shows what your last run gave. Type what each row should be beside it. The mark on a bar
is your target:

![a new calibration: each mode of the tours to work with the share that the model gives now, as a number and a bar, and a box with its target](https://cg.amarin.dev/stable/_images/ui-calibrate-new.png)

- **Only where** takes some of the rows, such as `tour_type == 'work'`, and **Apart by** gives each group targets of its own.
- **Close enough within** is how far the model may be and still count as met.
- Copy a column from a spreadsheet and paste it in the first box: it fills the boxes below.
- **Work targets out from a survey project** counts them from [your survey](calibration-targets.md#targets-from-a-survey) instead.
- A row that you leave empty has no target. Several decisions can be met together: add one below the first.

**2. What may move.** The page suggests the constants of the model behind your targets. **Which of them** opens the rows of a coefficient to click:

![the numbers that may move: a line for each coefficient, and the first one open, with a button for each purpose and each mode](https://cg.amarin.dev/stable/_images/ui-calibrate-moves.png)

- **They move** says how many separate numbers the search has: one for each option, one for all together, or one for each number.
- **By at most** is how far each may go from where it is now.
- The line at the bottom counts them. Click it to see every number with its value.

**3. How it searches.** *All at once* suits most calibrations. **Passes, at most** is how many times it may run the model again. **More settings** has the rest, and
[the calibration file](calibration-file.md) explains each.

**Make the calibration** writes `calibrations/NAME/calibration.yaml` with a CSV for each target, the same files that you could
[write by hand](calibration.md#1-write-the-calibration). When something does not fit, the page says what, and writes nothing. **Change NAME** on the Run tab opens the same page
for a calibration you have: a change is written as you leave its box, and your comments in the files stay.

### Before it starts

![the calibrations of a project, one picked, and what it will do: move 72 numbers of tour_mode_choice, run 31 of 45 steps, compare 21 target rows, again until every row is met. The steps that run in each pass are marked in the graph](https://cg.amarin.dev/stable/_images/ui-calibrate-plan.png)

Pick a calibration to see what it will do:

- **Move**: the numbers that it may change.
- **Run**: the steps that each pass runs again, also marked in the graph.
- **Compare**: the target rows it is held to.

Open a line under the boxes for each target with its sample, how far each number may move, and warnings about targets that rest on few observations.
When something in the file is wrong, the app says what, and the button waits.

For a quick try, type a number of **Households**. **Passes, at most** is how many times it may run the model again.

Targets [from a survey](calibration-targets.md#targets-from-a-survey) are shown as they were worked out last. When there are none yet, or their summary has other
columns since, they are worked out as you pick the calibration.

### While it goes

![a calibration while it runs: a bar for each pass, with 9, 20 and 20 of 23 target rows met, and pass 4 running, beside the graph with the times of the steps](https://cg.amarin.dev/stable/_images/ui-calibrate.png)

Each pass has a bar with how many target rows it met, and the pass that is kept is marked. A calibration started from a shell shows here too.

**See the report** opens [its report](ui-results.md#the-report-of-a-calibration) when it is done. Your project does not change until you press
[**Accept these numbers**](ui-results.md#accept-its-numbers) there. The result is also a run and a scenario of the calibration's name, so you can
[compare](ui-results.md#compare) it with other runs.

### When it stopped

![a stopped calibration: its three passes, the best of them named, and a button that carries on from pass 3](https://cg.amarin.dev/stable/_images/ui-calibrate-stopped.png)

After **Stop** or a failure, the result you had before is back, and the passes made so far are kept:

- **Carry on from pass 3** goes on from there ([`--resume`](calibration.md#carry-on-a-calibration-that-stopped)).
- A calibration that used up its passes can have more in the same way.
- When its targets changed since, the box says so, and it starts over from the best numbers so far.

The app offers this for a calibration saved under its own name. For one saved under another name, use the command line.
