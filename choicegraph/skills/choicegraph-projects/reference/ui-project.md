<!-- Copied from docs/ui-project.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Project settings in the app

**The Project tab has the settings that hold for every run: the files of your data and what their columns are, the constants of the formulas, how a choice is made, what a
run keeps, what this computer gives it, and the settings files themselves.** Change one there, and it is saved in the file that has it. This page shows how to read a row, and what is on each page of the tab, in
[the browser app](ui.md).

**Coming from ActivitySim:** the tab stands for `settings.yaml`, the `CONSTANTS:` of each model's YAML, and options such as `chunk_size`.


![The Constants page: costPerMile is 21, with "was 18.29" and Undo beside it. The other constants are grey, each with the models that read it](https://cg.amarin.dev/stable/_images/ui-project.png)

## Read a row

| You see | It means |
|---|---|
| **a grey value** | your project says nothing here. This is what holds: the value of the starter (`activitysim/mtc`), or the **standard value** |
| **a black value** | your project says it, or this machine |
| **was 18.29**, and **Undo** | you changed it, and Undo brings the old value back |
| the small name, such as `seed` | the key in the file |

Type a value and press Enter, or pick one: it is saved at once. **Empty the box**, and the grey value holds again. A value that the file cannot take is refused, with
the reason.

The bar at the bottom counts these changes together with [those of the models](ui.md#undo-and-revert). **Revert this page** takes back the open page.

## Which value holds


`choicegraph config` prints every value with the file that it came from.

## Data

**Bring your own files, whatever their columns are called.** Pick the file of a table, and the app puts each column that the models need beside the one of your file that
looks like it.


![The Data page: households is my_households.csv, and six of the seven columns that the models need are matched with columns of the file, each with some of its values](https://cg.amarin.dev/stable/_images/ui-project-data.png)

1. Put the file in the project's `inputs/` folder, a CSV or a Parquet file.
2. Pick it beside its table. A file that needs matching opens at once.
3. Press **Use the 6 that look right**, check them by the values beside them, and pick the rest from the list.

Every column is matched when the row says so in green. The file itself never changes: `project.yaml` gets the name of the file, and
[`rename:` and `links:`](inputs.md) for the columns that are called otherwise. Only the columns that some step of your run reads are listed.

| Also on the page | What it does |
|---|---|
| **Before a run** | the files that are not there yet, each with [the command that brings it](inputs.md#say-where-the-files-come-from) to copy |
| **More about this file** | Python that reads it, lines to pass over, and numbers for rows that have no ids |
| **Skims** | the OMX files or the store, other skims over them, and [some read times a number](scenarios.md#scale-skims): `*_FAR` × 1.2 makes every fare a fifth dearer |
| **Shapes of the zones and the network** | what [the maps](ui-map.md) draw. No run reads them |
| **Data from Python** | a function that fills tables itself, for data that is in no file |
| **Commands that bring files** | what the project shows to someone who opens it without its data |

A skim that a step of the run writes, such as the car times of a road assignment, cannot be read times a number, and the row says which step writes it.

## Constants

Numbers that the formulas read by name, such as `c.costPerMile`, saved in [`constants.yaml`](inputs.md#constants).

- **Used by** names the models that read it. Click one to open it, and see where.
- **A table**, such as a fare for each mode, has a row for each of its keys.
- **Add a constant** asks for its name, its number, and a note: the unit, and what it means. A constant of your own can be deleted while no model reads it.

## How it runs

![How it runs: explicit error terms are picked in place of Monte Carlo draws, and the project runs 200 households](https://cg.amarin.dev/stable/_images/ui-project-run.png)

| Setting | What it does |
|---|---|
| **How a choice is made** | [explicit error terms, or Monte Carlo draws](packages.md#how-choices-are-drawn). The first settles a loop sooner; the second draws as ActivitySim does |
| **Random seed** | the same seed makes the same choices again |
| **Households** | all, a number, a share, or those whose ids you type or list in a CSV ([more](inputs.md#run-on-a-sample)) |
| **Someone with no possible choice** | stops the run, or leaves the household out, up to a limit ([more](https://cg.amarin.dev/stable/models/spec.html#when-a-chooser-can-t-choose)) |
| **Options of the project's own code** | values that your Python reads, and `{name}` in the file of a table. **Add an option** makes one |

They are saved in `project.yaml`.

## What a run keeps

![What a run keeps: whose reasons, the tables and choices, how close each choice was, and the places to carry on from, set to the latest step](https://cg.amarin.dev/stable/_images/ui-project-keep.png)

A run always writes its results. These say what it keeps beside them, in `project.yaml`:

| Setting | What it is for |
|---|---|
| **Whose reasons** | `explain`, for the [few models](explain.md#what-explain-cannot-say) that it cannot ask again. Most need none |
| **Tables and choices** | the Explain tab, `explain`, and to carry the run on. Without them a run takes [a fraction of the disk](run-output.md#keep-the-results-only) |
| **How close each choice was** | how far ahead of the second best the choice came, with explicit error terms ([more](https://cg.amarin.dev/stable/concepts/choice-log.html#how-big-it-is)) |
| **Places to carry on from** | [a checkpoint](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) after the steps you pick, so that after an edit [only what changed runs again](ui-run.md#run-only-what-changed). Such a run is [in one piece](workers-memory-chunks.md#what-a-run-picks) |

## This machine

![This machine: a run may use 80% of the memory, the folders are those of the project, and this computer runs 1,000 households](https://cg.amarin.dev/stable/_images/ui-project-machine.png)

Saved in [`local.yaml`](https://cg.amarin.dev/stable/cli.html#local-yaml), which stays on this computer: Git leaves it out, so nobody else gets your folders.

- **Power**: the memory and the cores that a run may use. Leave them empty, and a run uses every core and the memory that is free ([what they do](workers-memory-chunks.md)).
- **Folders**: where the input files, the skims and the runs are, when they are not in the project. A folder that is not there says so.
- **To try things here**: other households, or other values of the project's options, on this computer only.
- **Ask in plain words**: the language model that [drafts a scenario from a question](https://cg.amarin.dev/stable/ui-what-if.html#set-a-model-up). It is off until you name one. The key shows as dots.

## Files


![The Files page: project.yaml is open. sample: 200 is crossed out in orange, with sample: 1000 in purple under it, and the new lines after it are purple too](https://cg.amarin.dev/stable/_images/ui-project-files.png)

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
