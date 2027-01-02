# Scenarios side by side

**The Scenarios tab of [the app](ui.md) is one sheet: a row for each thing that some scenario changes, and a column for each scenario. The tree over the
columns shows which scenario starts from which.** So you see at a glance how your scenarios differ, and you type in a cell to change one.

![Four scenarios under a tree. faster_and_dearer and work_on_the_train start from faster_transit: the number that it reads the transit times by is a violet band over all three. It was just changed, and the bar at the bottom says that the other two follow](ui-scenarios.png)

**Coming from ActivitySim:** this is what you would find by comparing copies of a configs folder, without the copies.

```{raw} html
:file: _generated/showcase/video-scenarios-side-by-side.html
```

## Read it

| You see | It means |
|---|---|
| **a dark value** with a thick left edge | the scenario says this itself |
| **a grey value** on the same band | it is taken from the scenario where the band begins, which this one [starts from](future-years.md) |
| **an empty cell** | it is as the project has it, in the column **Project** |
| `2050/households`, *30% more* | the file that the scenario reads for this table, and how many rows it has beside the project's. For skim files it counts the matrices |
| **times 1**, and 0.8 in a cell | a [skim that is read times a number](scenarios.md#scale-skims): here every time is 20% shorter |
| `coef_ivt`, *-0.0224 to -0.0134 by purpose* | a coefficient that has a number for each purpose. **1 of 10 changed** says how many a scenario changes. [Open it](#the-numbers-of-one-coefficient) to see each |
| ▸ with **20 changed** | a model with many changed numbers: click to see its rows |
| **its run is out of date** | something that the saved run read has changed since. Point at the words to see what |
| **From the calibration modes** | [`choicegraph calibrate`](calibration.md) keeps what it found as a scenario. **See it, and accept** opens its report |
| **From the search find-costPerMile** | the scenario holds the answer of [a search for a value](find-a-value.md). **See it** opens the search |
| **A run would not start** | what is wrong with the scenario's file |

```{raw} html
:file: _generated/showcase/video-a-tree-of-scenarios.html
```

## Many scenarios

With seven scenarios or more, a list stands at the left of the sheet. It has the whole tree, and **only the scenarios that you tick have a column**. So you put the three or four that you compare side by side, and the rest stay out of the way.

```{raw} html
:file: _generated/showcase/video-pick-scenarios-from-a-list.html
```

| You want to | Do this |
|---|---|
| give a scenario a column, or take it away | tick it, or untick it |
| fold a branch | click ▾ before its name. **9 in it, 1 shown** says what is in there |
| find some of many | type a part of the name, or of what it is, in **Find a scenario**. **Add these 7** ticks them all |
| start over | **Show none**, then tick |
| have the whole width | **Close** the list. The button **3 of 24 shown** opens it again |

On a phone that button is under the title, and the list takes the whole screen.

- **Nothing is lost out of sight.** After an edit, the bar at the bottom says how many of the scenarios that follow are not shown.
- **Where a scenario starts from one without a column**, its line is dashed and *starts from 2050* stands under its name.
- **Rows that only other scenarios change** are one line at the end of the sheet. **Show them** opens them and says which scenarios change each.
- **Your ticks are kept** for the next time you open the project in this browser. The first time, the sheet has up to six scenarios that start from the project.

With six or fewer, each has a column. **Choose scenarios** opens the list all the same.

## Change a scenario

- **Type in a cell** and press Enter. The number is saved at once, with *was 25* and **Undo** under it. The bar at the bottom says which scenarios follow, and how many saved
  runs are out of date.
- **Type over a grey value**, and the scenario has its own. It no longer follows.
- **Empty a cell** to take the value again from the scenario that this one starts from, or from the project.
- **Click the words under the name** to say what the scenario is.
- **Run it** opens the [Run tab](ui-run.md) with the scenario ticked.

A value that a run would not read is refused with the reason, and nothing is written.

## The numbers of one coefficient

```{raw} html
:file: _generated/showcase/video-numbers-of-a-coefficient.html
```

Many coefficients have more than one number: the weight of a minute for each purpose, or a constant for each purpose and mode. Such a coefficient is one row, and you choose:

- **One value for all.** Type it in the cell of the row. It says *for all 10 numbers* under it.
- **Each its own value.** Click **Show the 10 numbers**, or the cell and **Give each its own value**. A row for each number opens under it. Type in the ones that differ and leave the others.

![The row of coef_ivt is open. Under it is a row for each purpose, from Work and School to Social, with the project's number and a cell for each scenario. work_on_the_train changes two of them, and the row above says 2 of 10 changed](ui-scenarios-numbers.png)

A number that you type for one purpose counts there, and the value for all counts for the rest. Empty the cell to take that number back.

**Where the numbers differ by two things**, such as purpose and mode, they open as a table, of one scenario at a time:

![The table of ASC_auto_deficient in work_on_the_train: a line for each mode, a column for each purpose. The column School is chosen, 19 numbers, and ×0.9 is typed for all of them. Two numbers that the scenario changes are dark with a thick left edge](ui-scenarios-table.png)

- **Many at once:** click the name of a column or a line, or drag over a block. Then type one value, or **×0.9** to make each 10% smaller, and press **Change all 19**.
- **From a spreadsheet:** copy the block there, click the number where it begins, and paste. You can copy a block out of the table in the same way.
- **Only what is changed** hides the rest.

In a column of a [study](ui-studies.md), type a range in the same places: one for all numbers, which then vary together, or one for each.

A hatched cell belongs to a scenario [with terms of its own](other-terms.md) for that model. The project's numbers are not in it, so change them in the scenario's own copy: point at the cell to see its file.

## Change something else

**Change something else** (**Change something**, while there is no row) lists what has no row yet: a constant, a coefficient of any model, a skim, the file of a table, the
skim files or an option. Pick one, and type its new value in the new row.

![The list under the sheet: the coefficients of tour_mode_choice with auto_ in their name, and how many numbers each has](ui-scenarios-add.png)

For skims you can type a pattern, as `*_FAR` for every fare.

A scenario can also find [shadow prices by another method](models/shadow-pricing.md#try-another-method). Press **Change something else**, then
**Shadow pricing**, which is there only if a model of the project has shadow prices. Pick the method in the scenario's column. The other settings of a
method, such as its iterations, are shown under it and set in the scenario's file.

## Change it for one group of people

Click **For everybody** under the name of a skim or a constant, and pick a [group](one-group.md), such as people from age 65. It gets a row of its own under everybody's, and the number that you type there is
for these people alone.

![Under the row of the fares for everybody, 1.2 in fair_fares, are a row for over_65 with 0 and one for low_income with 0.5](ui-scenarios-group.png)

An empty cell in such a row means that the group has everybody's number.

(find-a-value-for-a-goal)=
## Goal seek

**Goal seek** asks for a value to change, a result and what that is to be, such as 5% fewer car trips. The model then runs until it is there, and the answer can be kept as a
scenario here. The button shows once the project has a finished run to start from. [Goal seek](find-a-value.md) shows the page.

## Make, copy, rename and delete

**New scenario** asks for a name, and for two things that you can leave as they are:

- **It starts from** the project, or another scenario whose values it then follows.
- **Its data** is that of the one it starts from, or [the files of a folder](future-years.md#in-the-app), such as those of another year.

The others are in the **⋯** menu of a column:

| | What it does |
|---|---|
| **New scenario from it** | a new scenario that starts from this one: a policy of [2050](future-years.md), say |
| **Copy it, also under another** | a new scenario with the same changes, which may start from another one: today's toll, in 2050 too. The copy of a calibration's scenario is your own to edit |
| **Let it start from another** | what it says itself stays, and the rest comes from the other one |
| **Make it the project…** | [the tree is turned](new-base.md): this scenario is the project from then on, and the project as it was is a scenario. Every number stays, and the saved runs too |
| **Save as a project of its own…** | [a new folder](new-base.md#save-it-as-a-project-of-its-own) with the project as this scenario has it. Nothing changes here |
| **Rename it** | the file gets the new name, also in the scenarios that start from it and in the [studies](studies.md) that run it |
| **Delete it** | says which files go, and asks what becomes of the scenarios that start from this one: they keep their numbers, which are then written into their own files, or they go too. Saved runs stay |

**Revert all**, or **Undo** in the list of changes, brings back what you changed or deleted.

## What it writes

Each scenario is [a small file](scenarios.md#write-one), `scenarios/NAME.yaml`, and the sheet changes only the lines that you change. Comments stay.

| You change | It is written to |
|---|---|
| a cell | the line of `scenarios/NAME.yaml` |
| a coefficient that is in a CSV of the scenario | that row of the CSV |
| one value for all numbers of a coefficient | `coef_ivt[*]: -0.01`, and `coef_ivt[work]: -0.02` beside it for one that differs. [The more exact one counts](concepts/changing-a-project.md#changing-a-few-coefficients) |
| more than ten numbers of a model | a CSV of the changed rows, `scenarios/NAME_MODEL.csv`, which the scenario's file names |
| what a scenario starts from | the line `extends:` of `scenarios/NAME.yaml` |
| a scenario of a project that yours `extends:` | a copy in your own `scenarios/`, made at the first change |

You can edit the files by hand while the app is open: the sheet follows.

Your [studies](ui-studies.md) stand after the scenarios. Their cells are ranges, such as `-20% to +50%`.

## Read next

- [Scenarios](scenarios.md): every key of a scenario's file, and how to run and compare it on the command line.
- [Future years](future-years.md): one project with today, 2050 and the policies of both.
- [Studies in the app](ui-studies.md): say how far off a number may be, and see how far the results can move.
- [Run and calibrate in the app](ui-run.md): run a scenario.
- [Results and households](ui-results.md): put the runs side by side.
