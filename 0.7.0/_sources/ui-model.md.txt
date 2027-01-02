# Build a model in the app

**Change the rules, formulas and nests of a model, every setting of a step, what the columns hold and what runs when, and add steps, without opening a file.**
This page is about the models of [the app](ui.md), whose first page shows how to read one, and change a coefficient.

```{raw} html
:file: _generated/showcase/video-app-model.html
```

(formulas)=
## Write a formula

```{raw} html
:file: _generated/showcase/video-write-a-formula.html
```

![A term of auto_ownership open in its row, with p. typed: the coefficients of the model in a list, and beside it the values of the first](ui-formula.png)

Click a formula and type. A list shows what fits, what each name is and its values, and a name that is done turns into a pill. Terms, rules of
**Availability**, **Prepared columns** and **Attributes** are all written this way.

<details>
<summary>What the list has for what you type</summary>

| Type | The list has |
|---|---|
| `p.` | the coefficients of the model, each with its values |
| `hh.`, `person.`, `tour.` | what is known of the household, the person or the tour |
| `workers`, or `work` | every name with that word, whosever data it is |
| `ptype ==` | the values it can have, with what each code means |
| `p.new_name` | a new coefficient with that name, at 0 |

</details>

- **Enter** takes the marked line, and saves the formula when there is nothing to take. A click elsewhere saves too, and **Esc** drops what you wrote.
- **Short names are for typing.** `hh.num_workers` goes into the file by its long name, such as `chooser.num_workers` where a household chooses.
- **A term without a coefficient gets one of its own** in front, at 0, so nothing changes yet: one for each alternative when the rest of the term
  is the same for all.
- **A slip of the pen** is underlined, and the line below says what it may be: *There is no hh.num_wrkers. Did you mean workers?*
- **The name of a term** stands over its formula. Type in it, or put a `#` and the name after the formula.

<details>
<summary>All the keys</summary>

| Key | Does |
|---|---|
| ↑ and ↓ | move in the list |
| Enter or Tab | take the marked line, or save |
| ← and → | step over a name as over one letter |
| Backspace | take out the sign before the caret, or open the name there to type it again |
| Home and End | go to an end of the formula |
| Ctrl+A, then Ctrl+C | copy all of it, as the file has it. A formula that you paste turns into pills |
| Ctrl+Z | take back the last step |
| Ctrl+Space | open the list again after Esc has closed it |
| Ctrl+Enter | save, whatever is said of a name |
| F2, on the name of a term | write its formula |

</details>

On a phone, a formula has a page of its own, with keys for `p.`, `hh.`, `×` and brackets over the keyboard.

![Three phone screens: the list while a name is typed, what can come after it, and the new term in the table](_static/ui-formula-phone.png)

### Rules, attributes and prepared columns

- **Add a rule**, **Add an attribute** or **Add a column** at the top of the tab. Say which alternatives it holds for: one, a group of them, or every alternative.
- **Limit who makes this choice** keeps the step to the choosers that a formula is true for.
- **Delete** is in the editor. A formula that another one still names stays, and the message says which.

(many-numbers)=
(change-many-numbers-at-once)=
## Change many coefficients at once

```{raw} html
:file: _generated/showcase/video-many-numbers.html
```

![Nine numbers of auto_ownership in one frame, and the bar under the table: multiply by 0.9 gives 2.395 to 8.623](ui-many-numbers.png)

Drag over the coefficients, as in a spreadsheet. The bar under the table says what they are, and what they would become.

| To | Do |
|---|---|
| choose a block | drag, or hold Shift and click |
| choose a row, or a column | click its number at the left, or its name at the top |
| multiply all of them, or add to them | use the bar, or type `×0.9` and press Enter |
| give all of them the same number | type it, and press Ctrl+Enter |
| fill down, or to the right | Ctrl+D or Ctrl+R |
| take back your last edit, whole | Ctrl+Z, or **Undo** at the bottom |

<details>
<summary>Copy to a spreadsheet, and paste back</summary>

- **Whole rows take their names with them**, and those of the columns. Pasted back, each number goes to the row and the column of its name, in any order.
- **Numbers alone** go in from the number that you clicked. One number, pasted on many, goes to all of them.
- **All of it is pasted, or nothing.** A name that the table does not have, or a word where a number should be, is said, and no number changes.
- **Numbers are read as your spreadsheet shows them**, such as `1,234.5`, `0,5` or `(0.5)` for less than 0. A blank cell is pasted as a blank.

</details>

<details>
<summary>All the keys</summary>

On a Mac, press ⌘ for Ctrl.

| Key | Does |
|---|---|
| Shift+arrow | choose one more, or one less. With Ctrl too, up to the end |
| Shift+Space, or Ctrl+Space | choose the whole row, or the whole column |
| Ctrl+A | choose the whole table, also the rows that it does not show yet |
| `×0.9`, `x0.9` or `/2`, then Enter | multiply or divide what is chosen, or the one number that you are in |
| a number, then Enter | change this one alone, and go to the one below |
| a number, then Ctrl+Enter | change all that are chosen |
| Delete | make them blank |
| Ctrl+C, Ctrl+X and Ctrl+V | copy, cut and paste |
| Ctrl+Z, then Ctrl+Shift+Z | take back the last edit of the page, then make it again |
| Esc | choose nothing |

</details>

On a phone, a number has keys of its own, with a ±. Tap the number of a row, or drag the round corner, to choose more.

![Three phone screens: a number with its keys under the table, a chosen row with ×0.9 typed, and the row after it](_static/ui-many-numbers-phone.png)

(term-lines)=
## Move, copy and switch off terms

```{raw} html
:file: _generated/showcase/video-term-lines.html
```

![The table of auto_ownership: the term 2 drivers switched off, in grey, and a copy of 3 drivers being written for 5 drivers](ui-term-lines.png)

Click the name of a term to open it.

| To | Do | Or press |
|---|---|---|
| move it | drag it by its name | Alt+↑ or Alt+↓ |
| copy it, with a coefficient of its own | **Copy** | Alt+Shift+↓ |
| switch it off, and on again | **Switch off**, **Switch on** | Ctrl+/ |

What does a term do? Switch it off, and run. It keeps its coefficients, and stays in the file as a comment:

```yaml
utilities:
  # - p.coef_drivers_2[alt] * (chooser.num_drivers == 2)   # 2 drivers
  - p.coef_drivers_3[alt] * (chooser.num_drivers == 3)   # 3 drivers
```

- **A copy starts with the same coefficients**, as coefficients of its own. Change what it is about, such as 3 drivers to 5, and press Enter.
- **Several terms** move or go off together: choose their rows by number.
- **The order is for reading**, and changes no utility. **Undo** takes a move back.

(options-and-nests)=
## Alternatives and nests

![The nests of two and of three or more in a car, picked on the Nests tab, with the bar that moves them or puts them in a new nest](ui-nests-edit.png)

- **Move an alternative**: drag it onto a nest, or click it and pick one under **Move to**. A nest moves the same way, with all that is in it.
- **Make a nest**: click the alternatives it is to hold, type a name and press **Make a nest of them**. It starts at the scale of the nest around it, which
  changes no choice, so you see what your own scale does.
- **Take out the nest** leaves its alternatives in the nest around it.
- **Add an alternative**, on **Alternatives**: give it a name, and an alternative to **start from**. The new one then has the same coefficients, rules, attributes and
  nest, and you change what differs. **Take out** removes an alternative from all of them.

(option-formula)=
(the-whole-utility-of-an-option)=
## The whole utility of an alternative

![The Alternatives tab of auto_ownership: under each number of cars, its utility on one line, with the values in place of the names of the coefficients](ui-option-formula.png)

On **Alternatives** and **Attributes**, each alternative has its terms added up, as one formula.

<details>
<summary>What is left out, filled in and picked</summary>

| In the table | In the alternative's formula |
|---|---|
| a term whose coefficient is 0 or blank for the alternative | left out |
| a term that multiplies an attribute the alternative doesn't have | left out |
| a coefficient, such as `p.car_minutes` | its value, such as 10 |
| an attribute that differs by alternative, such as `by_car` | what the alternative has, such as `places` |

A long formula shows its first terms and **+ 17 more terms**: press it to see them all. Where coefficients differ by a key, such as the purpose of a tour,
pick it at the top of the tab. To change a formula, change its terms on **Utility**.

</details>

## What a household does together

```{raw} html
:file: _generated/showcase/video-app-household.html
```

![The Interactions tab of cdap, with a new coefficient: 0.6 for a full-time worker who stays home with a school child and a preschool child](ui-together.png)

In `cdap`, the members of a household choose [their day together](models/group-and-scheduling.md). **Interactions** has what they gain by doing the same: two people, three, or
all of them. Click a coefficient to change it. **Add a coefficient**, under the tables, is for a group that has none yet: pick who they are and the kind of day.

- **To leave a group out**, make its coefficient 0.
- **How many people choose together**, and which column has their type, is under **Settings**. So is a choice that all of them make at once, such as a tour together.

## Settings of a step

```{raw} html
:file: _generated/showcase/video-app-step-settings.html
```

![The Settings tab of workplace_location: 50 zones sampled for each worker, which was 30, with Undo beside it, and under it how the shadow prices are found](ui-step-settings.png)

**Settings**, the last tab of a model, has a row for each thing that the step can be told. A row says what the setting does and where its value comes from: the
starter, this project, or the standard value that holds when nobody says another. A step that is not a model has them under **Reads** and **Writes**.

| Under | You set |
|---|---|
| **Which zones** | whether each person chooses among all zones or a sample, its size, and how it is drawn ([sampling](models/spec.md#sampling-alternatives)) |
| **Shadow prices** | whether everyone has to fit, the places in each zone, and how the prices are found ([shadow pricing](models/shadow-pricing.md)) |
| **Time windows** | whose hours a tour or trip takes up, and what it knows of the one before |
| **Its own settings** | what this kind of step takes, such as the person types that count as workers |
| **The model** | whether it has nests, what happens to a row with no alternative available, and whose reasons a run keeps |
| **The step** | [blocks](workers-memory-chunks.md#blocks-for-one-step-blocks) and [memory](workers-memory-chunks.md#chunks-chunk-mb) of its own, and the sentence that says what it does |

- **A value in grey** comes from the starter, or is the standard one. Type over it to set your own, and empty the box to have it back.
- **More settings** opens those that one hardly ever changes. One that you change stays in view.
- **Set by the extension** lists what the step's code needs as it is.
- **Add a setting** is for one that has no row yet. A misspelt one, or one that the step does not take, shows under **1 problem**, at the top of the page.

## Add a step

```{raw} html
:file: _generated/showcase/video-app-add-step.html
```

![The page Add a step with the form of a new yes or no model open: its name, what it decides, who chooses and the step it runs after](ui-add-step.png)

**Add a step**, over the run order on the **Models** tab, puts a model or a calculation into the run, after the step that you pick. There are three places to take one from.

- **A new one.** Pick its kind and give it a name. The app writes its files with one term or an even share in them, and opens its page for you to fill in.
- **Ready, and not in the run.** The starter has it, or it is a file of your own `models/` folder. One that you took out has **Put back** instead.
- **From another starter.** Its files are copied into your project.

| A new one | What each row gets | It starts with |
|---|---|---|
| Yes or no | true or false | one constant, 0 |
| One of a list | one of the alternatives you name | a constant for each alternative, 0 |
| One of the zones | a zone, or a row of another table | the size of each zone, by the column you pick |
| Shares from a table | one of the alternatives you name | the same share for each, or a row of shares for each code of a column |
| Python code of your own | a column | [a function](models/write-your-own-step.md) that you fill in, in `packages/<package>/<name>.py` |

Before you add a step that is ready, the app says what would not fit, such as a column that your households do not have. You can add it all the same and put that right
after: until then it has a mark in the run order. **Undo** takes the step out again, with the files that the app made for it.

A step runs in the stage of the one it comes after. So one that is put after a step in a loop runs in each pass of the loop.

## Tables and columns

```{raw} html
:file: _generated/showcase/video-app-tables.html
```

![The table persons on the Project tab: the column age open, with its type, its limits and its unit, and 110 as the largest age, which was 120](ui-tables.png)

**Tables and columns**, on the **Project** tab, says what each column of a table holds. A run checks its inputs against it before the first model, and `check` checks the
formulas. Pick a table at the left, and a column to open its settings.

| Under | You set |
|---|---|
| **Columns** | what a column holds (a whole number, a number, yes or no, text, or one of some codes), its limits, unit and meaning, and whether it may be empty |
| **Worked out by a formula** | [columns](concepts/entities.md#entities) that every model can read, such as `income_in_thousands` |
| **Links** | [which row of another table](concepts/entities.md#links) each row belongs to, or which several rows |
| **Checks** | a formula that every row should meet, and whether the run stops when one does not |

- **Your region has other codes?** Open the column, and change a code or what it means. `check` then finds the formulas that ask for a code that is gone.
- **Add** a column, a formula, a link, a check or a table at the end of each part. One that you added has **Delete**, once nothing reads it.
- **A check of the starter** that does not suit your data can be turned off: **Not checked**.

Your project's `entities.yaml` gets only what is new or other than in the starter ([how the two go together](concepts/changing-a-project.md#package-files)).

## Save as a page

```{raw} html
:file: _generated/showcase/video-save-as-a-page.html
```

**Save as a page** puts what you see into one file, for someone who has no choicegraph. It opens in any browser, on a phone too, and needs no network.

![the page of the tables of a project, with income typed in its search box: the columns of households and persons that have it, what each holds, and a mark on those that the input files must have](ui-saved-tables.png)

| The button is on | The file has | In a terminal |
|---|---|---|
| **Run**, beside the search box of [the graph](ui-run.md#the-graph) | the steps of the model, and what feeds each. <a href="graphs/mtc-loop.html">Open one</a> | [`choicegraph graph -o page.html`](cli.md#graph) |
| **Project**, on **Tables and columns** | every table: what its columns hold, its formulas, links and checks. <a href="graphs/mtc-loop-tables.html">Open one</a> | [`choicegraph tables -o page.html`](cli.md#tables) |

The mark **input** is on each column that the input files must have, with the first step that reads it: a list for whoever prepares your data. Save again after a change.

## The order of the run

```{raw} html
:file: _generated/showcase/video-app-arrange.html
```

![The page Arrange the run: a stage to a row, and a box around those that the loop demand_supply repeats, with its two limits](ui-arrange.png)

**Arrange**, over the run order on the **Models** tab, shows the stages of your packages from top to bottom, as
[`run:`](concepts/packages.md#the-order-of-the-run) in project.yaml has them.

- **Move a stage** by its arrows, or drag it. Over the edge of a loop, it goes in or comes out. **Steps** opens a stage, to move the steps within it.
- **A loop** is a box around the stages it repeats, with [the two limits that end it](ui-run.md#the-limits-of-a-loop). It moves as one. **Take out the loop**
  leaves its stages in the run, each run once. **Put stages in a loop** makes a new one.
- **Take out** a stage, and it is listed under **Not in this run**, with **Put in**.
- **Add a flow** for another way to run the project, such as one without the loop for [a calibration](calibration-targets.md#a-project-with-a-demand-and-supply-loop).
  It starts as a copy of the one that shows. Each flow is a tab, and the [Run tab](ui-run.md) runs any of them.

`check` checks each new order: a stage that reads a column before it is written gets a mark in the run order at the left, and its step says what is missing.

## What an edit writes

Every edit is saved at once to [the files of your project](ui.md#which-file-an-edit-goes-to), and [Undo](ui.md#undo-and-revert) takes it back. One that
the model would not load with is refused with the reason, and nothing is written.
