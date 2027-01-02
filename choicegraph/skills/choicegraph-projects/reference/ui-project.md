<!-- Copied from docs/ui-project.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Project settings in the app

**The Project tab has the settings that hold for every run, grouped by what you came to do.** Change one there, and it is saved in the file that has it. This page shows how to read a row, and what is
on each page of the tab, in [the app](ui.md).

| Group | Page | What you set there |
|---|---|---|
| **Inputs** | [Input tables](#input-tables) | which file fills which table, and which of its columns is which |
| | [Skims](#skims) | their files, small zones, and skims that are scaled |
| | [Map layers](#map-layers) | the shapes of the zones, and the network |
| **Model** | [Constants and options](#constants-and-options) | values that the formulas and your own code read by name |
| | [Tables and columns](ui-model.md#tables-and-columns) | types, codes, links and checks |
| | [Choice simulation](#choice-simulation) | the method, the random seed, no available alternative |
| **Runs** | [Run size and speed](#run-size-and-speed) | households, memory and cores |
| | [Saved outputs](#saved-outputs) | tables and choices, checkpoints, the folder of the runs |
| | [Disk space](#disk-space) | what the runs take, and deleting some of it |
| **AI assistant** | [Connect to AI](#connect-to-ai) | the setup of an AI assistant, and what it may read |
| **Files** | [Settings files](#settings-files) | the files themselves |
| | [Change log](#change-log) | who changed what, and going back |

**Coming from ActivitySim:** the tab stands for `settings.yaml`, the `CONSTANTS:` of each model's YAML, and options such as `chunk_size`.


![The page Constants and options: costPerMile is 21, with "was 18.29" and Undo beside it. The other constants are grey, each with the models that read it](https://cg.amarin.dev/stable/_images/ui-project.png)

## Read a row

| You see | It means |
|---|---|
| **a grey value** | your project says nothing here. This is what holds: the value of the starter (`activitysim/mtc`), or the **standard value** |
| **a black value** | your project says it, or this machine |
| **was 18.29**, and **Undo** | you changed it, and Undo brings the old value back |
| the small name, such as `seed` | the key in the file |
| **This computer only** | it stays on this computer ([more](#this-computer-only)) |

Type a value and press Enter, or pick one: it is saved at once. **Empty the box**, and the grey value holds again. A value that the file cannot take is refused, with
the reason.

The bar at the bottom counts these changes together with [those of the models](https://cg.amarin.dev/stable/ui-changes.html#undo-and-revert). **Revert this page** takes back the open page.

## Which value holds


`choicegraph config` prints every value with the file that it came from.

### This computer only

A setting with this badge is saved in [`local.yaml`](https://cg.amarin.dev/stable/cli.html#local-yaml), which Git leaves out, so nobody else gets your folders or your memory limit. It stands beside the settings that it belongs
with: the folder of the skims is on **Skims**, the memory on **Run size and speed**. All of them together are in `local.yaml` on [Settings files](#settings-files).

## Input tables

**Bring your own files, whatever their columns are called.** Pick the file of a table, and the app puts each column that the models need beside the one of your file that
looks like it.


![The page Input tables: households is my_households.csv, and six of the seven columns that the models need are matched with columns of the file, each with some of its values](https://cg.amarin.dev/stable/_images/ui-project-data.png)

1. Put the file in the project's `inputs/` folder, a CSV or a Parquet file.
2. Pick it beside its table. A file that needs matching opens at once.
3. Press **Use the 6 that look right**, check them by the values beside them, and pick the rest from the list.

Every column is matched when the row says so in green. The file itself never changes: `project.yaml` gets the name of the file, and
[`rename:` and `links:`](inputs.md) for the columns that are called otherwise. Only the columns that some step of your run reads are listed.

| Also on the page | What it does |
|---|---|
| **Before a run** | the files that are not there yet, each with [the command that brings it](inputs.md#say-where-the-files-come-from). [**Get it**](ui-run.md#when-the-button-is-grey) runs it |
| **More about this file** | Python that reads it, lines to pass over, and numbers for rows that have no ids |
| **Folder** | where the files are on this computer, when they are not in the project. A folder that is not there says so |
| **Data from Python** | a function that fills tables itself, for data that is in no file |
| **Commands that bring files** | what the project shows to someone who opens it without its data |

## Check the data


Above the tables, and above the skims, **Check the data** does what [`check --data`](https://cg.amarin.dev/stable/cli.html#check-the-data) does: it loads every household as a run does, looks at
the tables and the skims, and runs no model. Use it before a long run. The Run tab leads there with **Check the input data first**.

| What it shows | What it means |
|---|---|
| **Problems** | a run would stop, or a model can't use a value |
| **Warnings** | values that a run would not tell you about, such as a negative time in a skim |
| **Notes** | columns that models read and that nothing checks: [say what they may be](ui-model.md#tables-and-columns) |

A scenario that reads other input tables or skims than the project can be picked under **Data of**. The result names the file of each table that was loaded. It stays
while the app is open, and says so when a file of the project changed since. Data files that you change by hand are not watched: press **Check again**.

## Skims

Pick the OMX files or the store with the times, costs and distances between zones. You can also:

- lay other skims over them: a skim that both have is read from the later file
- [scale some skims](https://cg.amarin.dev/stable/scenarios.html#scale-skims): `*_FAR` × 1.2 makes every fare a fifth dearer
- name the folder of the small zones, for a model with two levels of zones
- say where the skims are on this computer, such as on a fast disk.

A skim that a step of the run writes, such as the car times of a road assignment, cannot be scaled, and the row says which step writes it.

## Map layers

The shapes of the zones and the points of the network, which [the maps](ui-map.md) draw. No run reads them.

## Constants and options

**Constants** are numbers and lists that the formulas read by name, such as `c.costPerMile`, saved in [`constants.yaml`](inputs.md#constants).

- **Used by** names the models that read it. Click one to open it, and see where.
- **A table**, such as a fare for each mode, has a row for each of its keys.
- **Add a constant** asks for its name, its number or list, and a note: the unit, and what it means. A list is words or numbers with commas, such as `WALK, BIKE`; square brackets work too. A constant of your own can be deleted while no model reads it.

**Options** are values that your project's own Python reads, and `{name}` in the file of a table. **Add an option** makes one. The row under each gives it another value on this computer only.

## Choice simulation

![Choice simulation: explicit error terms are picked in place of Monte Carlo draws, and a run stops when someone has no available alternative](https://cg.amarin.dev/stable/_images/ui-project-simulation.png)

| Setting | What it does |
|---|---|
| **How a choice is made** | [explicit error terms, or Monte Carlo draws](packages.md#how-choices-are-drawn). The first settles a loop sooner; the second draws as ActivitySim does |
| **Random seed** | the same seed makes the same choices again |
| **A chooser with no available alternative** | stops the run, or leaves the household out, up to a limit ([more](https://cg.amarin.dev/stable/models/spec.html#when-a-chooser-can-t-choose)) |

## Run size and speed

![Run size and speed: the project runs 200 households and this computer 1,000, and a run may use 80% of the memory](https://cg.amarin.dev/stable/_images/ui-project-size.png)

| Setting | What it does |
|---|---|
| **Households** | all, a number, a share, or those whose ids you type or list in a CSV ([more](inputs.md#run-on-a-sample)) |
| **Households here** | another number on this computer, such as 1,000 on a laptop while the server runs them all |
| **Memory** and **cores** | what a run may use. Leave them empty, and a run uses every core and the memory that is free ([what they do](workers-memory-chunks.md)) |

## Saved outputs

![Saved outputs: the tables and choices, whose reasons and how close each choice was, checkpoints set to the latest step, the passes of a loop, and the folder of the runs](https://cg.amarin.dev/stable/_images/ui-project-keep.png)

A run always writes its results. These say what it saves beside them, and where:

| Setting | What it is for |
|---|---|
| **Tables and choices** | the Explain tab, `explain`, and to carry the run on. Without them a run takes [a fraction of the disk](run-output.md#keep-the-results-only) |
| **Whose reasons** | `explain`, for the [few models](explain.md#what-explain-cannot-say) that it cannot ask again. Most need none |
| **How close each choice was** | how far ahead of the second best the choice came, with explicit error terms ([more](https://cg.amarin.dev/stable/concepts/choice-log.html#how-big-it-is)) |
| **Checkpoints** | [a checkpoint](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) to start another run from. **Automatic** saves them after each stage, in the runs that [scenarios start from](https://cg.amarin.dev/stable/scenario-reuse.html). Or pick the steps, so that after an edit [only what changed runs again](ui-run.md#run-only-what-changed) |
| **Passes of a loop** | keeps [what each pass did](loops.md#look-inside-each-pass), to find why a loop does not settle |
| **Folder of the runs** | where the runs are on this computer, as they can take many GB |

## Disk space

![Disk space: a box for each part that can go, with what you lose and what it frees, then a box for each whole run. Two parts are ticked, and the button says Free 2.5 MB](https://cg.amarin.dev/stable/_images/ui-project-disk.png)

The page measures the runs and lists what can go. **By kind** leaves the results of finished runs. **Whole runs** deletes a run with its results. Tick some, and the button says what
they free together. Press it, and the app asks once more, with what you lose. There is no undo, and nothing goes by itself.

A run that is going, or that a going run starts from, can't be ticked. Inputs, skims and models are never touched.
The same from a terminal: [`choicegraph prune`](https://cg.amarin.dev/stable/cli.html#prune).

## Connect to AI


Connects an AI assistant on this computer to the project, so that you can [ask from a chat](https://cg.amarin.dev/stable/ai-chat.html). Pick the one that you use and do its three
steps. The page ticks each by itself. How it works, and for whom: [Connect it](https://cg.amarin.dev/stable/ai-chat-connect.html#connect-it).

![The page Connect to AI, with the steps of the Claude desktop app and, under them, what the AI may read](https://cg.amarin.dev/stable/_images/ui-connect-to-ai.png)

Under the steps stands **what the AI may read**. Totals and settings always go to it. **Share simulated households** lets it read
[the household on your screen](https://cg.amarin.dev/stable/ai-chat-sees.html#the-household-on-your-screen). **Share records of surveys** is there where the project has a
survey: [what goes to the AI then](https://cg.amarin.dev/stable/ai-chat-sees.html#records-of-a-survey).

## Settings files


![The page Settings files: project.yaml is open. sample: 200 is crossed out in orange, with sample: 1000 in purple under it, and the new lines after it are purple too](https://cg.amarin.dev/stable/_images/ui-project-files.png)

Every setting of the app is a line in one of these files, and this page shows them all. Your data and your runs are not among them.

| You see | It means |
|---|---|
| **a number beside a file** | how many of its lines are not as they were before you changed them in the app. A copy of a starter's file is compared with the starter's |
| **a purple line** | a line that is new, or that says something else now |
| **an orange line**, crossed out | what stood there before |

**Next change** goes from one to the next. In the list of changes at the bottom of the app, click the name of a file to see its lines here.

**Edit as text** opens the whole file, for the rare thing that no page has a place for. **Check and save** reads it first, as a run would:

![A text that is refused: line 27 is picked, and the message above it says that explicit is no method](https://cg.amarin.dev/stable/_images/ui-project-files-refused.png)

- A text that does not load is refused with its line, and nothing is written.
- So is a file that someone else changed after you opened it. Yours stays in the box, so that you can copy it.
- A file with a mistake from before does not stop you: mend it here, and the app goes on.

Python files can only be read here.

### Open the project's folder

Your inputs, models and runs are files in one folder. Click the folder beside the project's name, on any screen, to open it in Finder, File Explorer or the file manager of Linux:


![The top of the app: a folder button beside the project's name](https://cg.amarin.dev/stable/_images/ui-open-folder.png)

**Settings files** has the same button with the path beside it. It opens the project that you are in and nothing else. In a narrow window only **Settings files** has it.

Where the app runs on another computer, it can't open a window on yours, so it shows the path and **Copy path**.

## Change log

**Every change of a setting, a model or a scenario is one line: when, who, the value before and after.** The log begins by itself.


![The page Change log: a line for each change with its time, who made it, the value before crossed out and the value after. Under it the app asks whether to go back to before 17 December, and lists the three values that would change](https://cg.amarin.dev/stable/_images/ui-project-log.png)

Type a part of a name to find every change of one setting or model. **By hand** is a change made outside the app.

### Go back

Press **Go back** beside a line. The app lists what would change, and asks:

| Button | What goes back |
| --- | --- |
| **Only costPerMile, to 18.29** | that one change. What was changed since stays |
| **The whole project** | every setting, to what it was just before that line |

**Nothing is lost.** Going back is one more line, so you can come back the same way. Inputs and runs stay. Where one change can't go back alone, the app says why.

The log is the folder `history/` of your project. In Git, it holds the changes of everyone: [The change log](https://cg.amarin.dev/stable/concepts/change-log.html).
