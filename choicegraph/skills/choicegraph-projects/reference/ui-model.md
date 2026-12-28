<!-- Copied from docs/ui-model.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Build a model in the app

**Change when an option can be chosen, what a term reads, how the options are nested and what runs when, and add steps, without opening a file.**
This page is about the models of [the browser app](ui.md), whose first page shows how to read one, and change its numbers and terms.


## Formulas

![The rule of WALK open in its editor on the Availability tab, with the names that fit what is typed](https://cg.amarin.dev/stable/_images/ui-formula.png)

**Edit**, beside a formula on **Availability**, **Prepared columns** or **Attributes**, opens the editor that terms have. The columns, level of service,
constants and functions that fit show as you type.

- **Add a rule**, **Add an attribute** or **Add a column** at the top of the tab. Say which options it holds for: one, a group of them, or every option.
- **Limit who makes this choice** keeps the step to the choosers that a formula is true for.
- **Delete** is in the editor. A formula that another one still names stays, and the message says which.

## Options and nests

![The nests of two and of three or more in a car, picked on the Nests tab, with the bar that moves them or puts them in a new nest](https://cg.amarin.dev/stable/_images/ui-nests-edit.png)

- **Move an option**: drag it onto a nest, or click it and pick one under **Move to**. A nest moves the same way, with all that is in it.
- **Make a nest**: click the options it is to hold, type a name and press **Make a nest of them**. It starts at the scale of the nest around it, which
  changes no choice, so you see what your own number does.
- **Take out the nest** leaves its options in the nest around it.
- **Add an option**, on **Alternatives**: give it a name, and an option to **start from**. The new one then has the same coefficients, rules, attributes and
  nest, and you change what differs. **Take out** removes an option from all of them.

## Add a step


![The page Add a step with the form of a new yes or no model open: its name, what it decides, who chooses and the step it runs after](https://cg.amarin.dev/stable/_images/ui-add-step.png)

**Add a step**, over the run order on the **Models** tab, puts a model or a calculation into the run, after the step that you pick. There are three places to take one from.

- **A new one.** Pick its kind and give it a name. The app writes its files with one term or an even share in them, and opens its page for you to fill in.
- **Ready, and not in the run.** The starter has it, or it is a file of your own `models/` folder. One that you took out is here too.
- **From another starter.** Its files are copied into your project.

| A new one | What each row gets | It starts with |
|---|---|---|
| Yes or no | true or false | one constant, 0 |
| One of a list | one of the options you name | a constant for each option, 0 |
| One of the zones | a zone, or a row of another table | the size of each zone, by the column you pick |
| Shares from a table | one of the options you name | the same share for each, or a row of shares for each code of a column |
| Python code of your own | a column | [a function](https://cg.amarin.dev/stable/models/write-your-own-step.html) that you fill in, in `packages/<package>/<name>.py` |

Before you add a step that is ready, the app says what would not fit, such as a column that your households do not have. You can add it all the same and put that right
after: until then it has a mark in the run order. **Undo** takes the step out again, with the files that the app made for it.

A step runs in the stage of the one it comes after. So one that is put after a step in a loop runs in each pass of the loop.

## The order of the run


![The page Arrange the run: a stage to a row, and a box around those that the loop demand_supply repeats, with its two limits](https://cg.amarin.dev/stable/_images/ui-arrange.png)

**Arrange**, over the run order on the **Models** tab, shows the stages of your packages from top to bottom, as
[`run:`](packages.md#the-order-of-the-run) in project.yaml has them.

- **Move a stage** by its arrows, or drag it. Over the edge of a loop, it goes in or comes out. **Steps** opens a stage, to move the steps within it.
- **A loop** is a box around the stages it repeats, with [the two limits that end it](ui-run.md#the-limits-of-a-loop). It moves as one. **Take out the loop**
  leaves its stages in the run, each run once. **Put stages in a loop** makes a new one.
- **Take out** a stage, and it is listed under **Not in this run**, with **Put in**.
- **Add a flow** for another way to run the project, such as one without the loop for [a calibration](calibration-targets.md#a-project-with-a-demand-and-supply-loop).
  It starts as a copy of the one that shows. Each flow is a tab, and the [Run tab](ui-run.md) runs any of them.

Lint checks each new order: a stage that reads a column before it is written gets a mark in the run order at the left, and its step says what is missing.

## What an edit writes

Every edit is saved at once to [the files of your project](ui.md#which-file-an-edit-goes-to), and [Undo](ui.md#undo-and-revert) takes it back. One that
the model would not load with is refused with the reason, and nothing is written.
