# Scenarios side by side

**The Scenarios tab of [the browser app](ui.md) is one sheet: a row for each thing that some scenario changes, and a column for each scenario.**
So you see at a glance how your scenarios differ, and you type in a cell to change one. This page shows how to read the sheet, change it, and make a scenario.

![Three scenarios side by side: dearer_driving has 25 for costPerMile, faster_transit reads the transit times 0.8 times, and work_on_the_train has another coef_ivt for work, which was just changed](ui-scenarios.png)

**Coming from ActivitySim:** this is what you would find by comparing copies of a configs folder, without the copies.

```{raw} html
:file: _generated/showcase/video-scenarios-side-by-side.html
```

## Read it

| You see | It means |
|---|---|
| **a number in a cell** | the scenario has this in place of the project's value, which is in the column **Project** |
| **an empty cell** | the scenario leaves it as the project has it |
| **a grey value** with *from 2050* | the scenario [starts from another one](future-years.md), and takes this value from there |
| **times 1**, and 0.8 in a cell | a [skim that is read times a number](scenarios.md#scale-skims): here every time is 20% shorter |
| `coef_ivt[*]` | all numbers of that coefficient, `coef_ivt[work]` only the one for work |
| ▸ with **20 changed** | a model with many changed numbers: click to see its rows |
| **From the calibration modes** | [`choicegraph calibrate`](calibration.md) keeps what it found as a scenario. **See it, and accept** opens its report |
| **From the search find-costPerMile** | the scenario holds the answer of [a search for a value](find-a-value.md). **See it** opens the search |
| **A run would not start** | what is wrong with the scenario's file |

## Change a scenario

- **Type in a cell** and press Enter. The number is saved at once, with *was 25* and **Undo** under it.
- **Empty a cell** to have the project's value again, or that of the scenario that this one starts from.
- **Click the words under a name** to say what the scenario is.
- **Starts from**, under the words, is the project or another scenario. Every value that the scenario does not set itself then comes from there.
- **Run it** opens the [Run tab](ui-run.md) with the scenario ticked.

A value that a run would not read is refused with the reason, and nothing is written.

## Change something else

**Change something else** (**Change something**, while there is no row) lists what has no row yet: a constant, a coefficient of any model, a skim, the file of a table, the
skim files or an option. Pick one, and type its new value in the new row.

![The list under the sheet: the coefficients of tour_mode_choice with ivt in their name, one for each purpose, each with its number](ui-scenarios-add.png)

For skims you can type a pattern, as `*_FAR` for every fare.

## Find a value for a goal

**Find a value** asks for a number, a result and what that is to be, such as 5% fewer car trips. The model then runs until it is there, and the answer can be kept as a
scenario here. The button shows once the project has a finished run to start from. [Find a value](find-a-value.md) shows the page.

## Make, copy, rename and delete

**New scenario** asks for a name and what it starts from: the project, or another scenario whose values it then follows. The others are in the **⋯** menu of a column:

| | What it does |
|---|---|
| **New scenario from it** | a new scenario that starts from this one: a policy of [2050](future-years.md), say |
| **Copy it** | a new scenario with the same changes. The copy of a calibration's scenario is your own to edit |
| **Rename it** | the file gets the new name, also in the scenarios that start from it and in the [studies](studies.md) that run it |
| **Delete it** | asks once more, and says which files go. Saved runs stay. It is off while another scenario starts from this one |

**Revert all**, or **Undo** in the list of changes, brings back what you changed or deleted.

## What it writes

Each scenario is [a small file](scenarios.md#write-one), `scenarios/NAME.yaml`, and the sheet changes only the lines that you change. Comments stay.

| You change | It is written to |
|---|---|
| a cell | the line of `scenarios/NAME.yaml` |
| a coefficient that is in a CSV of the scenario | that row of `scenarios/NAME.csv` |
| a scenario of a project that yours `extends:` | a copy in your own `scenarios/`, made at the first change |

You can edit the files by hand while the app is open: the sheet follows.

Your [studies](ui-studies.md) stand after the scenarios. Their cells are ranges, such as `-20% to +50%`.

## Read next

- [Scenarios](scenarios.md): every key of a scenario's file, and how to run and compare it on the command line.
- [Future years](future-years.md): one project with today, 2050 and the policies of both.
- [Studies in the app](ui-studies.md): say how far off a number may be, and see how far the results can move.
- [Run and calibrate in the app](ui-run.md): run a scenario.
- [Results and households](ui-results.md): put the runs side by side.
