<!-- Copied from docs/ui-run.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Run and calibrate in the app

**Open the Run tab, tick what to run and press Start. The runs go one after the other, each step of the model shows its time, and one click compares them.**
This page shows how to start runs, read the graph of the model, set the limits of a loop, and start a calibration, all in [the app](ui.md).

**Coming from ActivitySim:** the form stands for a script with an `activitysim run -c ... -o ...` line for each scenario.


Also see [Estimate](https://cg.amarin.dev/stable/ui-estimate.html) and [Validate](https://cg.amarin.dev/stable/validation.html#in-the-app).

## Start a run


![the Run tab before a run: every step of the model by name, a card for each stage, and beside it the form. The project as it is and the scenario dearer_driving are ticked, and the button says Start 2 runs](https://cg.amarin.dev/stable/_images/ui-run-form.png)

**Tick what to run**, and press the button:

| You tick | What it makes |
|---|---|
| **The project as it is** | one run, `base` |
| **a [scenario](https://cg.amarin.dev/stable/scenarios.html)** | one run with its changes, under its own name |
| **a [study](https://cg.amarin.dev/stable/ui-studies.html#run-it)** | many runs, each with other numbers: the form says how many. It keeps the ones that are there already |

What a scenario [starts from](https://cg.amarin.dev/stable/future-years.html), most often the project as it is, goes first: the scenario runs [only the steps from its change on](https://cg.amarin.dev/stable/scenario-reuse.html)
and is compared with it. Several scenarios go [at the same time](https://cg.amarin.dev/stable/scenarios.html#memory-and-time) where memory and cores allow.

**An empty box means as the project says**, which stands in it in grey. What holds for every run is on [the Project tab](ui-project.md).

| Box | What it does |
|---|---|
| **Save it as** | shown when one thing is ticked. The name offered is a free one: `base`, then `run-2`, or the scenario's |
| **Flow** | shown when the project has several. The graph and the check follow your choice |
| **Households** | a number, a share such as `10%`, or [some of them](inputs.md#run-on-a-sample) |
| **Random seed** | another one makes other draws |
| **Runs with other seeds** | how many runs of each. One run is enough for [most ranges](https://cg.amarin.dev/stable/how-sure.html#when-to-run-several-seeds); the roads and the matrices need several |
| **Memory, cores, checkpoints** | what this computer gives the runs. [A run picks it by itself](workers-memory-chunks.md#what-a-run-picks). **Checkpoints** keeps a [checkpoint](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) after every step |
| **More settings** | [what scenarios start from, probabilities, the project's options](#more-settings) |

Under the button stand the commands that it starts, the same as you would type.

**When a run of that name is there**, the button asks once more, and says which runs it replaces. The old run is kept as `NAME.before` until the new one
finishes, and stays when the new one fails. To keep both, run it alone and give it another name.

<details>
<summary>What is under More settings</summary>


![the fold More settings, open: scenarios start from the run last_week, the result is probabilities, and the project's option people is empty. The command under the button says the same](https://cg.amarin.dev/stable/_images/ui-run-rare.png)

| Box | What it does | In a terminal |
|---|---|---|
| **Scenarios start from** | another run than `base`, or than that of the scenario [it starts from](https://cg.amarin.dev/stable/future-years.html): a scenario [takes its first steps](https://cg.amarin.dev/stable/scenario-reuse.html) from it, and it is what the scenario is compared with. **nothing: from the start** runs every step | `--base`, `--cold` |
| **Result** | **probabilities** gives each row the probability of every alternative in place of one simulated choice, for a model of [weighted segments](https://cg.amarin.dev/stable/concepts/micro-fractional.html). When a step needs one simulated choice for each person, as most of the starters' do, the box is grey and names the step | `--mode fractional` |
| **The project's options** | another value of [an option of your own code](packages.md) for these runs | `--option` |

Nobody makes one choice in a run of probabilities, so Explain and Results' Alternatives tab can't open it.

The number in brackets, such as **More settings (2 set)**, counts what is not as usual when the fold is closed. Under **Calibrate it** the same fold holds the processor cores and
the project's options.

</details>

## When the button is grey


Start the run waits for two things:

- **No problems found.** The app makes the check of [`choicegraph check`](https://cg.amarin.dev/stable/cli.html#check), and lists each problem with a link to its step.
- **Everything the run needs is on this machine.** When a data file or a Python package is missing, the tab shows the command that brings it:

![the Run tab of a new project: its data files are missing, with the command that downloads them, and the buttons Get it and Copy under it](https://cg.amarin.dev/stable/_images/ui-to-get.png)

Press **Get it**, and the app runs the command. It asks first, as the command is the project's own, from
[`fetch:`](inputs.md#say-where-the-files-come-from) in `project.yaml`: run it only if you trust who wrote it. The tab says how much has come, and the note goes
away when the files are there. If the command stops half way, **Remove** takes away what it left. **Copy** is for a terminal, where Python packages are always installed.

## While it runs

![a run in 4 blocks: the steps that are done have their time, those that some blocks have done say 2/4, and the ones that run now are yellow](https://cg.amarin.dev/stable/_images/ui-run.png)

**A first run gets the models ready**, which can take a minute or two.

| On a step | What it says |
|---|---|
| yellow, with a line around it | it runs now |
| `1.2 s` | it is done, and took this long. The longer the bar behind its name, the more of the time it took |
| `2/4` | in a [run in blocks](workers-memory-chunks.md): two of the four blocks have done it |
| grey time | in a loop: the time of the pass before, until this pass gets there |

The graph follows the step that runs. Scroll, and it stays there; **Follow** takes it back. **Rows** shows how many choices each step made in place
of its time.

**What it prints**, at the bottom, opens
what a shell would show.

### Several, one after the other

![two runs were asked for: base is done, dearer_driving runs and has Stop beside it, and the graph shows its times](https://cg.amarin.dev/stable/_images/ui-run-asked.png)

The panel lists the runs that you asked for, with the time of each. Click one to see its times on the graph. A study has a bar with how many of its runs are done.

- **Stop** beside a run ends that one, as Ctrl-C would, and the others go on. **Stop all**, at the top, ends them all, and what waits does not start.
- **When a scenario fails**, the others go on. When the project as it is fails, they do not start.
- **When you close the app**, the run that goes goes on, and the app follows it when you open it again. The ones that wait do not start.

Runs that you start from a shell show here too, each with a button at the top. Of a run of several seeds, each seed has a button.

## When it ends

![two finished runs with a Compare them button. The times of base are on the graph: transit assign and assign have the longest bars, and the panel lists where the time went](https://cg.amarin.dev/stable/_images/ui-run-done.png)

**Compare them** opens [Results](ui-results.md#compare) with the runs side by side, each beside the one it starts from. **See the results** opens those of one run.
The times stay on the graph, and the panel lists the steps that took the longest.

- **Each pass of a [loop](loops.md)** has a button with its time and how much of the demand it moved. The tick marks the pass that settled it.
- **A scenario** says what it took from its base.
- **Click a step** for its time, rows and memory in each pass and in each block.
- **Times of** picks another saved run. The Results tab leads here too, with **See the times on the graph**.

**When a run fails**, its step is red, and the panel says why, with a button that opens the step. The names of the steps that did not run are grey:

![a run that failed: atwork_subtour_destination is red, the panel says that 682 choosers have no available alternative, and the steps after it are grey](https://cg.amarin.dev/stable/_images/ui-run-failed.png)

## Run only what changed


![Only what changed is picked in the form: 12 steps run again, from stop frequency on, and 33 are taken from base. On the graph those 12 are marked again and the others are grey](https://cg.amarin.dev/stable/_images/ui-run-only-changed.png)

After an edit, run only the steps from it on:

1. **Have a run keep checkpoints**: `base` does by itself, another run under **Memory, cores, checkpoints**.
2. **Change the model**, choose **Only what changed** and run it. The result is a run of its own, with the choices that a whole run makes.
3. **Compare with base** puts the two side by side.

A changed input file or skim is not seen: run everything then. A loop runs again whole. A run that failed or was stopped has **Carry on from there**.


## What feeds a step

![the graph with tour_mode_choice picked: 16 steps that feed it in blue, 8 that it feeds in orange, and a wire from each](https://cg.amarin.dev/stable/_images/ui-graph.png)

The colour before a step is the table that it writes.

- **Click a step**: what feeds it turns blue, what it feeds turns orange, and the panel names the columns that pass between them.
  **Open the step** goes to its page. **Show in the graph**, in the step's **⋯** menu, comes back.
- **All the way** adds the steps that are linked through others: everything that a change to this step can reach.
- **Click a table** above the drawing: blue steps write it, orange ones only read it.
- **!** marks a step with a problem.

[`choicegraph graph -o page.html`](https://cg.amarin.dev/stable/cli.html#the-interactive-page) writes the same drawing, without the times, as a page to send to someone.

## The limits of a loop


![The loop demand_supply open: its head in the run order says at most 6 passes, or under 1%, and its page has a box for each limit and for the skims that it keeps](https://cg.amarin.dev/stable/_images/ui-loop.png)

A [demand and supply loop](loops.md) ends at the first of its two limits. Click the loop in the run order of the **Models** tab, type a number in
a box and press Enter:

| Box | In project.yaml | What it does |
|---|---|---|
| **At most … passes** | `max_iterations: 10` | the loop never runs more passes than this |
| **Once demand moves under … %** | `until: {demand_change: 0.01}` | it ends sooner, when a pass moves less demand than this; `1` is `0.01` |
| **Skims kept** | `keep_versions: 2` | how many [versions of the travel times](loops.md#what-a-run-keeps) stay in the run's folder; `all` keeps those of every pass |
| **What it is for** | `description:` | a sentence for those who read the run order |

Leave the second box empty to run every pass. A change is listed [with the others](ui.md#undo-and-revert), with **Undo** and
**Revert this loop**. **Arrange** changes [what the loop repeats](ui-model.md#the-order-of-the-run), or adds a loop.

<details>
<summary>When the run order is your starter's</summary>

A project that [extends](changing-a-project.md#extending-another-project) another may have no `run:` of its own. The first change then copies the
parent's `run:` into your project.yaml, and later changes to the parent's run order do not reach it. Undo the change while the same app runs, and the copy goes.

</details>

## A calibration


A [calibration](https://cg.amarin.dev/stable/calibration.html) moves coefficients of a model until the run meets your targets. Choose **Calibrate it** on the Run tab, beside **Run the model**:
the violet box there says what to press, from set-up to accepting its coefficients. The targets in these pictures are made up.

### Set one up

**+ New calibration** opens a page of three parts. Nothing is written until you press **Make the calibration**.

**1. Targets.** Pick a choice model, and the page shows what your last run gave. Type what each row should be beside it. The mark on a bar
is your target:

![a new calibration: each mode of the tours to work with the share that the model gives now, as a number and a bar, and a box with its target](https://cg.amarin.dev/stable/_images/ui-calibrate-new.png)

- **Only where** takes some of the rows, such as `tour_type == 'work'`, and **Apart by** gives each group targets of its own.
- **Close enough within** is how far the model may be and still count as met.
- Copy a column from a spreadsheet and paste it in the first box: it fills the boxes below.
- **Work targets out from a survey project** counts them from [your survey](https://cg.amarin.dev/stable/calibration-targets.html#targets-from-a-survey) instead.
- A row that you leave empty has no target. Several models can be met together: add one below the first.

**2. Coefficients to adjust.** The page suggests the constants of the model behind your targets. **Which of them** opens the rows of a coefficient to click:

![the coefficients to adjust: a line for each coefficient, and the first one open, with a button for each purpose and each mode](https://cg.amarin.dev/stable/_images/ui-calibrate-moves.png)

- **They move** says how many separate coefficients the search has: one for each alternative, one for all together, or each by itself.
- **By at most** is how far each may go from where it is now.
- The line at the bottom counts them. Click it to see every coefficient with its value.

**3. Method.** *All at once* suits most calibrations. **Passes, at most** is how many times it may run the model again. **More settings** has the rest, and
[the calibration file](https://cg.amarin.dev/stable/calibration-file.html) explains each.

**Make the calibration** writes `calibrations/NAME/calibration.yaml` with a CSV for each target, the same files that you could
[write by hand](https://cg.amarin.dev/stable/calibration.html#1-write-the-calibration). When something does not fit, the page says what, and writes nothing. **Change NAME** on the Run tab opens the same page
for a calibration you have: a change is written as you leave its box, and your comments in the files stay.

### Before it starts

![the calibrations of a project, one picked, and what it will do: move 72 coefficients of tour_mode_choice, run 31 of 45 steps, compare 21 target rows, again until every row is met. The steps that run in each pass are marked in the graph](https://cg.amarin.dev/stable/_images/ui-calibrate-plan.png)

Pick a calibration to see what it will do:

- **Move**: the coefficients that it may change.
- **Run**: the steps that each pass runs again, also marked in the graph.
- **Compare**: the target rows it is held to.

Open a line under the boxes for each target with its sample, how far each coefficient may move, and warnings about targets that rest on few observations.
When something in the file is wrong, the app says what, and the button waits.

For a quick try, type a number of **Households**. **Passes, at most** is how many times it may run the model again.

Targets [from a survey](https://cg.amarin.dev/stable/calibration-targets.html#targets-from-a-survey) are shown as they were worked out last. When there are none yet, or their summary has other
columns since, they are worked out as you pick the calibration.

### While it goes

![a calibration while it runs: a bar for each pass, with 16, 23 and 24 of 27 target rows met, and pass 4 running, beside the graph with the times of the steps](https://cg.amarin.dev/stable/_images/ui-calibrate.png)

Each pass has a bar with how many target rows it met, and the pass that is kept is marked. A calibration started from a shell shows here too.

**See the report** opens [its report](ui-results.md#the-report-of-a-calibration) when it is done. Your project does not change until you press
[**Accept these coefficients**](ui-results.md#accept-its-coefficients) there. The result is also a run and a scenario of the calibration's name, so you can
[compare](ui-results.md#compare) it with other runs.

### When it stopped

![a stopped calibration: its three passes, the best of them named, and a button that carries on from pass 3](https://cg.amarin.dev/stable/_images/ui-calibrate-stopped.png)

After **Stop** or a failure, the result you had before is back, and the passes made so far are kept:

- **Carry on from pass 3** goes on from there ([`--resume`](https://cg.amarin.dev/stable/calibration.html#carry-on-a-calibration-that-stopped)).
- A calibration that used up its passes can have more in the same way.
- When its targets changed since, the box says so, and it starts over from the best coefficients so far.

A calibration that you saved under another name has a box of its own, with the name of its run.
