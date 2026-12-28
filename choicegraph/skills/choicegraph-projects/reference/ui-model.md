<!-- Copied from docs/ui-model.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Build a model in the app

**Change when an option can be chosen, what a term reads, how the options are nested and what runs when, without opening a file.**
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
